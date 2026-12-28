import Foundation
import GRDB

// Hito M1 (§7): structs que reflejan EXACTAMENTE las tablas del DDL §4.
// Decodificación vía `Codable + FetchableRecord` de GRDB (mapeo explícito con CodingKeys a
// los nombres de columna literales del contrato). Solo Foundation + GRDB; structs Sendable
// (§8.5: viajan ligeros al @MainActor, nunca se consulta la BD desde él).

// MARK: - files

public struct FileRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var path: String
    public var hash: String?
    public var width: Int?
    public var height: Int?
    public var mtime: Double?
    public var addedAt: Double?
    public var isVideo: Int      // NOT NULL DEFAULT 0 (§4)
    public var inTrash: Int      // NOT NULL DEFAULT 0 (§4)
    public var trashAt: Double?
    public var favorite: Int     // NOT NULL DEFAULT 0 (§4)
    public var size: Int?
    public var duration: Double?
    public var trashMtimeNs: Int?
    public var trashSize: Int?
    public var trashHash: String?
    public var dirPath: String?

    enum CodingKeys: String, CodingKey {
        case id, path, hash, width, height, mtime
        case addedAt = "added_at"
        case isVideo = "is_video"
        case inTrash = "in_trash"
        case trashAt = "trash_at"
        case favorite, size, duration
        case trashMtimeNs = "trash_mtime_ns"
        case trashSize = "trash_size"
        case trashHash = "trash_hash"
        case dirPath = "dir_path"
    }

    /// Lista de columnas del DDL §4 (orden literal) para SELECTs con alias.
    static var columns: [String] {
        ["id", "path", "hash", "width", "height", "mtime", "added_at", "is_video",
         "in_trash", "trash_at", "favorite", "size", "duration", "trash_mtime_ns",
         "trash_size", "trash_hash", "dir_path"]
    }
}

/// Datos de entrada del escáner para alta/actualización de `files` (§7 M2 los poblará).
public struct FileDraft: Sendable, Equatable {
    public var path: String
    public var hash: String?
    public var width: Int?
    public var height: Int?
    public var mtime: Double?
    public var isVideo: Int = 0
    public var size: Int?
    public var duration: Double?
    public var dirPath: String?

    public init(
        path: String, hash: String? = nil, width: Int? = nil, height: Int? = nil,
        mtime: Double? = nil, isVideo: Int = 0, size: Int? = nil, duration: Double? = nil,
        dirPath: String? = nil
    ) {
        self.path = path; self.hash = hash; self.width = width; self.height = height
        self.mtime = mtime; self.isVideo = isVideo; self.size = size
        self.duration = duration; self.dirPath = dirPath
    }
}

// MARK: - álbumes

public struct AlbumRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String          // NOT NULL UNIQUE (§4)
    public var coverFileId: Int?
    public var createdAt: Double?

    enum CodingKeys: String, CodingKey {
        case id, name
        case coverFileId = "cover_file_id"
        case createdAt = "created_at"
    }
}

/// Proyección de consulta para listados (incluye la ruta de portada resuelta por JOIN;
/// `cover_path` NO es columna del DDL §4, es un alias de SELECT).
public struct AlbumListRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String
    public var coverFileId: Int?
    public var createdAt: Double?
    public var coverPath: String?

    enum CodingKeys: String, CodingKey {
        case id, name
        case coverFileId = "cover_file_id"
        case createdAt = "created_at"
        case coverPath = "cover_path"
    }
}

// MARK: - personas y rostros

public struct PersonRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String?
    public var createdAt: Double?
    public var coverFileId: Int?
    public var coverBBox: String? // JSON "[x1,y1,x2,y2]" en píxeles (§4)

    enum CodingKeys: String, CodingKey {
        case id, name
        case createdAt = "created_at"
        case coverFileId = "cover_file_id"
        case coverBBox = "cover_bbox"
    }
}

/// Proyección de consulta con el conteo de rostros aceptados (alias calculado).
public struct PersonListRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String?
    public var createdAt: Double?
    public var coverFileId: Int?
    public var acceptedFaceCount: Int

    enum CodingKeys: String, CodingKey {
        case id, name
        case createdAt = "created_at"
        case coverFileId = "cover_file_id"
        case acceptedFaceCount = "accepted_face_count"
    }
}

public struct FaceLinkRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var fileId: Int             // NOT NULL REFERENCES files(id) (§4)
    public var bbox: String            // JSON "[x1,y1,x2,y2]" NOT NULL (§4)
    public var timeMs: Int             // -1 fotos; >= 0 ms fotogramas de vídeo (DEFAULT -1 §4)
    public var personId: Int?
    public var state: String           // 'auto' | 'accepted' | 'rejected' (DEFAULT 'auto' §4)
    public var createdAt: Double?

    enum CodingKeys: String, CodingKey {
        case id, bbox, state
        case fileId = "file_id"
        case timeMs = "time_ms"
        case personId = "person_id"
        case createdAt = "created_at"
    }
}

// MARK: - temáticas

public struct TematicaRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String // NOT NULL UNIQUE (§4)
    public var createdAt: Double?

    enum CodingKeys: String, CodingKey {
        case id, name
        case createdAt = "created_at"
    }
}

// MARK: - carpetas vinculadas (M5 las usará; el tipo vive aquí por cercanía al DDL)

