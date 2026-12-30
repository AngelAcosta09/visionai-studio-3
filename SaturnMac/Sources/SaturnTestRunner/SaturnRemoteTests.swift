// SaturnRemoteTests — suite de aceptación para la conexión entre SaturnMac y cualquier
// servidor Saturn (`saturn_server.py`) + modos de origen de galería (`Solo local`,
// `Local + Servidor`, `Solo servidor`). Sin red externa: usa un URLProtocol en memoria.
import Foundation
import SaturnCore
import SaturnRemote

// MARK: - Puente async síncrono para SaturnTestRunner

private final class RemoteAsyncBox<T>: @unchecked Sendable {
    var value: T?
    var error: Error?
}

private func runRemoteBlocking<T>(
    _ timeoutS: TimeInterval = 15,
    _ op: @escaping @Sendable () async throws -> T
) throws -> T {
    let box = RemoteAsyncBox<T>()
    let sem = DispatchSemaphore(value: 0)
    Task.detached {
        do { box.value = try await op() } catch { box.error = error }
        sem.signal()
    }
    guard sem.wait(timeout: .now() + timeoutS) == .success else {
        try TestKit.fail("runRemoteBlocking timed out tras \(timeoutS)s")
        throw TestKitFailure()
    }
    if let err = box.error { throw err }
    guard let val = box.value else {
        try TestKit.fail("runRemoteBlocking sin resultado ni error")
        throw TestKitFailure()
    }
    return val
}

// MARK: - Stub URLProtocol (simula saturn_server.py 1:1 en memoria)

private final class MockSaturnState: @unchecked Sendable {
    let lock = NSLock()
    var handler: MockSaturnURLProtocol.Handler?
    var recordedHeaders: [[String: String]] = []
}

private final class FetchCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var value = 0

    func increment() {
        lock.lock()
        value += 1
        lock.unlock()
    }

    func current() -> Int {
        lock.lock()
        defer { lock.unlock() }
        return value
    }
}

private final class MockSaturnURLProtocol: URLProtocol, @unchecked Sendable {
    typealias Handler = @Sendable (URLRequest) throws -> (Int, [String: String], Data)

    private static let state = MockSaturnState()

    static func install(_ handler: @escaping Handler) {
        state.lock.lock()
        state.handler = handler
        state.recordedHeaders = []
        state.lock.unlock()
    }

    static func recordedHeaders() -> [[String: String]] {
        state.lock.lock()
        defer { state.lock.unlock() }
        return state.recordedHeaders
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        Self.state.lock.lock()
        let handler = Self.state.handler
        Self.state.recordedHeaders.append(request.allHTTPHeaderFields ?? [:])
        Self.state.lock.unlock()

        guard let handler else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        do {
            let (status, headers, data) = try handler(request)
            let url = request.url ?? URL(string: "http://127.0.0.1:8765")!
            let response = HTTPURLResponse(
                url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: data)
            client?.urlProtocolDidFinishLoading(self)
        } catch {
            client?.urlProtocol(self, didFailWithError: error)
        }
    }

    override func stopLoading() {}
}

private func makeMockSession() -> URLSession {
    let cfg = URLSessionConfiguration.ephemeral
    cfg.protocolClasses = [MockSaturnURLProtocol.self]
    return URLSession(configuration: cfg)
}

private func jsonData(_ object: Any) throws -> Data {
    try JSONSerialization.data(withJSONObject: object, options: [])
}

// MARK: - Suite

enum SaturnRemoteTests {
    static let cases: [(String, () throws -> Void)] = [
        ("testURLNormalizerHandlesIPPortAndHTTPS", testURLNormalizerHandlesIPPortAndHTTPS),
        ("testUnifiedGalleryMergerThreeModesAndFilters", testUnifiedGalleryMergerThreeModesAndFilters),
        ("testProfileStorePersistsProfilesAndSourceMode", testProfileStorePersistsProfilesAndSourceMode),
        ("testRemoteClientConnectListAndCacheThumbnails", testRemoteClientConnectListAndCacheThumbnails),
        ("testRemoteClientRejectsInvalidPINAndRateLimit", testRemoteClientRejectsInvalidPINAndRateLimit),
    ]

