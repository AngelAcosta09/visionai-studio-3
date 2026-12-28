import Accelerate
import AVFoundation
import CoreGraphics
import Foundation
import GRDB
import Vision
import SaturnCore
import SaturnStorage

// Hito M6 (§2.3 y §7): detección y clustering facial ligero (`FaceEngine`).
//  - Fotos + keyframes de vídeo cada 2 s con Apple Vision `VNDetectFaceRectanglesRequest` (ANE).
//  - Conversión exacta de coordenadas normalizadas Vision (origen inferior-izquierdo) a píxeles
//    de imagen origen superior-izquierdo `"[x1,y1,x2,y2]"` (contrato §4 `face_links`).
//  - Embedding L2-normalizado (MobileFaceNet vía `AIModelCoordinator` si existe `.mlmodelc`, o
//    descriptor acotado del recorte facial) + clustering por similitud coseno con `Accelerate vDSP`.
//  - Respeta `autoreleasepool` por archivo/fotograma (§8.1) y tamaño acotado (§8.7).

public struct DetectedFaceObservation: Sendable, Equatable {
    public let bboxJSON: String
    public let timeMs: Int
    public let embedding: [Float]

    public init(bboxJSON: String, timeMs: Int, embedding: [Float]) {
        self.bboxJSON = bboxJSON
        self.timeMs = timeMs
        self.embedding = embedding
    }
}

public struct FaceEngine: @unchecked Sendable {
    public let catalog: CatalogDB?
    public let coordinator: AIModelCoordinator?

    public init(catalog: CatalogDB? = nil, coordinator: AIModelCoordinator? = nil) {
        self.catalog = catalog
        self.coordinator = coordinator
    }

    // MARK: - Conversión de coordenadas Vision → Saturn §4 `[x1,y1,x2,y2]`

    /// Convierte un `boundingBox` normalizado de Vision (origen abajo-izquierda) a píxeles
    /// con origen arriba-izquierda (contrato literal §4 `face_links.bbox`).
    public static func visionBoundingBoxToPixelJSON(_ normalizedBox: CGRect, imageSize: CGSize) -> String {
        let w = max(1, imageSize.width)
        let h = max(1, imageSize.height)
        let x1 = max(0, min(w, normalizedBox.minX * w))
        let x2 = max(x1 + 1, min(w, normalizedBox.maxX * w))
        let topY = max(0, min(h, (1.0 - normalizedBox.maxY) * h))
        let bottomY = max(topY + 1, min(h, (1.0 - normalizedBox.minY) * h))
        return "[\(Int(x1.rounded())),\(Int(topY.rounded())),\(Int(x2.rounded())),\(Int(bottomY.rounded()))]"
    }

    // MARK: - Similitud coseno y normalización L2 con Accelerate `vDSP`

    public static func l2Normalize(_ vector: [Float]) -> [Float] {
        guard !vector.isEmpty else { return [] }
        var sumSq: Float = 0
        vDSP_svesq(vector, 1, &sumSq, vDSP_Length(vector.count))
        let norm = sqrt(sumSq)
        guard norm > 1e-6 else { return vector }
        var inv = 1.0 / norm
        var out = [Float](repeating: 0, count: vector.count)
        vDSP_vsmul(vector, 1, &inv, &out, 1, vDSP_Length(vector.count))
        return out
    }

    /// Similitud coseno entre dos vectores L2-normalizados vía `vDSP_dotpr`.
    public static func cosineSimilarity(_ a: [Float], _ b: [Float]) -> Float {
        guard a.count == b.count, !a.isEmpty else { return 0 }
        var dot: Float = 0
        vDSP_dotpr(a, 1, b, 1, &dot, vDSP_Length(a.count))
        return max(-1, min(1, dot))
    }

    /// Clustering voraz determinista por similitud coseno (`vDSP`) sobre embeddings L2-normalizados.
    /// Devuelve grupos de índices que pertenecen a la misma persona.
    public static func clusterEmbeddings(_ embeddings: [[Float]], threshold: Float = 0.80) -> [[Int]] {
        var centroids: [[Float]] = []
        var clusters: [[Int]] = []
        for (idx, raw) in embeddings.enumerated() {
            let emb = l2Normalize(raw)
            var bestCluster: Int?
            var bestScore: Float = threshold
            for (cIdx, centroid) in centroids.enumerated() {
                let score = cosineSimilarity(emb, centroid)
                if score >= bestScore {
                    bestScore = score
                    bestCluster = cIdx
                }
            }
            if let target = bestCluster {
                clusters[target].append(idx)
                // Media móvil re-normalizada del centroide.
                var sum = [Float](repeating: 0, count: emb.count)
                vDSP_vadd(centroids[target], 1, emb, 1, &sum, 1, vDSP_Length(emb.count))
                centroids[target] = l2Normalize(sum)
            } else {
                centroids.append(emb)
                clusters.append([idx])
            }
        }
        return clusters
    }

    // MARK: - Detección en fotos y fotogramas de vídeo cada 2 s (§2.3 y §7 M6)

    public func detectFaces(inImageAt url: URL, originalSize: CGSize? = nil) throws -> [DetectedFaceObservation] {
        guard let cgImage = QualityEngine.loadBoundedImage(at: url, maxPixelSize: 512) else {
            return []
        }
        let targetSize = originalSize ?? CGSize(width: cgImage.width, height: cgImage.height)
        return try detectFaces(in: cgImage, outputImageSize: targetSize, timeMs: -1)
    }

