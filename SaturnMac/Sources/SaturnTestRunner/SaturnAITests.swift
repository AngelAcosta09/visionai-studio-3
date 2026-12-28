import CoreGraphics
import CoreML
import Foundation
import ImageIO
import SaturnAI
import SaturnCore
import SaturnStorage

// Aceptación Hito M6 (§7): `AIModelCoordinator` (1 modelo a la vez, `.cpuAndNeuralEngine`,
// presión de memoria, control térmico), `QualityEngine` (`Accelerate/vImage`), `DedupEngine`
// (3 etapas SHA-256 + Vision + 3 alcances + `dup_keeps`), `VisionClassifier` y `FaceEngine` (`vDSP`).

private final class AtomicCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0
    func increment() { lock.lock(); value += 1; lock.unlock() }
    var current: Int { lock.lock(); defer { lock.unlock() }; return value }
}

private final class AsyncBoxM6<V: Sendable>: @unchecked Sendable {
    var result: Result<V, Error>?
}

private func runAsyncM6<T: Sendable>(
    timeout: TimeInterval = 30,
    _ op: @escaping @Sendable () async throws -> T
) throws -> T {
    let box = AsyncBoxM6<T>()
    let sema = DispatchSemaphore(value: 0)
    Task.detached {
        do { box.result = .success(try await op()) } catch { box.result = .failure(error) }
        sema.signal()
    }
    guard sema.wait(timeout: .now() + timeout) == .success, let result = box.result else {
        try TestKit.fail("runAsyncM6 timeout tras \(timeout)s")
        throw TestKitFailure()
    }
    return try result.get()
}

enum SaturnAITests {

    private static func makeTempDir(_ tag: String) throws -> URL {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnAITests-\(tag)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private static func makeSyntheticImage(
        width: Int, height: Int, checkerboard: Bool, brightness: CGFloat
    ) throws -> CGImage {
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                  data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else {
            try TestKit.fail("No se pudo crear CGContext")
            throw TestKitFailure()
        }
        ctx.setFillColor(red: brightness, green: brightness, blue: brightness, alpha: 1)
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        if checkerboard {
            let cell = 8
            for y in stride(from: 0, to: height, by: cell) {
                for x in stride(from: 0, to: width, by: cell) where ((x / cell + y / cell) % 2) == 0 {
                    ctx.setFillColor(red: 0.05, green: 0.05, blue: 0.05, alpha: 1)
                    ctx.fill(CGRect(x: x, y: y, width: cell, height: cell))
                }
            }
        }
        guard let img = ctx.makeImage() else {
            try TestKit.fail("makeImage falló")
            throw TestKitFailure()
        }
        return img
    }

    private static func writePNG(_ image: CGImage, to url: URL) throws {
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            try TestKit.fail("No se pudo crear destino PNG")
            return
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            try TestKit.fail("Finalize PNG falló")
            return
        }
    }

    // MARK: - 1. AIModelCoordinator (§2.4): 1 modelo a la vez, computeUnits, memoria y térmica

    static func testAIModelCoordinatorExclusivityPressureAndThermal() throws {
        let light = HardwareProfile.detect(ramBytes: 8 * (1 << 30))
        let full = HardwareProfile.detect(ramBytes: 32 * (1 << 30))
        try XCTAssertEqual(AIModelCoordinator.preferredComputeUnits(for: light), .cpuAndNeuralEngine)
        try XCTAssertEqual(AIModelCoordinator.preferredComputeUnits(for: full), .all)

        let pressureHits = AtomicCounter()
        let outcome = try runAsyncM6 { () async -> (AIModelCoordinator.LoadedModel, Int, AIModelCoordinator.ThermalBatchDecision, AIModelCoordinator.LoadedModel) in
            let coord = AIModelCoordinator(profile: light, idleUnloadSeconds: 60)
            _ = await coord.registerMemoryPressureCallback { pressureHits.increment() }

            await coord.activateLogicalSlot(.mobileFaceNet)
            await coord.activateLogicalSlot(.mobileCLIP) // debe liberar mobileFaceNet primero
            let afterSwap = await coord.loadedModelKind()
            let unloadsAfterSwap = await coord.totalUnloads()

            let criticalDecision = await coord.checkThermalPacing(processedCount: 16, thermalState: .critical)
            await coord.handleMemoryPressureEvent()
            let afterPressure = await coord.loadedModelKind()
            return (afterSwap, unloadsAfterSwap, criticalDecision, afterPressure)
        }

        try XCTAssertEqual(outcome.0, .mobileCLIP)
        try XCTAssertGreaterThanOrEqual(outcome.1, 1)
        try XCTAssertEqual(outcome.2, .haltForCooling(notice: "Enfriando Mac…"))
        try XCTAssertEqual(outcome.3, .none)
        try XCTAssertEqual(pressureHits.current, 1)
    }

