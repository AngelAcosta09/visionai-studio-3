import CoreGraphics
import Foundation
import GRDB
import Vision
import SaturnCore
import SaturnStorage

// Hito M6 (§2.3 y §7): clasificación de imágenes con Apple Vision `VNClassifyImageRequest`
// (corre en Apple Neural Engine, ~45 MB RAM, 0 MB de descarga) mapeada a las temáticas en
// español de Saturn, persistiendo en `analyses` y `library_analysis_suggestions` (§4 literal).

public struct ClassificationResult: Sendable, Equatable {
    public let category: String
    public let top3: [(label: String, score: Double)]
    public let autoTags: [String]

    public static func == (lhs: ClassificationResult, rhs: ClassificationResult) -> Bool {
        lhs.category == rhs.category && lhs.autoTags == rhs.autoTags && lhs.top3.count == rhs.top3.count
    }
}

public struct VisionClassifier: @unchecked Sendable {
    public let catalog: CatalogDB?

    public init(catalog: CatalogDB? = nil) {
        self.catalog = catalog
    }

    /// Mapeo determinista de taxonomía Apple Vision → temáticas en español de Saturn (§7 M6).
    public static func mapIdentifierToTematica(_ identifier: String) -> String {
        let low = identifier.lowercased()
        let rules: [(keywords: [String], tematica: String)] = [
            (["person", "people", "portrait", "face", "selfie", "crowd", "smile", "child", "wedding"], "Personas y retratos"),
            (["dog", "cat", "pet", "animal", "bird", "horse", "wildlife", "insect", "fish"], "Mascotas y animales"),
            (["food", "meal", "dish", "drink", "coffee", "dessert", "fruit", "restaurant", "cake", "pizza"], "Comida"),
            (["beach", "ocean", "sea", "mountain", "forest", "landscape", "sunset", "sky", "lake", "river", "waterfall", "valley"], "Paisajes"),
            (["flower", "plant", "tree", "garden", "botanical", "leaf", "nature"], "Naturaleza"),
            (["building", "architecture", "city", "street", "bridge", "house", "interior", "room", "church", "tower"], "Arquitectura"),
            (["car", "vehicle", "bicycle", "motorcycle", "train", "airplane", "boat", "ship", "bus"], "Vehículos"),
            (["document", "text", "screenshot", "receipt", "paper", "book", "handwriting", "sign", "chart", "screen"], "Documentos y capturas"),
            (["sport", "soccer", "football", "basketball", "tennis", "gym", "running", "cycling", "swimming"], "Deportes"),
            (["art", "painting", "drawing", "sculpture", "illustration", "music", "concert", "stage"], "Arte y cultura"),
            (["night", "fireworks", "party", "celebration", "holiday", "christmas"], "Eventos"),
        ]
        for rule in rules {
            if rule.keywords.contains(where: { low.contains($0) }) {
                return rule.tematica
            }
        }
        return "General"
    }

    /// Clasifica una imagen en disco usando una miniatura <= 512 px dentro de `autoreleasepool` (§8.1/§8.7).
    public func classify(url: URL) throws -> ClassificationResult? {
        guard let cgImage = QualityEngine.loadBoundedImage(at: url, maxPixelSize: 512) else {
            return nil
        }
        return try classify(cgImage: cgImage)
    }

    public func classify(cgImage: CGImage) throws -> ClassificationResult {
        try autoreleasepool { () throws -> ClassificationResult in
            let request = VNClassifyImageRequest()
            let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
            try handler.perform([request])

            let observations = (request.results ?? [])
                .filter { $0.confidence >= 0.12 }
                .sorted { $0.confidence > $1.confidence }

            var categoryScores: [String: Double] = [:]
            var autoTags: [String] = []
            for obs in observations.prefix(12) {
                let tema = Self.mapIdentifierToTematica(obs.identifier)
                categoryScores[tema] = max(categoryScores[tema] ?? 0, Double(obs.confidence))
                if autoTags.count < 8 {
                    autoTags.append(obs.identifier.replacingOccurrences(of: "_", with: " "))
                }
            }

            let ranked = categoryScores
                .map { (label: $0.key, score: $0.value) }
                .sorted { lhs, rhs in
                    if lhs.score != rhs.score { return lhs.score > rhs.score }
                    return lhs.label < rhs.label
                }

            let top3 = Array(ranked.prefix(3))
            let primary = top3.first?.label ?? "General"
            return ClassificationResult(category: primary, top3: top3, autoTags: autoTags)
        }
    }

    /// Persiste clasificación + calidad + conteo de rostros en `analyses` y `library_analysis_suggestions` (§4 literal).
    public func persistAnalysis(
        fileId: Int,
        hash: String?,
        classification: ClassificationResult?,
        quality: QualityAssessment?,
        faceCount: Int?
    ) throws {
        guard let catalog else { return }
        let now = Date().timeIntervalSince1970
        let top3JSON: String? = classification.flatMap { c in
            let pairs = c.top3.map { ["label": $0.label, "score": String(format: "%.3f", $0.score)] }
            guard let data = try? JSONSerialization.data(withJSONObject: pairs) else { return nil }
            return String(data: data, encoding: .utf8)
        }
        let tagsJSON: String? = classification.flatMap { c in
            guard let data = try? JSONEncoder().encode(c.autoTags) else { return nil }
            return String(data: data, encoding: .utf8)
        }

        try catalog.queue.write { db in
            let hashSQL = hash.map(CatalogSQL.quote) ?? "NULL"
            let catSQL = classification.map { CatalogSQL.quote($0.category) } ?? "NULL"
            let top3SQL = top3JSON.map(CatalogSQL.quote) ?? "NULL"
            let tagsSQL = tagsJSON.map(CatalogSQL.quote) ?? "NULL"
            let qualSQL = quality.map { CatalogSQL.quote($0.jsonString) } ?? "NULL"
            let facesSQL = CatalogSQL.int(faceCount)
            try db.execute(sql: """
                INSERT INTO analyses(file_id, hash, category, top3, auto_tags, quality, n_faces, analyzed_at)
                VALUES(\(CatalogSQL.int(fileId)), \(hashSQL), \(catSQL), \(top3SQL), \(tagsSQL),
                       \(qualSQL), \(facesSQL), \(now))
                ON CONFLICT(file_id) DO UPDATE SET
                    hash = COALESCE(excluded.hash, analyses.hash),
                    category = COALESCE(excluded.category, analyses.category),
                    top3 = COALESCE(excluded.top3, analyses.top3),
                    auto_tags = COALESCE(excluded.auto_tags, analyses.auto_tags),
                    quality = COALESCE(excluded.quality, analyses.quality),
                    n_faces = COALESCE(excluded.n_faces, analyses.n_faces),
                    analyzed_at = excluded.analyzed_at
                """)

            if let classification {
                try db.execute(sql: "DELETE FROM library_analysis_suggestions WHERE file_id = \(CatalogSQL.int(fileId))")
                for (rankIdx, item) in classification.top3.enumerated() {
                    try db.execute(sql: """
                        INSERT OR REPLACE INTO library_analysis_suggestions(file_id, label, score, rank)
                        VALUES(\(CatalogSQL.int(fileId)), \(CatalogSQL.quote(item.label)), \(item.score), \(rankIdx + 1))
                        """)
                }
            }
        }
    }
}
