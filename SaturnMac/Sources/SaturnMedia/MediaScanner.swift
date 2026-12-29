import Foundation
import ImageIO
import AVFoundation
import GRDB
import SaturnCore     // HardwareProfile / HardwareTier (§2.2)
import SaturnStorage  // CatalogDB, FileDraft, upsertFile (§7 M1)

// Hito M2 (§7): escáner incremental de fotos/vídeos sobre carpetas vinculadas.
//
// Fuente de verdad de las extensiones: `src/visionai/gui_web/api_gestor.py` líneas 25–33
// (Saturn Windows). Se replican EXACTAS, sin añadir ni quitar ninguna.
//
// Contrato incremental (§7 M1 lo prepara): se reutiliza `CatalogDB.upsertFile`, cuyo
// ON CONFLICT(path) refresca SOLO metadatos técnicos y preserva flags de usuario
// (favorite / in_trash / snapshots). added_at solo se fija al insertar. Un re-escaneo
// con mtime idéntico y metadatos completos NO escribe nada (skip), así que el coste
// en régimen estable es solo de lectura.
//
// Trampas §8 aplicadas:
//  - §8.1 `autoreleasepool` por archivo en todo el procesamiento de imágenes/vídeos.
//  - §8.5 métodos no-@MainActor y síncronos dentro de la cola GRDB; nunca tocar disco/SQLite desde main.
//  - §8.6 el acceso security-scoped lo envuelve `BookmarkStore.withAccess` (llamador): el escáner
//    recibe una URL ya resuelta y normalizada.

/// Whitelist de extensiones espejo 1:1 de `api_gestor.py` (`_IMAGE_EXTS | _VIDEO_EXTS`).
public enum MediaExtensions: Sendable {
    public static let image: Set<String> = [
        ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
        ".heic", ".heif", ".avif", ".jfif", ".jpe", ".dng", ".cr2", ".nef", ".arw",
    ]
    public static let video: Set<String> = [
        ".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".flv",
        ".3gp", ".3g2", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".ogv",
    ]

    /// 0 para foto, 1 para vídeo (espejo de `files.is_video`), nil si no es medio.
    public static func isVideo(ext: String) -> Int? {
        let normalized = ext.hasPrefix(".") ? ext.lowercased() : "." + ext.lowercased()
        if video.contains(normalized) { return 1 }
        if image.contains(normalized) { return 0 }
        return nil
    }
}

/// Un archivo candidato hallado en disco durante la recolección.
public struct ScanItem: Sendable, Equatable {
    public let path: String
    public let dirPath: String
    public let size: Int
    public let mtime: Double
    /// 0 foto / 1 vídeo (mirrors `files.is_video`).
    public let isVideo: Int

    public init(path: String, dirPath: String, size: Int, mtime: Double, isVideo: Int) {
        self.path = path; self.dirPath = dirPath; self.size = size
        self.mtime = mtime; self.isVideo = isVideo
    }
}

/// Resultado de un escaneo. Parcial y honesto ante cancelación o errores por archivo:
/// `indexed` cuenta solo las filas realmente escritas.
public struct ScanSummary: Sendable, Equatable {
    /// Archivos con extensión de medio encontrados bajo la raíz.
    public var scanned: Int = 0
    /// Filas nuevas o actualizadas escritas en catalog.db.
    public var indexed: Int = 0
    /// mtime idéntico y metadatos completos: cero escrituras (camino incremental).
    public var unchangedSkipped: Int = 0
    public var failed: Int = 0
    /// Motivos con tope de 20 entradas ("ruta: razón") para no inflar memoria en bibliotecas rotas.
    public var failures: [String] = []
    /// true si se pidió cancelar y el escaneo terminó antes de procesar todo.
    public var cancelled: Bool = false
    public var elapsedMS: Double = 0

    public init() {}
}

public enum MediaScannerError: Error, CustomStringConvertible {
    case rootUnreachable(URL, String)
    /// Cabecera de imagen/vídeo no legible por ImageIO/AVFoundation (archivo dañado o formato exótico).
    case probeFailed(URL, String)

