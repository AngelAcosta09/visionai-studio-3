import Foundation
import SaturnCore

// Hito M7 (§6 y §7) + Paridad 1:1 con `src/visionai/gui_web/saturn_server.py` y `api.py`:
//  - GET  /_auth/status    (Authorization: Bearer <token>)
//  - POST /_auth/login     ({"clave": "<PIN>", "dispositivo": "Saturn Escritorio (macOS)"})
//  - POST /_auth/logout
//  - POST /_api/<metodo>   ({"args": [...]}) -> envuelve en {"ok": true, "result": ...}
//  - Cabecera `X-Saturn-Client: desktop` para recibir URLs completas `http://<host>/...`
//  - GET  /_api/thumbs_base -> prefijo de miniaturas `<thumbsBase><id>?tam=360`
//  - POST /_api/video_src   -> URL directa de streaming `AVPlayer` (HTTP Range / HLS)
//  - POST /_upload          (X-Saturn-Filename, X-Saturn-Folder)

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
    public var favorite: Bool
    public let width: Int?
    public let height: Int?
    public let sizeBytes: Int?
    public let duration: Double?
    public let tematica: String?
    public let mtime: Double?
    public let thumbnailURL: URL?
    public let fullImageURL: URL?
    public let videoURL: URL?
    /// B01 · Marcado manualmente +18 en el servidor (solo afecta a la presentación).
    public var isBlurry18: Bool

    public init(
        id: String,
        fileId: Int?,
        title: String,
        path: String,
        isVideo: Bool,
        favorite: Bool = false,
        width: Int? = nil,
        height: Int? = nil,
        sizeBytes: Int? = nil,
        duration: Double? = nil,
        tematica: String? = nil,
        mtime: Double? = nil,
        thumbnailURL: URL? = nil,
        fullImageURL: URL? = nil,
        videoURL: URL? = nil,
        isBlurry18: Bool = false
    ) {
        self.id = id
        self.fileId = fileId
        self.title = title
        self.path = path
        self.isVideo = isVideo
        self.favorite = favorite
        self.width = width
        self.height = height
        self.sizeBytes = sizeBytes
        self.duration = duration
        self.tematica = tematica
        self.mtime = mtime
        self.thumbnailURL = thumbnailURL
        self.fullImageURL = fullImageURL
        self.videoURL = videoURL
        self.isBlurry18 = isBlurry18
    }
}

public struct RemoteGalleryPage: Sendable, Equatable {
    public let items: [RemoteGalleryItem]
    public let total: Int

    public init(items: [RemoteGalleryItem], total: Int) {
        self.items = items
        self.total = total
    }
}

public struct RemoteAlbumSummary: Identifiable, Sendable, Equatable {
    public let id: Int
    public let name: String
    public let count: Int
    public let coverThumbnailURL: URL?

    public init(id: Int, name: String, count: Int, coverThumbnailURL: URL? = nil) {
        self.id = id
        self.name = name
        self.count = count
        self.coverThumbnailURL = coverThumbnailURL
    }
}

public struct RemotePersonSummary: Identifiable, Sendable, Equatable {
    public let id: Int
    public let name: String?
    public let fileCount: Int
    public let coverThumbnailURL: URL?

    public var displayName: String {
        if let n = name?.trimmingCharacters(in: .whitespacesAndNewlines), !n.isEmpty {
            return n
        }
        return "Persona #\(id)"
    }

    public init(id: Int, name: String?, fileCount: Int, coverThumbnailURL: URL? = nil) {
        self.id = id
        self.name = name
        self.fileCount = fileCount
        self.coverThumbnailURL = coverThumbnailURL
    }
}

/// Miembro de un grupo de duplicados devuelto por `/_api/duplicados`.
public struct RemoteDuplicateMember: Identifiable, Sendable, Equatable {
    public var id: Int { fileId }
    public let fileId: Int
    public let name: String
    public let path: String?
    /// true cuando el servidor la marcó como la mejor copia del grupo.
    public let isBest: Bool
    /// Carpeta (`carpeta` del servidor o derivada de `ruta`) para la tarjeta estilo PC.
    public let folderPath: String?
    public let sizeBytes: Int?
    public let isVideo: Bool
    /// Miniatura `<thumbsBase><file_id>?tam=360`, nil si el servidor aún no dio base.
    public let thumbnailURL: URL?

