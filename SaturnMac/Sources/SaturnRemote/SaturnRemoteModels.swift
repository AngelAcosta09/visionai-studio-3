import Foundation
import SaturnCore

// Modelos de red y utilidades puras para conectar SaturnMac con cualquier servidor Saturn
// (`src/visionai/gui_web/saturn_server.py`). Solo Foundation + SaturnCore, 100 % Sendable.

/// Puerto TCP por defecto del Servidor Saturn (`api_servidor.py`).
public let saturnDefaultServerPort = 8765

// MARK: - Normalización de URLs

public enum SaturnURLNormalizer {
    /// Normaliza la dirección escrita por el usuario (IP sola, IP:puerto o URL completa).
    /// Ejemplos:
    /// - `"192.168.1.50"` -> `"http://192.168.1.50:8765"`
    /// - `"192.168.1.50:8765/"` -> `"http://192.168.1.50:8765"`
    /// - `"https://pc.tailnet.ts.net/"` -> `"https://pc.tailnet.ts.net"`
    public static func normalize(_ raw: String, defaultPort: Int = saturnDefaultServerPort) -> String? {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }

        let hadExplicitScheme = trimmed.lowercased().hasPrefix("http://") || trimmed.lowercased().hasPrefix("https://")
        let candidate = hadExplicitScheme ? trimmed : "http://\(trimmed)"

        guard var components = URLComponents(string: candidate),
              let scheme = components.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              let host = components.host?.trimmingCharacters(in: .whitespacesAndNewlines),
              !host.isEmpty
        else {
            return nil
        }

        components.scheme = scheme
        // Si el usuario escribió una IP (LAN o Tailscale) o localhost sin puerto y sin HTTPS,
        // añadimos automáticamente el puerto estándar de Saturn (8765).
        if components.port == nil && scheme == "http" && (!hadExplicitScheme || isIPv4OrLocalhost(host)) {
            components.port = defaultPort
        }
        components.path = ""
        components.query = nil
        components.fragment = nil

        guard let out = components.string?.trimmingCharacters(in: CharacterSet(charactersIn: "/")),
              !out.isEmpty
        else {
            return nil
        }
        return out
    }

    /// Resuelve una ruta relativa (`/thumb/tok/`) o absoluta (`http://IP:8765/thumb/tok/`)
    /// devuelta por el servidor contra `baseURL`.
    public static func resolveMediaURL(baseURL: String, pathOrURL: String) -> URL? {
        let trimmed = pathOrURL.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }
        if trimmed.lowercased().hasPrefix("http://") || trimmed.lowercased().hasPrefix("https://") {
            return URL(string: trimmed)
        }
        guard let base = normalize(baseURL) else { return nil }
        let suffix = trimmed.hasPrefix("/") ? trimmed : "/\(trimmed)"
        return URL(string: base + suffix)
    }

    /// Construye la URL de miniatura para un `fileId` dado `thumbsBaseURL`.
    public static func thumbnailURL(thumbsBaseURL: URL?, fileId: Int) -> URL? {
        guard let base = thumbsBaseURL else { return nil }
        let raw = base.absoluteString
        let sep = raw.hasSuffix("/") ? "" : "/"
        return URL(string: "\(raw)\(sep)\(fileId)")
    }

    private static func isIPv4OrLocalhost(_ host: String) -> Bool {
        let lower = host.lowercased()
        if lower == "localhost" { return true }
        let parts = lower.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 4 else { return false }
        return parts.allSatisfy { part in
            guard let n = Int(part), n >= 0, n <= 255 else { return false }
            return true
        }
    }
}

// MARK: - Valor JSON tipado y Sendable para argumentos RPC

/// Árbol JSON ligero y `Sendable` para enviar `{"args": [...]}` a `/_api/<metodo>` bajo Swift 6.
public enum JSONValue: Sendable, Encodable, Equatable {
    case null
    case bool(Bool)
    case int(Int)
    case double(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    public func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .null: try container.encodeNil()
        case .bool(let v): try container.encode(v)
        case .int(let v): try container.encode(v)
        case .double(let v): try container.encode(v)
        case .string(let v): try container.encode(v)
        case .array(let v): try container.encode(v)
        case .object(let v): try container.encode(v)
        }
    }
}

