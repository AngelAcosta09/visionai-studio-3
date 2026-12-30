import Foundation
import SaturnCore

// Persistencia atómica de servidores Saturn guardados y del modo de origen de la galería
// (`Solo local` | `Local + Servidor` | `Solo servidor`).
// Vive junto al catálogo local y el sidecar de bookmarks en:
//   ~/Library/Application Support/Saturn/remote_servers.json

public struct RemotePreferencesSnapshot: Codable, Sendable, Equatable {
    public var version: Int = 1
    public var sourceMode: GallerySourceMode = .localOnly
    public var activeProfileID: UUID? = nil
    public var profiles: [SaturnServerProfile] = []

    public init(
        version: Int = 1,
        sourceMode: GallerySourceMode = .localOnly,
        activeProfileID: UUID? = nil,
        profiles: [SaturnServerProfile] = []
    ) {
        self.version = version
        self.sourceMode = sourceMode
        self.activeProfileID = activeProfileID
        self.profiles = profiles
    }

    public var activeProfile: SaturnServerProfile? {
        guard let activeProfileID else { return nil }
        return profiles.first { $0.id == activeProfileID }
    }
}

public struct RemoteServerProfileStore: Sendable {
    public let fileURL: URL

    public init(fileURL: URL? = nil) {
        self.fileURL = fileURL ?? Self.defaultFileURL
    }

    public static var defaultFileURL: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("Saturn/remote_servers.json")
    }

    public func load() -> RemotePreferencesSnapshot {
        guard FileManager.default.fileExists(atPath: fileURL.path),
              let data = try? Data(contentsOf: fileURL),
              let snapshot = try? JSONDecoder().decode(RemotePreferencesSnapshot.self, from: data)
        else {
            return RemotePreferencesSnapshot()
        }
        return snapshot
    }

    public func save(_ snapshot: RemotePreferencesSnapshot) throws {
        let dir = fileURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(snapshot)
        try data.write(to: fileURL, options: [.atomic])
    }

    /// Inserta o actualiza un perfil deduplicando por `baseURL` (case-insensitive).
    @discardableResult
    public func upsertProfile(_ profile: SaturnServerProfile, setActive: Bool = true) throws -> RemotePreferencesSnapshot {
        var snapshot = load()
        let key = profile.baseURL.lowercased()
        var saved = profile
        if let idx = snapshot.profiles.firstIndex(where: { $0.baseURL.lowercased() == key }) {
            saved.id = snapshot.profiles[idx].id
            snapshot.profiles[idx] = saved
        } else {
            snapshot.profiles.insert(saved, at: 0)
        }
        if setActive {
            snapshot.activeProfileID = saved.id
        }
        try save(snapshot)
        return snapshot
    }

    @discardableResult
    public func removeProfile(id: UUID) throws -> RemotePreferencesSnapshot {
        var snapshot = load()
        snapshot.profiles.removeAll { $0.id == id }
        if snapshot.activeProfileID == id {
            snapshot.activeProfileID = nil
        }
        try save(snapshot)
        return snapshot
    }

    @discardableResult
    public func setActiveProfile(id: UUID?) throws -> RemotePreferencesSnapshot {
        var snapshot = load()
        snapshot.activeProfileID = id
        try save(snapshot)
        return snapshot
    }

    @discardableResult
    public func setSourceMode(_ mode: GallerySourceMode) throws -> RemotePreferencesSnapshot {
        var snapshot = load()
        snapshot.sourceMode = mode
        try save(snapshot)
        return snapshot
    }
}
