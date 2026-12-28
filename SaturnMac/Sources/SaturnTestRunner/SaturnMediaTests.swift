// SaturnMediaTests — suite de aceptación del Hito M2 (§7): escáner incremental, bookmarks
// security-scoped (sidecar), vigilancia FSEvents nativa (sin polling) y pipeline de
// miniaturas ImageIO/AVFoundation. Corre en el runner NATIVO (ver main.swift) porque las CLT
// del MacBook Air no traen XCTest; aserciones vía TestKit, mismas convenciones que M1.
//
// Puente async: `scan`/`warm`/`thumbnail` son async y el runner es síncrono ⇒ se envuelven
// con `runBlocking` (Task.detached + semáforo). Es seguro bloquear el hilo del runner porque
// nada de SaturnMedia exige MainActor (§8.5: el trabajo pesado vive fuera del main actor).
import Foundation
import Darwin      // mach_task_basic_info: medición de RAM para el gate §7 M2 (+120 MB).
import ImageIO     // generación de JPEG/PNG sintéticos (fixtures reales, no mocks).
import GRDB        // lecturas en crudo de catalog.db vía catalog.queue (patrón probado en M1).
import SaturnCore  // HardwareTier (mapeo scanWorkers 2/3/4 del §7 M2).
import SaturnStorage
import SaturnMedia

// MARK: - Puente async para el runner síncrono

private final class AsyncOutcome<T>: @unchecked Sendable {
    var value: T?
    var error: Error?
}

/// Ejecuta una operación async bloqueando el hilo actual del runner. El orden signal/wait
/// garantiza happens-before sobre `outcome` sin locks; si la operación tarda más que
/// `timeoutS` se reporta como fallo explícito (nunca cuelga la suite en silencio).
private func runBlocking<T>(
    _ timeoutS: TimeInterval = 90,
    _ op: @escaping @Sendable () async throws -> T
) throws -> T {
    let outcome = AsyncOutcome<T>()
    let semaphore = DispatchSemaphore(value: 0)
    Task.detached {
        do { outcome.value = try await op() } catch { outcome.error = error }
        semaphore.signal()
    }
    guard semaphore.wait(timeout: .now() + timeoutS) == .success else {
        try TestKit.fail("runBlocking: timed out tras \(timeoutS)s (¿deadlock? ¿trabajo muy lento?)")
        throw TestKitFailure()
    }
    if let error = outcome.error { throw error }
    guard let value = outcome.value else {
        try TestKit.fail("runBlocking: la operación no devolvió valor ni error")
        throw TestKitFailure()
    }
    return value
}

/// RSS del proceso en MB (mach_task_basic_info.resident_size). Devuelve 0 si la medición
/// no está disponible ⇒ quien la use debe saltar el gate (nunca fallar por instrumentación).
private func residentMB() -> Double {
    var info = mach_task_basic_info()
    var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
    let result = withUnsafeMutablePointer(to: &info) { pointer in
        pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { rebound in
            task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), rebound, &count)
        }
    }
    guard result == KERN_SUCCESS else { return 0 }
    return Double(info.resident_size) / (1024 * 1024)
}

/// Acumula lo observado por el handler de FSEvents. El handler corre en la queue serial del
/// watcher ⇒ acceso con NSLock; las aserciones hacen snapshot inmutable fuera de ahí.
private final class ChangeLog: @unchecked Sendable {
    private let lock = NSLock()
    private var seenPaths = Set<String>()
    private var totalChanges = 0

    func record(_ changes: [FSEventChange]) {
        lock.lock()
        totalChanges += changes.count
        for change in changes { seenPaths.insert(normalizedPath(change.path)) }
        lock.unlock()
    }

    func snapshot() -> (seen: Set<String>, total: Int) {
        lock.lock()
        defer { lock.unlock() }
        return (seenPaths, totalChanges)
    }
}