// MARK: - Perfil guardado de servidor Saturn

public struct SaturnServerProfile: Codable, Sendable, Equatable, Identifiable, Hashable {
    public var id: UUID
    public var name: String
    public var baseURL: String
    /// Token Bearer de sesión persistido para reconectar sin volver a teclear el PIN.
    public var token: String?
    /// Aceptar certificados HTTPS autofirmados en LAN/Tailscale (generados por Saturn).
    public var allowInsecureTLS: Bool
    public var soloLectura: Bool
    public var permiteBorrarDisco: Bool
    public var lastConnectedAt: Double?

    public init(
        id: UUID = UUID(),
        name: String,
        baseURL: String,
        token: String? = nil,
        allowInsecureTLS: Bool = true,
        soloLectura: Bool = true,
        permiteBorrarDisco: Bool = false,
        lastConnectedAt: Double? = nil
    ) {
        self.id = id
        self.name = name
        self.baseURL = baseURL
        self.token = token
        self.allowInsecureTLS = allowInsecureTLS
        self.soloLectura = soloLectura
        self.permiteBorrarDisco = permiteBorrarDisco
        self.lastConnectedAt = lastConnectedAt
    }
}

// MARK: - Errores tipados del cliente remoto

public enum SaturnRemoteError: Error, LocalizedError, Sendable, Equatable {
    case invalidURL(String)
    case invalidPIN(String)
    case rateLimited(String)
    case authRequired(String)
    case httpError(Int, String)
    case rpcError(String)
    case decodingError(String)
    case networkUnavailable(String)
    case notConnected

    public var errorDescription: String? {
        switch self {
        case .invalidURL(let raw):
            return "Dirección de servidor inválida: «\(raw)». Ejemplo: http://192.168.1.50:8765"
        case .invalidPIN(let msg):
            return msg.isEmpty ? "Clave o PIN incorrecto." : msg
        case .rateLimited(let msg):
            return msg.isEmpty ? "Demasiados intentos fallidos. Espera un minuto." : msg
        case .authRequired(let msg):
            return msg.isEmpty ? "Sesión expirada. Introduce el PIN de nuevo." : msg
        case .httpError(let code, let msg):
            return msg.isEmpty ? "El servidor respondió con error HTTP \(code)." : "HTTP \(code): \(msg)"
        case .rpcError(let msg):
            return msg.isEmpty ? "Error en la operación remota." : msg
        case .decodingError(let msg):
            return "Respuesta inesperada del servidor Saturn: \(msg)"
        case .networkUnavailable(let msg):
            return msg.isEmpty ? "No se pudo conectar con el servidor Saturn. Comprueba la IP, el puerto y que el servidor esté encendido." : msg
        case .notConnected:
            return "No hay ningún servidor Saturn conectado."
        }
    }
}

// MARK: - DTOs compatibles 1:1 con `src/visionai/gui_web/saturn_server.py`

public struct RemoteAuthStatus: Codable, Sendable, Equatable {
    public let ok: Bool
    public let autenticado: Bool
    public let nombreServidor: String
    public let soloLectura: Bool
    public let permiteBorrarDisco: Bool
    public let puerto: Int?
    public let transporte: String?
    public let version: String?

    enum CodingKeys: String, CodingKey {
        case ok, autenticado, puerto, transporte, version
        case nombreServidor = "nombre_servidor"
        case soloLectura = "solo_lectura"
        case permiteBorrarDisco = "permite_borrar_disco"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? false
        autenticado = try c.decodeIfPresent(Bool.self, forKey: .autenticado) ?? false
        nombreServidor = try c.decodeIfPresent(String.self, forKey: .nombreServidor) ?? "Saturn"
        soloLectura = try c.decodeIfPresent(Bool.self, forKey: .soloLectura) ?? true
        permiteBorrarDisco = try c.decodeIfPresent(Bool.self, forKey: .permiteBorrarDisco) ?? false
        puerto = try c.decodeIfPresent(Int.self, forKey: .puerto)
        transporte = try c.decodeIfPresent(String.self, forKey: .transporte)
        version = try c.decodeIfPresent(String.self, forKey: .version)
    }
}

