import Foundation
import GRDB

// Hito M5 (§7): operaciones de catálogo para Álbumes, Personas (fusión, portada,
// «No pertenece», «No es persona», «Solo estas personas…»), Carpetas (actualización
// atómica de rutas/prefijos) y Papelera + ejecución real de deshacer (`Cmd+Z`) sobre
// la tabla `corrections` del DDL §4 (cero tablas ni columnas inventadas).

/// Resumen de álbum con portada y conteo real de archivos activos (`in_trash = 0`).
public struct AlbumSummaryRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String
    public var coverFileId: Int?
    public var createdAt: Double?
    public var coverPath: String?
    public var fileCount: Int

    enum CodingKeys: String, CodingKey {
        case id, name
        case coverFileId = "cover_file_id"
        case createdAt = "created_at"
        case coverPath = "cover_path"
        case fileCount = "file_count"
    }
}

/// Resumen enriquecido de persona con ruta de portada y conteo de rostros aceptados.
public struct PersonSummaryRow: Codable, FetchableRecord, Sendable, Equatable, Identifiable {
    public var id: Int
    public var name: String?
    public var createdAt: Double?
    public var coverFileId: Int?
    public var coverBBox: String?
    public var coverPath: String?
    public var acceptedFaceCount: Int
    public var totalFaceCount: Int

    enum CodingKeys: String, CodingKey {
        case id, name
        case createdAt = "created_at"
        case coverFileId = "cover_file_id"
        case coverBBox = "cover_bbox"
        case coverPath = "cover_path"
        case acceptedFaceCount = "accepted_face_count"
        case totalFaceCount = "total_face_count"
    }

    public var displayName: String {
        if let name, !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return name
        }
        return "Persona #\(id)"
    }
}

/// Resultado legible de aplicar `Cmd+Z` sobre la última entrada de `corrections`.
public struct UndoExecutionResult: Sendable, Equatable {
    public let kind: String
    public let summary: String

    public init(kind: String, summary: String) {
        self.kind = kind
        self.summary = summary
    }
}

// Payloads JSON internos serializados en `corrections.payload` (compatibles con §4).
private struct TrashMovePayload: Codable { let fileIds: [Int] }
private struct FavoriteTogglePayload: Codable { let fileId: Int; let previousFavorite: Int }
private struct PersonRenamePayload: Codable { let personId: Int; let previousName: String? }
private struct AlbumRenamePayload: Codable { let albumId: Int; let previousName: String }
private struct FaceChangePayload: Codable {
    let faceLinkId: Int
    let previousPersonId: Int?
    let previousState: String
}
private struct PersonMergePayload: Codable {
    let sourceName: String?
    let sourceCoverFileId: Int?
    let sourceCoverBBox: String?
    let targetPersonId: Int
    let movedFaceLinkIds: [Int]
}

extension CatalogDB {

    // MARK: - Álbumes (M5)

