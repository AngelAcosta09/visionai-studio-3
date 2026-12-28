import CoreGraphics
import Darwin
import Foundation
import SaturnAI
import SaturnCore
import SaturnRemote
import SaturnStorage

// Aceptación Hito M7 (§6 y §7):
//  - `EnhanceEngine` Metal rápido + teselado 256×256 px con solape 16 px (gate RAM 1080p → 4K
//    < 1,5 GB), bloqueo de SeedVR2 en local para ≤ 16 GB y persistencia en `enhanced_links`.
//  - `SaturnRemoteClient`: contrato completo §6 (`/_auth/login`, `/_auth/status`, `/_api/listar`,
//    `/_api/mejora_lanzar`, `/_upload`, `/_auth/logout`) probado con `URLProtocol` determinista.

private final class MockRemoteURLProtocol: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) static var handler: ((URLRequest) throws -> (Int, Data))?

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let handler = Self.handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.badServerResponse))
            return
        }
        do {
            let (status, data) = try handler(request)
            let response = HTTPURLResponse(
                url: request.url ?? URL(string: "http://127.0.0.1")!,
                statusCode: status, httpVersion: "HTTP/1.1",
                headerFields: ["Content-Type": "application/json"])!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

private final class AsyncBoxM7<V: Sendable>: @unchecked Sendable {
    var result: Result<V, Error>?
}

private func runAsyncM7<T: Sendable>(
    timeout: TimeInterval = 30,
    _ op: @escaping @Sendable () async throws -> T
) throws -> T {
    let box = AsyncBoxM7<T>()
    let sema = DispatchSemaphore(value: 0)
    Task.detached {
        do { box.result = .success(try await op()) } catch { box.result = .failure(error) }
        sema.signal()
    }
    guard sema.wait(timeout: .now() + timeout) == .success, let result = box.result else {
        try TestKit.fail("runAsyncM7 timeout tras \(timeout)s")
        throw TestKitFailure()
    }
    return try result.get()
}

private func residentMBM7() -> Double {
    var info = mach_task_basic_info()
    var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
    let result = withUnsafeMutablePointer(to: &info) { ptr in
        ptr.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { rebound in
            task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), rebound, &count)
        }
    }
    guard result == KERN_SUCCESS else { return 0 }
    return Double(info.resident_size) / (1024 * 1024)
}

enum M7EnhanceRemoteTests {

    private static func makeGradientImage(width: Int, height: Int) throws -> CGImage {
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                  data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else {
            try TestKit.fail("No se pudo crear imagen sintética M7")
            throw TestKitFailure()
        }
        ctx.setFillColor(red: 0.25, green: 0.45, blue: 0.72, alpha: 1)
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        ctx.setFillColor(red: 0.9, green: 0.75, blue: 0.3, alpha: 1)
        ctx.fill(CGRect(x: width / 4, y: height / 4, width: width / 2, height: height / 2))
        guard let img = ctx.makeImage() else {
            try TestKit.fail("makeImage M7 falló")
            throw TestKitFailure()
        }
        return img
    }

    // MARK: - 1. Regla §2.3: SeedVR2 bloqueado en local en ≤ 16 GB

    static func testSeedVR2DisabledLocallyOnLightweightAndBalanced() throws {
        let light = HardwareProfile.detect(ramBytes: 8 * (1 << 30))
        let balanced = HardwareProfile.detect(ramBytes: 16 * (1 << 30))
        let full = HardwareProfile.detect(ramBytes: 32 * (1 << 30))

        try XCTAssertFalse(EnhanceProfile.remoteSeedVR2.isSupportedLocally(for: light))
        try XCTAssertFalse(EnhanceProfile.remoteSeedVR2.isSupportedLocally(for: balanced))
        try XCTAssertTrue(EnhanceProfile.remoteSeedVR2.isSupportedLocally(for: full))
        try XCTAssertTrue(EnhanceProfile.fastMetal.isSupportedLocally(for: light))
        try XCTAssertTrue(EnhanceProfile.lightweightTiles.isSupportedLocally(for: light))
    }