public struct RemoteLoginResponse: Codable, Sendable, Equatable {
    public let ok: Bool
    public let token: String?
    public let nombreServidor: String?
    public let soloLectura: Bool
    public let permiteBorrarDisco: Bool
    public let bloqueado: Bool
    public let mensaje: String?

    enum CodingKeys: String, CodingKey {
        case ok, token, bloqueado, mensaje
        case nombreServidor = "nombre_servidor"
        case soloLectura = "solo_lectura"
        case permiteBorrarDisco = "permite_borrar_disco"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? false
        token = try c.decodeIfPresent(String.self, forKey: .token)
        nombreServidor = try c.decodeIfPresent(String.self, forKey: .nombreServidor)
        soloLectura = try c.decodeIfPresent(Bool.self, forKey: .soloLectura) ?? true
        permiteBorrarDisco = try c.decodeIfPresent(Bool.self, forKey: .permiteBorrarDisco) ?? false
        bloqueado = try c.decodeIfPresent(Bool.self, forKey: .bloqueado) ?? false
        mensaje = try c.decodeIfPresent(String.self, forKey: .mensaje)
    }
}

public struct RemoteServerMeta: Codable, Sendable, Equatable {
    public let remoto: Bool
    public let nombre: String
    public let soloLectura: Bool
    public let permiteBorrarDisco: Bool
    public let puerto: Int?

    enum CodingKeys: String, CodingKey {
        case remoto, nombre, puerto
        case soloLectura = "solo_lectura"
        case permiteBorrarDisco = "permite_borrar_disco"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        remoto = try c.decodeIfPresent(Bool.self, forKey: .remoto) ?? true
        nombre = try c.decodeIfPresent(String.self, forKey: .nombre) ?? "Saturn"
        soloLectura = try c.decodeIfPresent(Bool.self, forKey: .soloLectura) ?? true
        permiteBorrarDisco = try c.decodeIfPresent(Bool.self, forKey: .permiteBorrarDisco) ?? false
        puerto = try c.decodeIfPresent(Int.self, forKey: .puerto)
    }
}

public struct RemoteStatusPayload: Codable, Sendable, Equatable {
    public let fotos: Int
    public let videos: Int
    public let favoritos: Int
    public let personas: Int
    public let albumes: Int
    public let papelera: Int
    public let blur18Marcados: Int
    public let bytesTotal: Int64?
    public let thumbsBase: String?
    public let downloadBase: String?
    public let servidorRemoto: RemoteServerMeta?

    enum CodingKeys: String, CodingKey {
        case fotos, videos, favoritos, personas, albumes, papelera
        case blur18Marcados = "blur18_marcados"
        case bytesTotal = "bytes_total"
        case thumbsBase = "thumbs_base"
        case downloadBase = "download_base"
        case servidorRemoto = "servidor_remoto"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        fotos = try c.decodeIfPresent(Int.self, forKey: .fotos) ?? 0
        videos = try c.decodeIfPresent(Int.self, forKey: .videos) ?? 0
        favoritos = try c.decodeIfPresent(Int.self, forKey: .favoritos) ?? 0
        personas = try c.decodeIfPresent(Int.self, forKey: .personas) ?? 0
        albumes = try c.decodeIfPresent(Int.self, forKey: .albumes) ?? 0
        papelera = try c.decodeIfPresent(Int.self, forKey: .papelera) ?? 0
        blur18Marcados = try c.decodeIfPresent(Int.self, forKey: .blur18Marcados) ?? 0
        bytesTotal = try c.decodeIfPresent(Int64.self, forKey: .bytesTotal)
        thumbsBase = try c.decodeIfPresent(String.self, forKey: .thumbsBase)
        downloadBase = try c.decodeIfPresent(String.self, forKey: .downloadBase)
        servidorRemoto = try c.decodeIfPresent(RemoteServerMeta.self, forKey: .servidorRemoto)
    }

    public var totalMediaCount: Int { fotos + videos }
}

public struct RemoteMediaItem: Codable, Sendable, Equatable, Identifiable {
    public let id: Int
    public let nombre: String
    public let ruta: String
    public let mtime: Double?
    public let addedAt: Double?
    public let peso: Int
    public let video: Bool
    public let favorito: Bool
    public let blur18: Bool
    public let ancho: Int?
    public let alto: Int?
    public let categoria: String?
    public let tematica: String?

