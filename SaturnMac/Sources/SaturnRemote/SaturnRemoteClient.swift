import Foundation
import SaturnCore

// Hito M7 (§6 y §7): cliente HTTP nativo compatible 1:1 con `saturn_server.py` (PC RTX 5070 Ti
// vía LAN o Tailscale).
//
// Contrato literal de §6 (nunca inventar endpoints):
//  - GET  /_auth/status    (Authorization: Bearer <token>)
//  - POST /_auth/login     ({"clave": "<PIN>"} → token + nombre + permisos)
//  - POST /_auth/logout
//  - POST /_api/<metodo>   ({"args": [...]})
//  - POST /_upload         (X-Saturn-Filename, X-Saturn-Folder)
//  - GET  thumbs_base / video_src (streaming directo en AVPlayer con HTTP Range / HLS)

public struct RemoteAuthSession: Sendable, Equatable, Codable {
    public let authenticated: Bool
    public let token: String?
    public let name: String?
    public let soloLectura: Bool
    public let permiteBorrarDisco: Bool

    public init(
        authenticated: Bool,
        token: String? = nil,
        name: String? = nil,
        soloLectura: Bool = true,
        permiteBorrarDisco: Bool = false
    ) {
        self.authenticated = authenticated
        self.token = token
        self.name = name
        self.soloLectura = soloLectura
        self.permiteBorrarDisco = permiteBorrarDisco
    }
}

public struct RemoteGalleryItem: Identifiable, Sendable, Equatable {
    public let id: String
    public let fileId: Int?
    public let title: String
    public let path: String
    public let isVideo: Bool
    public let width: Int?
    public let height: Int?
    public let duration: Double?
    public let thumbnailURL: URL?
    public let videoURL: URL?

    public init(
        id: String,
        fileId: Int?,
        title: String,
        path: String,
        isVideo: Bool,
        width: Int? = nil,
        height: Int? = nil,
        duration: Double? = nil,
        thumbnailURL: URL? = nil,
        videoURL: URL? = nil
    ) {
        self.id = id
        self.fileId = fileId
        self.title = title
        self.path = path
        self.isVideo = isVideo
        self.width = width
        self.height = height
        self.duration = duration
        self.thumbnailURL = thumbnailURL
        self.videoURL = videoURL
    }
}

public enum SaturnRemoteError: Error, CustomStringConvertible, Equatable {
    case invalidBaseURL(String)
    case httpStatus(Int, String)
    case unauthorized
    case malformedResponse(String)

    public var description: String {
        switch self {
        case .invalidBaseURL(let s): return "URL de servidor Saturn no válida: «\(s)»"
        case .httpStatus(let code, let msg): return "Servidor remoto HTTP \(code): \(msg)"
        case .unauthorized: return "Sesión remota no autenticada o PIN incorrecto."
        case .malformedResponse(let why): return "Respuesta remota inválida: \(why)"
        }
    }
}

