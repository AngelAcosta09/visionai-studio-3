import AVFoundation
import CoreGraphics
import CoreVideo
import Foundation
import ImageIO
import SaturnCore
import SaturnMedia

// Aceptación Hito M4 (§7): visor nativo de fotos/vídeos (`ViewerModels`, `FaceOverlayState`,
// `PhotoPredecoder` y `VideoPlayerCore` sobre AVFoundation / VideoToolbox).
//
// Reglas verificadas:
//  - §5 / §7 M4: recuadros faciales SIEMPRE ocultos por defecto al abrir cualquier foto o vídeo
//    y al navegar entre elementos; enfoque temporal al pulsar minuto de vídeo y dibujo manual.
//  - §7 M4 vídeo: reproducción y arrastre rápido de la barra de tiempo (.mov generado con
//    AVAssetWriter) con chase-seek coalescido sin errores ni pausas involuntarias.
//  - §8.1 / §8.7: `PhotoPredecoder` decodifica acotado y respeta techo LRU de memoria.

private final class MainActorBox<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false
    private var result: Result<T, Error>?

    func finish(_ r: Result<T, Error>) {
        lock.lock()
        result = r
        done = true
        lock.unlock()
    }

    var isDone: Bool {
        lock.lock(); defer { lock.unlock() }
        return done
    }

    var outcome: Result<T, Error>? {
        lock.lock(); defer { lock.unlock() }
        return result
    }
}

/// Ejecuta código `@MainActor async` desde el hilo principal síncrono del runner bombeando
/// `RunLoop.main` (evita deadlock con `DispatchSemaphore` y permite que `AVPlayer` entregue
/// sus callbacks periódicos en `.main`).
private func runMainActorBlocking<T: Sendable>(
    timeout: TimeInterval = 20,
    _ op: @escaping @MainActor () async throws -> T
) throws -> T {
    let box = MainActorBox<T>()
    Task { @MainActor in
        do {
            let value = try await op()
            box.finish(.success(value))
        } catch {
            box.finish(.failure(error))
        }
    }
    let deadline = Date().addingTimeInterval(timeout)
    while !box.isDone && Date() < deadline {
        RunLoop.main.run(mode: .default, before: Date(timeIntervalSinceNow: 0.015))
    }
    guard let outcome = box.outcome else {
        try TestKit.fail("runMainActorBlocking: timeout tras \(timeout)s")
        throw TestKitFailure()
    }
    return try outcome.get()
}

enum ViewerTests {

    // MARK: - Helpers de fixtures sintéticos reales

    private static func makeTempDir(_ tag: String) throws -> URL {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnViewerTests-\(tag)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private static func writeSyntheticPNG(to url: URL, width: Int, height: Int) throws {
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                  data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else {
            try TestKit.fail("No se pudo crear CGContext para PNG sintético")
            return
        }
        ctx.setFillColor(red: 0.35, green: 0.55, blue: 0.85, alpha: 1)
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        guard let cgImage = ctx.makeImage(),
              let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil)
        else {
            try TestKit.fail("No se pudo escribir PNG sintético")
            return
        }
        CGImageDestinationAddImage(dest, cgImage, nil)
        guard CGImageDestinationFinalize(dest) else {
            try TestKit.fail("CGImageDestinationFinalize falló")
            return
        }
    }