    enum CodingKeys: String, CodingKey {
        case id, nombre, ruta, mtime, peso, video, favorito, blur18, ancho, alto, categoria, tematica
        case addedAt = "added_at"
    }

    public init(
        id: Int,
        nombre: String,
        ruta: String,
        mtime: Double? = nil,
        addedAt: Double? = nil,
        peso: Int = 0,
        video: Bool = false,
        favorito: Bool = false,
        blur18: Bool = false,
        ancho: Int? = nil,
        alto: Int? = nil,
        categoria: String? = nil,
        tematica: String? = nil
    ) {
        self.id = id
        self.nombre = nombre
        self.ruta = ruta
        self.mtime = mtime
        self.addedAt = addedAt
        self.peso = peso
        self.video = video
        self.favorito = favorito
        self.blur18 = blur18
        self.ancho = ancho
        self.alto = alto
        self.categoria = categoria
        self.tematica = tematica
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(Int.self, forKey: .id)
        nombre = try c.decodeIfPresent(String.self, forKey: .nombre) ?? "archivo_\(id)"
        ruta = try c.decodeIfPresent(String.self, forKey: .ruta) ?? nombre
        mtime = try c.decodeIfPresent(Double.self, forKey: .mtime)
        addedAt = try c.decodeIfPresent(Double.self, forKey: .addedAt)
        peso = try c.decodeIfPresent(Int.self, forKey: .peso) ?? 0
        video = try c.decodeIfPresent(Bool.self, forKey: .video) ?? false
        favorito = try c.decodeIfPresent(Bool.self, forKey: .favorito) ?? false
        blur18 = try c.decodeIfPresent(Bool.self, forKey: .blur18) ?? false
        ancho = try c.decodeIfPresent(Int.self, forKey: .ancho)
        alto = try c.decodeIfPresent(Int.self, forKey: .alto)
        categoria = try c.decodeIfPresent(String.self, forKey: .categoria)
        tematica = try c.decodeIfPresent(String.self, forKey: .tematica)
    }

    /// Proyección al modelo unificado de galería con URL de miniatura lista para cargar.
    public func toUnifiedEntry(thumbsBaseURL: URL?) -> UnifiedGalleryEntry {
        UnifiedGalleryEntry(
            origin: .remote,
            sourceId: id,
            name: nombre,
            path: ruta,
            width: ancho,
            height: alto,
            mtime: mtime ?? addedAt ?? 0,
            size: peso,
            isVideo: video,
            isFavorite: favorito,
            isBlur18: blur18,
            category: tematica ?? categoria,
            remoteThumbnailURL: SaturnURLNormalizer.thumbnailURL(thumbsBaseURL: thumbsBaseURL, fileId: id)
        )
    }
}

public struct RemoteListResponse: Codable, Sendable, Equatable {
    public let items: [RemoteMediaItem]
    public let total: Int

    public init(items: [RemoteMediaItem], total: Int) {
        self.items = items
        self.total = total
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        items = try c.decodeIfPresent([RemoteMediaItem].self, forKey: .items) ?? []
        total = try c.decodeIfPresent(Int.self, forKey: .total) ?? items.count
    }
}

public struct RemoteActionResult: Codable, Sendable, Equatable {
    public let ok: Bool
    public let mensaje: String?

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? true
        mensaje = try c.decodeIfPresent(String.self, forKey: .mensaje)
    }
}

public struct RemoteRPCEnvelope<T: Decodable & Sendable>: Decodable, Sendable {
    public let ok: Bool
    public let result: T?
    public let error: String?
    public let authRequired: Bool
    public let mensaje: String?

    enum CodingKeys: String, CodingKey {
        case ok, result, error, mensaje
        case authRequired = "auth_required"
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        ok = try c.decodeIfPresent(Bool.self, forKey: .ok) ?? false
        result = try c.decodeIfPresent(T.self, forKey: .result)
        error = try c.decodeIfPresent(String.self, forKey: .error)
        authRequired = try c.decodeIfPresent(Bool.self, forKey: .authRequired) ?? false
        mensaje = try c.decodeIfPresent(String.self, forKey: .mensaje)
    }
}