    public var description: String {
        switch self {
        case .rootUnreachable(let url, let why): return "Raíz no legible \(url.path): \(why)"
        case .probeFailed(let url, let why): return "Sondeo fallido \(url.lastPathComponent): \(why)"
        }
    }
}

// CatalogDB agrupa colas GRDB thread-safe por diseño (DatabaseQueue) y HardwareProfile son
// valores puros ⇒ @unchecked Sendable es seguro y evita el gate estricto de Swift 6 al cruzar
// el struct a TaskGroups (mismo criterio ya usado en M1 para los tipos de catálogo).
public struct MediaScanner: @unchecked Sendable {
    public let catalog: CatalogDB
    public let profile: HardwareProfile

    public init(catalog: CatalogDB, profile: HardwareProfile = .machine) {
        self.catalog = catalog
        self.profile = profile
    }

    /// §7 M2: «escaneo concurrente acotado a 2–4 tareas según `HardwareProfile`».
    /// Mapeo por tier conservador: Ligero (M1 8 GB, §2.4 ya limita thumbs a 2) → 2;
    /// Equilibrado → 3; Completo → 4 (tope superior del rango del blueprint).
    public static func scanWorkers(for tier: HardwareTier) -> Int {
        switch tier {
        case .lightweight: return 2
        case .balanced: return 3
        case .full: return 4
        }
    }

    // MARK: - Escaneo

    private static let ignoredDirectoryNames: Set<String> = [
        "$RECYCLE.BIN", "System Volume Information", ".Trashes", ".Spotlight-V100", ".fseventsd",
    ]

    /// Recolección síncrona de candidatos a medio (stat ligero; jamás lee contenido).
    /// Excluye archivos ocultos (`._*` AppleDouble), paquetes y carpetas de sistema de discos externos.
    private static func collectScanItems(at rootURL: URL, resourceKeys: [URLResourceKey]) throws -> [ScanItem] {
        guard let enumerator = FileManager.default.enumerator(
            at: rootURL,
            includingPropertiesForKeys: resourceKeys,
            options: [.skipsHiddenFiles, .skipsPackageDescendants],
            errorHandler: { _, _ in true }
        ) else {
            throw MediaScannerError.rootUnreachable(rootURL, "el enumerador no pudo abrir la raíz")
        }

        var items: [ScanItem] = []
        for case let url as URL in enumerator {
            let name = url.lastPathComponent
            if name.hasPrefix(".") || Self.ignoredDirectoryNames.contains(name) {
                enumerator.skipDescendants()
                continue
            }
            guard let values = try? url.resourceValues(forKeys: Set(resourceKeys)),
                  values.isRegularFile == true else { continue }
            guard let isVideo = MediaExtensions.isVideo(ext: "." + url.pathExtension) else { continue }
            items.append(ScanItem(
                path: url.path,
                dirPath: url.deletingLastPathComponent().path,
                size: values.fileSize ?? 0,
                mtime: values.contentModificationDate?.timeIntervalSince1970 ?? 0,
                isVideo: isVideo))
        }
        return items
    }