/// Lleva cualquier ruta al espacio canónico con realpath(3): `URL.resolvingSymlinksInPath()`
/// resultó ser un no-op en este Foundation (no resuelve /var → /private/var; sondeo en el Mac),
/// mientras el enumerador y el daemon de FSEvents sí reportan realpath. Buffer 4096 ≫ PATH_MAX;
/// si la ruta excede el buffer, realpath falla y se devuelve la original (degrada con elegancia).
private func normalizedPath(_ path: String) -> String {
    var buffer = [Int8](repeating: 0, count: 4096)
    guard realpath(path, &buffer) != nil else { return path }
    let end = buffer.firstIndex(of: 0) ?? buffer.endIndex
    // El SDK desaconseja String(cString:) sobre [Int8]; se decodifica UTF-8 truncando el NUL.
    return String(decoding: buffer[..<end].map { UInt8(bitPattern: $0) }, as: UTF8.self)
}

// MARK: - Suite

enum SaturnMediaTests {

    // MARK: Fixtures y helpers

    /// Raíz aislada bajo NSTemporaryDirectory con nombre único por test (sin compartir estado).
    private static func makeTestRoot(_ name: String) throws -> URL {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnM2Tests", isDirectory: true)
            .appendingPathComponent("\(name)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        // El enumerador Foundation y el daemon de FSEvents reportan realpath (/private/var/...);
        // la raíz canónica mantiene fixtures, catálogo y vigilancia en un único espacio de paths.
        return URL(fileURLWithPath: normalizedPath(root.path), isDirectory: true)
    }

    /// JPEG/PNG reales y decodificables (ImageIO): el sondeo del escáner y las miniaturas
    /// tienen algo legible que medir, en vez de fixtures vacíos.
    private static func writeImageFile(_ url: URL, width: Int, height: Int, png: Bool) throws {
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        guard let context = CGContext(
            data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4,
            space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
            try TestKit.fail("no se pudo crear el CGContext de prueba (\(width)x\(height))")
            throw TestKitFailure()
        }
        context.setFillColor(CGColor(red: 0.85, green: 0.35, blue: 0.15, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        guard let cgImage = context.makeImage() else {
            try TestKit.fail("CGContext.makeImage devolvió nil")
            throw TestKitFailure()
        }
        guard let cfMutable = CFDataCreateMutable(kCFAllocatorDefault, 0) else {
            try TestKit.fail("CFDataCreateMutable devolvió nil (es opcional en el SDK actual)")
            throw TestKitFailure()
        }
        guard let destination = CGImageDestinationCreateWithData(
            cfMutable, (png ? "public.png" : "public.jpeg") as CFString, 1, nil) else {
            try TestKit.fail("CGImageDestinationCreateWithData nil (\(url.lastPathComponent))")
            throw TestKitFailure()
        }
        if png {
            CGImageDestinationAddImage(destination, cgImage, nil)
        } else {
            CGImageDestinationAddImage(
                destination, cgImage, [kCGImageDestinationLossyCompressionQuality: 0.9] as CFDictionary)
        }
        guard CGImageDestinationFinalize(destination) else {
            try TestKit.fail("CGImageDestinationFinalize falló (\(url.lastPathComponent))")
            throw TestKitFailure()
        }
        try (cfMutable as Data).write(to: url)
    }

    private typealias FileMeta = (isVideo: Int, width: Int?, height: Int?, size: Int?, dirPath: String?)

    /// Fila de `files` en crudo (§4 literal); nil si la ruta no está indexada.
    private static func fileMeta(_ catalog: CatalogDB, _ path: String) throws -> FileMeta? {
        let escaped = path.replacingOccurrences(of: "'", with: "''") // paranoia; las rutas UUID no llevan comillas
        return try catalog.queue.read { db in
            guard let row = try Row.fetchOne(
                db, sql: "SELECT is_video, width, height, size, dir_path FROM files WHERE path = '\(escaped)'") else {
                return nil
            }
            let isVideo: Int = row["is_video"]
            let width: Int? = row["width"]
            let height: Int? = row["height"]
            let size: Int? = row["size"]
            let dirPath: String? = row["dir_path"]
            return (isVideo, width, height, size, dirPath)
        }
    }

    private static func countLinkedFolders(_ catalog: CatalogDB) throws -> Int {
        try catalog.queue.read { db in
            try Int.fetchOne(db, sql: "SELECT COUNT(*) FROM linked_folders") ?? -1
        }
    }

    private static func linkedAddedAtRaw(_ catalog: CatalogDB) throws -> Double {
        try catalog.queue.read { db in
            try Double.fetchOne(db, sql: "SELECT added_at FROM linked_folders LIMIT 1") ?? -1
        }
    }

    /// Comparación de opcionales con mensaje claro (XCTest promotes no asumido en TestKit).
    private static func expectInt(_ actual: Int?, _ expected: Int, _ what: String) throws {
        guard let actual else {
            try TestKit.fail("\(what): se esperaba \(expected), llegó nil")
            throw TestKitFailure()
        }
        try XCTAssertEqual(actual, expected, what)
    }

    private static func expectString(_ actual: String?, _ expected: String, _ what: String) throws {
        guard let actual else {
            try TestKit.fail("\(what): se esperaba «\(expected)», llegó nil")
            throw TestKitFailure()
        }
        try XCTAssertEqual(actual, expected, what)
    }

    // MARK: Tests

    /// Espejo EXACTO de la whitelist Windows (api_gestor.py L25–33, verificada en este repo):
    /// 17 extensiones de imagen + 16 de vídeo. Cualquier deriva se rompe aquí primero.
    static func testWhitelistMirrorOfApiGestor() throws {
        try XCTAssertEqual(MediaExtensions.image.count, 17)
        try XCTAssertEqual(MediaExtensions.video.count, 16)
        try XCTAssertEqual(MediaExtensions.isVideo(ext: ".mkv"), 1)   // vídeo Windows (.ts/.mts/…)
        try XCTAssertEqual(MediaExtensions.isVideo(ext: "MP4"), 1)    // normalización mayúsculas y sin punto
        try XCTAssertEqual(MediaExtensions.isVideo(ext: ".heic"), 0)  // HEIC es imagen (familia RAW también)
        try XCTAssertEqual(MediaExtensions.isVideo(ext: ".dng"), 0)
        try XCTAssertNil(MediaExtensions.isVideo(ext: ".txt"))        // no-medio ⇒ fuera del escaneo
        try XCTAssertNil(MediaExtensions.isVideo(ext: ""))            // caso degenerado sin explosionar
    }

    /// §7 M2: «escaneo concurrente acotado a 2–4 tareas según HardwareProfile».
    static func testScanWorkersPerTier() throws {
        try XCTAssertEqual(MediaScanner.scanWorkers(for: .lightweight), 2) // M1 8 GB ⇒ mínimo del rango (§2.4)
        try XCTAssertEqual(MediaScanner.scanWorkers(for: .balanced), 3)
        try XCTAssertEqual(MediaScanner.scanWorkers(for: .full), 4)       // tope superior del blueprint
    }

    /// Escaneo inicial sobre fixtures reales: media blanco-indexada con metadatos técnicos,
    /// no-medios ignorados y tolerancia a contenedores de vídeo ilegibles.
    static func testScannerIndexesSyntheticMediaAndIgnoresNonMedia() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let root = try makeTestRoot("scanner")
        let sub = root.appendingPathComponent("sub", isDirectory: true)
        try FileManager.default.createDirectory(at: sub, withIntermediateDirectories: true)

        let foto = root.appendingPathComponent("foto.jpg")
        let retrato = sub.appendingPathComponent("retrato.png")
        let clip = root.appendingPathComponent("clip.mp4")
        let nota = root.appendingPathComponent("nota.txt")
        try writeImageFile(foto, width: 64, height: 32, png: false)
        try writeImageFile(retrato, width: 16, height: 9, png: true)
        try Data("esto no es un contenedor de video valido".utf8).write(to: clip)
        try Data("hola".utf8).write(to: nota)

        let scanner = MediaScanner(catalog: catalog) // perfil .machine (en el M1 ⇒ Ligero, 2 workers)
        let summary = try runBlocking { try await scanner.scan(rootURL: root) }

        // Recolección: solo medios de la whitelist (.txt fuera); fixtures sanos ⇒ cero fallos.
        try XCTAssertEqual(summary.scanned, 3)
        try XCTAssertEqual(summary.indexed, 3)
        try XCTAssertEqual(summary.failed, 0)
        try XCTAssertFalse(summary.cancelled)

        // Foto JPEG: dimensiones sondeadas de la cabecera ImageIO + directorio relativo.
        guard let fm = try fileMeta(catalog, foto.path) else {
            // Diagnóstico byte-level: cadena buscada vs filas reales del catálogo.
            let filas = try catalog.queue.read { db in try String.fetchAll(db, sql: "SELECT path FROM files") }
            try TestKit.fail("foto.jpg no quedó indexada; buscado(\(foto.path.utf8.count)B)=\(foto.path); filas=\(filas)")
            throw TestKitFailure()
        }
        try expectInt(fm.isVideo, 0, "foto.jpg is_video")
        try expectInt(fm.width, 64, "foto.jpg width")
        try expectInt(fm.height, 32, "foto.jpg height")
        let diskSize = try FileManager.default.attributesOfItem(atPath: foto.path)[.size] as? Int
        try XCTAssertEqual(fm.size ?? -1, diskSize ?? -2, "foto.jpg size == tamaño en disco")
        try expectString(fm.dirPath, root.path, "foto.jpg dir_path")

        // PNG en subdirectorio: mismo trato (dir_path apunta al subdir).
        guard let rm = try fileMeta(catalog, retrato.path) else {
            try TestKit.fail("retrato.png no quedó indexado")
            throw TestKitFailure()
        }
        try expectInt(rm.isVideo, 0, "retrato.png is_video")
        try expectInt(rm.width, 16, "retrato.png width")
        try expectString(rm.dirPath, sub.path, "retrato.png dir_path")

        // Vídeo con basura: se indexa como vídeo SIN dimensiones (AVFoundation no puede sonderlo).
        guard let cm = try fileMeta(catalog, clip.path) else {
            try TestKit.fail("clip.mp4 no quedó indexado")
            throw TestKitFailure()
        }
        try expectInt(cm.isVideo, 1, "clip.mp4 is_video")
        try XCTAssertNil(cm.width, "un vídeo basura no debe inventar width/height")

        // No-medio: cero filas en el catálogo.
        try XCTAssertNil(try fileMeta(catalog, nota.path), ".txt fuera de la whitelist ⇒ sin fila")
    }

    /// Camino incremental (§7 M2): segunda pasada con mtime idéntico y metadatos completos
    /// ⇒ cero escrituras; al «tocar» un archivo solo ese se re-sondea.
    static func testScannerIncrementalSkipAndTouchRescan() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let root = try makeTestRoot("incremental")
        let foto = root.appendingPathComponent("foto.jpg")
        let otra = root.appendingPathComponent("otra.png")
        try writeImageFile(foto, width: 48, height: 24, png: false)
        try writeImageFile(otra, width: 12, height: 12, png: true)

        let scanner = MediaScanner(catalog: catalog)
        let first = try runBlocking { try await scanner.scan(rootURL: root) }
        try XCTAssertEqual(first.indexed, 2)
        try XCTAssertEqual(first.unchangedSkipped, 0)

        // Camino caliente: mismo mtime + metadatos completos ⇒ ninguna escritura al catálogo.
        let second = try runBlocking { try await scanner.scan(rootURL: root) }
        try XCTAssertEqual(second.indexed, 0)
        try XCTAssertEqual(second.unchangedSkipped, 2)

        // Touch: reescribir el JPEG válido cambia su mtime ⇒ solo ese archivo se re-sondea.
        Thread.sleep(forTimeInterval: 0.05) // garantiza Δmtime > tolerancia de 1 ms del diff
        try writeImageFile(foto, width: 48, height: 24, png: false)
        let third = try runBlocking { try await scanner.scan(rootURL: root) }
        try XCTAssertEqual(third.indexed, 1)
        try XCTAssertEqual(third.unchangedSkipped, 1)

        // El re-sondeo conserva los metadatos técnicos (mismas dimensiones).
        guard let meta = try fileMeta(catalog, foto.path) else {
            // Diagnóstico byte-level: cadena buscada vs filas reales del catálogo.
            let filas = try catalog.queue.read { db in try String.fetchAll(db, sql: "SELECT path FROM files") }
            try TestKit.fail("foto.jpg desapareció tras el rescan; buscado(\(foto.path.utf8.count)B)=\(foto.path); filas=\(filas)")
            throw TestKitFailure()
        }
        try expectInt(meta.width, 48, "foto.jpg width tras touch")
        try expectInt(meta.height, 24, "foto.jpg height tras touch")
    }

    /// Gate de aceptación §7 M2 (literal): «al generar 500 miniaturas la RAM no sube de
    /// +120 MB y no hay fugas». Fixtures de 64×64 px ⇒ coste decodificado ~8 MB en total.
    static func testWarmFiftyThumbnailsRespectsMemoryGate() throws {
        let root = try makeTestRoot("warm500")
        let base = root.appendingPathComponent("base.jpg")
        try writeImageFile(base, width: 64, height: 64, png: false)
        var urls: [URL] = []
        for i in 0..<500 {
            let copy = root.appendingPathComponent(String(format: "foto_%03d.jpg", i))
            try FileManager.default.copyItem(at: base, to: copy)
            urls.append(copy)
        }
        let frozenURLs = urls // copia inmutable: las closures @Sendable de runBlocking no capturan vars (build 18)

        // Caché disco aislada (el dir ya existe ⇒ el pipeline solo escribe .jpg clave).
        let thumbsDir = try makeTestRoot("warm500-thumbs")
        let pipeline = ThumbnailPipeline(thumbsDirURL: thumbsDir)
        try XCTAssertEqual(pipeline.currentCostLimit, ThumbnailPipeline.adaptiveCostLimit(for: pipeline.profile))
        try XCTAssertGreaterThan(pipeline.workerCount, 0)

        let beforeMB = residentMB()
        let summary = try runBlocking { await pipeline.warm(urls: frozenURLs) }
        let afterMB = residentMB()

        if beforeMB > 0 && afterMB > 0 {
            let deltaMB = afterMB - beforeMB
            print(String(format: "  · footprint warm(500): %.1f MB → %.1f MB (Δ %.1f MB; gate +120 MB)",
                         beforeMB, afterMB, deltaMB))
            try XCTAssertLessThan(deltaMB, 120.0, "gate §7 M2: +500 miniaturas no debe sumar más de +120 MB")
        } else {
            print("  · task_info no disponible ⇒ gate de RAM solo informativo en esta corrida")
        }

        try XCTAssertEqual(summary.requested, 500)
        try XCTAssertEqual(summary.generated, 500) // todo nuevo: caché disco vacía al empezar
        try XCTAssertEqual(summary.failed, 0)
        let onDisk = try FileManager.default.contentsOfDirectory(atPath: thumbsDir.path).count
        try XCTAssertEqual(onDisk, 500, "cada miniatura debe quedar en la caché disco (JPEG)")

        // Segunda pasada: memoria/disco absorben todo; nada se regenera (sin fugas de trabajo).
        let second = try runBlocking { await pipeline.warm(urls: frozenURLs) }
        try XCTAssertEqual(second.generated, 0)
        try XCTAssertEqual(second.failed, 0)
        try XCTAssertEqual(second.fromMemory + second.fromDisk, 500)

        // API unitaria + gate §8.7: el output queda acotado a ≤512 px por lado.
        let dimsOK = try runBlocking { () async throws -> Bool in
            let image = try await pipeline.thumbnail(for: frozenURLs[0])
            return image.width > 0 && max(image.width, image.height) <= ThumbnailPipeline.thumbnailMaxPixelSize
        }
        try XCTAssertTrue(dimsOK, "thumbnail(for:) debe devolver una imagen ≤512 px (§8.7)")

        // Lote vacío: no explode y reporta ceros.
        let empty = try runBlocking { await pipeline.warm(urls: []) }
        try XCTAssertEqual(empty.requested, 0)
        try XCTAssertEqual(empty.generated, 0)
    }

    /// Tolerancia del lote (§7 M2): un archivo corrompido NO aborta `warm`; se acumula en
    /// `failures` (tope 20) y el resto de miniaturas se generan igual.
    static func testWarmToleratesCorruptImage() throws {
        let root = try makeTestRoot("corrupt")
        let buena1 = root.appendingPathComponent("buena1.jpg")
        let buena2 = root.appendingPathComponent("buena2.jpg")
        let basura = root.appendingPathComponent("basura.png")
        try writeImageFile(buena1, width: 32, height: 32, png: false)
        try writeImageFile(buena2, width: 40, height: 28, png: false)
        try Data("esto ni siquiera parece una cabecera PNG".utf8).write(to: basura)

        let pipeline = ThumbnailPipeline(thumbsDirURL: try makeTestRoot("corrupt-thumbs"))
        let summary = try runBlocking { await pipeline.warm(urls: [buena1, buena2, basura]) }

        try XCTAssertEqual(summary.generated, 2)
        try XCTAssertEqual(summary.failed, 1)
        guard let reason = summary.failures.first else {
            try TestKit.fail("se esperaba un registro de fallo para basura.png")
            throw TestKitFailure()
        }
        try XCTAssertTrue(reason.contains("basura"), "el fallo debe nombrar el archivo: \(reason)")
    }

    /// Bookmarks security-scoped (§8.6 / trampa recurrente): round-trip link→sidecar+DDL,
    /// idempotencia por ruta (INSERT OR IGNORE conserva added_at) y degradación honesta de
    /// `withAccess` cuando no hay bookmark (ruta en plano, sin abortar al llamador).
    static func testBookmarkStoreLinkUnlinkRoundTrip() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let sidecarURL = try makeTestRoot("bookmarks").appendingPathComponent("folder_bookmarks.json")
        let store = BookmarkStore(catalog: catalog, sidecarURL: sidecarURL)
        let folder = try makeTestRoot("linked-folder")

        let linked = try store.link(url: folder)
        try XCTAssertEqual(linked.path, folder.standardizedFileURL.path)
        guard let bookmark = linked.bookmarkData else {
            try TestKit.fail("link() debe devolver bookmark security-scoped no nil")
            throw TestKitFailure()
        }
        try XCTAssertGreaterThan(bookmark.count, 0)

        // DDL §4: la fila existe en linked_folders y listLinked la refleja con su bookmark.
        try XCTAssertEqual(try countLinkedFolders(catalog), 1)
        let listed = try store.listLinked()
        guard let only = listed.first else {
            try TestKit.fail("listLinked() devolvió lista vacía tras link()")
            throw TestKitFailure()
        }
        try XCTAssertEqual(only.path, linked.path)
        try XCTAssertNotNil(only.bookmarkData)
        if let addedAt = only.addedAt as Double? {
            try XCTAssertGreaterThan(addedAt, 0)
        }

        // Idempotencia por ruta: re-vincular conserva el added_at ORIGINAL de la BD.
        let beforeRelink = try linkedAddedAtRaw(catalog)
        try store.link(url: folder)
        let afterRelink = try linkedAddedAtRaw(catalog)
        try XCTAssertEqual(afterRelink, beforeRelink)
        try XCTAssertEqual(try countLinkedFolders(catalog), 1) // sin fila duplicada

        // unlink limpia ambos lados; repetir unlink es un no-op inocuo.
        try store.unlink(path: linked.path)
        try XCTAssertEqual(try countLinkedFolders(catalog), 0)
        try XCTAssertEqual(try store.listLinked().count, 0)
        try store.unlink(path: linked.path) // idempotente (documentado en el módulo)
        try XCTAssertTrue(FileManager.default.fileExists(atPath: sidecarURL.path))

        // withAccess SIN bookmark degrada a la ruta en plano (§8.6): nunca bloquea al llamador.
        let resolved = store.withAccess(toPath: "/ruta/que/no/existe") { $0.path } // sin try: el closure no lanza (rethrows)
        try XCTAssertEqual(resolved, "/ruta/que/no/existe")

        // CON bookmark: el cuerpo recibe una URL usable (lastPathComponent es estable aunque
        // la resolución canonicalice los symlinks /var → /private/var).
        try store.link(url: folder)
        let leaf = store.withAccess(toPath: linked.path) { $0.lastPathComponent } // sin try: closure no lanzadora
        try XCTAssertEqual(leaf, folder.lastPathComponent)
    }

