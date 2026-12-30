import Foundation
import SaturnCore

// Cliente HTTP/HTTPS nativo de SaturnMac compatible 1:1 con `saturn_server.py`.
//
// Características clave:
//  - `actor SaturnRemoteClient`: aislamiento total bajo Swift 6 strict concurrency.
//  - Autenticación por PIN (`POST /_auth/login`) + Bearer token persistente y sondeo `/_auth/status`.
//  - Cabecera `X-Saturn-Client: desktop` + `User-Agent: Saturn-Mac/3.1` para que el servidor
//    reescriba las URLs de miniaturas/medios al host accesible en LAN/Tailscale y muestre
//    «Saturn Mac» en sus sesiones activas.
//  - Soporte de certificados HTTPS autofirmados en LAN/Tailscale (configurable por perfil).
//  - Caché de miniaturas remotas en memoria (NSCache acotado por HardwareProfile) + disco
//    (`~/Library/Caches/Saturn/remote_thumbs/<hash>/`) con coalescing de peticiones.

private final class SelfSignedTLSDelegate: NSObject, URLSessionDelegate, Sendable {
    let allowSelfSigned: Bool

    init(allowSelfSigned: Bool) {
        self.allowSelfSigned = allowSelfSigned
    }

    func urlSession(
        _ session: URLSession,
        didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        guard allowSelfSigned,
              challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              let trust = challenge.protectionSpace.serverTrust
        else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

public struct RemoteConnectionSnapshot: Sendable, Equatable {
    public let baseURL: String
    public let token: String
    public let serverName: String
    public let isReadOnly: Bool
    public let allowsDiskDelete: Bool
    public let thumbsBaseURL: URL?
    public let downloadBaseURL: URL?
    public let allowInsecureTLS: Bool

    public init(
        baseURL: String,
        token: String,
        serverName: String,
        isReadOnly: Bool,
        allowsDiskDelete: Bool,
        thumbsBaseURL: URL?,
        downloadBaseURL: URL?,
        allowInsecureTLS: Bool
    ) {
        self.baseURL = baseURL
        self.token = token
        self.serverName = serverName
        self.isReadOnly = isReadOnly
        self.allowsDiskDelete = allowsDiskDelete
        self.thumbsBaseURL = thumbsBaseURL
        self.downloadBaseURL = downloadBaseURL
        self.allowInsecureTLS = allowInsecureTLS
    }
}

public actor SaturnRemoteClient {
    public static let userAgent = "Saturn-Mac/3.1"

    private let strictSession: URLSession
    private let insecureSession: URLSession
    private let customSession: URLSession?
    private let thumbMemoryCache = NSCache<NSString, NSData>()
    private let diskCacheRoot: URL
    private var inFlightThumbs: [String: Task<Data, Error>] = [:]

    private var connection: RemoteConnectionSnapshot?

    public init(
        profile: HardwareProfile = .machine,
        session: URLSession? = nil,
        diskCacheRoot: URL? = nil
    ) {
        self.customSession = session

        let strictCfg = URLSessionConfiguration.default
        strictCfg.timeoutIntervalForRequest = 12
        strictCfg.timeoutIntervalForResource = 45
        strictCfg.waitsForConnectivity = false
        strictCfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        self.strictSession = URLSession(configuration: strictCfg)

        let insecureCfg = URLSessionConfiguration.default
        insecureCfg.timeoutIntervalForRequest = 12
        insecureCfg.timeoutIntervalForResource = 45
        insecureCfg.waitsForConnectivity = false
        insecureCfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        let tlsDelegate = SelfSignedTLSDelegate(allowSelfSigned: true)
        self.insecureSession = URLSession(configuration: insecureCfg, delegate: tlsDelegate, delegateQueue: nil)

        // Presupuesto conservador de RAM para miniaturas remotas (M1 8 GB: 48 MiB).
        let memLimit = profile.tier == .lightweight ? (48 * 1024 * 1024) : (96 * 1024 * 1024)
        self.thumbMemoryCache.totalCostLimit = memLimit

        if let diskCacheRoot {
            self.diskCacheRoot = diskCacheRoot
        } else {
            let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
                ?? URL(fileURLWithPath: NSHomeDirectory())
                    .appendingPathComponent("Library/Caches", isDirectory: true)
            self.diskCacheRoot = caches.appendingPathComponent("Saturn/remote_thumbs", isDirectory: true)
        }
    }

    public var currentConnection: RemoteConnectionSnapshot? { connection }

    public var isConnected: Bool { connection != nil }

    private func urlSession(allowInsecureTLS: Bool) -> URLSession {
        if let customSession { return customSession }
        return allowInsecureTLS ? insecureSession : strictSession
    }

    // MARK: - Autenticación y ciclo de sesión

    /// Comprueba si un servidor Saturn responde en `rawBaseURL` y si el `token` (opcional) sigue válido.
    public func checkStatus(
        baseURL rawBaseURL: String,
        token: String? = nil,
        allowInsecureTLS: Bool = true
    ) async throws -> RemoteAuthStatus {
        guard let normalized = SaturnURLNormalizer.normalize(rawBaseURL),
              let url = URL(string: "\(normalized)/_auth/status")
        else {
            throw SaturnRemoteError.invalidURL(rawBaseURL)
        }

        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 8
        applyCommonHeaders(&request, token: token)

        let (data, http) = try await perform(request, allowInsecureTLS: allowInsecureTLS)
        guard (200...299).contains(http.statusCode) else {
            throw SaturnRemoteError.httpError(http.statusCode, extractMessage(from: data))
        }
        do {
            return try JSONDecoder().decode(RemoteAuthStatus.self, from: data)
        } catch {
            throw SaturnRemoteError.decodingError(error.localizedDescription)
        }
    }

    /// Inicia sesión con PIN contra `/_auth/login`, obtiene `/_api/estado` para descubrir `thumbs_base`
    /// y deja el cliente conectado y listo para listar y descargar miniaturas.
    @discardableResult
    public func connect(
        baseURL rawBaseURL: String,
        pin: String,
        deviceName: String? = nil,
        allowInsecureTLS: Bool = true
    ) async throws -> (snapshot: RemoteConnectionSnapshot, status: RemoteStatusPayload) {
        guard let normalized = SaturnURLNormalizer.normalize(rawBaseURL),
              let loginURL = URL(string: "\(normalized)/_auth/login")
        else {
            throw SaturnRemoteError.invalidURL(rawBaseURL)
        }

        let cleanPIN = pin.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanPIN.isEmpty else {
            throw SaturnRemoteError.invalidPIN("Introduce el PIN del servidor Saturn.")
        }

        let hostName = deviceName?.trimmingCharacters(in: .whitespacesAndNewlines)
        let label = (hostName?.isEmpty == false)
            ? "Saturn Mac (\(hostName!))"
            : "Saturn Mac (\(ProcessInfo.processInfo.hostName))"

        var request = URLRequest(url: loginURL)
        request.httpMethod = "POST"
        request.timeoutInterval = 10
        request.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        applyCommonHeaders(&request, token: nil)
        request.httpBody = try JSONEncoder().encode([
            "clave": cleanPIN,
            "dispositivo": label,
        ])

        let (data, http) = try await perform(request, allowInsecureTLS: allowInsecureTLS)
        let loginResp = try? JSONDecoder().decode(RemoteLoginResponse.self, from: data)

        if http.statusCode == 429 || loginResp?.bloqueado == true {
            throw SaturnRemoteError.rateLimited(loginResp?.mensaje ?? "Demasiados intentos fallidos.")
        }
        if http.statusCode == 401 || loginResp?.ok == false {
            throw SaturnRemoteError.invalidPIN(loginResp?.mensaje ?? "Clave o PIN incorrecto.")
        }
        guard (200...299).contains(http.statusCode),
              let loginResp,
              let token = loginResp.token,
              !token.isEmpty
        else {
            throw SaturnRemoteError.httpError(http.statusCode, loginResp?.mensaje ?? extractMessage(from: data))
        }

        self.connection = RemoteConnectionSnapshot(
            baseURL: normalized,
            token: token,
            serverName: loginResp.nombreServidor ?? normalized,
            isReadOnly: loginResp.soloLectura,
            allowsDiskDelete: loginResp.permiteBorrarDisco,
            thumbsBaseURL: nil,
            downloadBaseURL: nil,
            allowInsecureTLS: allowInsecureTLS
        )

        let status = try await fetchState()
        guard let updated = self.connection else {
            throw SaturnRemoteError.notConnected
        }
        return (updated, status)
    }

    /// Reconecta usando un token ya guardado sin pedir de nuevo el PIN.
    @discardableResult
    public func reconnect(
        baseURL rawBaseURL: String,
        token: String,
        allowInsecureTLS: Bool = true
    ) async throws -> (snapshot: RemoteConnectionSnapshot, status: RemoteStatusPayload) {
        guard let normalized = SaturnURLNormalizer.normalize(rawBaseURL) else {
            throw SaturnRemoteError.invalidURL(rawBaseURL)
        }
        let auth = try await checkStatus(baseURL: normalized, token: token, allowInsecureTLS: allowInsecureTLS)
        guard auth.ok && auth.autenticado else {
            throw SaturnRemoteError.authRequired("La sesión guardada expiró. Introduce el PIN para reconectar.")
        }
        self.connection = RemoteConnectionSnapshot(
            baseURL: normalized,
            token: token,
            serverName: auth.nombreServidor,
            isReadOnly: auth.soloLectura,
            allowsDiskDelete: auth.permiteBorrarDisco,
            thumbsBaseURL: nil,
            downloadBaseURL: nil,
            allowInsecureTLS: allowInsecureTLS
        )
        let status = try await fetchState()
        guard let updated = self.connection else {
            throw SaturnRemoteError.notConnected
        }
        return (updated, status)
    }

    /// Cierra sesión limpiamente en el servidor (`/_auth/logout`) y limpia el estado local del actor.
    public func disconnect() async {
        let prev = connection
        connection = nil
        for (_, task) in inFlightThumbs { task.cancel() }
        inFlightThumbs.removeAll()
        thumbMemoryCache.removeAllObjects()

        guard let prev, let url = URL(string: "\(prev.baseURL)/_auth/logout") else { return }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 4
        applyCommonHeaders(&request, token: prev.token)
        _ = try? await perform(request, allowInsecureTLS: prev.allowInsecureTLS)
    }

    // MARK: - RPC JSON (`/_api/<metodo>`)

    public func callRPC<T: Decodable & Sendable>(
        _ method: String,
        args: [JSONValue] = []
    ) async throws -> T {
        guard let conn = connection else {
            throw SaturnRemoteError.notConnected
        }
        let encodedMethod = method.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? method
        guard let url = URL(string: "\(conn.baseURL)/_api/\(encodedMethod)") else {
            throw SaturnRemoteError.invalidURL(conn.baseURL)
        }

        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 20
        request.setValue("application/json; charset=utf-8", forHTTPHeaderField: "Content-Type")
        applyCommonHeaders(&request, token: conn.token)
        request.httpBody = try JSONEncoder().encode(["args": args])

        let (data, http) = try await perform(request, allowInsecureTLS: conn.allowInsecureTLS)

        if http.statusCode == 401 {
            throw SaturnRemoteError.authRequired(extractMessage(from: data))
        }
        guard (200...299).contains(http.statusCode) else {
            throw SaturnRemoteError.httpError(http.statusCode, extractMessage(from: data))
        }

        let envelope: RemoteRPCEnvelope<T>
        do {
            envelope = try JSONDecoder().decode(RemoteRPCEnvelope<T>.self, from: data)
        } catch {
            throw SaturnRemoteError.decodingError("[\(method)] \(error.localizedDescription)")
        }

        if envelope.authRequired {
            throw SaturnRemoteError.authRequired(envelope.mensaje ?? "Sesión expirada.")
        }
        guard envelope.ok, let result = envelope.result else {
            throw SaturnRemoteError.rpcError(envelope.error ?? envelope.mensaje ?? "Error ejecutando \(method).")
        }
        return result
    }

    /// Consulta `/_api/estado` y actualiza `thumbsBaseURL` y metadatos del servidor conectado.
    @discardableResult
    public func fetchState() async throws -> RemoteStatusPayload {
        let status: RemoteStatusPayload = try await callRPC("estado")
        if let conn = connection {
            let thumbsURL = status.thumbsBase.flatMap {
                SaturnURLNormalizer.resolveMediaURL(baseURL: conn.baseURL, pathOrURL: $0)
            }
            let downloadURL = status.downloadBase.flatMap {
                SaturnURLNormalizer.resolveMediaURL(baseURL: conn.baseURL, pathOrURL: $0)
            }
            let srvName = status.servidorRemoto?.nombre ?? conn.serverName
            let readOnly = status.servidorRemoto?.soloLectura ?? conn.isReadOnly
            let delDisk = status.servidorRemoto?.permiteBorrarDisco ?? conn.allowsDiskDelete
            self.connection = RemoteConnectionSnapshot(
                baseURL: conn.baseURL,
                token: conn.token,
                serverName: srvName,
                isReadOnly: readOnly,
                allowsDiskDelete: delDisk,
                thumbsBaseURL: thumbsURL ?? conn.thumbsBaseURL,
                downloadBaseURL: downloadURL ?? conn.downloadBaseURL,
                allowInsecureTLS: conn.allowInsecureTLS
            )
        }
        return status
    }

    /// Lista una página de fotos/vídeos del servidor Saturn (`POST /_api/listar`).
    public func listMedia(
        offset: Int = 0,
        limit: Int = 400,
        sort: UnifiedGallerySort = .recent,
        query: String = "",
        onlyFavorites: Bool = false,
        mediaType: Int? = nil
    ) async throws -> RemoteListResponse {
        var filterObj: [String: JSONValue] = [
            "limite": .int(max(1, min(limit, 1000))),
            "offset": .int(max(0, offset)),
            "orden": .string(sort.serverOrderKey),
        ]
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty {
            filterObj["q"] = .string(trimmed)
        }
        if onlyFavorites {
            filterObj["favorito"] = .bool(true)
        }
        if let mediaType {
            if mediaType == 1 {
                filterObj["video"] = .bool(true)
            } else if mediaType == 0 {
                filterObj["imagen"] = .bool(true)
            }
        }
        return try await callRPC("listar", args: [.object(filterObj)])
    }

    /// Cambia el estado favorito en el servidor remoto (`Api.favorito(ids, valor)`).
    public func setFavorite(fileIds: [Int], favorite: Bool) async throws {
        guard !fileIds.isEmpty else { return }
        let _: RemoteActionResult = try await callRPC(
            "favorito",
            args: [.array(fileIds.map { .int($0) }), .bool(favorite)]
        )
    }

    /// Envía archivos remotos a la papelera del servidor Saturn (`Api.papelera(ids)`).
    public func moveToTrash(fileIds: [Int]) async throws {
        guard !fileIds.isEmpty else { return }
        let _: RemoteActionResult = try await callRPC(
            "papelera",
            args: [.array(fileIds.map { .int($0) })]
        )
    }

    /// Marca o quita Blur +18 en lote en el servidor Saturn (`Api.blur18_marcar(ids, valor)`).
    public func setBlur18(fileIds: [Int], value: Bool) async throws {
        guard !fileIds.isEmpty else { return }
        let _: RemoteActionResult = try await callRPC(
            "blur18_marcar",
            args: [.array(fileIds.map { .int($0) }), .bool(value)]
        )
    }

    // MARK: - Miniaturas remotas (memoria + disco + coalescing)

    public func fetchThumbnailData(for fileId: Int, explicitURL: URL? = nil) async throws -> Data {
        guard let conn = connection else {
            throw SaturnRemoteError.notConnected
        }
        let targetURL = explicitURL ?? SaturnURLNormalizer.thumbnailURL(thumbsBaseURL: conn.thumbsBaseURL, fileId: fileId)
        guard let targetURL else {
            throw SaturnRemoteError.rpcError("El servidor no expuso URL de miniaturas.")
        }

        let serverHash = Self.fnv1aHex(conn.baseURL)
        let cacheKey = "\(serverHash)_\(fileId)"

        if let cached = thumbMemoryCache.object(forKey: cacheKey as NSString) {
            return cached as Data
        }

        let diskFile = diskCacheRoot
            .appendingPathComponent(serverHash, isDirectory: true)
            .appendingPathComponent("\(fileId).jpg")
        if let diskData = try? Data(contentsOf: diskFile), !diskData.isEmpty {
            thumbMemoryCache.setObject(diskData as NSData, forKey: cacheKey as NSString, cost: diskData.count)
            return diskData
        }

        if let existingTask = inFlightThumbs[cacheKey] {
            return try await existingTask.value
        }

        let session = urlSession(allowInsecureTLS: conn.allowInsecureTLS)
        let token = conn.token
        let task = Task<Data, Error> {
            var request = URLRequest(url: targetURL)
            request.httpMethod = "GET"
            request.timeoutInterval = 15
            request.setValue(Self.userAgent, forHTTPHeaderField: "User-Agent")
            request.setValue("desktop", forHTTPHeaderField: "X-Saturn-Client")
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")

            let (data, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode), !data.isEmpty else {
                let code = (response as? HTTPURLResponse)?.statusCode ?? 0
                throw SaturnRemoteError.httpError(code, "No se pudo descargar la miniatura \(fileId).")
            }
            return data
        }

        inFlightThumbs[cacheKey] = task
        defer { inFlightThumbs.removeValue(forKey: cacheKey) }

        let data = try await task.value
        thumbMemoryCache.setObject(data as NSData, forKey: cacheKey as NSString, cost: data.count)
        try? FileManager.default.createDirectory(at: diskFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? data.write(to: diskFile, options: [.atomic])
        return data
    }

    /// Descarga la imagen en resolución completa desde `/img/<media_tok>/<id>` o `/download/<media_tok>/<id>`
    /// para el visor con zoom de SaturnMac (con respaldo automático a miniatura si no existe).
    public func fetchFullImageData(for fileId: Int, fallbackThumbnailURL: URL? = nil) async throws -> Data {
        guard let conn = connection else {
            throw SaturnRemoteError.notConnected
        }
        var candidates: [URL] = []
        if let thumbsBase = conn.thumbsBaseURL {
            let raw = thumbsBase.absoluteString
            if raw.contains("/thumb/") {
                let imgBase = raw.replacingOccurrences(of: "/thumb/", with: "/img/")
                let sep = imgBase.hasSuffix("/") ? "" : "/"
                if let u = URL(string: "\(imgBase)\(sep)\(fileId)") { candidates.append(u) }
            }
        }
        if let dlBase = conn.downloadBaseURL {
            let raw = dlBase.absoluteString
            let sep = raw.hasSuffix("/") ? "" : "/"
            if let u = URL(string: "\(raw)\(sep)\(fileId)") { candidates.append(u) }
        }

        let session = urlSession(allowInsecureTLS: conn.allowInsecureTLS)
        for url in candidates {
            var request = URLRequest(url: url)
            request.httpMethod = "GET"
            request.timeoutInterval = 25
            applyCommonHeaders(&request, token: conn.token)
            if let (data, response) = try? await session.data(for: request),
               let http = response as? HTTPURLResponse,
               (200...299).contains(http.statusCode),
               !data.isEmpty {
                return data
            }
        }
        return try await fetchThumbnailData(for: fileId, explicitURL: fallbackThumbnailURL)
    }

    // MARK: - Helpers internos

    private func applyCommonHeaders(_ request: inout URLRequest, token: String?) {
        request.setValue(Self.userAgent, forHTTPHeaderField: "User-Agent")
        request.setValue("desktop", forHTTPHeaderField: "X-Saturn-Client")
        if let token, !token.isEmpty {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
    }

    private func perform(
        _ request: URLRequest,
        allowInsecureTLS: Bool
    ) async throws -> (Data, HTTPURLResponse) {
        let session = urlSession(allowInsecureTLS: allowInsecureTLS)
        do {
            let (data, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse else {
                throw SaturnRemoteError.networkUnavailable("Respuesta HTTP inválida del servidor.")
            }
            return (data, http)
        } catch let err as SaturnRemoteError {
            throw err
        } catch {
            throw SaturnRemoteError.networkUnavailable(error.localizedDescription)
        }
    }

    private func extractMessage(from data: Data) -> String {
        if let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            if let msg = dict["mensaje"] as? String, !msg.isEmpty { return msg }
            if let err = dict["error"] as? String, !err.isEmpty { return err }
        }
        return ""
    }

    private static func fnv1aHex(_ value: String) -> String {
        var hash: UInt64 = 0xcbf29ce484222325
        for byte in value.lowercased().utf8 {
            hash ^= UInt64(byte)
            hash = hash &* 0x100000001b3
        }
        return String(hash, radix: 16)
    }
}