    /// Escaneo ultrarrápido en streaming por lotes SQLite para bibliotecas grandes (100k+ archivos):
    /// escribe el primer lote a los 120 medios (~100 ms) y luego lotes de `batchSize` (500) en una
    /// sola transacción SQLite por lote, sin bloquear esperando ImageIO/AVAsset sobre todo el disco.
    public func scanFastStreaming(
        rootURL: URL,
        batchSize: Int = 500,
        firstBatchSize: Int = 120,
        onBatch: (@Sendable (Int, Int) -> Void)? = nil
    ) throws -> ScanSummary {
        let startMS = Date().timeIntervalSince1970 * 1000
        var summary = ScanSummary()
        let resourceKeys: [URLResourceKey] = [.isRegularFileKey, .isDirectoryKey, .fileSizeKey, .contentModificationDateKey]
        let keySet = Set(resourceKeys)

        guard let enumerator = FileManager.default.enumerator(
            at: rootURL,
            includingPropertiesForKeys: resourceKeys,
            options: [.skipsHiddenFiles, .skipsPackageDescendants],
            errorHandler: { _, _ in true }
        ) else {
            throw MediaScannerError.rootUnreachable(rootURL, "el enumerador no pudo abrir la raíz")
        }

        var pending: [FileDraft] = []
        pending.reserveCapacity(batchSize)
        var emittedFirst = false

        func flushPending() {
            guard !pending.isEmpty else { return }
            do {
                let written = try catalog.upsertFilesBatch(pending)
                summary.indexed += written
            } catch {
                appendFailure(&summary, "lote SQLite: \(error.localizedDescription)")
            }
            pending.removeAll(keepingCapacity: true)
            onBatch?(summary.scanned, summary.indexed)
        }

        for case let url as URL in enumerator {
            if Task.isCancelled {
                summary.cancelled = true
                break
            }
            let name = url.lastPathComponent
            if name.hasPrefix(".") || Self.ignoredDirectoryNames.contains(name) {
                enumerator.skipDescendants()
                continue
            }
            guard let values = try? url.resourceValues(forKeys: keySet) else { continue }
            if values.isDirectory == true { continue }
            guard values.isRegularFile == true else { continue }
            guard let isVideo = MediaExtensions.isVideo(ext: "." + url.pathExtension) else { continue }

            summary.scanned += 1
            pending.append(FileDraft(
                path: url.path,
                hash: nil,
                width: nil,
                height: nil,
                mtime: values.contentModificationDate?.timeIntervalSince1970 ?? 0,
                isVideo: isVideo,
                size: values.fileSize ?? 0,
                duration: nil,
                dirPath: url.deletingLastPathComponent().path
            ))

            let threshold = emittedFirst ? batchSize : firstBatchSize
            if pending.count >= threshold {
                emittedFirst = true
                flushPending()
            }
        }

        if !pending.isEmpty {
            flushPending()
        }
        summary.elapsedMS = Date().timeIntervalSince1970 * 1000 - startMS
        return summary
    }

