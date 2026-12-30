import Foundation

// Origen de la galería y fusión unificada (Local / Local + Servidor / Solo servidor).
// Vive en SaturnCore (solo Foundation, sin AppKit ni GRDB) para que tanto
// SaturnRemote como SaturnApp y SaturnTestRunner compartan exactamente el mismo contrato.

/// Modo de origen de la galería en SaturnMac.
public enum GallerySourceMode: String, Sendable, CaseIterable, Hashable, Identifiable, Codable {
    /// Muestra únicamente la biblioteca local del Mac.
    case localOnly
    /// Muestra la galería unificada combinando los archivos locales del Mac y los del servidor Saturn.
    case localAndServer
    /// Muestra únicamente la galería del servidor Saturn remoto conectado.
    case serverOnly

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .localOnly: return "Solo local"
        case .localAndServer: return "Local + Servidor"
        case .serverOnly: return "Solo servidor"
        }
    }

    public var systemImage: String {
        switch self {
        case .localOnly: return "laptopcomputer"
        case .localAndServer: return "square.stack.3d.up"
        case .serverOnly: return "server.rack"
        }
    }

    /// Indica si este modo debe consultar el servidor Saturn conectado.
    public var includesServer: Bool {
        self == .localAndServer || self == .serverOnly
    }
}

/// Procedencia real de un elemento en la galería unificada.
///
/// El origen viaja en el ID (`file-<id>` / `remote-<id>`), el mismo esquema que usan la galería
/// y el visor, para que dos catálogos con el mismo `files.id` nunca colisionen.
public enum MediaOrigin: String, Sendable, Equatable, Hashable, Codable {
    case local
    case remote

    public func itemID(_ sourceId: Int) -> String {
        switch self {
        case .local: return "file-\(sourceId)"
        case .remote: return "remote-\(sourceId)"
        }
    }

    public static func isRemote(itemID: String) -> Bool { itemID.hasPrefix("remote-") }
}

/// Orden de la galería combinada (el servidor no expone temática al fusionar).
public enum UnifiedGallerySort: String, Sendable, CaseIterable, Hashable {
    case recent
    case old
    case name
    case size
}

/// Elemento mínimo para fusionar el catálogo local y el del servidor.
public struct UnifiedGalleryEntry: Identifiable, Sendable, Equatable {
    public let id: String
    public let origin: MediaOrigin
    public let sourceId: Int
    public let name: String
    public let path: String
    public let mtime: Double
    public let size: Int
    public let isVideo: Bool
    public let isFavorite: Bool

    public init(
        origin: MediaOrigin, sourceId: Int, name: String, path: String,
        mtime: Double = 0, size: Int = 0, isVideo: Bool = false, isFavorite: Bool = false
    ) {
        self.id = origin.itemID(sourceId)
        self.origin = origin
        self.sourceId = sourceId
        self.name = name
        self.path = path
        self.mtime = mtime
        self.size = size
        self.isVideo = isVideo
        self.isFavorite = isFavorite
    }
}

/// Fusión pura y determinista de la biblioteca local con la del servidor.
public enum UnifiedGalleryMerger {
    /// Los filtros se aplican solo a `local`: `remote` ya llega filtrado por el servidor, que además
    /// busca por persona, etiqueta y temática (volver a filtrarlo por nombre perdería resultados).
    public static func merge(
        local: [UnifiedGalleryEntry],
        remote: [UnifiedGalleryEntry],
        sort: UnifiedGallerySort = .recent,
        query: String = "",
        onlyFavorites: Bool = false,
        onlyVideos: Bool? = nil
    ) -> [UnifiedGalleryEntry] {
        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        var combined = local.filter { entry in
            if onlyFavorites && !entry.isFavorite { return false }
            if let onlyVideos, entry.isVideo != onlyVideos { return false }
            return needle.isEmpty || entry.path.localizedCaseInsensitiveContains(needle)
        }
        combined.append(contentsOf: remote)
        combined.sort { lhs, rhs in
            switch sort {
            case .recent:
                if lhs.mtime != rhs.mtime { return lhs.mtime > rhs.mtime }
            case .old:
                if lhs.mtime != rhs.mtime { return lhs.mtime < rhs.mtime }
            case .name:
                let cmp = lhs.name.localizedCaseInsensitiveCompare(rhs.name)
                if cmp != .orderedSame { return cmp == .orderedAscending }
            case .size:
                if lhs.size != rhs.size { return lhs.size > rhs.size }
            }
            if lhs.origin != rhs.origin { return lhs.origin == .local }
            return lhs.sourceId > rhs.sourceId
        }
        return combined
    }
}