    /// Genera un archivo `.mov` H.264 real de 2 segundos (320×240, 15 fps) usando `AVAssetWriter`
    /// para probar `VideoPlayerCore` con decodificación hardware VideoToolbox sin dependencias externas.
    private static func writeSyntheticMov(to url: URL, width: Int = 320, height: Int = 240, fps: Int32 = 15, frameCount: Int = 30) throws {
        if FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
        let writer = try AVAssetWriter(outputURL: url, fileType: .mov)
        let settings: [String: Any] = [
            AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: width,
            AVVideoHeightKey: height,
        ]
        let input = AVAssetWriterInput(mediaType: .video, outputSettings: settings)
        input.expectsMediaDataInRealTime = false

        let pixelAttrs: [String: Any] = [
            kCVPixelBufferPixelFormatTypeKey as String: Int(kCVPixelFormatType_32BGRA),
            kCVPixelBufferWidthKey as String: width,
            kCVPixelBufferHeightKey as String: height,
        ]
        let adaptor = AVAssetWriterInputPixelBufferAdaptor(
            assetWriterInput: input, sourcePixelBufferAttributes: pixelAttrs)
        guard writer.canAdd(input) else {
            try TestKit.fail("AVAssetWriter rechazó el input de vídeo")
            return
        }
        writer.add(input)
        guard writer.startWriting() else {
            try TestKit.fail("AVAssetWriter.startWriting falló: \(String(describing: writer.error))")
            return
        }
        writer.startSession(atSourceTime: .zero)

        for i in 0..<frameCount {
            while !input.isReadyForMoreMediaData {
                Thread.sleep(forTimeInterval: 0.005)
            }
            var buffer: CVPixelBuffer?
            let status = CVPixelBufferCreate(
                kCFAllocatorDefault, width, height, kCVPixelFormatType_32BGRA, nil, &buffer)
            guard status == kCVReturnSuccess, let pb = buffer else {
                try TestKit.fail("CVPixelBufferCreate falló con estado \(status)")
                return
            }
            CVPixelBufferLockBaseAddress(pb, [])
            if let base = CVPixelBufferGetBaseAddress(pb) {
                let bytesPerRow = CVPixelBufferGetBytesPerRow(pb)
                let shade = UInt8((i * 8) % 255)
                memset(base, Int32(shade), bytesPerRow * height)
            }
            CVPixelBufferUnlockBaseAddress(pb, [])

            let pts = CMTime(value: CMTimeValue(i), timescale: fps)
            guard adaptor.append(pb, withPresentationTime: pts) else {
                try TestKit.fail("No se pudo escribir el fotograma \(i)")
                return
            }
        }

        input.markAsFinished()
        let sema = DispatchSemaphore(value: 0)
        writer.finishWriting { sema.signal() }
        guard sema.wait(timeout: .now() + 15) == .success else {
            try TestKit.fail("AVAssetWriter.finishWriting excedió el tiempo")
            return
        }
        guard writer.status == .completed else {
            try TestKit.fail("AVAssetWriter terminó en estado \(writer.status.rawValue): \(String(describing: writer.error))")
            return
        }
    }

    // MARK: - 1. Invariante facial oculto por defecto (§5 y §7 M4)

    static func testFaceOverlayHiddenByDefaultOnOpenAndNavigation() throws {
        var state = FaceOverlayState()
        let photoFace = ViewerFaceBox(
            id: "f1", x1: 100, y1: 100, x2: 300, y2: 300, timeMs: -1, personName: "Ana", state: "accepted")
        let videoFace = ViewerFaceBox(
            id: "f2", x1: 50, y1: 50, x2: 180, y2: 200, timeMs: 4000, personName: "Luis", state: "auto")

        // Al abrir cualquier foto o vídeo: recuadros ocultos.
        try XCTAssertFalse(state.showFaceBoxes)
        try XCTAssertFalse(state.effectiveShowBoxes)
        try XCTAssertTrue(state.visibleFaces(from: [photoFace], kind: .photo, currentTimeMs: -1).isEmpty)
        try XCTAssertTrue(state.visibleFaces(from: [videoFace], kind: .video, currentTimeMs: 4000).isEmpty)

        // Toggle explícito los muestra.
        state.toggleUserBoxes()
        try XCTAssertTrue(state.showFaceBoxes)
        try XCTAssertEqual(state.visibleFaces(from: [photoFace], kind: .photo, currentTimeMs: -1).count, 1)

        // Al cambiar de archivo o cerrar visor se restaura el estado oculto por defecto.
        state.resetForMediaChange()
        try XCTAssertFalse(state.showFaceBoxes)
        try XCTAssertFalse(state.effectiveShowBoxes)
        try XCTAssertTrue(state.visibleFaces(from: [photoFace], kind: .photo, currentTimeMs: -1).isEmpty)
    }