    /// FSEvents (§7 M2, sin polling): rutas vacías lanzan .emptyPaths de forma síncrona y
    /// stop() repetido (incluso sin start) es seguro.
    static func testFSEventsEmptyPathsThrowsAndStopIsIdempotent() throws {
        let watcher = FSEventsWatcher(paths: []) { _ in }
        try XCTAssertEqual(watcher.pathsBeingWatched, [])

        var caught = false
        do {
            try watcher.start()
        } catch FSEventsWatcherError.emptyPaths {
            caught = true
        }
        try XCTAssertTrue(caught, "rutas vacías debe lanzar .emptyPaths de forma síncrona")

        watcher.stop() // nunca started: no-op
        watcher.stop() // doble stop: idempotente
    }

    /// Vigilancia REAL sobre un directorio temporal (sin mocks): los archivos creados se
    /// entregan coalescidos al handler. /var/folders es symlink de /private/var ⇒ se
    /// canicaliza la raíz para que las cadenas esperadas coincidan con lo que reporta el daemon.
    static func testFSEventsDeliversCoalescedChanges() throws {
        let rawRoot = try makeTestRoot("fsevents")
        let root = rawRoot.resolvingSymlinksInPath()
        let names = ["uno.txt", "dos.txt", "tres.txt"]
        let expected = Set(names.map { normalizedPath(root.appendingPathComponent($0).path) })

        let log = ChangeLog()
        let watcher = FSEventsWatcher(paths: [root], latency: 0.1, coalesceWindow: 0.15) { changes in
            log.record(changes) // handler en la queue serial del watcher; NSLock interno
        }
        try watcher.start()
        defer { watcher.stop() }
        Thread.sleep(forTimeInterval: 0.2) // deja que el daemon arranque a observar antes de escribir

        for name in names.dropLast() {
            try Data("x".utf8).write(to: root.appendingPathComponent(name))
        }
        let ultimo = root.appendingPathComponent(names[2])
        try Data("y".utf8).write(to: ultimo)
        Thread.sleep(forTimeInterval: 0.05)
        try Data("yy".utf8).write(to: ultimo) // reescritura ⇒ evento `modified` sobre la misma ruta

        // El coalescing entrega lotes tras la ventana de silencio; deadline generoso (CI lenta).
        let deadline = Date().addingTimeInterval(10)
        while Date() < deadline {
            if expected.isSubset(of: log.snapshot().seen) { break }
            Thread.sleep(forTimeInterval: 0.1)
        }

        let snap = log.snapshot()
        for name in names {
            let wanted = normalizedPath(root.appendingPathComponent(name).path)
            try XCTAssertTrue(
                snap.seen.contains(wanted),
                "FSEvents no reportó \(name); esperado(\(wanted.utf8.count)B)=\(wanted); vistos=\(snap.seen.sorted())")
        }
        // Los 3 paths se entregaron al menos una vez ⇒ lote coalescido total ≥ 3.
        try XCTAssertGreaterThanOrEqual(snap.total, 3)
    }