    // MARK: - 2. EnhanceEngine: Rápido Metal + tiles 256×256 (1080p → 4K bajo gate RAM 1,5 GB) + enhanced_links

    static func testEnhanceFastMetalAndTiled1080pTo4KUnderRAMGate() throws {
        let img1080 = try makeGradientImage(width: 1920, height: 1080)
        let smallImg = try makeGradientImage(width: 320, height: 240)
        let lightProfile = HardwareProfile.detect(ramBytes: 8 * (1 << 30))

        let ramBefore = residentMBM7()
        let out = try runAsyncM7(timeout: 45) { () async throws -> (Int, Int, Int, Int, Int) in
            let engine = EnhanceEngine(hardwareProfile: lightProfile)
            let fast = try await engine.enhance(
                cgImage: smallImg,
                params: EnhanceParameters(profile: .fastMetal, scaleFactor: 2.0))
            let tiled = try await engine.enhance(
                cgImage: img1080,
                params: EnhanceParameters(profile: .lightweightTiles, scaleFactor: 2.0))
            return (fast.image.width, fast.image.height, tiled.image.width, tiled.image.height, tiled.tilesProcessed)
        }
        let ramAfter = residentMBM7()
        if ramBefore > 0 && ramAfter > 0 {
            print(String(format: "  · footprint enhance 1080p→4K tiles: %.1f MB → %.1f MB (gate < 1536 MB)", ramBefore, ramAfter))
            try XCTAssertLessThan(ramAfter, 1536.0, "RAM en enhance 1080p→4K superó 1,5 GB")
        }

        try XCTAssertEqual(out.0, 640)
        try XCTAssertEqual(out.1, 480)
        // 1920×1080 × 2 = 3840×2160 (4K) con 8×5 = 40 tiles de 256×256 px.
        try XCTAssertEqual(out.2, 3840)
        try XCTAssertEqual(out.3, 2160)
        try XCTAssertEqual(out.4, 40)

        // Persistencia en disco y tabla `enhanced_links` (§4 literal).
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnM7Save-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let parentId = try catalog.insertFile(FileDraft(path: "/Fotos/orig.jpg", mtime: 10))
        let saved = try runAsyncM7 { () async throws -> Int? in
            let engine = EnhanceEngine(hardwareProfile: lightProfile)
            let res = try await engine.enhance(
                cgImage: smallImg,
                params: EnhanceParameters(profile: .fastMetal, scaleFactor: 1.0))
            return try engine.saveEnhancedCopy(
                res,
                parentFileId: parentId,
                destinationURL: dir.appendingPathComponent("orig_enh.jpg"),
                catalog: catalog)
        }
        try XCTAssertNotNil(saved)
        try XCTAssertTrue(FileManager.default.fileExists(atPath: dir.appendingPathComponent("orig_enh.jpg").path))
    }

    // MARK: - 3. SaturnRemoteClient (§6): login, status, listar, mejora_lanzar, upload y logout

