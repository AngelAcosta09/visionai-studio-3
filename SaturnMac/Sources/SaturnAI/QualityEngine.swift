import Accelerate
import CoreGraphics
import Foundation
import ImageIO

// Hito M6 (§2.3 y §7): motor de calidad de imagen (`QualityEngine`) usando exclusivamente
// `Accelerate / vImage` (convolución Laplaciana 3×3 para nitidez/borrosidad + histograma de
// luminancia para exposición). < 15 MB de RAM, < 2 ms por imagen, 0 dependencias externas.
// Trampas §8.1 y §8.7: `autoreleasepool` y decodificación acotada a <= 512 px.

public struct QualityAssessment: Codable, Sendable, Equatable {
    /// Varianza de la respuesta Laplaciana (mayor = más nítida).
    public let sharpnessScore: Double
    /// Luminancia media normalizada en 0...1.
    public let meanLuminance: Double
    /// Fracción de píxeles oscuros (< 0.12) y quemados (> 0.92).
    public let shadowClippedRatio: Double
    public let highlightClippedRatio: Double
    public let isBlurry: Bool
    /// `"subexpuesta" | "correcta" | "sobreexpuesta"`
    public let exposureLabel: String

    public init(
        sharpnessScore: Double,
        meanLuminance: Double,
        shadowClippedRatio: Double,
        highlightClippedRatio: Double,
        isBlurry: Bool,
        exposureLabel: String
    ) {
        self.sharpnessScore = sharpnessScore
        self.meanLuminance = meanLuminance
        self.shadowClippedRatio = shadowClippedRatio
        self.highlightClippedRatio = highlightClippedRatio
        self.isBlurry = isBlurry
        self.exposureLabel = exposureLabel
    }

    public var jsonString: String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        guard let data = try? encoder.encode(self),
              let str = String(data: data, encoding: .utf8)
        else { return "{}" }
        return str
    }
}

public enum QualityEngine {
    /// Tope de resolución de análisis (trampa §8.7: nunca cargar RAW de 48 MP).
    public static let analysisMaxPixelSize = 512
    /// Umbral por debajo del cual una foto se considera borrosa/desenfocada.
    public static let defaultBlurThreshold: Double = 85.0

    /// Analiza un archivo de imagen en disco decodificándolo acotado (<= 512 px) en `autoreleasepool`.
    public static func analyze(url: URL, blurThreshold: Double = defaultBlurThreshold) -> QualityAssessment? {
        autoreleasepool { () -> QualityAssessment? in
            guard let cgImage = loadBoundedImage(at: url, maxPixelSize: analysisMaxPixelSize) else {
                return nil
            }
            return analyze(cgImage: cgImage, blurThreshold: blurThreshold)
        }
    }