    /// Escanea `rootURL` (el llamador debe haber resuelto el bookmark con
    /// `BookmarkStore.withAccess`, trampa §8.6) y sincroniza el catálogo de forma incremental.
    public func scan(rootURL: URL) async throws -> ScanSummary {
        let startMS = Date().timeIntervalSince1970 * 1000
        var summary = ScanSummary()

        // ——— Fase 1: recolección (solo stat ligero; Jamás se lee el contenido del archivo),
        // delegada al helper síncrono de arriba.
        let keys: [URLResourceKey] = [.isRegularFileKey, .fileSizeKey, .contentModificationDateKey]
        let items = try Self.collectScanItems(at: rootURL, resourceKeys: keys)
        summary.scanned = items.count
        guard !Task.isCancelled else {
            summary.cancelled = true
            summary.elapsedMS = Date().timeIntervalSince1970 * 1000 - startMS
            return summary
        }

        // ——— Fase 2: diff incremental contra catalog.db (mtime + metadatos completos).
        let existing = try fetchExistingMeta(items.map(\.path))
        var toProbe: [ScanItem] = []
        for item in items {
            guard let meta = existing[item.path] else {
                toProbe.append(item)          // nuevo
                continue
            }
            let mtimeChanged = meta.mtime == nil || abs(item.mtime - (meta.mtime ?? 0)) >= 0.001
            if mtimeChanged {
                toProbe.append(item)          // modified: re-sondear metadatos técnicos
                continue
            }
            let needsMeta = item.isVideo == 1 ? meta.duration == nil : (meta.width == nil || meta.height == nil)
            if needsMeta {
                toProbe.append(item)          // mtime igual pero faltan width/height/duration
            } else {
                summary.unchangedSkipped += 1 // camino caliente: cero escrituras
            }
        }

        // ——— Fase 3: sondeo concurrente acotado (dimensiones vía cabecera ImageIO, duración AVAsset).
        var probed: [String: ProbedMeta] = [:]
        let workers = Self.scanWorkers(for: profile.tier)
        // Particionado determinista en `workers` bloques contiguos (tamaño redondeado hacia arriba):
        var chunks: [[ScanItem]] = []
        if !toProbe.isEmpty {
            let perChunk = Int((Double(toProbe.count) / Double(workers)).rounded(.up))
            var idx = 0
            while idx < toProbe.count {
                chunks.append(Array(toProbe[idx..<min(idx + perChunk, toProbe.count)]))
                idx += perChunk
            }
        }

        if !Task.isCancelled && !chunks.isEmpty {
            try await withThrowingTaskGroup(of: ProbeSliceResult.self) { group in
                for chunk in chunks {
                    group.addTask {
                        var metas: [ProbedMeta] = []
                        var fails: [String] = []
                        for item in chunk {
                            if Task.isCancelled { break }   // los hijos heredan la cancelación del padre
                            do {
                                let meta = try await Self.probeItem(item: item)
                                metas.append(meta)
                            } catch {
                                // Un archivo ilegible no aborta el escaneo: se registra y sigue.
                                fails.append("\(item.path): \(error.localizedDescription)")
                            }
                        }
                        return ProbeSliceResult(metas: metas, failures: fails)
                    }
                }
                for try await slice in group {
                    for meta in slice.metas { probed[meta.path] = meta }
                    for f in slice.failures { appendFailure(&summary, f) }
                }
            }
        }

        if Task.isCancelled { summary.cancelled = true }

        // ——— Fase 4: escrituras por lotes en SQLite (hasta 500 filas por transacción).
        var batch: [FileDraft] = []
        batch.reserveCapacity(500)
        for item in items {
            if Task.isCancelled { summary.cancelled = true; break }
            let meta = existing[item.path]
            if let meta, let metaMtime = meta.mtime, abs(item.mtime - metaMtime) < 0.001 {
                let needsMeta = item.isVideo == 1 ? meta.duration == nil : (meta.width == nil || meta.height == nil)
                if !needsMeta { continue }
            }
            let probe = probed[item.path]
            batch.append(FileDraft(
                path: item.path,
                hash: nil,
                width: item.isVideo == 1 ? nil : (probe?.width ?? meta?.width),
                height: item.isVideo == 1 ? nil : (probe?.height ?? meta?.height),
                mtime: item.mtime,
                isVideo: item.isVideo,
                size: item.size,
                duration: probe?.duration ?? meta?.duration,
                dirPath: item.dirPath))
            if batch.count >= 500 {
                do {
                    summary.indexed += try catalog.upsertFilesBatch(batch)
                } catch {
                    appendFailure(&summary, "lote SQLite: \(error.localizedDescription)")
                }
                batch.removeAll(keepingCapacity: true)
            }
        }
        if !batch.isEmpty {
            do {
                summary.indexed += try catalog.upsertFilesBatch(batch)
            } catch {
                appendFailure(&summary, "lote SQLite: \(error.localizedDescription)")
            }
        }

        summary.elapsedMS = Date().timeIntervalSince1970 * 1000 - startMS
        return summary
    }

    // MARK: - Helpers internos

    private func appendFailure(_ summary: inout ScanSummary, _ message: String) {
        summary.failed += 1
        if summary.failures.count < 20 { summary.failures.append(message) }
    }

    /// Lee metadatos existentes de `files` en lotes (IN(...) parameterizado por literales escapados).
    private func fetchExistingMeta(_ paths: [String]) throws -> [String: ExistingMeta] {
        var result: [String: ExistingMeta] = [:]
        guard !paths.isEmpty else { return result }
        let chunkSize = 400   // mantiene el SQL por debajo de límites absurdos con rutas largas
        var idx = 0
        while idx < paths.count {
            let chunk = Array(paths[idx..<min(idx + chunkSize, paths.count)])
            idx += chunkSize
            let inList = chunk.map(saturnSQLLiteral).joined(separator: ", ")
            try catalog.queue.read { db in
                let sql = "SELECT path, mtime, width, height, duration FROM files WHERE path IN (\(inList))"
                for row in try Row.fetchAll(db, sql: sql) {
                    guard let path = row["path"] as? String else { continue }
                    // GRDB materializa INTEGER como Int64; los `as? Int` pelados fallaban en
                    // silencio ⇒ needsMeta eterno y re-indexado en cada pasada (test incremental,
                    // build 19). El puente NSNumber cubre Int/Int64/CFNumber por igual.
                    result[path] = ExistingMeta(
                        mtime: Self.nsDouble(row["mtime"]),
                        width: Self.nsInt(row["width"]),
                        height: Self.nsInt(row["height"]),
                        duration: Self.nsDouble(row["duration"]))
                }
            }
        }
        return result
    }