    // MARK: - 2. Enfoque temporal de minuto en vídeo y modo dibujo manual

    static func testFaceOverlayTemporalFocusAndDrawingRestore() throws {
        var state = FaceOverlayState()
        try XCTAssertFalse(state.showFaceBoxes)

        // Clic en chip de minuto: revela temporalmente sin activar `showFaceBoxes`.
        state.focusTemporarily(boxID: "vid-face-1")
        try XCTAssertFalse(state.showFaceBoxes)
        try XCTAssertTrue(state.effectiveShowBoxes)
        try XCTAssertEqual(state.temporaryFocusBoxID, "vid-face-1")

        // Quitar enfoque temporal restaura el estado oculto.
        state.clearTemporaryFocus()
        try XCTAssertFalse(state.effectiveShowBoxes)

        // Modo «Marcar rostro» activa visibilidad temporal y restaura al salir.
        state.setDrawingManualBox(true)
        try XCTAssertTrue(state.effectiveShowBoxes)
        try XCTAssertFalse(state.showFaceBoxes)
        state.setDrawingManualBox(false)
        try XCTAssertFalse(state.effectiveShowBoxes)
    }

    // MARK: - 3. Ventana temporal de rostros en vídeo y lista cronológica de minutos

    static func testFaceOverlayTimeWindowFilteringAndTimestamps() throws {
        var state = FaceOverlayState()
        state.toggleUserBoxes()

        let faces: [ViewerFaceBox] = [
            ViewerFaceBox(id: "late", x1: 10, y1: 10, x2: 80, y2: 80, timeMs: 12_000, personName: "B", state: "auto"),
            ViewerFaceBox(id: "early", x1: 10, y1: 10, x2: 80, y2: 80, timeMs: 2_000, personName: "A", state: "accepted"),
            ViewerFaceBox(id: "rejected", x1: 10, y1: 10, x2: 80, y2: 80, timeMs: 2_100, personName: "X", state: "rejected"),
        ]

        // En t = 2.5 s con tolerancia 1.5 s: aparece `early`, no `late` ni `rejected`.
        let nearEarly = state.visibleFaces(from: faces, kind: .video, currentTimeMs: 2_500, toleranceMs: 1_500)
        try XCTAssertEqual(nearEarly.map(\.id), ["early"])

        // Chips de minutos ordenados cronológicamente y excluyendo `rejected`.
        let chips = FaceOverlayState.videoTimestamps(from: faces)
        try XCTAssertEqual(chips.map(\.id), ["early", "late"])
        try XCTAssertEqual(chips.first?.formattedTimestamp, "0:02")
        try XCTAssertEqual(chips.last?.formattedTimestamp, "0:12")
    }

    // MARK: - 4. Contrato JSON §4 `[x1,y1,x2,y2]` y proyección vista ↔ píxeles