    /// Clave de caché determinista (FNV-1a hex, §8.7/implementation) y cableado del gate de
    /// memoria: NSCache nominal 180 MiB con techo adaptativo por perfil (§2.2 Ligero ≈96,6 MB).
    static func testCacheKeyDeterministicAndLimitWiring() throws {
        let urlA = URL(fileURLWithPath: "/Fotos/a.jpg")
        let keyA = ThumbnailPipeline.cacheKey(for: urlA)
        try XCTAssertEqual(keyA, ThumbnailPipeline.cacheKey(for: urlA)) // misma ruta ⇒ misma clave
        try XCTAssertNotEqual(keyA, ThumbnailPipeline.cacheKey(for: URL(fileURLWithPath: "/Fotos/b.jpg")))
        let hexDigits = Set("0123456789abcdef")
        try XCTAssertTrue(Set(keyA).isSubset(of: hexDigits), "cacheKey debe ser hex minúsculas FNV-1a: \(keyA)")

        try XCTAssertEqual(ThumbnailPipeline.nominalCostLimitBytes, 180 * 1024 * 1024) // §7 M2 literal
        let pipeline = ThumbnailPipeline(thumbsDirURL: try makeTestRoot("cachekey"))
        try XCTAssertEqual(pipeline.currentCostLimit, ThumbnailPipeline.adaptiveCostLimit(for: pipeline.profile))
        try XCTAssertGreaterThan(pipeline.currentCostLimit, 0)
    }
}

