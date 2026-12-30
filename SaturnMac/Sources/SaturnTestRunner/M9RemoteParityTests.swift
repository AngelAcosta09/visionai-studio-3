import Foundation
import SaturnRemote

// Paridad oleada (blur18 + búsqueda semántica + duplicados remotos): contrato cliente↔servidor
// de `/_api/blur18_marcar`, `/_api/buscar_semantica` y `/_api/duplicados` con URLProtocol determinista.
// Convención copiada de M7/M8: mock propio, runner asíncrono por semáforo y `try` en cada assert.

private final class MockParityURLProtocol: URLProtocol, @unchecked Sendable {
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

private final class AsyncBoxM9<V: Sendable>: @unchecked Sendable {
    var result: Result<V, Error>?
}

private func runAsyncM9<T: Sendable>(
    timeout: TimeInterval = 30,
    _ op: @escaping @Sendable () async throws -> T
) throws -> T {
    let box = AsyncBoxM9<T>()
    let sema = DispatchSemaphore(value: 0)
    Task.detached {
        do { box.result = .success(try await op()) } catch { box.result = .failure(error) }
        sema.signal()
    }
    guard sema.wait(timeout: .now() + timeout) == .success, let result = box.result else {
        try TestKit.fail("runAsyncM9 timeout tras \(timeout)s")
        throw TestKitFailure()
    }
    return try result.get()
}

private func bodyDataM9(_ req: URLRequest) -> Data? {
    if let body = req.httpBody { return body }
    // URLSession puede entregar el cuerpo como stream: hay que consumirlo explícitamente.
    guard let stream = req.httpBodyStream else { return nil }
    stream.open()
    defer { stream.close() }
    var data = Data()
    let buffer = UnsafeMutablePointer<UInt8>.allocate(capacity: 4096)
    defer { buffer.deallocate() }
    while stream.hasBytesAvailable {
        let read = stream.read(buffer, maxLength: 4096)
        if read <= 0 { break }
        data.append(buffer, count: read)
    }
    return data.isEmpty ? nil : data
}

private func apiArgsM9(_ req: URLRequest) throws -> [Any] {
    guard let body = bodyDataM9(req),
          let obj = try JSONSerialization.jsonObject(with: body) as? [String: Any],
          let args = obj["args"] as? [Any] else {
        throw NSError(domain: "M9", code: 1, userInfo: [NSLocalizedDescriptionKey: "body sin args"])
    }
    return args
}

enum M9RemoteParityTests {

    static var cases: [(String, () throws -> Void)] {
        [
            ("testBlur18MarcarPosicional", testBlur18MarcarPosicional),
            ("testListarDecodificaBlur18", testListarDecodificaBlur18),
            ("testBuscarSemanticaDecodifica", testBuscarSemanticaDecodifica),
            ("testDuplicadosRemotosDecodifica", testDuplicadosRemotosDecodifica),
            ("testPersonasCoverConCara", testPersonasCoverConCara),
        ]
    }

    private static func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.protocolClasses = [MockParityURLProtocol.self]
        return URLSession(configuration: config)
    }

    // MARK: - 1. blur18_marcar: args posicionales `(ids, valor)` + rechazo visible en solo lectura