    public init(fileId: Int, name: String, path: String?, isBest: Bool, folderPath: String? = nil, sizeBytes: Int? = nil, isVideo: Bool = false, thumbnailURL: URL? = nil) {
        self.fileId = fileId
        self.name = name
        self.path = path
        self.isBest = isBest
        self.folderPath = folderPath
        self.sizeBytes = sizeBytes
        self.isVideo = isVideo
        self.thumbnailURL = thumbnailURL
    }
}

/// Grupo de duplicados del servidor (`grupo` + `tipo` exacto/similar + miembros).
public struct RemoteDuplicateGroup: Identifiable, Sendable, Equatable {
    public var id: String { "\(groupNumber)-\(kind)" }
    public let groupNumber: Int
    /// "exacto" (mismo hash) o "similar" (dedupe visual).
    public let kind: String
    public let chosenFileId: Int?
    public let members: [RemoteDuplicateMember]

    public init(groupNumber: Int, kind: String, chosenFileId: Int?, members: [RemoteDuplicateMember]) {
        self.groupNumber = groupNumber
        self.kind = kind
        self.chosenFileId = chosenFileId
        self.members = members
    }
}

public enum SaturnRemoteError: LocalizedError, CustomStringConvertible, Equatable {
    case invalidBaseURL(String)
    case httpStatus(Int, String)
    case unauthorized
    case rateLimited(String)
    case untrustedCertificate
    case malformedResponse(String)
    case serverError(String)

    public var description: String {
        switch self {
        case .invalidBaseURL(let s): return "URL de servidor Saturn no válida: «\(s)». Ejemplo: 192.168.1.50:8765"
        case .httpStatus(let code, let msg): return "Servidor remoto HTTP \(code): \(msg)"
        case .unauthorized: return "Sesión remota no autenticada o PIN incorrecto."
        case .rateLimited(let msg): return msg.isEmpty ? "Demasiados intentos fallidos. Espera un minuto." : msg
        case .untrustedCertificate: return "El certificado HTTPS del servidor no es de confianza. Si es el autofirmado de tu Saturn, activa «Aceptar certificado autofirmado»."
        case .malformedResponse(let why): return "Respuesta remota inválida: \(why)"
        case .serverError(let msg): return msg
        }
    }

    // Sin esto, `error.localizedDescription` mostraba un texto genérico de Foundation.
    public var errorDescription: String? { description }
}

/// Acepta certificados autofirmados únicamente para el host al que el usuario decidió conectarse.
private final class SelfSignedTLSDelegate: NSObject, URLSessionDelegate, Sendable {
    let host: String
    init(host: String) { self.host = host }