    /// Analiza un `CGImage` ya acotado mediante `vImageConvolve_Planar8` (Laplaciano 3×3) y `vDSP`.
    public static func analyze(cgImage: CGImage, blurThreshold: Double = defaultBlurThreshold) -> QualityAssessment? {
        autoreleasepool { () -> QualityAssessment? in
            let w = min(cgImage.width, analysisMaxPixelSize)
            let h = min(cgImage.height, analysisMaxPixelSize)
            guard w >= 4, h >= 4 else { return nil }

            // Convertir a escala de grises 8 bits (1 byte/píxel) de forma determinista.
            var gray = [UInt8](repeating: 0, count: w * h)
            let graySpace = CGColorSpaceCreateDeviceGray()
            let rendered = gray.withUnsafeMutableBytes { rawBuf -> Bool in
                guard let base = rawBuf.baseAddress,
                      let ctx = CGContext(
                          data: base, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
                          space: graySpace, bitmapInfo: CGImageAlphaInfo.none.rawValue)
                else { return false }
                ctx.interpolationQuality = .low
                ctx.draw(cgImage, in: CGRect(x: 0, y: 0, width: w, height: h))
                return true
            }
            guard rendered else { return nil }

            // 1) Histograma de luminancia vía Accelerate vImageHistogramCalculation_Planar8.
            var histogram = [vImagePixelCount](repeating: 0, count: 256)
            gray.withUnsafeMutableBytes { srcRaw in
                var srcBuf = vImage_Buffer(
                    data: srcRaw.baseAddress,
                    height: vImagePixelCount(h),
                    width: vImagePixelCount(w),
                    rowBytes: w)
                histogram.withUnsafeMutableBufferPointer { histPtr in
                    if let base = histPtr.baseAddress {
                        _ = vImageHistogramCalculation_Planar8(&srcBuf, base, vImage_Flags(kvImageNoFlags))
                    }
                }
            }

            let totalPixels = Double(w * h)
            var weightedSum = 0.0
            var darkCount: vImagePixelCount = 0
            var brightCount: vImagePixelCount = 0
            for bin in 0..<256 {
                let count = histogram[bin]
                weightedSum += Double(bin) * Double(count)
                if bin < 30 { darkCount += count }
                if bin > 235 { brightCount += count }
            }
            let meanLum = (weightedSum / totalPixels) / 255.0
            let shadowRatio = Double(darkCount) / totalPixels
            let highlightRatio = Double(brightCount) / totalPixels

            // 2) Convolución Laplaciana 3×3 en PlanarF con Accelerate vImageConvolve_PlanarF.
            var floatSrc = [Float](repeating: 0, count: w * h)
            vDSP_vfltu8(gray, 1, &floatSrc, 1, vDSP_Length(w * h))

            var laplacian = [Float](repeating: 0, count: w * h)
            let kernel: [Float] = [
                 0,  1,  0,
                 1, -4,  1,
                 0,  1,  0,
            ]
            floatSrc.withUnsafeMutableBytes { srcRaw in
                laplacian.withUnsafeMutableBytes { dstRaw in
                    var srcBuf = vImage_Buffer(
                        data: srcRaw.baseAddress,
                        height: vImagePixelCount(h),
                        width: vImagePixelCount(w),
                        rowBytes: w * MemoryLayout<Float>.size)
                    var dstBuf = vImage_Buffer(
                        data: dstRaw.baseAddress,
                        height: vImagePixelCount(h),
                        width: vImagePixelCount(w),
                        rowBytes: w * MemoryLayout<Float>.size)
                    _ = vImageConvolve_PlanarF(
                        &srcBuf, &dstBuf, nil, 0, 0, kernel, 3, 3, 0, vImage_Flags(kvImageEdgeExtend))
                }
            }

            // Varianza del Laplaciano con vDSP (E[X²] - E[X]²).
            var meanLap: Float = 0
            var meanSqLap: Float = 0
            vDSP_meanv(laplacian, 1, &meanLap, vDSP_Length(laplacian.count))
            vDSP_measqv(laplacian, 1, &meanSqLap, vDSP_Length(laplacian.count))
            let variance = max(0.0, Double(meanSqLap - meanLap * meanLap))

            let exposureLabel: String
            if meanLum < 0.22 || shadowRatio > 0.55 {
                exposureLabel = "subexpuesta"
            } else if meanLum > 0.82 || highlightRatio > 0.45 {
                exposureLabel = "sobreexpuesta"
            } else {
                exposureLabel = "correcta"
            }

            return QualityAssessment(
                sharpnessScore: variance,
                meanLuminance: meanLum,
                shadowClippedRatio: shadowRatio,
                highlightClippedRatio: highlightRatio,
                isBlurry: variance < blurThreshold,
                exposureLabel: exposureLabel)
        }
    }

    /// Helper compartido en `SaturnAI` para decodificar imágenes acotadas (§8.1 + §8.7).
    static func loadBoundedImage(at url: URL, maxPixelSize: Int = 512) -> CGImage? {
        autoreleasepool { () -> CGImage? in
            guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceShouldCacheImmediately: false,
                kCGImageSourceThumbnailMaxPixelSize: maxPixelSize,
            ]
            return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
        }
    }
}