extension SaturnMediaTests {
    // Registro explícito para el runner nativo (main.swift): sin XCTest no hay reflejo.
    static var cases: [(String, () throws -> Void)] {
        [
            ("testWhitelistMirrorOfApiGestor", SaturnMediaTests.testWhitelistMirrorOfApiGestor),
            ("testScanWorkersPerTier", SaturnMediaTests.testScanWorkersPerTier),
            ("testScannerIndexesSyntheticMediaAndIgnoresNonMedia", SaturnMediaTests.testScannerIndexesSyntheticMediaAndIgnoresNonMedia),
            ("testScannerIncrementalSkipAndTouchRescan", SaturnMediaTests.testScannerIncrementalSkipAndTouchRescan),
            ("testWarmFiftyThumbnailsRespectsMemoryGate", SaturnMediaTests.testWarmFiftyThumbnailsRespectsMemoryGate),
            ("testWarmToleratesCorruptImage", SaturnMediaTests.testWarmToleratesCorruptImage),
            ("testBookmarkStoreLinkUnlinkRoundTrip", SaturnMediaTests.testBookmarkStoreLinkUnlinkRoundTrip),
            ("testFSEventsEmptyPathsThrowsAndStopIsIdempotent", SaturnMediaTests.testFSEventsEmptyPathsThrowsAndStopIsIdempotent),
            ("testFSEventsDeliversCoalescedChanges", SaturnMediaTests.testFSEventsDeliversCoalescedChanges),
            ("testCacheKeyDeterministicAndLimitWiring", SaturnMediaTests.testCacheKeyDeterministicAndLimitWiring),
        ]
    }
}