    public func listAlbumSummaries() throws -> [AlbumSummaryRow] {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                SELECT a.id, a.name, a.cover_file_id, a.created_at,
                       COALESCE(
                           f.path,
                           (SELECT f2.path FROM album_files af2
                            JOIN files f2 ON f2.id = af2.file_id
                            WHERE af2.album_id = a.id AND f2.in_trash = 0
                            ORDER BY f2.mtime DESC LIMIT 1)
                       ) AS cover_path,
                       (SELECT COUNT(*) FROM album_files af
                        JOIN files f3 ON f3.id = af.file_id
                        WHERE af.album_id = a.id AND f3.in_trash = 0) AS file_count
                FROM albums a
                LEFT JOIN files f ON f.id = a.cover_file_id
                ORDER BY a.name COLLATE NOCASE ASC
                """
            return try AlbumSummaryRow.fetchAll(db, sql: sql)
        }
    }

    public func renameAlbum(id: Int, to newName: String, recordUndo: Bool = true) throws {
        let trimmed = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let oldName = try Row.fetchOne(
                db, sql: "SELECT name FROM albums WHERE id = \(CatalogSQL.int(id))")?["name"] as String?
            try db.execute(
                sql: "UPDATE albums SET name = \(CatalogSQL.quote(trimmed)) WHERE id = \(CatalogSQL.int(id))")
            if recordUndo, let oldName, oldName != trimmed {
                try insertCorrectionInTx(
                    db, kind: "album_rename", fileId: nil, personId: nil,
                    payload: encodeJSON(AlbumRenamePayload(albumId: id, previousName: oldName)))
            }
        }
    }

    public func deleteAlbum(id: Int) throws {
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "DELETE FROM album_files WHERE album_id = \(CatalogSQL.int(id))")
            try db.execute(sql: "DELETE FROM albums WHERE id = \(CatalogSQL.int(id))")
        }
    }

    // MARK: - Personas y rostros (M5)

    public func listPersonSummaries(search: String? = nil) throws -> [PersonSummaryRow] {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let trimmed = search?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let whereSQL = trimmed.isEmpty
                ? "1 = 1"
                : "COALESCE(p.name, '') LIKE \(CatalogSQL.likeContains(trimmed)) ESCAPE '\\'"
            let sql = """
                SELECT p.id, p.name, p.created_at, p.cover_file_id, p.cover_bbox,
                       COALESCE(
                           cf.path,
                           (SELECT f2.path FROM face_links fl2
                            JOIN files f2 ON f2.id = fl2.file_id
                            WHERE fl2.person_id = p.id AND fl2.state != 'rejected' AND f2.in_trash = 0
                            ORDER BY f2.mtime DESC LIMIT 1)
                       ) AS cover_path,
                       (SELECT COUNT(*) FROM face_links fl
                        JOIN files fa ON fa.id = fl.file_id
                        WHERE fl.person_id = p.id AND fl.state = 'accepted' AND fa.in_trash = 0) AS accepted_face_count,
                       (SELECT COUNT(*) FROM face_links fl
                        JOIN files fa ON fa.id = fl.file_id
                        WHERE fl.person_id = p.id AND fl.state != 'rejected' AND fa.in_trash = 0) AS total_face_count
                FROM persons p
                LEFT JOIN files cf ON cf.id = p.cover_file_id
                WHERE \(whereSQL)
                ORDER BY accepted_face_count DESC, COALESCE(p.name, '') COLLATE NOCASE ASC, p.id ASC
                """
            return try PersonSummaryRow.fetchAll(db, sql: sql)
        }
    }

    public func setPersonCover(personId: Int, fileId: Int?, bboxJSON: String? = nil) throws {
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let bboxSQL = bboxJSON.map(CatalogSQL.quote) ?? "NULL"
            try db.execute(sql: """
                UPDATE persons SET cover_file_id = \(CatalogSQL.int(fileId)), cover_bbox = \(bboxSQL)
                WHERE id = \(CatalogSQL.int(personId))
                """)
        }
    }

    public func renamePersonWithUndo(id: Int, name: String?) throws {
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let oldName = try Row.fetchOne(
                db, sql: "SELECT name FROM persons WHERE id = \(CatalogSQL.int(id))")?["name"] as String?
            let nameSQL = name.map(CatalogSQL.quote) ?? "NULL"
            try db.execute(sql: "UPDATE persons SET name = \(nameSQL) WHERE id = \(CatalogSQL.int(id))")
            if oldName != name {
                try insertCorrectionInTx(
                    db, kind: "person_rename", fileId: nil, personId: id,
                    payload: encodeJSON(PersonRenamePayload(personId: id, previousName: oldName)))
            }
        }
    }

    /// Fusiona `sourceId` dentro de `targetId`, moviendo todos sus `face_links` y grabando
    /// una entrada reversible `"person_merge"` en `corrections` para `Cmd+Z` (§7 M5).
    public func mergePerson(sourceId: Int, into targetId: Int) throws {
        guard sourceId != targetId else { return }
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            guard let sourceRow = try Row.fetchOne(
                db, sql: "SELECT name, cover_file_id, cover_bbox FROM persons WHERE id = \(CatalogSQL.int(sourceId))"
            ) else { return }
            let movedIds = try Row.fetchAll(
                db, sql: "SELECT id FROM face_links WHERE person_id = \(CatalogSQL.int(sourceId))"
            ).compactMap { $0["id"] as Int? }

            if !movedIds.isEmpty {
                let idList = movedIds.map(String.init).joined(separator: ", ")
                try db.execute(
                    sql: "UPDATE face_links SET person_id = \(CatalogSQL.int(targetId)) WHERE id IN (\(idList))")
            }

            // Si el destino no tiene portada, hereda la de la persona fusionada.
            let targetCover = try Row.fetchOne(
                db, sql: "SELECT cover_file_id FROM persons WHERE id = \(CatalogSQL.int(targetId))"
            )?["cover_file_id"] as Int?
            let sourceCover = sourceRow["cover_file_id"] as Int?
            let sourceBBox = sourceRow["cover_bbox"] as String?
            if targetCover == nil, let sourceCover {
                let bboxSQL = sourceBBox.map(CatalogSQL.quote) ?? "NULL"
                try db.execute(sql: """
                    UPDATE persons SET cover_file_id = \(CatalogSQL.int(sourceCover)), cover_bbox = \(bboxSQL)
                    WHERE id = \(CatalogSQL.int(targetId))
                    """)
            }

            try db.execute(sql: "DELETE FROM persons WHERE id = \(CatalogSQL.int(sourceId))")

            let payload = PersonMergePayload(
                sourceName: sourceRow["name"] as String?,
                sourceCoverFileId: sourceCover,
                sourceCoverBBox: sourceBBox,
                targetPersonId: targetId,
                movedFaceLinkIds: movedIds)
            try insertCorrectionInTx(
                db, kind: "person_merge", fileId: nil, personId: targetId,
                payload: encodeJSON(payload))
        }
    }

    public func listFaceLinks(personId: Int) throws -> [FaceLinkRow] {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                SELECT fl.id, fl.file_id, fl.bbox, fl.time_ms, fl.person_id, fl.state, fl.created_at
                FROM face_links fl
                JOIN files f ON f.id = fl.file_id
                WHERE fl.person_id = \(CatalogSQL.int(personId))
                  AND fl.state != 'rejected'
                  AND f.in_trash = 0
                ORDER BY f.mtime DESC, fl.id ASC
                """
            return try FaceLinkRow.fetchAll(db, sql: sql)
        }
    }

    public func listFaceLinks(fileId: Int) throws -> [FaceLinkRow] {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                SELECT id, file_id, bbox, time_ms, person_id, state, created_at
                FROM face_links
                WHERE file_id = \(CatalogSQL.int(fileId)) AND state != 'rejected'
                ORDER BY time_ms ASC, id ASC
                """
            return try FaceLinkRow.fetchAll(db, sql: sql)
        }
    }

    /// Acción «No pertenece» (§7 M5): desvincula el rostro de la persona y registra undo.
    public func unassignFaceLink(id faceLinkId: Int) throws {
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            guard let row = try Row.fetchOne(
                db, sql: "SELECT file_id, person_id, state FROM face_links WHERE id = \(CatalogSQL.int(faceLinkId))"
            ) else { return }
            let fileId = row["file_id"] as Int?
            let prevPerson = row["person_id"] as Int?
            let prevState = (row["state"] as String?) ?? "auto"
            try db.execute(
                sql: "UPDATE face_links SET person_id = NULL, state = 'auto' WHERE id = \(CatalogSQL.int(faceLinkId))")
            try insertCorrectionInTx(
                db, kind: "face_unassign", fileId: fileId, personId: prevPerson,
                payload: encodeJSON(FaceChangePayload(
                    faceLinkId: faceLinkId, previousPersonId: prevPerson, previousState: prevState)))
        }
    }

    /// Acción «No es persona» (§7 M5): marca el rostro como `rejected` y registra undo.
    public func rejectFaceLink(id faceLinkId: Int) throws {
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            guard let row = try Row.fetchOne(
                db, sql: "SELECT file_id, person_id, state FROM face_links WHERE id = \(CatalogSQL.int(faceLinkId))"
            ) else { return }
            let fileId = row["file_id"] as Int?
            let prevPerson = row["person_id"] as Int?
            let prevState = (row["state"] as String?) ?? "auto"
            try db.execute(
                sql: "UPDATE face_links SET person_id = NULL, state = 'rejected' WHERE id = \(CatalogSQL.int(faceLinkId))")
            try insertCorrectionInTx(
                db, kind: "face_reject", fileId: fileId, personId: prevPerson,
                payload: encodeJSON(FaceChangePayload(
                    faceLinkId: faceLinkId, previousPersonId: prevPerson, previousState: prevState)))
        }
    }

    /// Filtro «Solo estas personas…» (§7 M5): devuelve únicamente archivos donde aparecen TODAS
    /// las personas indicadas (con `state = 'accepted'`) y NINGUNA otra persona aceptada fuera del conjunto.
    public func listarFilesOnlyPersons(
        personIds: [Int],
        includeTrashed: Bool = false,
        limit: Int? = nil
    ) throws -> [FileRow] {
        let unique = Array(Set(personIds)).sorted()
        guard !unique.isEmpty else { return [] }
        let idList = unique.map(String.init).joined(separator: ", ")
        let cols = FileRow.columns.map { "f.\($0)" }.joined(separator: ", ")
        let trashClause = includeTrashed ? "1 = 1" : "f.in_trash = 0"
        var sql = """
            SELECT \(cols) FROM files f
            WHERE \(trashClause)
              AND (SELECT COUNT(DISTINCT fl.person_id) FROM face_links fl
                   WHERE fl.file_id = f.id AND fl.state = 'accepted' AND fl.person_id IN (\(idList))) = \(unique.count)
              AND NOT EXISTS (
                   SELECT 1 FROM face_links fl2
                   WHERE fl2.file_id = f.id AND fl2.state = 'accepted'
                     AND fl2.person_id IS NOT NULL
                     AND fl2.person_id NOT IN (\(idList))
              )
            ORDER BY f.mtime DESC, f.id DESC
            """
        if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
        return try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return try FileRow.fetchAll(db, sql: sql)
        }
    }

    // MARK: - Carpetas en disco + SQLite (M5)

    public func registerUserFolder(path: String) throws {
        let normalized = URL(fileURLWithPath: path).standardizedFileURL.path
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: """
                INSERT OR IGNORE INTO user_folders(path, created_at)
                VALUES(\(CatalogSQL.quote(normalized)), \(Date().timeIntervalSince1970))
                """)
        }
    }

    public func listUserFolders() throws -> [String] {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return try Row.fetchAll(db, sql: "SELECT path FROM user_folders ORDER BY path ASC")
                .compactMap { $0["path"] as String? }
        }
    }

    /// Lista archivos bajo `dirPath` (exacto o incluyendo subcarpetas).
    public func listarInFolder(
        dirPath: String,
        includeSubfolders: Bool = false,
        sort: GallerySort = .recent,
        limit: Int? = nil
    ) throws -> [FileRow] {
        let normalized = URL(fileURLWithPath: dirPath).standardizedFileURL.path
        let cols = FileRow.columns.map { "f.\($0)" }.joined(separator: ", ")
        let dirPredicate: String
        if includeSubfolders {
            let prefixLike = CatalogSQL.quote(
                normalized
                    .replacingOccurrences(of: "\\", with: "\\\\")
                    .replacingOccurrences(of: "%", with: "\\%")
                    .replacingOccurrences(of: "_", with: "\\_") + "/%")
            dirPredicate = "(f.dir_path = \(CatalogSQL.quote(normalized)) OR f.dir_path LIKE \(prefixLike) ESCAPE '\\')"
        } else {
            dirPredicate = "f.dir_path = \(CatalogSQL.quote(normalized))"
        }
        let joins = sort.needsTematicaJoin
            ? "LEFT JOIN file_tematica_override o ON o.file_id = f.id LEFT JOIN custom_tematicas t ON t.name = o.tematica"
            : ""
        var sql = "SELECT \(cols) FROM files f \(joins) WHERE f.in_trash = 0 AND \(dirPredicate) ORDER BY \(sort.orderSQL)"
        if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
        return try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return try FileRow.fetchAll(db, sql: sql)
        }
    }

    /// Actualiza atómicamente `files.path` + `files.dir_path` (disparando el trigger FTS5 `files_fts_au`),
    /// `linked_folders` y `user_folders` tras renombrar o mover una carpeta en disco (§7 M5).
    @discardableResult
    public func updatePathsAfterFolderMoveOrRename(from oldFolderPath: String, to newFolderPath: String) throws -> Int {
        let oldNorm = URL(fileURLWithPath: oldFolderPath).standardizedFileURL.path
        let newNorm = URL(fileURLWithPath: newFolderPath).standardizedFileURL.path
        guard oldNorm != newNorm else { return 0 }

        facetBox.bumpGeneration()
        return try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let prefix = oldNorm + "/"
            let escapedLike = CatalogSQL.quote(
                prefix
                    .replacingOccurrences(of: "\\", with: "\\\\")
                    .replacingOccurrences(of: "%", with: "\\%")
                    .replacingOccurrences(of: "_", with: "\\_") + "%")
            let rows = try Row.fetchAll(
                db,
                sql: "SELECT id, path, dir_path FROM files WHERE path LIKE \(escapedLike) ESCAPE '\\'")
            for row in rows {
                guard let id = row["id"] as Int?, let oldPath = row["path"] as String? else { continue }
                let suffix = String(oldPath.dropFirst(oldNorm.count))
                let updatedPath = newNorm + suffix
                let updatedDir = URL(fileURLWithPath: updatedPath).deletingLastPathComponent().path
                try db.execute(sql: """
                    UPDATE files SET path = \(CatalogSQL.quote(updatedPath)), dir_path = \(CatalogSQL.quote(updatedDir))
                    WHERE id = \(CatalogSQL.int(id))
                    """)
            }

            // Actualizar referencias exactas o descendientes en `linked_folders` y `user_folders`.
            for table in ["linked_folders", "user_folders"] {
                let folderRows = try Row.fetchAll(
                    db,
                    sql: "SELECT path FROM \(table) WHERE path = \(CatalogSQL.quote(oldNorm)) OR path LIKE \(escapedLike) ESCAPE '\\'")
                for frow in folderRows {
                    guard let p = frow["path"] as String? else { continue }
                    let updated = newNorm + String(p.dropFirst(oldNorm.count))
                    try db.execute(
                        sql: "UPDATE OR REPLACE \(table) SET path = \(CatalogSQL.quote(updated)) WHERE path = \(CatalogSQL.quote(p))")
                }
            }
            return rows.count
        }
    }

    /// Actualiza la ubicación de un único archivo en `files` tras moverlo en disco (§7 M5).
    public func updateFileLocation(oldPath: String, newPath: String) throws {
        let oldNorm = URL(fileURLWithPath: oldPath).standardizedFileURL.path
        let newNorm = URL(fileURLWithPath: newPath).standardizedFileURL.path
        let newDir = URL(fileURLWithPath: newNorm).deletingLastPathComponent().path
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: """
                UPDATE files SET path = \(CatalogSQL.quote(newNorm)), dir_path = \(CatalogSQL.quote(newDir))
                WHERE path = \(CatalogSQL.quote(oldNorm))
                """)
        }
    }

    // MARK: - Papelera y Deshacer real (Cmd+Z, §7 M5)

    public func setFavoriteWithUndo(fileId: Int, favorite: Bool) throws {
        facetBox.bumpGeneration()
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let prev = (try Row.fetchOne(
                db, sql: "SELECT favorite FROM files WHERE id = \(CatalogSQL.int(fileId))")?["favorite"] as Int?) ?? 0
            let next = favorite ? 1 : 0
            guard prev != next else { return }
            try db.execute(sql: "UPDATE files SET favorite = \(next) WHERE id = \(CatalogSQL.int(fileId))")
            try insertCorrectionInTx(
                db, kind: "favorite_toggle", fileId: fileId, personId: nil,
                payload: encodeJSON(FavoriteTogglePayload(fileId: fileId, previousFavorite: prev)))
        }
    }

    public func moveToTrashWithUndo(ids: [Int]) throws {
        guard !ids.isEmpty else { return }
        try moveToTrash(ids: ids)
        _ = try recordCorrection(
            kind: "trash_move", fileId: ids.first, personId: nil,
            payloadJSON: encodeJSON(TrashMovePayload(fileIds: ids)))
    }

    /// Lista todos los archivos actualmente en la papelera ordenados por `trash_at DESC`.
    public func listTrashedFiles(limit: Int? = nil) throws -> [FileRow] {
        let cols = FileRow.columns.map { "f.\($0)" }.joined(separator: ", ")
        var sql = "SELECT \(cols) FROM files f WHERE f.in_trash = 1 ORDER BY f.trash_at DESC, f.id DESC"
        if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
        return try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return try FileRow.fetchAll(db, sql: sql)
        }
    }

    /// Extrae la última entrada de `corrections` y aplica la operación inversa real en `catalog.db` (§7 M5).
    public func applyUndoLastCorrection() throws -> UndoExecutionResult? {
        guard let entry = try undoLastCorrection() else { return nil }

        switch entry.kind {
        case "trash_move":
            if let payload = decodeJSON(TrashMovePayload.self, from: entry.payload), !payload.fileIds.isEmpty {
                try restoreFromTrash(ids: payload.fileIds)
                return UndoExecutionResult(
                    kind: entry.kind,
                    summary: "Restaurados \(payload.fileIds.count) archivo(s) de la papelera")
            }
            if let fid = entry.fileId {
                try restoreFromTrash(ids: [fid])
                return UndoExecutionResult(kind: entry.kind, summary: "Archivo restaurado de la papelera")
            }

        case "favorite_toggle":
            if let payload = decodeJSON(FavoriteTogglePayload.self, from: entry.payload) {
                try setFavorite(fileId: payload.fileId, favorite: payload.previousFavorite == 1)
                return UndoExecutionResult(kind: entry.kind, summary: "Estado de favorito restaurado")
            }

        case "person_rename":
            if let payload = decodeJSON(PersonRenamePayload.self, from: entry.payload) {
                try renamePerson(id: payload.personId, name: payload.previousName)
                return UndoExecutionResult(kind: entry.kind, summary: "Nombre de persona restaurado")
            }

        case "album_rename":
            if let payload = decodeJSON(AlbumRenamePayload.self, from: entry.payload) {
                try renameAlbum(id: payload.albumId, to: payload.previousName, recordUndo: false)
                return UndoExecutionResult(kind: entry.kind, summary: "Nombre de álbum restaurado")
            }

        case "face_unassign", "face_reject":
            if let payload = decodeJSON(FaceChangePayload.self, from: entry.payload) {
                facetBox.bumpGeneration()
                try queue.write { db in
                    try CatalogDB.applyConnectionPragmas(db, tier: tier)
                    try db.execute(sql: """
                        UPDATE face_links
                        SET person_id = \(CatalogSQL.int(payload.previousPersonId)),
                            state = \(CatalogSQL.quote(payload.previousState))
                        WHERE id = \(CatalogSQL.int(payload.faceLinkId))
                        """)
                }
                return UndoExecutionResult(kind: entry.kind, summary: "Asignación de rostro restaurada")
            }

        case "person_merge":
            if let payload = decodeJSON(PersonMergePayload.self, from: entry.payload) {
                facetBox.bumpGeneration()
                try queue.write { db in
                    try CatalogDB.applyConnectionPragmas(db, tier: tier)
                    let nameSQL = payload.sourceName.map(CatalogSQL.quote) ?? "NULL"
                    let bboxSQL = payload.sourceCoverBBox.map(CatalogSQL.quote) ?? "NULL"
                    try db.execute(sql: """
                        INSERT INTO persons(name, created_at, cover_file_id, cover_bbox)
                        VALUES(\(nameSQL), \(Date().timeIntervalSince1970),
                               \(CatalogSQL.int(payload.sourceCoverFileId)), \(bboxSQL))
                        """)
                    let restoredPersonId = Int(db.lastInsertedRowID)
                    if !payload.movedFaceLinkIds.isEmpty {
                        let idList = payload.movedFaceLinkIds.map(String.init).joined(separator: ", ")
                        try db.execute(sql: """
                            UPDATE face_links SET person_id = \(CatalogSQL.int(restoredPersonId))
                            WHERE id IN (\(idList))
                            """)
                    }
                }
                return UndoExecutionResult(kind: entry.kind, summary: "Fusión de personas deshecha")
            }

        default:
            return UndoExecutionResult(kind: entry.kind, summary: "Corrección «\(entry.kind)» revertida")
        }

        return UndoExecutionResult(kind: entry.kind, summary: "Último cambio revertido")
    }

    // MARK: - Helpers JSON / tx

    private func insertCorrectionInTx(
        _ db: Database, kind: String, fileId: Int?, personId: Int?, payload: String?
    ) throws {
        let payloadSQL = payload.map(CatalogSQL.quote) ?? "NULL"
        try db.execute(sql: """
            INSERT INTO corrections(kind, file_id, person_id, payload, created_at)
            VALUES(\(CatalogSQL.quote(kind)), \(CatalogSQL.int(fileId)), \(CatalogSQL.int(personId)),
                   \(payloadSQL), \(Date().timeIntervalSince1970))
            """)
    }

    private func encodeJSON<T: Encodable>(_ value: T) -> String? {
        guard let data = try? JSONEncoder().encode(value) else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private func decodeJSON<T: Decodable>(_ type: T.Type, from text: String?) -> T? {
        guard let text, let data = text.data(using: .utf8) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }
}