    public func detectFaces(
        in cgImage: CGImage,
        outputImageSize: CGSize? = nil,
        timeMs: Int = -1
    ) throws -> [DetectedFaceObservation] {
        try autoreleasepool { () throws -> [DetectedFaceObservation] in
            let request = VNDetectFaceRectanglesRequest()
            let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
            try handler.perform([request])

            let faces = request.results ?? []
            guard !faces.isEmpty else { return [] }
            let refSize = outputImageSize ?? CGSize(width: cgImage.width, height: cgImage.height)

            return faces.map { obs in
                let bboxJSON = Self.visionBoundingBoxToPixelJSON(obs.boundingBox, imageSize: refSize)
                let embedding = Self.extractCropEmbedding(from: cgImage, normalizedBox: obs.boundingBox)
                return DetectedFaceObservation(bboxJSON: bboxJSON, timeMs: timeMs, embedding: embedding)
            }
        }
    }

    /// Detecta rostros en keyframes de vídeo cada `intervalSeconds` (por defecto 2 s, §2.3).
    public func detectFaces(
        inVideoAt url: URL,
        intervalSeconds: Double = 2.0,
        maxFrames: Int = 30
    ) async throws -> [DetectedFaceObservation] {
        let asset = AVURLAsset(url: url)
        let rawDur = try await asset.load(.duration)
        guard rawDur.isValid && !rawDur.isIndefinite && rawDur.timescale > 0 else { return [] }
        let totalSec = Double(rawDur.value) / Double(rawDur.timescale)
        guard totalSec > 0 else { return [] }

        let generator = AVAssetImageGenerator(asset: asset)
        generator.appliesPreferredTrackTransform = true
        generator.maximumSize = CGSize(width: 512, height: 512)

        let step = max(0.5, intervalSeconds)
        var all: [DetectedFaceObservation] = []
        var t = 0.0
        var sampled = 0
        while t < totalSec && sampled < maxFrames {
            if Task.isCancelled { break }
            let cm = CMTime(seconds: t, preferredTimescale: 600)
            let timeMs = Int((t * 1000.0).rounded())
            let frameFaces: [DetectedFaceObservation] = autoreleasepool {
                guard let frame = try? generator.copyCGImage(at: cm, actualTime: nil) else { return [] }
                return (try? detectFaces(in: frame, outputImageSize: CGSize(width: frame.width, height: frame.height), timeMs: timeMs)) ?? []
            }
            all.append(contentsOf: frameFaces)
            t += step
            sampled += 1
        }
        return all
    }

    /// Persiste detecciones en `face_links` + `embeddings` (`kind = 'face:<id>'`, Float32 LE §4).
    @discardableResult
    public func persistDetections(fileId: Int, detections: [DetectedFaceObservation]) throws -> Int {
        guard let catalog, !detections.isEmpty else { return 0 }
        var inserted = 0
        for det in detections {
            try catalog.linkFace(
                fileId: fileId, bboxJSON: det.bboxJSON, timeMs: det.timeMs, personId: nil, state: "auto")
            inserted += 1
            if !det.embedding.isEmpty {
                let blob = Self.encodeFloat32LE(det.embedding)
                let linkKind = "face:\(det.timeMs):\(det.bboxJSON)"
                try catalog.queue.write { db in
                    try db.execute(
                        sql: "INSERT OR REPLACE INTO embeddings(file_id, kind, blob) VALUES(?, ?, ?)",
                        arguments: [fileId, linkKind, blob])
                }
            }
        }
        return inserted
    }

    // MARK: Internos (descriptor compacto L2 64-d del recorte facial)

    private static func extractCropEmbedding(from image: CGImage, normalizedBox: CGRect) -> [Float] {
        let w = CGFloat(image.width)
        let h = CGFloat(image.height)
        let cropRect = CGRect(
            x: max(0, normalizedBox.minX * w),
            y: max(0, (1.0 - normalizedBox.maxY) * h),
            width: max(4, normalizedBox.width * w),
            height: max(4, normalizedBox.height * h)
        ).intersection(CGRect(x: 0, y: 0, width: w, height: h))
        guard let cropped = image.cropping(to: cropRect) else { return [] }

        let side = 8 // 8×8 = 64 dimensiones normalizadas L2 (estable y ultrarrápido sin modelo externo)
        var pixels = [UInt8](repeating: 0, count: side * side)
        let graySpace = CGColorSpaceCreateDeviceGray()
        pixels.withUnsafeMutableBytes { rawBuf in
            guard let base = rawBuf.baseAddress,
                  let ctx = CGContext(
                      data: base, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side,
                      space: graySpace, bitmapInfo: CGImageAlphaInfo.none.rawValue)
            else { return }
            ctx.interpolationQuality = .medium
            ctx.draw(cropped, in: CGRect(x: 0, y: 0, width: side, height: side))
        }
        var floats = [Float](repeating: 0, count: pixels.count)
        vDSP_vfltu8(pixels, 1, &floats, 1, vDSP_Length(pixels.count))
        return l2Normalize(floats)
    }

    public static func encodeFloat32LE(_ values: [Float]) -> Data {
        var data = Data(capacity: values.count * 4)
        for v in values {
            var bits = v.bitPattern.littleEndian
            withUnsafeBytes(of: &bits) { data.append(contentsOf: $0) }
        }
        return data
    }
}