    /// Sondeo de UN archivo. Fotos: dimension de cabecera con ImageIO (sin decodificar píxeles —
    /// economía análoga a la trampa §8.7). Vídeos: duración del contenedor vía AVAsset.
    /// Los valores no obtenibles quedan nil; solo se lanza si el archivo ni siquiera tiene cabecera.
    private static func probeItem(item: ScanItem) async throws -> ProbedMeta {
        let url = URL(fileURLWithPath: item.path)
        if item.isVideo == 1 {
            // macOS 13+: el `.duration` síncrono está deprecado y su reemplazo `load(.duration)`
            // es async throws, incompatible con el closure sincrónico del autoreleasepool.
            // §8.1 queda así para la rama de imagen (donde CGImageSource acumula por hilo); aquí
            // AVURLAsset es local — ARC lo libera al salir del scope y leer metadatos no retiene
            // píxeles (§8.7). Forma verificada en Mac con /tmp/probe_dur.swift (variantA).
            // §7 M2 tolerancia: un contenedor ilegible NO debe fallar el escaneo — se indexa
            // como vídeo con duración nil (lo verifica el test de aceptación). load(.duration)
            // lanza sobre basura; `try?` degrada a nil. Tiempo inválido/indefinido también → nil.
            let time = try? await AVURLAsset(url: url).load(.duration)
            var duration: Double?
            if let time, time.isValid && !time.isIndefinite && time.timescale > 0 {
                duration = Double(time.value) / Double(time.timescale)
            }
            return ProbedMeta(path: item.path, width: nil, height: nil, duration: duration)
        }

        // §8.1: CGImageSource/props son objetos CoreFoundation acumulativos por hilo.
        // Solo se lee la CABECERA (dimensiones), nunca se decodifican píxeles (§8.7 por analogía).
        return try autoreleasepool { () throws -> ProbedMeta in
            guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
                throw MediaScannerError.probeFailed(url, "cabecera de imagen no decodable (ImageIO)")
            }
            if let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any] {
                return ProbedMeta(
                    path: item.path,
                    width: nsInt(props[kCGImagePropertyPixelWidth]),
                    height: nsInt(props[kCGImagePropertyPixelHeight]),
                    duration: nil)
            }
            // RAW/contenedores sin propiedades de píxel legibles: dimensiones nil (la fila se escribe igual).
            return ProbedMeta(path: item.path, width: nil, height: nil, duration: nil)
        }
    }

    /// NSNumber/Int/Double → Int? (ImageIO entrega CFNumber sin tipo garantizado; las filas
    /// SQLite de GRDB llegan como Int64 — el puente `as? NSNumber` cubre ambos casos).
    private static func nsInt(_ value: Any?) -> Int? {
        if let n = value as? NSNumber { return n.intValue }
        if let i = value as? Int { return i }
        if let d = value as? Double { return Int(d) }
        return nil
    }

    /// NSNumber/Double → Double? — mismo puente para mtime/duration leídos de filas SQLite.
    private static func nsDouble(_ value: Any?) -> Double? {
        if let n = value as? NSNumber { return n.doubleValue }
        if let d = value as? Double { return d }
        return nil
    }
}

// MARK: - Tipos internos del módulo (no forman API pública)

struct ExistingMeta: Sendable {
    let mtime: Double?
    let width: Int?
    let height: Int?
    let duration: Double?
}

struct ProbedMeta: Sendable {
    let path: String
    let width: Int?
    let height: Int?
    let duration: Double?
}

struct ProbeSliceResult: Sendable {
    let metas: [ProbedMeta]
    let failures: [String]
}