    static func testSaturnRemoteClientProtocolContract() throws {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [MockRemoteURLProtocol.self]
        let session = URLSession(configuration: config)

        MockRemoteURLProtocol.handler = { req in
            let path = req.url?.path ?? ""
            let auth = req.value(forHTTPHeaderField: "Authorization") ?? ""

            switch path {
            case "/_auth/login":
                return (200, Data(#"{"token":"tok_rtx5070","nombre":"PC RTX 5070 Ti","solo_lectura":false,"permite_borrar_disco":true}"#.utf8))
            case "/_auth/status":
                guard auth == "Bearer tok_rtx5070" else { return (401, Data("{}".utf8)) }
                return (200, Data(#"{"autenticado":true,"nombre":"PC RTX 5070 Ti","solo_lectura":false,"permite_borrar_disco":true}"#.utf8))
            case "/_api/listar":
                guard auth == "Bearer tok_rtx5070" else { return (401, Data("{}".utf8)) }
                let json = """
                {
                  "thumbs_base": "/thumbs/",
                  "items": [
                    {"id": 42, "path": "D:\\\\Fotos\\\\vacaciones.mov", "is_video": 1, "width": 1920, "height": 1080, "duration": 14.5, "thumb": "42.jpg", "video_src": "/media/video/42"}
                  ]
                }
                """
                return (200, Data(json.utf8))
            case "/_api/mejora_lanzar":
                return (200, Data(#"{"job_id":"j-1","estado":"en_cola"}"#.utf8))
            case "/_upload":
                let fn = req.value(forHTTPHeaderField: "X-Saturn-Filename") ?? ""
                let folder = req.value(forHTTPHeaderField: "X-Saturn-Folder") ?? ""
                return (200, Data("{\"ok\":true,\"filename\":\"\(fn)\",\"folder\":\"\(folder)\"}".utf8))
            case "/_auth/logout":
                return (200, Data(#"{"ok":true}"#.utf8))
            default:
                return (404, Data("not found".utf8))
            }
        }
        defer { MockRemoteURLProtocol.handler = nil }

        let tempUpload = FileManager.default.temporaryDirectory.appendingPathComponent("upload_\(UUID().uuidString).jpg")
        try Data("jpegdata".utf8).write(to: tempUpload)
        defer { try? FileManager.default.removeItem(at: tempUpload) }

        let check = try runAsyncM7 { () async throws -> (RemoteAuthSession, RemoteAuthSession, [RemoteGalleryItem], String, String?) in
            let client = try SaturnRemoteClient(baseURLString: "http://192.168.68.72:8765/", urlSession: session)
            let loggedIn = try await client.login(pin: "1234")
            let status = try await client.authStatus()
            let items = try await client.fetchRemoteGallery(limit: 50, offset: 0)
            _ = try await client.triggerRemoteEnhance(fileId: 42, profile: "seedvr2")
            let upData = try await client.upload(fileURL: tempUpload, targetFolder: "DesdeMac")
            let upStr = String(data: upData, encoding: .utf8) ?? ""
            try await client.logout()
            let afterLogoutToken = await client.token
            return (loggedIn, status, items, upStr, afterLogoutToken)
        }

        try XCTAssertTrue(check.0.authenticated)
        try XCTAssertEqual(check.0.token, "tok_rtx5070")
        try XCTAssertEqual(check.1.name, "PC RTX 5070 Ti")
        try XCTAssertTrue(check.1.permiteBorrarDisco)
        try XCTAssertEqual(check.2.count, 1)
        try XCTAssertTrue(check.2[0].isVideo)
        try XCTAssertEqual(check.2[0].thumbnailURL?.absoluteString, "http://192.168.68.72:8765/thumbs/42.jpg")
        try XCTAssertEqual(check.2[0].videoURL?.absoluteString, "http://192.168.68.72:8765/media/video/42")
        try XCTAssertTrue(check.3.contains("DesdeMac"))
        try XCTAssertNil(check.4)
    }
}

extension M7EnhanceRemoteTests {
    static var cases: [(String, () throws -> Void)] {
        [
            ("testSeedVR2DisabledLocallyOnLightweightAndBalanced", M7EnhanceRemoteTests.testSeedVR2DisabledLocallyOnLightweightAndBalanced),
            ("testEnhanceFastMetalAndTiled1080pTo4KUnderRAMGate", M7EnhanceRemoteTests.testEnhanceFastMetalAndTiled1080pTo4KUnderRAMGate),
            ("testSaturnRemoteClientProtocolContract", M7EnhanceRemoteTests.testSaturnRemoteClientProtocolContract),
        ]
    }
}