    func urlSession(
        _ session: URLSession,
        didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              space.host.caseInsensitiveCompare(host) == .orderedSame,
              let trust = space.serverTrust
        else { return completionHandler(.performDefaultHandling, nil) }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}

public actor SaturnRemoteClient {
    public let baseURL: URL
    public private(set) var token: String?
    public private(set) var sessionInfo: RemoteAuthSession?
    public private(set) var cachedThumbsBase: String = ""
    private let urlSession: URLSession
    private let ownsSession: Bool
    private let thumbnailCache: RemoteThumbnailCache
    private var inFlightThumbnails: [String: Task<Data, Error>] = [:]

    /// `urlSession` solo se inyecta en pruebas.
    public init(
        baseURLString: String,
        token: String? = nil,
        allowSelfSignedTLS: Bool = false,
        urlSession: URLSession? = nil,
        thumbnailCacheRoot: URL = RemoteThumbnailCache.defaultRoot
    ) throws {
        guard let normalized = SaturnURLNormalizer.normalize(baseURLString),
              let url = URL(string: normalized), let host = url.host
        else { throw SaturnRemoteError.invalidBaseURL(baseURLString) }
        self.baseURL = url
        self.token = token
        self.thumbnailCache = RemoteThumbnailCache(serverURL: url, root: thumbnailCacheRoot)
        self.ownsSession = urlSession == nil
        if let urlSession {
            self.urlSession = urlSession
        } else {
            let config = URLSessionConfiguration.default
            config.requestCachePolicy = .reloadIgnoringLocalCacheData
            self.urlSession = URLSession(
                configuration: config,
                delegate: allowSelfSignedTLS ? SelfSignedTLSDelegate(host: host) : nil,
                delegateQueue: nil)
        }
        let cache = thumbnailCache
        Task.detached(priority: .background) { cache.prune() }
    }

    deinit {
        if ownsSession { urlSession.finishTasksAndInvalidate() }
    }

    public func setToken(_ newToken: String?) {
        self.token = newToken
        self.cachedThumbsBase = ""
    }

    // MARK: - Autenticación (§6)

    /// `GET /_auth/status`
    public func authStatus() async throws -> RemoteAuthSession {
        let req = makeRequest(path: "/_auth/status", method: "GET")
        let (data, _) = try await perform(req)
        let dict = try decodeJSONObject(data)
        let auth = (dict["autenticado"] as? Bool) ?? (dict["authenticated"] as? Bool) ?? false
        let name = (dict["nombre_servidor"] as? String) ?? (dict["nombre"] as? String) ?? (dict["name"] as? String)
        let soloLectura = (dict["solo_lectura"] as? Bool) ?? true
        let permiteBorrar = (dict["permite_borrar_disco"] as? Bool) ?? false
        let session = RemoteAuthSession(
            authenticated: auth, token: token, name: name,
            soloLectura: soloLectura, permiteBorrarDisco: permiteBorrar)
        self.sessionInfo = session
        return session
    }

    /// `POST /_auth/login` con `{"clave": "<PIN>", "dispositivo": "Saturn Escritorio (macOS)"}`
    public func login(pin: String) async throws -> RemoteAuthSession {
        var req = makeRequest(path: "/_auth/login", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: [
            "clave": pin.trimmingCharacters(in: .whitespacesAndNewlines),
            "dispositivo": "Saturn Escritorio (macOS)",
        ])

        let (data, _) = try await perform(req)
        let dict = try decodeJSONObject(data)
        guard let receivedToken = (dict["token"] as? String), !receivedToken.isEmpty else {
            if let msg = dict["mensaje"] as? String, !msg.isEmpty {
                throw SaturnRemoteError.serverError(msg)
            }
            throw SaturnRemoteError.unauthorized
        }
        self.token = receivedToken
        self.cachedThumbsBase = ""
        let name = (dict["nombre_servidor"] as? String) ?? (dict["nombre"] as? String) ?? (dict["name"] as? String)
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
        self.cachedThumbsBase = ""
    }

    // MARK: - Llamadas JSON `/_api/<metodo>` (§6 + `saturn_server.py`)

    /// Invoca `POST /_api/<metodo>` con cuerpo `{"args": [...]}` y devuelve el JSON crudo (`Data`).
    public func invokeAPIRaw(method: String, args: [Any] = []) async throws -> Data {
        var req = makeRequest(path: "/_api/\(method)", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: ["args": args])
        let (data, _) = try await perform(req)
        return data
    }

    /// Invoca `/_api/<metodo>` y desempaqueta automáticamente `{"ok": true, "result": ...}` de
    /// `saturn_server.py` (o devuelve la raíz plana si el mock/servidor responde sin envoltorio).
    private func invokeAPIUnwrapped(method: String, args: [Any] = []) async throws -> Any {
        let data = try await invokeAPIRaw(method: method, args: args)
        let parsed = try JSONSerialization.jsonObject(with: data)
        if let dict = parsed as? [String: Any] {
            if let ok = dict["ok"] as? Bool, !ok {
                let errMsg = (dict["error"] as? String) ?? (dict["mensaje"] as? String) ?? "Error remoto en \(method)"
                throw SaturnRemoteError.serverError(errMsg)
            }
            if let result = dict["result"] {
                return result
            }
            return dict
        }
        return parsed
    }

    /// Acción que modifica el servidor. Los rechazos (p. ej. «solo lectura») llegan con HTTP 200 y
    /// `result.ok == false`; ignorarlos daba por hecha una acción que nunca ocurrió.
    private func invokeAction(method: String, args: [Any]) async throws {
        let result = try await invokeAPIUnwrapped(method: method, args: args)
        if let dict = result as? [String: Any], let ok = dict["ok"] as? Bool, !ok {
            throw SaturnRemoteError.serverError((dict["mensaje"] as? String) ?? "El servidor rechazó la acción.")
        }
    }

    /// Nombre de archivo tolerante a rutas del servidor PC (Windows: `D:\Carpeta\foto.jpg`).
    /// shortcut: no normaliza rutas remotas exóticas; alcanza porque el servidor manda ruta+nombre.
    static func nombreDeArchivo(_ ruta: String) -> String {
        let partes = ruta.split(whereSeparator: { $0 == "/" || $0 == "\\" })
        return partes.last.map(String.init) ?? ruta
    }

    /// Obtiene y cachea el prefijo oficial `/thumb/<mediaToken>/` de `api_media.py`.
    public func ensureThumbsBase() async -> String {
        if !cachedThumbsBase.isEmpty { return cachedThumbsBase }
        if let res = try? await invokeAPIUnwrapped(method: "thumbs_base", args: []) {
            if let str = res as? String, !str.isEmpty {
                cachedThumbsBase = normalizePrefixURL(str)
                return cachedThumbsBase
            }
        }
        return ""
    }

    private func normalizePrefixURL(_ raw: String) -> String {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return "" }
        if !s.hasPrefix("http://") && !s.hasPrefix("https://") {
            s = baseURL.absoluteString + (s.hasPrefix("/") ? s : "/" + s)
        }
        if !s.hasSuffix("/") { s += "/" }
        return s
    }

