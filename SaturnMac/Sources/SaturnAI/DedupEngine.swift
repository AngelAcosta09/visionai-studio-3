import CryptoKit
import Foundation
import GRDB
import Vision
import SaturnCore
import SaturnStorage

// Hito M6 (§2.3 y §7): motor de duplicados en 3 etapas (`DedupEngine`).
//  1) Agrupar por tamaño exacto (`size`) — descarta al instante todos los archivos únicos.
//  2) SHA-256 parcial (primeros + últimos 64 KiB) → SHA-256 completo por streaming en bloques
//     de 1 MiB usando `CryptoKit.SHA256` (< 20 MB RAM, acelerado por ARMv8 Crypto).
//  3) Similares visuales con Apple Vision `VNGenerateImageFeaturePrintRequest` + `computeDistance`
//     sobre miniaturas <= 512 px en `autoreleasepool` (§8.1/§8.7).
//  Soporta los 3 alcances de §7 M6: biblioteca completa, dentro de una carpeta y carpeta protegida
//  contra el resto (marcando decisiones en `dup_keeps` del DDL §4).

public enum DedupScope: Sendable, Equatable, Hashable {
    case entireLibrary
    case withinFolder(String)
    /// Protege los archivos dentro de la carpeta indicada frente a duplicados fuera de ella.
    case protectedFolderAgainstRest(String)
}

public enum DedupGroupKind: String, Sendable, Equatable {
    case exactSHA256
    case visualSimilar
}

public struct DuplicateGroup: Identifiable, Sendable, Equatable {
    public let id: String
    public let kind: DedupGroupKind
    /// Distancia Vision (0 = idéntico; en exactos es 0).
    public let distance: Float
    public let files: [FileRow]
    /// IDs recomendados para conservar (p.ej. los de la carpeta protegida o el más antiguo).
    public let recommendedKeepIds: Set<Int>

    public init(
        id: String,
        kind: DedupGroupKind,
        distance: Float,
        files: [FileRow],
        recommendedKeepIds: Set<Int>
    ) {
        self.id = id
        self.kind = kind
        self.distance = distance
        self.files = files
        self.recommendedKeepIds = recommendedKeepIds
    }

    public var similarityPercentage: Int {
        if kind == .exactSHA256 { return 100 }
        let clamped = max(0, min(1, 1.0 - Double(distance) / 2.0))
        return Int((clamped * 100).rounded())
    }
}

public struct DedupReport: Sendable, Equatable {
    public let exactGroups: [DuplicateGroup]
    public let visualGroups: [DuplicateGroup]
    public let scannedCount: Int
    public let elapsedMS: Double

    public var totalGroupCount: Int { exactGroups.count + visualGroups.count }
}

public struct DedupEngine: @unchecked Sendable {
    public let catalog: CatalogDB

    public init(catalog: CatalogDB) {
        self.catalog = catalog
    }

    // MARK: - Hashing streaming CryptoKit (< 20 MB RAM, §2.3)

    /// Hash parcial rápido (primeros 64 KiB + últimos 64 KiB + tamaño).
    public static func partialSHA256(url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        let attrs = try FileManager.default.attributesOfItem(atPath: url.path)
        let fileSize = (attrs[.size] as? NSNumber)?.uint64Value ?? 0

        var hasher = SHA256()
        var sizeLE = fileSize.littleEndian
        withUnsafeBytes(of: &sizeLE) { hasher.update(bufferPointer: $0) }

        let chunk = 64 * 1024
        if let head = try handle.read(upToCount: chunk), !head.isEmpty {
            hasher.update(data: head)
        }
        if fileSize > UInt64(chunk) {
            try handle.seek(toOffset: fileSize - UInt64(chunk))
            if let tail = try handle.read(upToCount: chunk), !tail.isEmpty {
                hasher.update(data: tail)
            }
        }
        return hexString(hasher.finalize())
    }

    /// SHA-256 completo por streaming en bloques de 1 MiB (§2.3: hardware ARMv8 Crypto).
    public static func fullSHA256(url: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        let blockSize = 1024 * 1024
        while true {
            let chunk: Data? = autoreleasepool {
                try? handle.read(upToCount: blockSize)
            }
            guard let chunk, !chunk.isEmpty else { break }
            hasher.update(data: chunk)
        }
        return hexString(hasher.finalize())
    }