public struct LinkedFolderRow: Codable, FetchableRecord, Sendable, Equatable {
    public var path: String // PRIMARY KEY (§4)
    public var addedAt: Double

    enum CodingKeys: String, CodingKey {
        case path
        case addedAt = "added_at"
    }
}

// MARK: - filtros y orden de `listar` (§7 M1)

public enum GallerySort: String, Sendable, CaseIterable {
    case recent   // mtime DESC (reciente primero)
    case old      // mtime ASC (antigua primero)
    case name     // path COLLATE NOCASE ASC
    case size     // peso DESC
    case tematica // temática personalizada (override); el DDL no fija orden canónico → se usa
                  // COALESCE(temática) ASC y, como desempate estable, reciente (§7 lista el orden).

    var orderSQL: String {
        switch self {
        case .recent:   return "f.mtime DESC, f.id DESC"
        case .old:      return "f.mtime ASC, f.id ASC"
        case .name:     return "f.path COLLATE NOCASE ASC, f.id ASC"
        case .size:     return "f.size DESC, f.id DESC"
        case .tematica: return "COALESCE(t.name, o.tematica) IS NULL, COALESCE(t.name, o.tematica) ASC, f.mtime DESC, f.id DESC"
        }
    }

    /// El orden por temática necesita los JOIN de override/custom_tematicas (los añade CatalogQueries).
    var needsTematicaJoin: Bool { self == .tematica }
}

public struct GalleryFilter: Sendable, Equatable {
    public var includeTrashed: Bool = false
    public var onlyFavorites: Bool = false
    /// nil = todos; 0 fotos / 1 vídeos (columna `is_video` del DDL §4).
    public var mediaType: Int? = nil
    /// Categoría del análisis (`analyses.category`) o nil.
    public var category: String? = nil
    /// Filtra por álbum concreto (unión `album_files`).
    public var albumId: Int? = nil
    /// Solo rostros aceptados de esta persona (`face_links.state = 'accepted'`).
    public var personId: Int? = nil

    public init() {}

    /// Fragmentos WHERE sobre el alias `f` (tabla files). Los valores se interpolan SIEMPRE vía
    /// `CatalogSQL.quote/int` (escape SQLite completo; los enteros no admiten escapado posible):
    /// no hay parámetros ligados porque la API exacta de GRDB 7 para ellos no es verificable sin
    /// compilador en este equipo.
    func whereClauses() -> [String] {
        var clauses = [includeTrashed ? "1 = 1" : "f.in_trash = 0"]
        if onlyFavorites { clauses.append("f.favorite = 1") }
        if let mediaType { clauses.append("f.is_video = \(mediaType == 1 ? 1 : 0)") }
        if let category, !category.isEmpty {
            clauses.append("EXISTS (SELECT 1 FROM analyses a WHERE a.file_id = f.id AND a.category = \(CatalogSQL.quote(category)))")
        }
        if let albumId {
            clauses.append("EXISTS (SELECT 1 FROM album_files af WHERE af.file_id = f.id AND af.album_id = \(CatalogSQL.int(albumId)))")
        }
        if let personId {
            clauses.append("""
                EXISTS (SELECT 1 FROM face_links fl \
                        WHERE fl.file_id = f.id AND fl.person_id = \(CatalogSQL.int(personId)) \
                        AND fl.state = 'accepted')
                """)
        }
        return clauses
    }
}

// MARK: - helpers SQL seguros (interpolación controlada)

public enum CatalogSQL {
    /// Entero sin escapado posible.
    public static func int(_ v: Int?) -> String { v.map(String.init) ?? "NULL" }

    /// Literal de texto entre comillas simples doblando las comillas internas (escape completo
    /// en SQLite; no existen secuencias backslash).
    public static func quote(_ s: String) -> String {
        "'" + s.replacingOccurrences(of: "'", with: "''") + "'"
    }

    /// Escapa los metacaracteres de LIKE (`\`, `%` y `_`) con backslash; el SQL que use el
    /// resultado debe declarar `ESCAPE '\'`.
    private static func escapeLike(_ s: String) -> String {
        s.replacingOccurrences(of: "\\", with: "\\\\")
         .replacingOccurrences(of: "%", with: "\\%")
         .replacingOccurrences(of: "_", with: "\\_")
    }

    /// Literal LIKE que casa exactamente el texto `s`: metacaracteres escapados y sin comodines
    /// envolventes (coincidencia literal).
    public static func likeLiteral(_ s: String) -> String {
        quote(escapeLike(s))
    }

    /// Patrón LIKE de substring `%texto%`: los metacaracteres de `s` quedan escapados y solo los
    /// `%` envolventes son comodines reales — un `%` dentro del texto se busca literalmente.
    public static func likeContains(_ s: String) -> String {
        quote("%" + escapeLike(s) + "%")
    }

    /// Término MATCH para FTS5 con tokenizer trigram (§4): búsqueda por substring entre
    /// comillas dobles (internas duplicadas). nil si el texto útil mide < 3 caracteres:
    /// el índice trigram no puede resolverlos y CatalogQueries cae a LIKE.
    public static func ftsMatchTerm(_ query: String) -> String? {
        let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.count >= 3 else { return nil }
        let escaped = trimmed.replacingOccurrences(of: "\"", with: "\"\"")
        return "\"\(escaped)\""
    }
}