    /// Invoca `/_api/listar` (compatible tanto con `api.py` español como con mocks en inglés).
    public func fetchRemoteGalleryPage(
        limit: Int = 240,
        offset: Int = 0,
        onlyFavorites: Bool = false,
        onlyVideos: Bool? = nil, // true = vídeos, false = fotos, nil = todo
        sort: String = "recientes",
        query: String = "",
        albumId: Int? = nil,
        personId: Int? = nil
    ) async throws -> RemoteGalleryPage {
        var filtros: [String: Any] = [
            "limite": max(1, min(limit, 1000)),
            "offset": max(0, offset),
            "orden": sort,
        ]
        // Claves exactas de `_construir_filtros_listar` (api.py); el servidor ignora las desconocidas.
        if onlyFavorites { filtros["favorito"] = true }
        if let onlyVideos { filtros[onlyVideos ? "video" : "imagen"] = true }
        let trimmedQ = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedQ.isEmpty { filtros["q"] = trimmedQ }
        if let albumId { filtros["album_id"] = albumId }
        if let personId { filtros["persona_id"] = personId }

        let unwrapped = try await invokeAPIUnwrapped(method: "listar", args: [filtros])
        guard let root = unwrapped as? [String: Any] else {
            throw SaturnRemoteError.malformedResponse("Se esperaba objeto en /_api/listar")
        }

        var thumbsBase = (root["thumbs_base"] as? String) ?? ""
        if thumbsBase.isEmpty {
            thumbsBase = await ensureThumbsBase()
        } else {
            thumbsBase = normalizePrefixURL(thumbsBase)
            cachedThumbsBase = thumbsBase
        }
        let imgBase = thumbsBase.replacingOccurrences(of: "/thumb/", with: "/img/")
        let mediaBase = thumbsBase.replacingOccurrences(of: "/thumb/", with: "/media/")

        let rawItems = (root["items"] as? [[String: Any]]) ?? (root["files"] as? [[String: Any]]) ?? []
        let total = (root["total"] as? NSNumber)?.intValue ?? rawItems.count

        let items: [RemoteGalleryItem] = rawItems.enumerated().map { idx, item in
            let fid = (item["id"] as? NSNumber)?.intValue
            let path = (item["ruta"] as? String) ?? (item["path"] as? String) ?? ""
            let title = (item["nombre"] as? String)
                ?? (item["name"] as? String)
                ?? (path.isEmpty ? "Remoto #\(idx + 1)" : Self.nombreDeArchivo(path))
            let isVideo: Bool = {
                if let b = item["video"] as? Bool { return b }
                if let b = item["is_video"] as? Bool { return b }
                if let n = item["is_video"] as? NSNumber { return n.intValue == 1 }
                if let n = item["video"] as? NSNumber { return n.intValue == 1 }
                return false
            }()
            let favorite: Bool = {
                if let b = item["favorito"] as? Bool { return b }
                if let b = item["favorite"] as? Bool { return b }
                if let n = item["favorito"] as? NSNumber { return n.intValue == 1 }
                return false
            }()
            let width = (item["ancho"] as? NSNumber)?.intValue ?? (item["width"] as? NSNumber)?.intValue
            let height = (item["alto"] as? NSNumber)?.intValue ?? (item["height"] as? NSNumber)?.intValue
            let sizeBytes = (item["peso"] as? NSNumber)?.intValue ?? (item["size"] as? NSNumber)?.intValue
            let duration = (item["duracion"] as? NSNumber)?.doubleValue ?? (item["duration"] as? NSNumber)?.doubleValue
            let tematica = (item["tematica"] as? String) ?? (item["categoria"] as? String)

            let explicitThumb = (item["thumb"] as? String) ?? (item["thumb_url"] as? String)
            let explicitVideo = (item["video_src"] as? String) ?? (item["video_url"] as? String)

            let thumbURL: URL? = {
                if let explicitThumb, !explicitThumb.isEmpty {
                    return resolveMediaURL(explicitThumb, prefix: thumbsBase)
                }
                if let fid, !thumbsBase.isEmpty {
                    return URL(string: "\(thumbsBase)\(fid)?tam=360")
                }
                return nil
            }()

            let fullImageURL: URL? = {
                if !isVideo, let fid, !imgBase.isEmpty, imgBase != thumbsBase {
                    return URL(string: "\(imgBase)\(fid)")
                }
                return thumbURL
            }()

            let videoURL: URL? = {
                if let explicitVideo, !explicitVideo.isEmpty {
                    return resolveMediaURL(explicitVideo, prefix: "")
                }
                if isVideo, let fid, !mediaBase.isEmpty, mediaBase != thumbsBase {
                    return URL(string: "\(mediaBase)\(fid)")
                }
                return nil
            }()

            return RemoteGalleryItem(
                id: "remote-\(fid ?? idx)",
                fileId: fid,
                title: title,
                path: path,
                isVideo: isVideo,
                favorite: favorite,
                width: width,
                height: height,
                sizeBytes: sizeBytes,
                duration: duration,
                tematica: tematica,
                mtime: (item["mtime"] as? NSNumber)?.doubleValue,
                thumbnailURL: thumbURL,
                fullImageURL: fullImageURL,
                videoURL: videoURL,
                isBlurry18: (item["blur18"] as? Bool) ?? ((item["blur18"] as? NSNumber).map { $0.intValue != 0 } ?? false)
            )
        }
        return RemoteGalleryPage(items: items, total: total)
    }