    static func testURLNormalizerHandlesIPPortAndHTTPS() throws {
        try XCTAssertEqual(SaturnURLNormalizer.normalize("192.168.1.50"), "http://192.168.1.50:8765")
        try XCTAssertEqual(SaturnURLNormalizer.normalize("100.64.10.5:9000/"), "http://100.64.10.5:9000")
        try XCTAssertEqual(SaturnURLNormalizer.normalize("https://pc.tailnet.ts.net/"), "https://pc.tailnet.ts.net")
        try XCTAssertEqual(SaturnURLNormalizer.normalize("http://localhost"), "http://localhost:8765")
        try XCTAssertNil(SaturnURLNormalizer.normalize("   "))

        let rel = SaturnURLNormalizer.resolveMediaURL(baseURL: "http://192.168.1.50:8765", pathOrURL: "/thumb/abc/")
        try XCTAssertEqual(rel?.absoluteString, "http://192.168.1.50:8765/thumb/abc/")
        let thumb = SaturnURLNormalizer.thumbnailURL(thumbsBaseURL: rel, fileId: 42)
        try XCTAssertEqual(thumb?.absoluteString, "http://192.168.1.50:8765/thumb/abc/42")
    }

    static func testUnifiedGalleryMergerThreeModesAndFilters() throws {
        // Mismo sourceId = 1 en local y remoto: el espacio de nombres evita cualquier colisión.
        let local = [
            UnifiedGalleryEntry(origin: .local, sourceId: 1, name: "mac_playa.jpg", path: "/Users/a/mac_playa.jpg", mtime: 200, size: 1000, isFavorite: true),
            UnifiedGalleryEntry(origin: .local, sourceId: 2, name: "mac_clip.mp4", path: "/Users/a/mac_clip.mp4", mtime: 50, size: 9000, isVideo: true),
        ]
        let remote = [
            UnifiedGalleryEntry(origin: .remote, sourceId: 1, name: "pc_montana.jpg", path: "F:\\Fotos\\pc_montana.jpg", mtime: 300, size: 4000, isFavorite: false),
            UnifiedGalleryEntry(origin: .remote, sourceId: 9, name: "pc_playa_4k.mp4", path: "F:\\Fotos\\pc_playa_4k.mp4", mtime: 100, size: 50000, isVideo: true, isFavorite: true),
        ]

        // 1) Solo local
        let onlyLocal = UnifiedGalleryMerger.merge(local: local, remote: remote, mode: .localOnly, sort: .recent)
        try XCTAssertEqual(onlyLocal.map(\.id), ["local:1", "local:2"])

        // 2) Solo servidor
        let onlyServer = UnifiedGalleryMerger.merge(local: local, remote: remote, mode: .serverOnly, sort: .recent)
        try XCTAssertEqual(onlyServer.map(\.id), ["remote:1", "remote:9"])

        // 3) Local + Servidor (ordenados por fecha descendente sin colisión de ID)
        let combined = UnifiedGalleryMerger.merge(local: local, remote: remote, mode: .localAndServer, sort: .recent)
        try XCTAssertEqual(combined.map(\.id), ["remote:1", "local:1", "remote:9", "local:2"])

        // 4) Filtro combinado (favoritos + búsqueda)
        let favPlaya = UnifiedGalleryMerger.merge(
            local: local, remote: remote, mode: .localAndServer, sort: .size, query: "playa", onlyFavorites: true)
        try XCTAssertEqual(favPlaya.map(\.id), ["remote:9", "local:1"])
    }

