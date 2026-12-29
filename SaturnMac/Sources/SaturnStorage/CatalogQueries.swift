import Foundation
import GRDB

// Hito M1 (§7): consultas del catálogo — CRUD de archivos/álbumes/personas/temáticas,
// listado paginado con filtros y órdenes, facetas cacheadas por `PRAGMA data_version`
// y búsqueda FTS5 trigram (tabla/trigger del DDL §4: tokenizado 'trigram', NO unicode61).
//
// Trampa §8.5: todo esto es síncrono y debe invocarse en segundo plano (nunca @MainActor);
// la UI recibe solo structs Sendable ligeros.

extension CatalogDB {

    // MARK: - CRUD de archivos (`files`)

    /// Alta simple; devuelve el id inserted. No toca flags de usuario (favorite/in_trash).
    @discardableResult
    public func insertFile(_ draft: FileDraft) throws -> Int {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                INSERT INTO files(path, hash, width, height, mtime, added_at, is_video, size, duration, dir_path)
                VALUES(\(CatalogSQL.quote(draft.path)), \(optString(draft.hash)), \(optInt(draft.width)), \
                        \(optInt(draft.height)), \(optDouble(draft.mtime)), \(nowLiteral()), \(draft.isVideo == 1 ? 1 : 0), \
                        \(optInt(draft.size)), \(optDouble(draft.duration)), \(optString(draft.dirPath)))
                """
            try db.execute(sql: sql)
            return Int(db.lastInsertedRowID)
        }
    }

    /// Upsert del escáner (§7 M2): refresca SOLO metadatos técnicos en conflicto de ruta.
    /// Los flags de usuario (favorite, in_trash y snapshots de papelera) se preservan:
    /// un re-escaneo nunca debe "des-marcar" estado del catálogo. `added_at` solo se fija al insertar.
    @discardableResult
    public func upsertFile(_ draft: FileDraft) throws -> Int {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                INSERT INTO files(path, hash, width, height, mtime, added_at, is_video, size, duration, dir_path)
                VALUES(\(CatalogSQL.quote(draft.path)), \(optString(draft.hash)), \(optInt(draft.width)), \
                        \(optInt(draft.height)), \(optDouble(draft.mtime)), \(nowLiteral()), \(draft.isVideo == 1 ? 1 : 0), \
                        \(optInt(draft.size)), \(optDouble(draft.duration)), \(optString(draft.dirPath)))
                ON CONFLICT(path) DO UPDATE SET
                    hash = excluded.hash, width = excluded.width, height = excluded.height,
                    mtime = excluded.mtime, is_video = excluded.is_video, size = excluded.size,
                    duration = excluded.duration, dir_path = excluded.dir_path
                """
            try db.execute(sql: sql)
            if let existing = try fileId(path: draft.path, in: db) { return existing }
            return Int(db.lastInsertedRowID)
        }
    }

    /// Upsert masivo en una sola transacción SQLite (500–2000 filas en ~2–5 ms).
    /// Conserva flags de usuario (`favorite`, `in_trash`) y metadatos ya sondeados
    /// (`COALESCE(excluded.width, files.width)`) para que el escaneo rápido en streaming
    /// pueble la galería al instante sin perder dimensiones ni duración previas.
    @discardableResult
    public func upsertFilesBatch(_ drafts: [FileDraft]) throws -> Int {
        guard !drafts.isEmpty else { return 0 }
        return try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let now = Date().timeIntervalSince1970
            let stmt = try db.makeStatement(sql: """
                INSERT INTO files(path, hash, width, height, mtime, added_at, is_video, size, duration, dir_path)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    hash = COALESCE(excluded.hash, files.hash),
                    width = COALESCE(excluded.width, files.width),
                    height = COALESCE(excluded.height, files.height),
                    mtime = excluded.mtime,
                    is_video = excluded.is_video,
                    size = excluded.size,
                    duration = COALESCE(excluded.duration, files.duration),
                    dir_path = excluded.dir_path
                """)
            for draft in drafts {
                try stmt.execute(arguments: [
                    draft.path,
                    draft.hash,
                    draft.width,
                    draft.height,
                    draft.mtime,
                    now,
                    draft.isVideo == 1 ? 1 : 0,
                    draft.size,
                    draft.duration,
                    draft.dirPath,
                ])
            }
            return drafts.count
        }
    }

    /// Resuelve una ruta a su id. Si se pasa `db` (p.ej. dentro de una transaccion de escritura
    /// ya abierta), se consulta directamente: NUNCA se abre un read anidado en la cola serial (§8: deadlock).
    public func fileId(path: String, in db: Database? = nil) throws -> Int? {
        let sql = "SELECT id FROM files WHERE path = \(CatalogSQL.quote(path))"
        if let db {
            return try Row.fetchOne(db, sql: sql)?["id"] as Int?
        }
        return try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return try Row.fetchOne(db, sql: sql)?["id"] as Int?
        }
    }

    /// Borrado definitivo (hard delete). Con `foreign_keys = ON` many child tables reference
    /// files(id) SIN cascade explícito en el DDL §4 (face_links, file_tags, album_files,
    /// embeddings, analyses), así que se podan a mano en orden antes de borrar el padre.
    /// Las que SÍ tienen ON DELETE CASCADE (§4 literal) las gestiona SQLite sola.
    public func deleteFiles(ids: [Int]) throws {
        guard !ids.isEmpty else { return }
        let idList = ids.map(String.init).joined(separator: ", ")
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            for table in ["face_links", "file_tags", "album_files", "embeddings", "analyses"] {
                try db.execute(sql: "DELETE FROM \(table) WHERE file_id IN (\(idList))")
            }
            // enhanced_links: la fila hija se borra por CASCADE; referencias como padre quedan NULL (SET NULL §4).
            try db.execute(sql: "DELETE FROM files WHERE id IN (\(idList))")
        }
    }

    public func setFavorite(fileId: Int, favorite: Bool) throws {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "UPDATE files SET favorite = \(favorite ? 1 : 0) WHERE id = \(CatalogSQL.int(fileId))")
        }
    }

    /// Papelera reversible (§7 M1/M5): marca in_trash + trash_at y guarda snapshot en las
    /// columnas trash_mtime_ns/trash_size/trash_hash del DDL §4 para restaurar con fidelidad.
    public func moveToTrash(ids: [Int]) throws {
        guard !ids.isEmpty else { return }
        let idList = ids.map(String.init).joined(separator: ", ")
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let ts = nowLiteral()
            // Snapshot de los valores previos exactamente como los guarda el contrato §4.
            let rows = try Row.fetchAll(
                db,
                sql: """
                    SELECT id, mtime, size, hash FROM files WHERE id IN (\(idList)) AND in_trash = 0
                    """)
            guard !rows.isEmpty else { return }
            for row in rows {
                let id = row["id"] as Int? ?? 0
                let mtimeNs: String = {
                    guard let mtime = (row["mtime"] as Double?) else { return "NULL" }
                    return String(Int((mtime * 1_000_000_000).rounded()))
                }()
                try db.execute(sql: """
                    UPDATE files SET in_trash = 1, trash_at = \(ts),
                        trash_mtime_ns = \(mtimeNs), trash_size = \(optInt(row["size"] as Int?)), \
                        trash_hash = \(optString(row["hash"] as String?))
                    WHERE id = \(id)
                    """)
            }
        }
    }

    public func restoreFromTrash(ids: [Int]) throws {
        guard !ids.isEmpty else { return }
        let idList = ids.map(String.init).joined(separator: ", ")
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: """
                UPDATE files SET in_trash = 0, trash_at = NULL,
                    trash_mtime_ns = NULL, trash_size = NULL, trash_hash = NULL
                WHERE id IN (\(idList))
                """)
        }
    }

    // MARK: - Listado paginado con filtros (§7 M1)

    public func listar(
        filter: GalleryFilter = GalleryFilter(),
        sort: GallerySort = .recent,
        limit: Int? = nil,
        offset: Int = 0
    ) throws -> [FileRow] {
        try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let (sql, _) = buildListSQL(filter: filter, sort: sort, limit: limit, offset: offset, count: false)
            return try FileRow.fetchAll(db, sql: sql)
        }
    }

    public func countFiles(filter: GalleryFilter = GalleryFilter()) throws -> Int {
        try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let (sql, _) = buildListSQL(filter: filter, sort: .recent, limit: nil, offset: 0, count: true)
            return (try Row.fetchOne(db, sql: sql)?["total"] as Int?) ?? 0
        }
    }

    private func buildListSQL(
        filter: GalleryFilter, sort: GallerySort,
        limit: Int?, offset: Int, count: Bool
    ) -> (String, [String]) {
        let whereSQL = filter.whereClauses().joined(separator: " AND ")
        let joins = sort.needsTematicaJoin
            ? "LEFT JOIN file_tematica_override o ON o.file_id = f.id "
                + "LEFT JOIN custom_tematicas t ON t.name = o.tematica"
            : ""
        var sql: String
        if count {
            sql = "SELECT COUNT(*) AS total FROM files f \(joins) WHERE \(whereSQL)"
        } else {
            let cols = FileRow.columns.map { "f.\($0)" }.joined(separator: ", ")
            sql = "SELECT \(cols) FROM files f \(joins) WHERE \(whereSQL) ORDER BY \(sort.orderSQL)"
            if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
            if offset > 0 || limit != nil { sql += " OFFSET \(CatalogSQL.int(offset))" }
        }
        return (sql, [])
    }

    // MARK: - Facetas cacheadas por PRAGMA data_version (§7 M1)

    public struct CatalogFacets: Sendable, Equatable {
        public var active: Int = 0       // in_trash = 0
        public var favorites: Int = 0
        public var videos: Int = 0
        public var trashed: Int = 0

        public init(active: Int = 0, favorites: Int = 0, videos: Int = 0, trashed: Int = 0) {
            self.active = active
            self.favorites = favorites
            self.videos = videos
            self.trashed = trashed
        }
    }

    public func facets() throws -> CatalogFacets {
        // Clave de caché = (PRAGMA data_version + generación local). Por qué dos: las sondas (§8;
        // 27-dic-2026) demostraron que data_version NO refleja escrituras del propio proceso (ni en
        // WAL ni en rollback journal), así que cada mutación sube `facetBox`. Mismo patrón que el
        // _gen_cat de Windows (`gui_web/api.py`). Caja por instancia: los BD temporales de tests
        // no se contaminan entre sí. Peor caso de una condición de carrera = un recálculo extra,
        // jamás datos rancios (la generación solo crece).
        let generation = facetBox.currentGeneration
        let dataVersion = try dataVersionValue()
        if let cached = facetBox.cachedFacets(version: dataVersion, generation: generation) { return cached }
        let fresh = try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            let sql = """
                SELECT COALESCE(SUM(CASE WHEN in_trash = 0 THEN 1 ELSE 0 END), 0) AS active, \
                       COALESCE(SUM(CASE WHEN in_trash = 0 AND favorite = 1 THEN 1 ELSE 0 END), 0) AS favorites, \
                       COALESCE(SUM(CASE WHEN in_trash = 0 AND is_video = 1 THEN 1 ELSE 0 END), 0) AS videos, \
                       COALESCE(SUM(CASE WHEN in_trash = 1 THEN 1 ELSE 0 END), 0) AS trashed \
                FROM files
                """
            let row = try Row.fetchOne(db, sql: sql)
            return CatalogFacets(
                active: (row?["active"] as Int?) ?? 0,
                favorites: (row?["favorites"] as Int?) ?? 0,
                videos: (row?["videos"] as Int?) ?? 0,
                trashed: (row?["trashed"] as Int?) ?? 0)
        }
        facetBox.setCachedFacets(fresh, version: dataVersion, generation: generation)
        return fresh
    }

    /// Delega en `dataVersion()` de CatalogDB.swift, que extrae el PRAGMA por índice de columna
    /// (robusto frente al nombre que SQLite devuelve). La caché de facetas trabaja en `Int`.
    func dataVersionValue() throws -> Int { Int(try dataVersion()) }

    // MARK: - Búsqueda FTS5 trigram (§4/§7 M1)

    /// Busca por substring de ruta/nombre contra `files_fts` (trigram). Con < 3 caracteres útiles
    /// el índice trigram no puede resolverlos → fallback LIKE escapado sobre `files.path`.
    public func search(
        _ query: String, filter: GalleryFilter = GalleryFilter(), limit: Int? = nil
    ) throws -> [FileRow] {
        let cols = FileRow.columns.map { "f.\($0)" }.joined(separator: ", ")
        let trashClause = filter.includeTrashed ? "1 = 1" : "f.in_trash = 0"
        var limitSQL = ""
        if let limit { limitSQL = " LIMIT \(CatalogSQL.int(limit))" }

        return try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            if let term = CatalogSQL.ftsMatchTerm(query) {
                // MATCH con frase entre comillas dobles (substring semantics del tokenizer trigram).
                let sql = """
                    SELECT \(cols) FROM files_fts \
                    JOIN files f ON f.id = files_fts.rowid \
                    WHERE files_fts MATCH \(CatalogSQL.quote(term)) AND \(trashClause) \
                    ORDER BY f.mtime DESC, f.id DESC\(limitSQL)
                    """
                return try FileRow.fetchAll(db, sql: sql)
            } else {
                let trimmed = query.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !trimmed.isEmpty else { return [] }
                let like = CatalogSQL.likeContains(trimmed)
                let sql = """
                    SELECT \(cols) FROM files f \
                    WHERE f.path LIKE \(like) ESCAPE '\\' AND \(trashClause) \
                    ORDER BY f.mtime DESC, f.id DESC\(limitSQL)
                    """
                return try FileRow.fetchAll(db, sql: sql)
            }
        }
    }

    // MARK: - Álbumes (§7 M1 CRUD)

    @discardableResult
    public func createAlbum(name: String) throws -> Int {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "INSERT OR IGNORE INTO albums(name, created_at) VALUES(\(CatalogSQL.quote(name)), \(nowLiteral()))")
            let sql = "SELECT id FROM albums WHERE name = \(CatalogSQL.quote(name))"
            return (try Row.fetchOne(db, sql: sql)?["id"] as Int?) ?? 0
        }
    }

    public func addToAlbum(albumId: Int, fileIds: [Int]) throws {
        guard !fileIds.isEmpty else { return }
        let values = fileIds.map { "(\(CatalogSQL.int(albumId)), \(CatalogSQL.int($0)))" }.joined(separator: ", ")
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            // PK compuesta (album_id, file_id) del DDL §4 → INSERT OR IGNORE idempotente.
            try db.execute(sql: "INSERT OR IGNORE INTO album_files(album_id, file_id) VALUES \(values)")
        }
    }

    public func removeFromAlbum(albumId: Int, fileIds: [Int]) throws {
        guard !fileIds.isEmpty else { return }
        let idList = fileIds.map(String.init).joined(separator: ", ")
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "DELETE FROM album_files WHERE album_id = \(CatalogSQL.int(albumId)) AND file_id IN (\(idList))")
        }
    }

    public func setAlbumCover(albumId: Int, fileId: Int?) throws {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "UPDATE albums SET cover_file_id = \(CatalogSQL.int(fileId)) WHERE id = \(CatalogSQL.int(albumId))")
        }
    }

    public func listAlbums(limit: Int? = nil, offset: Int = 0) throws -> [AlbumListRow] {
        try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            var sql = """
                SELECT a.id, a.name, a.cover_file_id, a.created_at, f.path AS cover_path \
                FROM albums a LEFT JOIN files f ON f.id = a.cover_file_id \
                ORDER BY a.name COLLATE NOCASE ASC
                """
            if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
            if offset > 0 || limit != nil { sql += " OFFSET \(CatalogSQL.int(offset))" }
            return try AlbumListRow.fetchAll(db, sql: sql)
        }
    }

    public func albumFileIds(albumId: Int, limit: Int? = nil, offset: Int = 0) throws -> [Int] {
        try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            var sql = "SELECT file_id FROM album_files WHERE album_id = \(CatalogSQL.int(albumId)) ORDER BY file_id ASC"
            if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
            if offset > 0 || limit != nil { sql += " OFFSET \(CatalogSQL.int(offset))" }
            return try Row.fetchAll(db, sql: sql).compactMap { $0["file_id"] as Int? }
        }
    }

    // MARK: - Personas y rostros (§7 M1 CRUD)

    @discardableResult
    public func createPerson(name: String?) throws -> Int {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "INSERT INTO persons(name, created_at) VALUES(\(optString(name)), \(nowLiteral()))")
            return Int(db.lastInsertedRowID)
        }
    }

    public func renamePerson(id: Int, name: String?) throws {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "UPDATE persons SET name = \(optString(name)) WHERE id = \(CatalogSQL.int(id))")
        }
    }

    public func deletePerson(id: Int) throws {
        // face_links.person_id es REFERENCES sin cascade en el DDL §4 → se desvincula a mano.
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "UPDATE face_links SET person_id = NULL WHERE person_id = \(CatalogSQL.int(id))")
            try db.execute(sql: "DELETE FROM persons WHERE id = \(CatalogSQL.int(id))")
        }
    }

    /// Enlaza un rostro; UNIQUE(file_id, bbox, time_ms) del DDL §4 → re-enlazar la misma caja
    /// actualiza persona/estado en vez de duplicar.
    public func linkFace(
        fileId: Int, bboxJSON: String, timeMs: Int = -1, personId: Int?, state: String = "auto"
    ) throws {
        let allowedStates: Set<String> = ["auto", "accepted", "rejected"]
        precondition(allowedStates.contains(state), "state debe ser 'auto' | 'accepted' | 'rejected' (§4)")
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: """
                INSERT INTO face_links(file_id, bbox, time_ms, person_id, state, created_at) \
                VALUES(\(CatalogSQL.int(fileId)), \(CatalogSQL.quote(bboxJSON)), \(CatalogSQL.int(timeMs)), \
                        \(optInt(personId)), \(CatalogSQL.quote(state)), \(nowLiteral())) \
                ON CONFLICT(file_id, bbox, time_ms) DO UPDATE SET \
                    person_id = excluded.person_id, state = excluded.state
                """)
        }
    }

    public func listPersons(limit: Int? = nil, offset: Int = 0) throws -> [PersonListRow] {
        try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            var sql = """
                SELECT p.id, p.name, p.created_at, p.cover_file_id, \
                       (SELECT COUNT(*) FROM face_links fl WHERE fl.person_id = p.id AND fl.state = 'accepted') AS accepted_face_count \
                FROM persons p ORDER BY COALESCE(p.name, '') COLLATE NOCASE ASC, p.id ASC
                """
            if let limit { sql += " LIMIT \(CatalogSQL.int(limit))" }
            if offset > 0 || limit != nil { sql += " OFFSET \(CatalogSQL.int(offset))" }
            return try PersonListRow.fetchAll(db, sql: sql)
        }
    }

    // MARK: - Temáticas (§7 M1 CRUD + orden por temática)

    @discardableResult
    public func createTematica(name: String) throws -> Int {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            try db.execute(sql: "INSERT OR IGNORE INTO custom_tematicas(name, created_at) VALUES(\(CatalogSQL.quote(name)), \(nowLiteral()))")
            let sql = "SELECT id FROM custom_tematicas WHERE name = \(CatalogSQL.quote(name))"
            return (try Row.fetchOne(db, sql: sql)?["id"] as Int?) ?? 0
        }
    }

    public func listTemáticasPublic() throws -> [TematicaRow] {
        try read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return try TematicaRow.fetchAll(db, sql: "SELECT id, name, created_at FROM custom_tematicas ORDER BY name COLLATE NOCASE ASC")
        }
    }

    /// Override de temática por archivo (tabla file_tematica_override del DDL §4). nil = quitar.
    public func setFileTematicaOverride(fileId: Int, tematica: String?) throws {
        try writeMutation { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            if let tematica {
                try db.execute(sql: """
                    INSERT INTO file_tematica_override(file_id, tematica, updated_at) \
                    VALUES(\(CatalogSQL.int(fileId)), \(CatalogSQL.quote(tematica)), \(nowLiteral())) \
                    ON CONFLICT(file_id) DO UPDATE SET tematica = excluded.tematica, updated_at = excluded.updated_at
                    """)
            } else {
                try db.execute(sql: "DELETE FROM file_tematica_override WHERE file_id = \(CatalogSQL.int(fileId))")
            }
        }
    }

    // MARK: - Primitivas de cola serializada (§8.5; invalidación local §7 M1)

    /// Lectura serializada sobre `DatabaseQueue`; el closure aplica sus propios PRAGMA.
    private func read<T>(_ body: (Database) throws -> T) throws -> T {
        try queue.read(body)
    }

    /// TODA mutación de este fichero pasa por aquí: sube la generación local de `facetBox` que
    /// invalida la caché de facetas. Si la transacción falla solo se pierde un recálculo, nunca
    /// datos rancios (patrón de sonda `_gen_cat`, §8).
    private func writeMutation<T>(_ body: (Database) throws -> T) throws -> T {
        facetBox.bumpGeneration()
        return try queue.write(body)
    }

    // MARK: - Helpers internos de SQL

    private func optString(_ v: String?) -> String { v.map(CatalogSQL.quote) ?? "NULL" }
    private func optInt(_ v: Int?) -> String { CatalogSQL.int(v) }
    private func optDouble(_ v: Double?) -> String { v.map { "\($0)" } ?? "NULL" }

    /// Epoch seconds REAL coherente con las columnas `*_at REAL` del DDL §4.
    private func nowLiteral() -> String { String(Date().timeIntervalSince1970) }
}

/// Caja thread-safe para la cache de facetas + contador local de mutaciones (§7 M1). Se guarda
/// por referencia dentro del struct `CatalogDB` (ver CatalogDB.swift): todas sus copias comparten
/// una caja, y cada instancia de catalogo tiene la suya propia.
final class FacetBox: @unchecked Sendable {
    private let lock = NSLock()
    private var generation = 0
    private var version: Int?
    private var gen: Int?
    private var facets: CatalogDB.CatalogFacets?

    func bumpGeneration() {
        lock.lock(); generation += 1; lock.unlock()
    }

    var currentGeneration: Int {
        lock.lock(); defer { lock.unlock() }
        return generation
    }

    /// Devuelve la cache solo si COINCIDEN las dos claves (data_version para escritores externos,
    /// generacion local para las propias).
    func cachedFacets(version v: Int, generation g: Int) -> CatalogDB.CatalogFacets? {
        lock.lock(); defer { lock.unlock() }
        guard version == v, gen == g, let facets else { return nil }
        return facets
    }

    func setCachedFacets(_ facets: CatalogDB.CatalogFacets, version v: Int, generation g: Int) {
        lock.lock()
        self.facets = facets; self.version = v; self.gen = g
        lock.unlock()
    }
}