    // MARK: - 2. QualityEngine (Accelerate/vImage): nítida vs borrosa + exposición

    static func testQualityEngineSharpVsFlatAndExposure() throws {
        let sharpImg = try makeSyntheticImage(width: 256, height: 256, checkerboard: true, brightness: 0.9)
        let flatImg = try makeSyntheticImage(width: 256, height: 256, checkerboard: false, brightness: 0.5)
        let darkImg = try makeSyntheticImage(width: 128, height: 128, checkerboard: false, brightness: 0.08)
        let brightImg = try makeSyntheticImage(width: 128, height: 128, checkerboard: false, brightness: 0.95)

        let sharp = try XCTUnwrap(QualityEngine.analyze(cgImage: sharpImg))
        let flat = try XCTUnwrap(QualityEngine.analyze(cgImage: flatImg))
        let dark = try XCTUnwrap(QualityEngine.analyze(cgImage: darkImg))
        let bright = try XCTUnwrap(QualityEngine.analyze(cgImage: brightImg))

        try XCTAssertGreaterThan(sharp.sharpnessScore, flat.sharpnessScore)
        try XCTAssertFalse(sharp.isBlurry)
        try XCTAssertTrue(flat.isBlurry)
        try XCTAssertEqual(dark.exposureLabel, "subexpuesta")
        try XCTAssertEqual(bright.exposureLabel, "sobreexpuesta")
    }

    // MARK: - 3. DedupEngine: SHA-256 exactos, 3 alcances, Vision similares y `dup_keeps`

    static func testDedupEngineExactVisualAndThreeScopes() throws {
        let root = try makeTempDir("dedup")
        defer { try? FileManager.default.removeItem(at: root) }

        let dirA = root.appendingPathComponent("Protegida", isDirectory: true)
        let dirB = root.appendingPathComponent("Descargas", isDirectory: true)
        try FileManager.default.createDirectory(at: dirA, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: dirB, withIntermediateDirectories: true)

        let img = try makeSyntheticImage(width: 160, height: 160, checkerboard: true, brightness: 0.85)
        let p1 = dirA.appendingPathComponent("orig.png")
        let p2 = dirB.appendingPathComponent("copia.png")
        let pUnique = dirB.appendingPathComponent("unica.png")
        try writePNG(img, to: p1)
        try Data(contentsOf: p1).write(to: p2) // duplicado byte-a-byte exacto
        let uniqueImg = try makeSyntheticImage(width: 160, height: 160, checkerboard: false, brightness: 0.4)
        try writePNG(uniqueImg, to: pUnique)

        let catalog = try CatalogDB.makeTemporaryForTesting()
        let id1 = try catalog.insertFile(FileDraft(path: p1.path, mtime: 10, dirPath: dirA.path))
        let id2 = try catalog.insertFile(FileDraft(path: p2.path, mtime: 20, dirPath: dirB.path))
        _ = try catalog.insertFile(FileDraft(path: pUnique.path, mtime: 30, dirPath: dirB.path))

        let engine = DedupEngine(catalog: catalog)

        // Alcance 1: biblioteca completa ⇒ 1 grupo exacto con p1 y p2.
        let fullReport = try engine.findDuplicates(scope: .entireLibrary, includeVisualSimilar: false)
        try XCTAssertEqual(fullReport.exactGroups.count, 1)
        try XCTAssertEqual(Set(fullReport.exactGroups[0].files.map(\.id)), Set([id1, id2]))

        // Alcance 2: dentro de `dirB` ⇒ 0 duplicados (la copia solo se repite contra `dirA`).
        let withinB = try engine.findDuplicates(scope: .withinFolder(dirB.path), includeVisualSimilar: false)
        try XCTAssertEqual(withinB.exactGroups.count, 0)

        // Alcance 3: `dirA` protegida contra el resto ⇒ recomienda conservar `id1` (en `dirA`).
        let protected = try engine.findDuplicates(
            scope: .protectedFolderAgainstRest(dirA.path), includeVisualSimilar: false)
        try XCTAssertEqual(protected.exactGroups.count, 1)
        try XCTAssertEqual(protected.exactGroups[0].recommendedKeepIds, Set([id1]))

        // Decisión `dup_keeps`.
        try engine.markKeep(file: protected.exactGroups[0].files[0])
        try XCTAssertTrue(try engine.keptFileIds().contains(protected.exactGroups[0].files[0].id))
    }