    static func testProfileStorePersistsProfilesAndSourceMode() throws {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnRemoteStoreTest-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: dir) }

        let store = RemoteServerProfileStore(fileURL: dir.appendingPathComponent("remote_servers.json"))
        try XCTAssertEqual(store.load().sourceMode, .localOnly)

        let p1 = SaturnServerProfile(name: "PC-RTX", baseURL: "http://192.168.1.50:8765", token: "tok123")
        _ = try store.upsertProfile(p1, setActive: true)
        _ = try store.setSourceMode(.localAndServer)

        let loaded = store.load()
        try XCTAssertEqual(loaded.sourceMode, .localAndServer)
        try XCTAssertEqual(loaded.profiles.count, 1)
        try XCTAssertEqual(loaded.activeProfile?.name, "PC-RTX")
        try XCTAssertEqual(loaded.activeProfile?.token, "tok123")

        // Actualizar misma URL no duplica el perfil
        let p1Updated = SaturnServerProfile(name: "PC-RTX-5070Ti", baseURL: "HTTP://192.168.1.50:8765", token: "tok999")
        let afterUpsert = try store.upsertProfile(p1Updated, setActive: true)
        try XCTAssertEqual(afterUpsert.profiles.count, 1)
        try XCTAssertEqual(afterUpsert.activeProfile?.name, "PC-RTX-5070Ti")
        try XCTAssertEqual(afterUpsert.activeProfile?.token, "tok999")

        // Cambiar a Solo servidor y eliminar perfil
        _ = try store.setSourceMode(.serverOnly)
        try XCTAssertEqual(store.load().sourceMode, .serverOnly)
        let afterRemove = try store.removeProfile(id: afterUpsert.profiles[0].id)
        try XCTAssertTrue(afterRemove.profiles.isEmpty)
        try XCTAssertNil(afterRemove.activeProfileID)
    }

    static func testRemoteClientConnectListAndCacheThumbnails() throws {
        let thumbBytes = Data([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46, 0x49, 0x46])
        let thumbCounter = FetchCounter()

        MockSaturnURLProtocol.install { req in
            let path = req.url?.path ?? ""
            if path == "/_auth/login" {
                let body = try jsonData([
                    "ok": true,
                    "token": "ses_tok_mac",
                    "nombre_servidor": "PC-RTX-5070Ti",
                    "solo_lectura": false,
                    "permite_borrar_disco": false,
                ])
                return (200, ["Content-Type": "application/json"], body)
            }
            if path == "/_api/estado" {
                let auth = req.value(forHTTPHeaderField: "Authorization")
                guard auth == "Bearer ses_tok_mac" else {
                    return (401, [:], try jsonData(["ok": false, "auth_required": true]))
                }
                let body = try jsonData([
                    "ok": true,
                    "result": [
                        "fotos": 10,
                        "videos": 2,
                        "favoritos": 3,
                        "personas": 1,
                        "albumes": 1,
                        "papelera": 0,
                        "thumbs_base": "http://192.168.1.50:8765/thumb/media_tok_xyz/",
                        "download_base": "http://192.168.1.50:8765/download/media_tok_xyz/",
                        "servidor_remoto": [
                            "remoto": true,
                            "nombre": "PC-RTX-5070Ti",
                            "solo_lectura": false,
                            "permite_borrar_disco": false,
                            "puerto": 8765,
                        ],
                    ],
                ])
                return (200, ["Content-Type": "application/json"], body)
            }
            if path == "/_api/listar" {
                let body = try jsonData([
                    "ok": true,
                    "result": [
                        "total": 1,
                        "items": [[
                            "id": 77,
                            "nombre": "foto_remota.jpg",
                            "ruta": "F:\\Fotos\\foto_remota.jpg",
                            "mtime": 1735000000.0,
                            "peso": 123456,
                            "video": false,
                            "favorito": true,
                            "blur18": false,
                            "ancho": 4000,
                            "alto": 3000,
                            "tematica": "Viajes",
                        ]],
                    ],
                ])
                return (200, ["Content-Type": "application/json"], body)
            }
            if path == "/thumb/media_tok_xyz/77" {
                thumbCounter.increment()
                return (200, ["Content-Type": "image/jpeg"], thumbBytes)
            }
            if path == "/_auth/logout" {
                return (200, ["Content-Type": "application/json"], try jsonData(["ok": true]))
            }
            return (404, [:], Data())
        }

        let cacheDir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnRemoteThumbTest-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: cacheDir) }

        let client = SaturnRemoteClient(
            profile: HardwareProfile.detect(ramBytes: 8 * (1 << 30)),
            session: makeMockSession(),
            diskCacheRoot: cacheDir
        )

        let (snap, status) = try runRemoteBlocking {
            try await client.connect(baseURL: "192.168.1.50", pin: "654321", deviceName: "MacBook-Air")
        }
        try XCTAssertEqual(snap.baseURL, "http://192.168.1.50:8765")
        try XCTAssertEqual(snap.serverName, "PC-RTX-5070Ti")
        try XCTAssertEqual(snap.thumbsBaseURL?.absoluteString, "http://192.168.1.50:8765/thumb/media_tok_xyz/")
        try XCTAssertEqual(status.totalMediaCount, 12)

        // Comprobar cabecera X-Saturn-Client: desktop y User-Agent Saturn-Mac
        let headers = MockSaturnURLProtocol.recordedHeaders()
        try XCTAssertTrue(headers.contains { $0["X-Saturn-Client"] == "desktop" })
        try XCTAssertTrue(headers.contains { ($0["User-Agent"] ?? "").contains("Saturn-Mac") })

        let listed = try runRemoteBlocking {
            try await client.listMedia(offset: 0, limit: 100, sort: .recent)
        }
        try XCTAssertEqual(listed.total, 1)
        try XCTAssertEqual(listed.items.first?.id, 77)

        let entry = try XCTUnwrap(listed.items.first).toUnifiedEntry(thumbsBaseURL: snap.thumbsBaseURL)
        try XCTAssertEqual(entry.id, "remote:77")
        try XCTAssertEqual(entry.origin, .remote)
        try XCTAssertEqual(entry.remoteThumbnailURL?.absoluteString, "http://192.168.1.50:8765/thumb/media_tok_xyz/77")

        // Primera descarga pega al servidor; la segunda sale de caché sin re-consultar HTTP
        let data1 = try runRemoteBlocking {
            try await client.fetchThumbnailData(for: 77, explicitURL: entry.remoteThumbnailURL)
        }
        let data2 = try runRemoteBlocking {
            try await client.fetchThumbnailData(for: 77, explicitURL: entry.remoteThumbnailURL)
        }
        try XCTAssertEqual(data1, thumbBytes)
        try XCTAssertEqual(data2, thumbBytes)
        try XCTAssertEqual(thumbCounter.current(), 1, "La segunda lectura de miniatura debe servirse desde caché")

        _ = try runRemoteBlocking { await client.disconnect(); return true }
        let stillConnected = try runRemoteBlocking { await client.isConnected }
        try XCTAssertFalse(stillConnected)
    }

    static func testRemoteClientRejectsInvalidPINAndRateLimit() throws {
        MockSaturnURLProtocol.install { _ in
            let body = try jsonData(["ok": false, "mensaje": "Clave o PIN incorrecto."])
            return (401, ["Content-Type": "application/json"], body)
        }
        let client = SaturnRemoteClient(session: makeMockSession())

        do {
            _ = try runRemoteBlocking { try await client.connect(baseURL: "192.168.1.50", pin: "000000") }
            try XCTFail("Debía rechazar un PIN incorrecto")
        } catch let err as SaturnRemoteError {
            if case .invalidPIN = err { /* ok */ } else {
                try XCTFail("Se esperaba invalidPIN y llegó: \(err)")
            }
        }

        MockSaturnURLProtocol.install { _ in
            let body = try jsonData(["ok": false, "bloqueado": true, "mensaje": "Demasiados intentos."])
            return (429, ["Content-Type": "application/json"], body)
        }
        do {
            _ = try runRemoteBlocking { try await client.connect(baseURL: "192.168.1.50", pin: "000000") }
            try XCTFail("Debía reportar rateLimited")
        } catch let err as SaturnRemoteError {
            if case .rateLimited = err { /* ok */ } else {
                try XCTFail("Se esperaba rateLimited y llegó: \(err)")
            }
        }
    }
}