    private static func hexString(_ digest: SHA256.Digest) -> String {
        digest.map { String(format: "%02x", $0) }.joined()
    }

    // MARK: - Embudo completo (exactos + opcionalmente similares visuales)

    public func findDuplicates(
        scope: DedupScope = .entireLibrary,
        includeVisualSimilar: Bool = true,
        visualDistanceThreshold: Float = 0.35
    ) throws -> DedupReport {
        let t0 = Date().timeIntervalSince1970 * 1000
        let allFiles = try fetchCandidateFiles(scope: scope)
        let protectedPrefix: String? = {
            if case .protectedFolderAgainstRest(let dir) = scope {
                return URL(fileURLWithPath: dir).standardizedFileURL.path
            }
            return nil
        }()

        // ——— Etapa 1: agrupar por tamaño exacto.
        var bySize: [Int: [FileRow]] = [:]
        for file in allFiles {
            let size = resolvedFileSize(file)
            guard size > 0 else { continue }
            bySize[size, default: []].append(file)
        }

        // ——— Etapa 2: SHA-256 parcial → SHA-256 completo por streaming.
        var byFullHash: [String: [FileRow]] = [:]
        for (_, sameSize) in bySize where sameSize.count >= 2 {
            var byPartial: [String: [FileRow]] = [:]
            for file in sameSize {
                let url = URL(fileURLWithPath: file.path)
                guard let partial = try? Self.partialSHA256(url: url) else { continue }
                byPartial[partial, default: []].append(file)
            }
            for (partial, partialMatches) in byPartial where partialMatches.count >= 2 {
                for file in partialMatches {
                    let url = URL(fileURLWithPath: file.path)
                    guard let full = try? Self.fullSHA256(url: url) else { continue }
                    byFullHash[full, default: []].append(file)
                    try? persistFingerprint(file: file, partial: partial, full: full)
                }
            }
        }

        var exactGroups: [DuplicateGroup] = []
        var exactFileIds = Set<Int>()
        for (hash, groupFiles) in byFullHash where groupFiles.count >= 2 {
            let sorted = groupFiles.sorted { ($0.mtime ?? 0) < ($1.mtime ?? 0) }
            if let protectedPrefix {
                let hasProtected = sorted.contains { isUnder($0.path, prefix: protectedPrefix) }
                let hasOutside = sorted.contains { !isUnder($0.path, prefix: protectedPrefix) }
                guard hasProtected && hasOutside else { continue }
            }
            let keeps = computeRecommendedKeeps(for: sorted, protectedPrefix: protectedPrefix)
            for f in sorted { exactFileIds.insert(f.id) }
            exactGroups.append(DuplicateGroup(
                id: "sha-\(hash.prefix(16))",
                kind: .exactSHA256,
                distance: 0,
                files: sorted,
                recommendedKeepIds: keeps))
        }
        exactGroups.sort { ($0.files.first?.size ?? 0) > ($1.files.first?.size ?? 0) }

        // ——— Etapa 3: similares visuales vía Apple Vision `VNGenerateImageFeaturePrintRequest` (§2.3).
        var visualGroups: [DuplicateGroup] = []
        if includeVisualSimilar {
            let photoCandidates = allFiles.filter { $0.isVideo == 0 && !exactFileIds.contains($0.id) }
            // Acotamos comparaciones por pasada para mantener respuesta fluida en M1 8 GB.
            let bounded = Array(photoCandidates.prefix(600))
            var prints: [(FileRow, VNFeaturePrintObservation)] = []
            prints.reserveCapacity(bounded.count)
            for file in bounded {
                if let fp = Self.computeFeaturePrint(url: URL(fileURLWithPath: file.path)) {
                    prints.append((file, fp))
                }
            }

            var visited = Set<Int>()
            for i in 0..<prints.count {
                let (baseFile, basePrint) = prints[i]
                if visited.contains(baseFile.id) { continue }
                var cluster: [FileRow] = [baseFile]
                var maxDist: Float = 0

                for j in (i + 1)..<prints.count {
                    let (otherFile, otherPrint) = prints[j]
                    if visited.contains(otherFile.id) { continue }
                    var dist: Float = 999
                    if (try? basePrint.computeDistance(&dist, to: otherPrint)) != nil,
                       dist <= visualDistanceThreshold {
                        cluster.append(otherFile)
                        maxDist = max(maxDist, dist)
                    }
                }

                if cluster.count >= 2 {
                    if let protectedPrefix {
                        let hasProtected = cluster.contains { isUnder($0.path, prefix: protectedPrefix) }
                        let hasOutside = cluster.contains { !isUnder($0.path, prefix: protectedPrefix) }
                        guard hasProtected && hasOutside else { continue }
                    }
                    for f in cluster { visited.insert(f.id) }
                    let keeps = computeRecommendedKeeps(for: cluster, protectedPrefix: protectedPrefix)
                    visualGroups.append(DuplicateGroup(
                        id: "vis-\(baseFile.id)",
                        kind: .visualSimilar,
                        distance: maxDist,
                        files: cluster,
                        recommendedKeepIds: keeps))
                }
            }
        }

        let elapsed = Date().timeIntervalSince1970 * 1000 - t0
        return DedupReport(
            exactGroups: exactGroups,
            visualGroups: visualGroups,
            scannedCount: allFiles.count,
            elapsedMS: elapsed)
    }