    static func testFaceBoxBboxJsonRoundTripAndCoordinateMapping() throws {
        let parsed = try XCTUnwrap(ViewerFaceBox.parseBboxJSON("[120, 80, 320, 280]"))
        try XCTAssertEqual(parsed.0, 120)
        try XCTAssertEqual(parsed.1, 80)
        try XCTAssertEqual(parsed.2, 320)
        try XCTAssertEqual(parsed.3, 280)

        let box = try XCTUnwrap(ViewerFaceBox.fromCatalog(
            id: "c1", bboxJSON: "[320,280,120,80]", timeMs: -1, personId: 7, personName: "Eva", state: "accepted"))
        try XCTAssertEqual(box.bboxJSON, "[120,80,320,280]")
        try XCTAssertNil(ViewerFaceBox.parseBboxJSON("[10,10,10,50]")) // ancho 0 ⇒ degenerado
        try XCTAssertNil(ViewerFaceBox.parseBboxJSON("no-es-json"))

        // Letterbox: imagen 1000×500 dentro de contenedor 800×800 ⇒ fit = (0, 200, 800, 400).
        let imageSize = CGSize(width: 1000, height: 500)
        let fit = ViewerGeometry.aspectFitRect(contentSize: imageSize, in: CGSize(width: 800, height: 800))
        try XCTAssertEqual(fit.origin.x, 0, accuracy: 0.01)
        try XCTAssertEqual(fit.origin.y, 200, accuracy: 0.01)
        try XCTAssertEqual(fit.width, 800, accuracy: 0.01)
        try XCTAssertEqual(fit.height, 400, accuracy: 0.01)

        // Round-trip píxel → vista → píxel.
        let viewRect = ViewerGeometry.pixelRectToViewRect(box.pixelRect, imageSize: imageSize, displayRect: fit)
        let roundTrip = try XCTUnwrap(
            ViewerGeometry.viewRectToPixelBox(viewRect, imageSize: imageSize, displayRect: fit))
        try XCTAssertEqual(roundTrip.0, 120, accuracy: 0.1)
        try XCTAssertEqual(roundTrip.1, 80, accuracy: 0.1)
        try XCTAssertEqual(roundTrip.2, 320, accuracy: 0.1)
        try XCTAssertEqual(roundTrip.3, 280, accuracy: 0.1)

        // Arrastre minúsculo (< 8 px) se descarta.
        try XCTAssertNil(
            ViewerGeometry.viewRectToPixelBox(
                CGRect(x: 10, y: 210, width: 2, height: 2), imageSize: imageSize, displayRect: fit))
    }

    // MARK: - 5. Zoom, pan acotado y reseteo

    static func testViewerZoomPanClampingAndReset() throws {
        var zoom = ViewerZoomState()
        let viewport = CGSize(width: 1000, height: 600)
        let fit = CGRect(x: 100, y: 0, width: 800, height: 600)

        // A 1× el pan siempre queda en .zero.
        zoom.panBy(delta: CGSize(width: 200, height: -150), viewport: viewport, contentRect: fit)
        try XCTAssertEqual(zoom.offset, .zero)

        // Escala acotada al techo 8×.
        zoom.setScale(50, viewport: viewport, contentRect: fit)
        try XCTAssertEqual(zoom.scale, ViewerZoomState.maxScale)

        // A 2×: ancho escalado = 1600, exceso = (1600 - 1000)/2 = 300; alto = 1200, exceso = 300.
        zoom.setScale(2.0, viewport: viewport, contentRect: fit)
        zoom.panBy(delta: CGSize(width: 900, height: -900), viewport: viewport, contentRect: fit)
        try XCTAssertEqual(zoom.offset.width, 300, accuracy: 0.01)
        try XCTAssertEqual(zoom.offset.height, -300, accuracy: 0.01)

        // Doble clic alterna 1× ↔ 2,5× y resetea el desplazamiento.
        zoom.reset()
        try XCTAssertEqual(zoom.scale, 1.0)
        try XCTAssertEqual(zoom.offset, .zero)
        zoom.toggleDoubleClickZoom(viewport: viewport, contentRect: fit)
        try XCTAssertEqual(zoom.scale, ViewerZoomState.doubleClickScale)
        zoom.toggleDoubleClickZoom(viewport: viewport, contentRect: fit)
        try XCTAssertEqual(zoom.scale, 1.0)
    }

    // MARK: - 6. Navegación ←/→ y ventana de precarga de vecinos