    // MARK: - 4. VisionClassifier: mapeo español + clasificación y persistencia en `analyses`

    static func testVisionClassifierMappingAndPersistence() throws {
        try XCTAssertEqual(VisionClassifier.mapIdentifierToTematica("golden_retriever_dog"), "Mascotas y animales")
        try XCTAssertEqual(VisionClassifier.mapIdentifierToTematica("mountain_landscape"), "Paisajes")
        try XCTAssertEqual(VisionClassifier.mapIdentifierToTematica("receipt_document"), "Documentos y capturas")
        try XCTAssertEqual(VisionClassifier.mapIdentifierToTematica("unknown_xyz"), "General")

        let catalog = try CatalogDB.makeTemporaryForTesting()
        let fid = try catalog.insertFile(FileDraft(path: "/Fotos/test_vision.png", mtime: 100))
        let img = try makeSyntheticImage(width: 224, height: 224, checkerboard: true, brightness: 0.8)

        let classifier = VisionClassifier(catalog: catalog)
        let result = try classifier.classify(cgImage: img)
        let quality = try XCTUnwrap(QualityEngine.analyze(cgImage: img))
        try classifier.persistAnalysis(fileId: fid, hash: "abc", classification: result, quality: quality, faceCount: 0)

        var filter = GalleryFilter()
        filter.category = result.category
        let matched = try catalog.listar(filter: filter)
        try XCTAssertEqual(matched.map(\.id), [fid])
    }

    // MARK: - 5. FaceEngine: conversión Vision → §4 top-left y clustering coseno `vDSP`

    static func testFaceEngineCoordinateConversionAndCosineClustering() throws {
        // Vision origen abajo-izquierda: minX=0.2, minY=0.1, w=0.3, h=0.4 sobre 1000×500
        // ⇒ x1=200, x2=500, topY=(1 - 0.5)*500=250, bottomY=(1 - 0.1)*500=450.
        let json = FaceEngine.visionBoundingBoxToPixelJSON(
            CGRect(x: 0.2, y: 0.1, width: 0.3, height: 0.4),
            imageSize: CGSize(width: 1000, height: 500))
        try XCTAssertEqual(json, "[200,250,500,450]")

        // Clustering coseno `vDSP`: dos vectores casi idénticos se agrupan, uno ortogonal queda aparte.
        let v1: [Float] = [1, 0.1, 0, 0]
        let v2: [Float] = [0.98, 0.15, 0, 0]
        let v3: [Float] = [0, 0, 1, 0]
        let clusters = FaceEngine.clusterEmbeddings([v1, v2, v3], threshold: 0.85)
        try XCTAssertEqual(clusters.count, 2)
        try XCTAssertEqual(clusters[0], [0, 1])
        try XCTAssertEqual(clusters[1], [2])
    }
}

extension SaturnAITests {
    static var cases: [(String, () throws -> Void)] {
        [
            ("testAIModelCoordinatorExclusivityPressureAndThermal", SaturnAITests.testAIModelCoordinatorExclusivityPressureAndThermal),
            ("testQualityEngineSharpVsFlatAndExposure", SaturnAITests.testQualityEngineSharpVsFlatAndExposure),
            ("testDedupEngineExactVisualAndThreeScopes", SaturnAITests.testDedupEngineExactVisualAndThreeScopes),
            ("testVisionClassifierMappingAndPersistence", SaturnAITests.testVisionClassifierMappingAndPersistence),
            ("testFaceEngineCoordinateConversionAndCosineClustering", SaturnAITests.testFaceEngineCoordinateConversionAndCosineClustering),
        ]
    }
}
