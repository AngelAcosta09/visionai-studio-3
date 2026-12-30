import CoreGraphics
import Foundation

// Origen de la galería y fusión unificada (Local / Local + Servidor / Solo servidor).
// Vive en SaturnCore (solo Foundation + CoreGraphics, sin AppKit ni GRDB) para que tanto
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

    public var shortLabel: String {
        switch self {
        case .localOnly: return "Local"
        case .localAndServer: return "Local + Servidor"
        case .serverOnly: return "Servidor"
        }
    }

    public var systemImage: String {
        switch self {
        case .localOnly: return "laptopcomputer"
        case .localAndServer: return "square.stack.3d.up"
        case .serverOnly: return "server.rack"
        }
    }

    /// Indica si este modo debe consultar la biblioteca local del Mac.
    public var includesLocal: Bool {
        self == .localOnly || self == .localAndServer
    }

    /// Indica si este modo debe consultar el servidor Saturn conectado.
    public var includesServer: Bool {
        self == .localAndServer || self == .serverOnly
    }
}

/// Procedencia real de un elemento en la galería unificada.
public enum MediaOrigin: String, Sendable, Equatable, Hashable, Codable {
    case local
    case remote
}

/// Orden compartido para vistas locales, remotas y combinadas.
public enum UnifiedGallerySort: String, Sendable, CaseIterable, Hashable, Identifiable, Codable {
    case recent
    case old
    case name
    case size

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .recent: return "Recientes"
        case .old: return "Antiguas"
        case .name: return "Nombre"
        case .size: return "Mayor peso"
        }
    }

    /// Clave `orden` esperada por `Api.listar` del servidor Saturn (`src/visionai/gui_web/api.py`).
    public var serverOrderKey: String {
        switch self {
        case .recent: return "recientes"
        case .old: return "antiguas"
        case .name: return "nombre"
        case .size: return "peso"
        }
    }
}

/// Elemento unificado listo para pintarse en la galería virtualizada sin colisiones de ID
/// entre el catálogo SQLite local del Mac y el del servidor remoto.
public struct UnifiedGalleryEntry: Identifiable, Sendable, Equatable, Hashable {
    /// Identificador único con espacio de nombres: `"local:<id>"` o `"remote:<id>"`.
    public let id: String
    public let origin: MediaOrigin
    /// Identificador numérico `files.id` dentro de su catálogo de origen.
    public let sourceId: Int
    public let name: String
    public let path: String
    public let width: Int?
    public let height: Int?
    public let mtime: Double
    public let size: Int
    public let isVideo: Bool
    public let isFavorite: Bool
    public let isBlur18: Bool
    public let category: String?
    /// URL directa de miniatura para elementos remotos (`<thumbs_base><id>`).
    public let remoteThumbnailURL: URL?

    public init(
        origin: MediaOrigin,
        sourceId: Int,
        name: String,
        path: String,
        width: Int? = nil,
        height: Int? = nil,
        mtime: Double = 0,
        size: Int = 0,
        isVideo: Bool = false,
        isFavorite: Bool = false,
        isBlur18: Bool = false,
        category: String? = nil,
        remoteThumbnailURL: URL? = nil
    ) {
        self.id = Self.makeID(origin: origin, sourceId: sourceId)
        self.origin = origin
        self.sourceId = sourceId
        self.name = name
        self.path = path
        self.width = width
        self.height = height
        self.mtime = mtime
        self.size = size
        self.isVideo = isVideo
        self.isFavorite = isFavorite
        self.isBlur18 = isBlur18
        self.category = category
        self.remoteThumbnailURL = remoteThumbnailURL
    }

    public static func makeID(origin: MediaOrigin, sourceId: Int) -> String {
        switch origin {
        case .local: return "local:\(sourceId)"
        case .remote: return "remote:\(sourceId)"
        }
    }

    /// Relación alto/ancho acotada para `MasonryPlanner` (evita saltos o huecos por panoramas extremos).
    public var aspect: CGFloat {
        if let width, let height, width > 0, height > 0 {
            let ratio = CGFloat(height) / CGFloat(width)
            return min(max(ratio, 0.35), 2.6)
        }
        return isVideo ? (9.0 / 16.0) : 0.75
    }
}

/// Fusión pura y determinista de listas locales y remotas según `GallerySourceMode` y filtros.
public enum UnifiedGalleryMerger {
    public static func merge(
        local: [UnifiedGalleryEntry],
        remote: [UnifiedGalleryEntry],
        mode: GallerySourceMode,
        sort: UnifiedGallerySort = .recent,
        query: String = "",
        onlyFavorites: Bool = false,
        mediaType: Int? = nil
    ) -> [UnifiedGalleryEntry] {
        var combined: [UnifiedGalleryEntry]
        switch mode {
        case .localOnly:
            combined = local
        case .serverOnly:
            combined = remote
        case .localAndServer:
            combined = []
            combined.reserveCapacity(local.count + remote.count)
            combined.append(contentsOf: local)
            combined.append(contentsOf: remote)
        }

        let needle = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if onlyFavorites || mediaType != nil || !needle.isEmpty {
            combined = combined.filter { entry in
                if onlyFavorites && !entry.isFavorite { return false }
                if let mediaType {
                    let wantVideo = (mediaType == 1)
                    if entry.isVideo != wantVideo { return false }
                }
                if !needle.isEmpty {
                    let matchName = entry.name.localizedCaseInsensitiveContains(needle)
                    let matchPath = entry.path.localizedCaseInsensitiveContains(needle)
                    let matchCat = entry.category?.localizedCaseInsensitiveContains(needle) ?? false
                    if !matchName && !matchPath && !matchCat { return false }
                }
                return true
            }
        }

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
            if lhs.origin != rhs.origin {
                return lhs.origin == .local
            }
            return lhs.sourceId > rhs.sourceId
        }

        return combined
    }
}