    static func testViewerNavigationAndNeighborPrefetchWindow() throws {
        var nav = ViewerNavigationState(currentIndex: 0, totalCount: 5)
        try XCTAssertFalse(nav.canGoPrevious)
        try XCTAssertTrue(nav.canGoNext)
        try XCTAssertEqual(nav.neighborIndices(radius: 1), [1])
        try XCTAssertEqual(nav.positionLabel, "1 / 5")

        try XCTAssertTrue(nav.goNext())
        try XCTAssertEqual(nav.currentIndex, 1)
        try XCTAssertEqual(nav.neighborIndices(radius: 1), [2, 0])

        try XCTAssertTrue(nav.goTo(4))
        try XCTAssertFalse(nav.canGoNext)
        try XCTAssertEqual(nav.neighborIndices(radius: 1), [3])
        try XCTAssertFalse(nav.goNext())
        try XCTAssertTrue(nav.goPrevious())
        try XCTAssertEqual(nav.currentIndex, 3)
    }

    // MARK: - 7. Predecodificador de fotos acotado con caché LRU (§8.1 y §8.7)

    static func testPhotoPredecoderDecodesBoundedAndEvictsLRU() throws {
        let dir = try makeTempDir("predecode")
        defer { try? FileManager.default.removeItem(at: dir) }

        var urls: [URL] = []
        for i in 0..<5 {
            let u = dir.appendingPathComponent("foto_\(i).png")
            try writeSyntheticPNG(to: u, width: 1200, height: 800)
            urls.append(u)
        }

        let summary = try runMainActorBlocking(timeout: 20) { () async throws -> (Int, Int, Int, Int) in
            let predecoder = PhotoPredecoder(maxPixelSize: 512, maxCachedEntries: 3)
            var lastW = 0
            var lastH = 0
            for url in urls {
                if let img = await predecoder.image(for: url) {
                    lastW = img.width
                    lastH = img.height
                }
            }
            let countAfterFive = await predecoder.cachedCount()
            await predecoder.evictAll()
            let countAfterEvict = await predecoder.cachedCount()
            return (lastW, lastH, countAfterFive, countAfterEvict)
        }

        try XCTAssertGreaterThan(summary.0, 0)
        try XCTAssertLessThanOrEqual(summary.0, 512)
        try XCTAssertLessThanOrEqual(summary.1, 512)
        try XCTAssertEqual(summary.2, 3, "LRU debe acotar a maxCachedEntries=3")
        try XCTAssertEqual(summary.3, 0, "evictAll debe vaciar la caché")
    }

    // MARK: - 8. Reproductor nativo AVFoundation / VideoToolbox + scrub rápido (§7 M4)

