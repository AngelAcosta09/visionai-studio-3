import Foundation
import SaturnCore

/// Servidor Saturn guardado. La URL normalizada es su identidad.
public struct RemoteServerProfile: Identifiable, Sendable, Equatable, Codable {
    public var id: String { url }
    public var name: String
    public var url: String
    /// Token Bearer de la última sesión, para reconectar sin volver a teclear el PIN.
    public var token: String?
    /// Aceptar el certificado HTTPS autofirmado que genera Saturn en LAN/Tailscale.
    public var allowSelfSignedTLS: Bool

    public init(name: String, url: String, token: String? = nil, allowSelfSignedTLS: Bool = false) {
        self.name = name
        self.url = url
        self.token = token
        self.allowSelfSignedTLS = allowSelfSignedTLS
    }

    private enum CodingKeys: String, CodingKey {
        case name, url, token, allowSelfSignedTLS
        case baseURL, allowInsecureTLS // claves del formato anterior de `remote_servers.json`
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = try c.decode(String.self, forKey: .name)
        url = try c.decodeIfPresent(String.self, forKey: .url) ?? c.decode(String.self, forKey: .baseURL)
        token = try c.decodeIfPresent(String.self, forKey: .token)
        allowSelfSignedTLS = try c.decodeIfPresent(Bool.self, forKey: .allowSelfSignedTLS)
            ?? c.decodeIfPresent(Bool.self, forKey: .allowInsecureTLS) ?? false
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(name, forKey: .name)
        try c.encode(url, forKey: .url)
        try c.encodeIfPresent(token, forKey: .token)
        try c.encode(allowSelfSignedTLS, forKey: .allowSelfSignedTLS)
    }
}

public struct RemotePreferences: Codable, Sendable, Equatable {
    public var sourceMode: GallerySourceMode
    public var activeProfileURL: String?
    public var profiles: [RemoteServerProfile]

    public init(
        sourceMode: GallerySourceMode = .localOnly,
        activeProfileURL: String? = nil,
        profiles: [RemoteServerProfile] = []
    ) {
        self.sourceMode = sourceMode
        self.activeProfileURL = activeProfileURL
        self.profiles = profiles
    }

    public var activeProfile: RemoteServerProfile? {
        profiles.first { $0.url == activeProfileURL }
    }

    /// Inserta o actualiza sin duplicar la misma dirección y lo marca como activo.
    public mutating func upsertActive(_ profile: RemoteServerProfile) {
        profiles.removeAll { $0.url.lowercased() == profile.url.lowercased() }
        profiles.insert(profile, at: 0)
        activeProfileURL = profile.url
    }

    public mutating func remove(url: String) {
        profiles.removeAll { $0.url == url }
        if activeProfileURL == url { activeProfileURL = nil }
    }

    /// Tras cerrar sesión el servidor revoca el token: conservarlo solo produciría un 401.
    public mutating func closeSession(url: String) {
        if let i = profiles.firstIndex(where: { $0.url == url }) { profiles[i].token = nil }
        if activeProfileURL == url { activeProfileURL = nil }
    }
}

/// Persistencia atómica en `~/Library/Application Support/Saturn/remote_servers.json`
/// (permisos 0600: contiene tokens de sesión).
public struct RemoteServerProfileStore: Sendable {
    public let fileURL: URL

    public init(fileURL: URL? = nil) {
        self.fileURL = fileURL ?? URL.applicationSupportDirectory.appending(path: "Saturn/remote_servers.json")
    }

    /// `nil` si todavía no existe el archivo o no se puede leer.
    public func load() -> RemotePreferences? {
        guard let data = try? Data(contentsOf: fileURL) else { return nil }
        return try? JSONDecoder().decode(RemotePreferences.self, from: data)
    }

    public func save(_ preferences: RemotePreferences) throws {
        let fm = FileManager.default
        try fm.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try encoder.encode(preferences).write(to: fileURL, options: .atomic)
        try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: fileURL.path)
    }
}