    /// Registra decisión de conservar en `dup_keeps` (§4 DDL literal).
    public func markKeep(file: FileRow) throws {
        let now = Date().timeIntervalSince1970
        let hashSQL = file.hash.map(CatalogSQL.quote) ?? "NULL"
        try catalog.queue.write { db in
            try db.execute(sql: """
                INSERT OR REPLACE INTO dup_keeps(file_id, path, hash, decided_at)
                VALUES(\(CatalogSQL.int(file.id)), \(CatalogSQL.quote(file.path)), \(hashSQL), \(now))
                """)
        }
    }

    public func keptFileIds() throws -> Set<Int> {
        try catalog.queue.read { db in
            let ids = try Row.fetchAll(db, sql: "SELECT file_id FROM dup_keeps").compactMap { $0["file_id"] as Int? }
            return Set(ids)
        }
    }

    // MARK: Internos

    private static func computeFeaturePrint(url: URL) -> VNFeaturePrintObservation? {
        autoreleasepool { () -> VNFeaturePrintObservation? in
            guard let cgImage = QualityEngine.loadBoundedImage(at: url, maxPixelSize: 512) else {
                return nil
            }
            let request = VNGenerateImageFeaturePrintRequest()
            let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
            guard (try? handler.perform([request])) != nil else { return nil }
            return request.results?.first as? VNFeaturePrintObservation
        }
    }

    private func fetchCandidateFiles(scope: DedupScope) throws -> [FileRow] {
        switch scope {
        case .entireLibrary, .protectedFolderAgainstRest:
            return try catalog.listar(filter: GalleryFilter(), sort: .recent)
        case .withinFolder(let dir):
            return try catalog.listarInFolder(dirPath: dir, includeSubfolders: true, sort: .recent)
        }
    }

    private func resolvedFileSize(_ file: FileRow) -> Int {
        if let size = file.size, size > 0 { return size }
        let attrs = try? FileManager.default.attributesOfItem(atPath: file.path)
        return (attrs?[.size] as? NSNumber)?.intValue ?? 0
    }

    private func isUnder(_ path: String, prefix: String) -> Bool {
        let std = URL(fileURLWithPath: path).standardizedFileURL.path
        return std == prefix || std.hasPrefix(prefix + "/")
    }

    private func computeRecommendedKeeps(for files: [FileRow], protectedPrefix: String?) -> Set<Int> {
        if let protectedPrefix {
            let protectedIds = Set(files.filter { isUnder($0.path, prefix: protectedPrefix) }.map(\.id))
            if !protectedIds.isEmpty { return protectedIds }
        }
        return files.first.map { Set([$0.id]) } ?? []
    }

    private func persistFingerprint(file: FileRow, partial: String, full: String) throws {
        let sig = "\(file.size ?? 0):\(Int((file.mtime ?? 0).rounded()))"
        try catalog.queue.write { db in
            try db.execute(sql: """
                INSERT OR REPLACE INTO duplicate_fingerprints(file_id, signature, partial, full, visual, path)
                VALUES(\(CatalogSQL.int(file.id)), \(CatalogSQL.quote(sig)), \(CatalogSQL.quote(partial)),
                       \(CatalogSQL.quote(full)), NULL, \(CatalogSQL.quote(file.path)))
                """)
            try db.execute(sql: "UPDATE files SET hash = \(CatalogSQL.quote(full)) WHERE id = \(CatalogSQL.int(file.id))")
        }
    }
}