    static func testVideoPlayerCorePlaysAndScrubsRealGeneratedMov() throws {
        let dir = try makeTempDir("video")
        defer { try? FileManager.default.removeItem(at: dir) }

        let movURL = dir.appendingPathComponent("clip_test.mov")
        try writeSyntheticMov(to: movURL, width: 320, height: 240, fps: 15, frameCount: 30)

        struct VideoCheckResult: Sendable {
            let isReady: Bool
            let loadError: String?
            let duration: Double
            let width: CGFloat
            let height: CGFloat
            let playingAfterLoad: Bool
            let playingAfterScrub: Bool
            let finalTime: Double
            let rateApplied: Float
            let completedSeeks: Int
            let isReadyAfterCleanup: Bool
        }

        let result = try runMainActorBlocking(timeout: 25) { () async throws -> VideoCheckResult in
            let core = VideoPlayerCore()
            core.load(url: movURL, autoPlay: true)

            // Esperar a que AVAsset cargue duración y dimensiones.
            let readyDeadline = Date().addingTimeInterval(10)
            while !core.isReady && core.loadError == nil && Date() < readyDeadline {
                try await Task.sleep(nanoseconds: 25_000_000)
            }
            let playingAfterLoad = core.isPlaying

            // Cambio de velocidad (0,5×–2×) y volumen/silencio.
            core.setRate(.x1_5)
            core.setVolume(0.6)
            core.toggleMute()
            core.toggleMute()
            let rateApplied = core.rate.rawValue

            // Ráfaga de arrastre rápido de la barra de tiempo (chase-seek coalescido §7 M4):
            // simula mover el slider por 15 posiciones consecutivas sin pausa y soltar en 1,2 s.
            core.beginScrubbing()
            for step in 1...15 {
                let t = (Double(step) / 16.0) * max(1.0, core.durationSeconds)
                core.scrub(to: t)
            }
            core.endScrubbing(at: 1.2)

            // Esperar a que el seek exacto final asiente y restaure la reproducción.
            let seekDeadline = Date().addingTimeInterval(5)
            while (core.completedSeekCount == 0 || !core.isPlaying) && Date() < seekDeadline {
                try await Task.sleep(nanoseconds: 25_000_000)
            }

            let snapshot = VideoCheckResult(
                isReady: core.isReady,
                loadError: core.loadError,
                duration: core.durationSeconds,
                width: core.naturalSize.width,
                height: core.naturalSize.height,
                playingAfterLoad: playingAfterLoad,
                playingAfterScrub: core.isPlaying,
                finalTime: core.currentTimeSeconds,
                rateApplied: rateApplied,
                completedSeeks: core.completedSeekCount,
                isReadyAfterCleanup: {
                    core.cleanup()
                    return core.isReady
                }()
            )
            return snapshot
        }

        try XCTAssertNil(result.loadError, "No debe haber error al cargar .mov real")
        try XCTAssertTrue(result.isReady, "VideoPlayerCore debe quedar listo")
        try XCTAssertGreaterThan(result.duration, 1.5, "Duración esperada ~2.0 s")
        try XCTAssertEqual(result.width, 320, accuracy: 1)
        try XCTAssertEqual(result.height, 240, accuracy: 1)
        try XCTAssertTrue(result.playingAfterLoad, "autoPlay debe arrancar sin pausas involuntarias")
        try XCTAssertTrue(result.playingAfterScrub, "Soltar scrub debe restaurar reproducción")
        try XCTAssertEqual(result.rateApplied, 1.5, accuracy: 0.01)
        try XCTAssertGreaterThan(result.completedSeeks, 0)
        try XCTAssertGreaterThanOrEqual(result.finalTime, 1.0)
        try XCTAssertFalse(result.isReadyAfterCleanup, "cleanup() debe liberar el item")
    }
}

extension ViewerTests {
    static var cases: [(String, () throws -> Void)] {
        [
            ("testFaceOverlayHiddenByDefaultOnOpenAndNavigation", ViewerTests.testFaceOverlayHiddenByDefaultOnOpenAndNavigation),
            ("testFaceOverlayTemporalFocusAndDrawingRestore", ViewerTests.testFaceOverlayTemporalFocusAndDrawingRestore),
            ("testFaceOverlayTimeWindowFilteringAndTimestamps", ViewerTests.testFaceOverlayTimeWindowFilteringAndTimestamps),
            ("testFaceBoxBboxJsonRoundTripAndCoordinateMapping", ViewerTests.testFaceBoxBboxJsonRoundTripAndCoordinateMapping),
            ("testViewerZoomPanClampingAndReset", ViewerTests.testViewerZoomPanClampingAndReset),
            ("testViewerNavigationAndNeighborPrefetchWindow", ViewerTests.testViewerNavigationAndNeighborPrefetchWindow),
            ("testPhotoPredecoderDecodesBoundedAndEvictsLRU", ViewerTests.testPhotoPredecoderDecodesBoundedAndEvictsLRU),
            ("testVideoPlayerCorePlaysAndScrubsRealGeneratedMov", ViewerTests.testVideoPlayerCorePlaysAndScrubsRealGeneratedMov),
        ]
    }
}