    static func testBlur18MarcarPosicional() throws {
        let session = makeSession()
        var capturedArgs: [Any] = []
        MockParityURLProtocol.handler = { req in
            capturedArgs = (try? apiArgsM9(req)) ?? []
            return (200, Data(#"{"ok":true,"result":{"ok":true,"marcados":2}}"#.utf8))
        }
        defer { MockParityURLProtocol.handler = nil }

        try runAsyncM9 { () async throws -> Void in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            try await client.setRemoteBlur18(fileIds: [42, 7], valor: true)
        }

        // Args posicionales exactos: [[ids], valor] (contrato `blur18_marcar(ids, valor)` del servidor).
        try XCTAssertEqual(capturedArgs.count, 2)
        let ids = capturedArgs[0] as? [NSNumber]
        try XCTAssertEqual(ids?.map(\.intValue), [42, 7])
        let valor = capturedArgs[1] as? Bool
        try XCTAssertEqual(valor, true)

        // Rechazo «solo lectura» (HTTP 200 + ok:false) debe lanzar con el mensaje del servidor.
        MockParityURLProtocol.handler = { _ in
            (200, Data(#"{"ok":false,"mensaje":"El servidor Saturn está en modo solo lectura."}"#.utf8))
        }
        defer { MockParityURLProtocol.handler = nil }
        let thrownBox = AsyncBoxM9<String>()
        try runAsyncM9 { () async throws -> Void in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            do {
                try await client.setRemoteBlur18(fileIds: [1], valor: false)
                thrownBox.result = .success("")
            } catch let error as SaturnRemoteError {
                thrownBox.result = .success(error.description)
            } catch {
                thrownBox.result = .failure(error)
            }
        }
        let msg = (try? thrownBox.result?.get()) ?? ""
        try XCTAssertTrue(msg.contains("solo lectura"), "el rechazo debe surfacear el mensaje del servidor, obtuve: \(msg)")
    }

    // MARK: - 2. listar decodifica `blur18` (Bool y NSNumber 0/1) por ítem

    static func testListarDecodificaBlur18() throws {
        let session = makeSession()
        MockParityURLProtocol.handler = { req in
            switch req.url?.path {
            case "/_api/thumbs_base":
                return (200, Data(#"{"ok":true,"result":"/thumb/tok/"}"#.utf8))
            case "/_api/listar":
                let json = #"{"thumbs_base":"/thumb/tok/","items":[{"id":1,"ruta":"D:\\Fotos\\a.jpg","blur18":true},{"id":2,"ruta":"D:\\Fotos\\b.jpg","blur18":0}]}"#
                return (200, Data(json.utf8))
            default:
                return (404, Data("not found".utf8))
            }
        }
        defer { MockParityURLProtocol.handler = nil }

        let items = try runAsyncM9 { () async throws -> [RemoteGalleryItem] in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            return try await client.fetchRemoteGallery(limit: 50, offset: 0)
        }
        try XCTAssertEqual(items.count, 2)
        try XCTAssertTrue(items[0].isBlurry18, "blur18:true debe decodificar a true")
        try XCTAssertFalse(items[1].isBlurry18, "blur18:0 debe decodificar a false")
    }

    // MARK: - 3. buscar_semantica: consulta tronada, límite clampado e ítems con blur18/video

    static func testBuscarSemanticaDecodifica() throws {
        let session = makeSession()
        nonisolated(unsafe) var capturedArgs: [Any] = []
        MockParityURLProtocol.handler = { req in
            switch req.url?.path {
            case "/_api/thumbs_base":
                return (200, Data(#"{"ok":true,"result":"/thumb/tok/"}"#.utf8))
            case "/_api/buscar_semantica":
                capturedArgs = (try? apiArgsM9(req)) ?? []
                let json = #"{"items":[{"id":11,"ruta":"D:\\Fotos\\playa.jpg","video":false,"favorito":true,"blur18":false},{"id":12,"ruta":"D:\\Vids\\clip.mov","is_video":1}],"total":2}"#
                return (200, Data(json.utf8))
            default:
                return (404, Data("not found".utf8))
            }
        }
        defer { MockParityURLProtocol.handler = nil }

        let (items, total) = try runAsyncM9 { () async throws -> ([RemoteGalleryItem], Int) in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            return try await client.buscarSemanticaRemota("  playa al atardecer  ", limite: 999)
        }

        // Args posicionales (consulta, filtros, limite) con clamp ≤ 240 y trim de la consulta.
        try XCTAssertEqual(capturedArgs.count, 3)
        try XCTAssertEqual(capturedArgs[0] as? String, "playa al atardecer")
        let limite = (capturedArgs[2] as? NSNumber)?.intValue ?? -1
        try XCTAssertEqual(limite, 240)

        try XCTAssertEqual(total, 2)
        try XCTAssertEqual(items.count, 2)
        try XCTAssertEqual(items[0].fileId, 11)
        try XCTAssertTrue(items[0].favorite)
        try XCTAssertFalse(items[0].isVideo)
        try XCTAssertTrue(items[1].isVideo, "is_video:1 debe decodificar como vídeo")
    }

    // MARK: - 4. duplicados: forma real del servidor + mensaje cuando aún no hay grupos

    static func testDuplicadosRemotosDecodifica() throws {
        let session = makeSession()
        var secondCall = false
        MockParityURLProtocol.handler = { req in
            if req.url?.path == "/_api/thumbs_base" {
                return (200, Data(#"{"ok":true,"result":"http://127.0.0.1:9/thumb/TOK/"}"#.utf8))
            }
            guard req.url?.path == "/_api/duplicados" else { return (404, Data("not found".utf8)) }
            if secondCall {
                secondCall = false
                let json = #"{"ok":true,"result":{"grupos":[],"mensaje":"Aún no hay duplicados detectados. Ejecuta un indexado o analiza ahora."}}"#
                return (200, Data(json.utf8))
            }
            secondCall = true
            // Forma exacta que produce `api_duplicados.py` (grupo/tipo/elegida_id/miembros con file_id+ruta).
            let json = #"{"ok":true,"result":{"fuente":"estado","grupos":[{"grupo":1,"tipo":"exacto","elegida_id":7,"miembros":[{"file_id":7,"ruta":"D:\\Fotos\\a.jpg","nombre":"a.jpg","mejor":true,"bytes":4096},{"file_id":8,"path":"D:\\Otras\\b.jpg","video":true,"bytes":2048}]}]}}"#
            return (200, Data(json.utf8))
        }
        defer { MockParityURLProtocol.handler = nil }

        let first = try runAsyncM9 { () async throws -> ([RemoteDuplicateGroup], String?) in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            return try await client.fetchRemoteDuplicateGroups()
        }
        try XCTAssertEqual(first.0.count, 1)
        let group = first.0[0]
        try XCTAssertEqual(group.groupNumber, 1)
        try XCTAssertEqual(group.kind, "exacto")
        try XCTAssertEqual(group.chosenFileId, 7)
        // Nombres derivados de la ruta cuando el servidor no manda `nombre`.
        try XCTAssertEqual(group.members.map(\.name), ["a.jpg", "b.jpg"])
        try XCTAssertEqual(group.members.map(\.fileId), [7, 8])
        // Paridad PC: carpeta derivada de la ruta, tamaño, vídeo y miniatura con token de sesión.
        try XCTAssertEqual(group.members[0].folderPath, "D:\\Fotos")
        try XCTAssertEqual(group.members[1].folderPath, "D:\\Otras")
        try XCTAssertEqual(group.members[0].sizeBytes, 4096)
        try XCTAssertEqual(group.members[1].sizeBytes, 2048)
        try XCTAssertFalse(group.members[0].isVideo)
        try XCTAssertTrue(group.members[1].isVideo)
        try XCTAssertEqual(group.members[0].thumbnailURL?.absoluteString, "http://127.0.0.1:9/thumb/TOK/7?tam=360")

        let second = try runAsyncM9 { () async throws -> ([RemoteDuplicateGroup], String?) in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            return try await client.fetchRemoteDuplicateGroups()
        }
        try XCTAssertEqual(second.0.count, 0)
        try XCTAssertTrue((second.1 ?? "").contains("Aún no hay duplicados"))
    }

    // MARK: - 5. personas: portada con bbox → recorte `&face=` como attrsThumbFace del PC

    static func testPersonasCoverConCara() throws {
        let session = makeSession()
        MockParityURLProtocol.handler = { req in
            switch req.url?.path {
            case "/_api/thumbs_base":
                return (200, Data(#"{"ok":true,"result":"http://127.0.0.1:9/thumb/TOK/"}"#.utf8))
            case "/_api/personas_lista":
                let json = #"{"ok":true,"result":[{"id":1,"nombre":"Ana","archivos":3,"portada_id":55,"portada_bbox":[1,2,30,40]},{"id":2,"nombre":"Ruta","n":1,"portada_id":66,"portada_bbox":[9,9,9,20]}]}"#
                return (200, Data(json.utf8))
            default:
                return (404, Data("not found".utf8))
            }
        }
        defer { MockParityURLProtocol.handler = nil }

        let personas = try runAsyncM9 { () async throws -> [RemotePersonSummary] in
            let client = try SaturnRemoteClient(baseURLString: "http://127.0.0.1:9/", urlSession: session)
            return try await client.fetchRemotePersons()
        }
        try XCTAssertEqual(personas.count, 2)
        // bbox válido → misma query de recorte que attrsThumbFace del PC.
        try XCTAssertEqual(personas[0].coverThumbnailURL?.absoluteString, "http://127.0.0.1:9/thumb/TOK/55?tam=360&face=1,2,30,40")
        // bbox degenerado (x2 == x1): el servidor lo ignoraría; no debe mandarse face.
        try XCTAssertEqual(personas[1].coverThumbnailURL?.absoluteString, "http://127.0.0.1:9/thumb/TOK/66?tam=360")
    }
}