    /// Compatibilidad directa con la firma existente (`M7EnhanceRemoteTests`).
    public func fetchRemoteGallery(limit: Int = 120, offset: Int = 0) async throws -> [RemoteGalleryItem] {
        try await fetchRemoteGalleryPage(limit: limit, offset: offset).items
    }

    /// Resuelve la URL de reproducción óptima de un vídeo remoto (`/_api/video_src`).
    public func fetchRemoteVideoURL(fileId: Int) async -> URL? {
        guard let res = try? await invokeAPIUnwrapped(method: "video_src", args: [fileId]) as? [String: Any] else {
            return nil
        }
        let raw = (res["src"] as? String) ?? (res["stream_url"] as? String)
        return resolveMediaURL(raw, prefix: "")
    }

    /// Lista álbumes remotos (`/_api/albums_lista`).
    /// B01 · Marca/desmarca archivos como +18 en el servidor (`blur18_marcar`, posicional `(ids, valor)`).
    public func setRemoteBlur18(fileIds: [Int], valor: Bool) async throws {
        try await invokeAction(method: "blur18_marcar", args: [fileIds, valor])
    }

    /// Búsqueda semántica remota (`buscar_semantica`): texto natural contra los embeddings del servidor.
    public func buscarSemanticaRemota(_ consulta: String, filtros: [String: Any] = [:], limite: Int = 120) async throws -> (items: [RemoteGalleryItem], total: Int) {
        let trimmed = consulta.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return ([], 0) }
        let res = try await invokeAPIUnwrapped(method: "buscar_semantica", args: [trimmed, filtros, max(1, min(limite, 240))])
        guard let root = res as? [String: Any] else {
            throw SaturnRemoteError.malformedResponse("Se esperaba objeto en /_api/buscar_semantica")
        }
        var thumbsBase = await ensureThumbsBase()
        if thumbsBase.isEmpty { thumbsBase = cachedThumbsBase }
        let imgBase = thumbsBase.replacingOccurrences(of: "/thumb/", with: "/img/")
        let mediaBase = thumbsBase.replacingOccurrences(of: "/thumb/", with: "/media/")
        let rawItems = (root["items"] as? [[String: Any]]) ?? []
        let items: [RemoteGalleryItem] = rawItems.enumerated().map { idx, item in
            let fid = (item["id"] as? NSNumber)?.intValue
            let path = (item["ruta"] as? String) ?? (item["path"] as? String) ?? ""
            let title = (item["nombre"] as? String) ?? (item["name"] as? String)
                ?? (path.isEmpty ? "Resultado #\(idx + 1)" : Self.nombreDeArchivo(path))
            var isVideo = false
            if let b = item["video"] as? Bool { isVideo = b }
            else if let b = item["is_video"] as? Bool { isVideo = b }
            else if let n = item["video"] as? NSNumber { isVideo = n.intValue != 0 }
            var favorite = false
            if let b = item["favorito"] as? Bool { favorite = b }
            else if let b = item["favorite"] as? Bool { favorite = b }
            else if let n = item["favorito"] as? NSNumber { favorite = n.intValue != 0 }
            var blur18 = false
            if let b = item["blur18"] as? Bool { blur18 = b }
            else if let n = item["blur18"] as? NSNumber { blur18 = n.intValue != 0 }
            let explicitThumb = (item["thumb"] as? String) ?? (item["thumb_url"] as? String)
            let explicitVideo = (item["video_src"] as? String) ?? (item["video_url"] as? String)
            let thumbURL: URL? = {
                if let explicitThumb, !explicitThumb.isEmpty { return resolveMediaURL(explicitThumb, prefix: thumbsBase) }
                if let fid, !thumbsBase.isEmpty { return URL(string: "\(thumbsBase)\(fid)?tam=360") }
                return nil
            }()
            let fullImageURL: URL? = {
                if !isVideo, let fid, !imgBase.isEmpty, imgBase != thumbsBase { return URL(string: "\(imgBase)\(fid)") }
                return thumbURL
            }()
            let videoURL: URL? = {
                if let explicitVideo, !explicitVideo.isEmpty { return resolveMediaURL(explicitVideo, prefix: "") }
                if isVideo, let fid, !mediaBase.isEmpty, mediaBase != thumbsBase { return URL(string: "\(mediaBase)\(fid)") }
                return nil
            }()
            return RemoteGalleryItem(
                id: "sem-\(fid ?? idx)",
                fileId: fid,
                title: title,
                path: path,
                isVideo: isVideo,
                favorite: favorite,
                width: (item["ancho"] as? NSNumber)?.intValue ?? (item["width"] as? NSNumber)?.intValue,
                height: (item["alto"] as? NSNumber)?.intValue ?? (item["height"] as? NSNumber)?.intValue,
                sizeBytes: (item["peso"] as? NSNumber)?.intValue ?? (item["size"] as? NSNumber)?.intValue,
                duration: (item["duracion"] as? NSNumber)?.doubleValue ?? (item["duration"] as? NSNumber)?.doubleValue,
                tematica: (item["tematica"] as? String) ?? (item["categoria"] as? String),
                mtime: (item["mtime"] as? NSNumber)?.doubleValue,
                thumbnailURL: thumbURL,
                fullImageURL: fullImageURL,
                videoURL: videoURL,
                isBlurry18: blur18
            )
        }
        let total = (root["total"] as? NSNumber)?.intValue ?? items.count
        return (items, total)
    }

    /// Duplicados detectados por el servidor (`duplicados`): grupos crudos para la vista remota.
    public func fetchRemoteDuplicateGroups() async throws -> (groups: [RemoteDuplicateGroup], message: String?) {
        let thumbsBase = await ensureThumbsBase()
        let res = try await invokeAPIUnwrapped(method: "duplicados", args: [])
        guard let root = res as? [String: Any] else { return ([], nil) }
        let rawGroups = (root["grupos"] as? [[String: Any]]) ?? []
        if rawGroups.isEmpty, let msg = root["mensaje"] as? String {
            return ([], msg)
        }
        let groups: [RemoteDuplicateGroup] = rawGroups.compactMap { g in
            let num = (g["grupo"] as? NSNumber)?.intValue ?? 0
            let tipo = (g["tipo"] as? String) ?? "exacto"
            let elegida = (g["elegida_id"] as? NSNumber)?.intValue
            let miembrosRaw = (g["miembros"] as? [[String: Any]]) ?? (g["archivos"] as? [[String: Any]]) ?? []
            let miembros: [RemoteDuplicateMember] = miembrosRaw.compactMap { m in
                guard let fid = (m["file_id"] as? NSNumber)?.intValue ?? (m["id"] as? NSNumber)?.intValue else { return nil }
                let ruta = (m["ruta"] as? String) ?? (m["path"] as? String)
                var nombre = (m["nombre"] as? String) ?? (m["name"] as? String) ?? ""
                if nombre.isEmpty, let ruta, !ruta.isEmpty {
                    nombre = Self.nombreDeArchivo(ruta)
                }
                if nombre.isEmpty { nombre = "Archivo #\(fid)" }
                let carpeta = (m["carpeta"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? ruta.flatMap(Self.carpetaDeRuta)
                let esVideo = (m["video"] as? Bool) ?? ((m["video"] as? NSNumber).map { $0.intValue != 0 } ?? false)
                let thumbURL: URL? = !thumbsBase.isEmpty ? URL(string: "\(thumbsBase)\(fid)?tam=360") : nil
                return RemoteDuplicateMember(fileId: fid, name: nombre, path: ruta, isBest: (m["mejor"] as? Bool) ?? false, folderPath: carpeta, sizeBytes: (m["bytes"] as? NSNumber)?.intValue, isVideo: esVideo, thumbnailURL: thumbURL)
            }
            guard !miembros.isEmpty else { return nil }
            return RemoteDuplicateGroup(groupNumber: num, kind: tipo, chosenFileId: elegida, members: miembros)
        }
        return (groups, nil)
    }

    public func fetchRemoteAlbums() async throws -> [RemoteAlbumSummary] {
        let thumbsBase = await ensureThumbsBase()
        let res = try await invokeAPIUnwrapped(method: "albums_lista", args: [])
        guard let list = res as? [[String: Any]] else { return [] }
        return list.compactMap { row in
            guard let id = (row["id"] as? NSNumber)?.intValue else { return nil }
            let name = (row["nombre"] as? String) ?? (row["name"] as? String) ?? "Álbum #\(id)"
            let count = (row["n"] as? NSNumber)?.intValue ?? 0
            let coverId = (row["portada_id"] as? NSNumber)?.intValue
            let coverURL = (coverId != nil && !thumbsBase.isEmpty) ? URL(string: "\(thumbsBase)\(coverId!)?tam=360") : nil
            return RemoteAlbumSummary(id: id, name: name, count: count, coverThumbnailURL: coverURL)
        }
    }

    /// Lista personas remotas (`/_api/personas_lista`).
    public func fetchRemotePersons() async throws -> [RemotePersonSummary] {
        let thumbsBase = await ensureThumbsBase()
        let res = try await invokeAPIUnwrapped(method: "personas_lista", args: [])
        guard let list = res as? [[String: Any]] else { return [] }
        return list.compactMap { row in
            guard let id = (row["id"] as? NSNumber)?.intValue else { return nil }
            let name = (row["nombre"] as? String) ?? (row["name"] as? String)
            let count = (row["archivos"] as? NSNumber)?.intValue ?? (row["n"] as? NSNumber)?.intValue ?? 0
            let coverId = (row["portada_id"] as? NSNumber)?.intValue ?? (row["portada"] as? NSNumber)?.intValue
            // Paridad con la web del PC (`attrsThumbFace`): recorte de cara cuando el servidor manda bbox válido.
            var query = "?tam=360"
            if let bbox = row["portada_bbox"] as? [NSNumber], bbox.count == 4 {
                let v = bbox.map(\.intValue)
                if v[0] >= 0, v[1] >= 0, v[2] > v[0], v[3] > v[1] {
                    query += "&face=\(v.map(String.init).joined(separator: ","))"
                }
            }
            let coverURL = (coverId != nil && !thumbsBase.isEmpty) ? URL(string: "\(thumbsBase)\(coverId!)\(query)") : nil
            return RemotePersonSummary(id: id, name: name, fileCount: count, coverThumbnailURL: coverURL)
        }
    }

    /// Carpeta de una ruta del servidor (separadores `/` o `\`). shortcut: con raíz POSIX («/data/x») devuelve nil; upgrade: conservar el prefijo si hiciera falta.
    static func carpetaDeRuta(_ ruta: String) -> String? {
        guard let ultSep = ruta.lastIndex(where: { $0 == "/" || $0 == "\\" }), ultSep != ruta.startIndex else { return nil }
        let partes = ruta.split(whereSeparator: { $0 == "/" || $0 == "\\" })
        guard partes.count > 1 else { return nil }
        return partes.dropLast().joined(separator: String(ruta[ultSep]))
    }

    /// Marca favoritos remotamente (`/_api/favorito`).
    public func setRemoteFavorite(fileIds: [Int], favorite: Bool) async throws {
        try await invokeAction(method: "favorito", args: [fileIds, favorite])
    }

    /// Envía archivos a la papelera remota (`/_api/papelera`).
    public func moveRemoteToTrash(fileIds: [Int]) async throws {
        try await invokeAction(method: "papelera", args: [fileIds])
    }

    /// Descarga binarios (miniatura o foto completa) adjuntando el token de sesión.
    public func fetchMediaData(from url: URL) async throws -> Data {
        var req = URLRequest(url: url)
        req.httpMethod = "GET"
        req.timeoutInterval = 25
        req.setValue("desktop", forHTTPHeaderField: "X-Saturn-Client")
        // El token solo viaja a nuestro servidor, nunca a otra URL que pudiera venir en la respuesta.
        if let token, !token.isEmpty, url.host == baseURL.host, url.port == baseURL.port {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let (data, _) = try await perform(req)
        return data
    }

    /// Miniatura con caché en disco; las peticiones simultáneas de la misma se comparten.
    public func fetchThumbnail(for item: RemoteGalleryItem) async throws -> Data? {
        guard let url = item.thumbnailURL else { return nil }
        guard let fileId = item.fileId else { return try await fetchMediaData(from: url) }
        let key = "\(fileId)_\(Int(item.mtime ?? 0))"
        if let running = inFlightThumbnails[key] { return try await running.value }
        let cache = thumbnailCache
        let task = Task<Data, Error> {
            if let hit = await Task.detached(operation: { cache.read(key) }).value { return hit }
            let data = try await self.fetchMediaData(from: url)
            await Task.detached { cache.write(data, for: key) }.value
            return data
        }
        inFlightThumbnails[key] = task
        defer { inFlightThumbnails[key] = nil }
        return try await task.value
    }

    /// Lanza un trabajo de Mejora IA (Real-ESRGAN / SeedVR2) en la RTX 5070 Ti remota (`/_api/mejora_lanzar`).
    public func triggerRemoteEnhance(fileId: Int, profile: String = "seedvr2") async throws {
        try await invokeAction(method: "mejora_lanzar", args: [fileId, profile])
    }

    // MARK: - Subida de archivo al PC `/_upload` (§6)

    /// `POST /_upload` con cabeceras `X-Saturn-Filename` y `X-Saturn-Folder`.
    public func upload(fileURL: URL, targetFolder: String = "") async throws -> Data {
        let payload = try Data(contentsOf: fileURL)
        var req = makeRequest(path: "/_upload", method: "POST")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        let encodedName = fileURL.lastPathComponent.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? fileURL.lastPathComponent
        req.setValue(encodedName, forHTTPHeaderField: "X-Saturn-Filename")
        if !targetFolder.isEmpty {
            let encodedFolder = targetFolder.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? targetFolder
            req.setValue(encodedFolder, forHTTPHeaderField: "X-Saturn-Folder")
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
        req.timeoutInterval = 25
        req.setValue("desktop", forHTTPHeaderField: "X-Saturn-Client")
        req.setValue("Saturn-Mac/3.2", forHTTPHeaderField: "User-Agent")
        if let token, !token.isEmpty {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return req
    }

    private func perform(_ request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let data: Data, response: URLResponse
        do {
            (data, response) = try await urlSession.data(for: request)
        } catch let error as URLError where [
            .serverCertificateUntrusted, .serverCertificateHasUnknownRoot,
            .serverCertificateHasBadDate, .secureConnectionFailed,
        ].contains(error.code) {
            throw SaturnRemoteError.untrustedCertificate
        }
        guard let http = response as? HTTPURLResponse else {
            throw SaturnRemoteError.malformedResponse("Respuesta no HTTP")
        }
        if http.statusCode == 401 || http.statusCode == 403 {
            throw SaturnRemoteError.unauthorized
        }
        if http.statusCode == 429 {
            let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
            throw SaturnRemoteError.rateLimited((body?["mensaje"] as? String) ?? "")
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

    /// Resuelve URLs absolutas o relativas devueltas por el servidor.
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