public actor SaturnRemoteClient {
    public private(set) var baseURL: URL
    public private(set) var token: String?
    public private(set) var sessionInfo: RemoteAuthSession?
    private let urlSession: URLSession

    public init(baseURLString: String, token: String? = nil, urlSession: URLSession = .shared) throws {
        let trimmed = baseURLString.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalized = trimmed.hasSuffix("/") ? String(trimmed.dropLast()) : trimmed
        guard let url = URL(string: normalized),
              let scheme = url.scheme?.lowercased(),
              (scheme == "http" || scheme == "https"),
              url.host != nil
        else {
            throw SaturnRemoteError.invalidBaseURL(baseURLString)
        }
        self.baseURL = url
        self.token = token
        self.urlSession = urlSession
    }

    public func setToken(_ newToken: String?) {
        self.token = newToken
    }

    // MARK: - Autenticación (§6)

    /// `GET /_auth/status`
    public func authStatus() async throws -> RemoteAuthSession {
        let req = makeRequest(path: "/_auth/status", method: "GET")
        let (data, _) = try await perform(req)
        let dict = try decodeJSONObject(data)
        let auth = (dict["autenticado"] as? Bool) ?? (dict["authenticated"] as? Bool) ?? (dict["ok"] as? Bool) ?? false
        let name = (dict["nombre"] as? String) ?? (dict["name"] as? String)
        let soloLectura = (dict["solo_lectura"] as? Bool) ?? true
        let permiteBorrar = (dict["permite_borrar_disco"] as? Bool) ?? false
        let session = RemoteAuthSession(
            authenticated: auth, token: token, name: name,
            soloLectura: soloLectura, permiteBorrarDisco: permiteBorrar)
        self.sessionInfo = session
        return session
    }

    /// `POST /_auth/login` con `{"clave": "<PIN>"}`
    public func login(pin: String) async throws -> RemoteAuthSession {
        var req = makeRequest(path: "/_auth/login", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: ["clave": pin])

        let (data, _) = try await perform(req)
        let dict = try decodeJSONObject(data)
        guard let receivedToken = (dict["token"] as? String), !receivedToken.isEmpty else {
            throw SaturnRemoteError.unauthorized
        }
        self.token = receivedToken
        let name = (dict["nombre"] as? String) ?? (dict["name"] as? String)
        let soloLectura = (dict["solo_lectura"] as? Bool) ?? false
        let permiteBorrar = (dict["permite_borrar_disco"] as? Bool) ?? false
        let session = RemoteAuthSession(
            authenticated: true, token: receivedToken, name: name,
            soloLectura: soloLectura, permiteBorrarDisco: permiteBorrar)
        self.sessionInfo = session
        return session
    }

    /// `POST /_auth/logout`
    public func logout() async throws {
        let req = makeRequest(path: "/_auth/logout", method: "POST")
        _ = try? await perform(req)
        self.token = nil
        self.sessionInfo = nil
    }

    // MARK: - Llamadas JSON `/_api/<metodo>` (§6)

    /// Invoca `POST /_api/<metodo>` con cuerpo `{"args": [...]}` y devuelve el JSON crudo (`Data`).
    public func invokeAPIRaw(method: String, args: [Any] = []) async throws -> Data {
        var req = makeRequest(path: "/_api/\(method)", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: ["args": args])
        let (data, _) = try await perform(req)
        return data
    }

    /// Invoca `/_api/listar` y traduce los ítems con sus URLs directas de miniatura y vídeo streaming.
    public func fetchRemoteGallery(limit: Int = 120, offset: Int = 0) async throws -> [RemoteGalleryItem] {
        let data = try await invokeAPIRaw(method: "listar", args: [["limit": limit, "offset": offset]])
        let root = try decodeJSONObject(data)
        let thumbsBase = (root["thumbs_base"] as? String) ?? ""
        let rawItems = (root["items"] as? [[String: Any]]) ?? (root["files"] as? [[String: Any]]) ?? []

        return rawItems.enumerated().map { idx, item in
            let fid = (item["id"] as? NSNumber)?.intValue
            let path = (item["path"] as? String) ?? ""
            let title = (item["name"] as? String) ?? (path.isEmpty ? "Remoto #\(idx + 1)" : URL(fileURLWithPath: path).lastPathComponent)
            let isVideo = ((item["is_video"] as? NSNumber)?.intValue ?? 0) == 1 || (item["is_video"] as? Bool == true)
            let thumbStr = (item["thumb"] as? String) ?? (item["thumb_url"] as? String)
            let videoStr = (item["video_src"] as? String) ?? (item["video_url"] as? String)

            let thumbURL = resolveMediaURL(thumbStr, prefix: thumbsBase)
            let videoURL = resolveMediaURL(videoStr, prefix: "")
            return RemoteGalleryItem(
                id: "remote-\(fid ?? idx)",
                fileId: fid,
                title: title,
                path: path,
                isVideo: isVideo,
                width: (item["width"] as? NSNumber)?.intValue,
                height: (item["height"] as? NSNumber)?.intValue,
                duration: (item["duration"] as? NSNumber)?.doubleValue,
                thumbnailURL: thumbURL,
                videoURL: videoURL)
        }
    }

    /// Lanza un trabajo de Mejora IA (Real-ESRGAN / SeedVR2) en la RTX 5070 Ti remota (`/_api/mejora_lanzar`).
    public func triggerRemoteEnhance(fileId: Int, profile: String = "seedvr2") async throws -> Data {
        try await invokeAPIRaw(method: "mejora_lanzar", args: [fileId, profile])
    }

    // MARK: - Subida de archivo al PC `/_upload` (§6)

    /// `POST /_upload` con cabeceras `X-Saturn-Filename` y `X-Saturn-Folder`.
    public func upload(fileURL: URL, targetFolder: String = "") async throws -> Data {
        let payload = try Data(contentsOf: fileURL)
        var req = makeRequest(path: "/_upload", method: "POST")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        req.setValue(fileURL.lastPathComponent, forHTTPHeaderField: "X-Saturn-Filename")
        if !targetFolder.isEmpty {
            req.setValue(targetFolder, forHTTPHeaderField: "X-Saturn-Folder")
        }
        req.httpBody = payload
        let (data, _) = try await perform(req)
        return data
    }

    // MARK: - Helpers HTTP

    private func makeRequest(path: String, method: String) -> URLRequest {
        let fullURL = URL(string: baseURL.absoluteString + path) ?? baseURL
        var req = URLRequest(url: fullURL)
        req.httpMethod = method
        req.timeoutInterval = 30
        if let token, !token.isEmpty {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return req
    }

    private func perform(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let (data, response) = try await urlSession.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw SaturnRemoteError.malformedResponse("Respuesta no HTTP")
        }
        if http.statusCode == 401 || http.statusCode == 403 {
            throw SaturnRemoteError.unauthorized
        }
        guard (200...299).contains(http.statusCode) else {
            let body = String(data: data, encoding: .utf8) ?? ""
            throw SaturnRemoteError.httpStatus(http.statusCode, String(body.prefix(200)))
        }
        return (data, http)
    }

    private func decodeJSONObject(_ data: Data) throws -> [String: Any] {
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw SaturnRemoteError.malformedResponse("Se esperaba objeto JSON")
        }
        return obj
    }

    /// Resuelve URLs absolutas o relativas devueltas por el servidor añadiendo token si aplica.
    public func resolveMediaURL(_ raw: String?, prefix: String) -> URL? {
        guard let raw, !raw.isEmpty else { return nil }
        if raw.hasPrefix("http://") || raw.hasPrefix("https://") {
            return URL(string: raw)
        }
        let joined: String
        if raw.hasPrefix("/") {
            joined = baseURL.absoluteString + raw
        } else if !prefix.isEmpty {
            let p = prefix.hasSuffix("/") ? prefix : prefix + "/"
            joined = (p.hasPrefix("http") ? p : baseURL.absoluteString + (p.hasPrefix("/") ? p : "/" + p)) + raw
        } else {
            joined = baseURL.absoluteString + "/" + raw
        }
        return URL(string: joined)
    }
}
