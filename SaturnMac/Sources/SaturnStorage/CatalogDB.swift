import Foundation
import GRDB
import SaturnCore // HardwareTier (§2.2) para dimensionar los PRAGMA de conexión según §4.

// Hito M1 (§7): `CatalogDB` sobre GRDB con el DDL EXACTO de la §4 del blueprint.
// Reglas vigentes:
//  - El esquema se copia literal de docs/SATURN_MACOS_SWIFT_BLUEPRINT.md §4 (nunca inventar).
//  - Trampa §8.5: jamás bloquear @MainActor con SQLite; esta API es síncrona y la capa UI
//    debe invocarla desde segundo plano (dbQueue.read / Task.detached), devolviendo structs Sendable.
//  - PRAGMAs de §4: WAL, synchronous NORMAL, foreign_keys ON, temp_store MEMORY,
//    busy_timeout 15000, mmap_size 128 MB (§4: reducible en perfil Ligero) y cache_size -16000
//    (el Windows usa -32000; §4 fija -16000 para M1 8 GB).
// WAL y synchronous se aplican al abrir la conexión (`config.journalMode = .wal`),
// nunca dentro de transacción (sondeo §8, 27-dic-2026); el resto se re-aplican por operación.

public enum CatalogError: Error, CustomStringConvertible {
    case invalidColumn(String)
    case fileNotFound(Int64)

    public var description: String {
        switch self {
        case .invalidColumn(let c): return "Columna no permitida en updateFileField: \(c)"
        case .fileNotFound(let id): return "Archivo inexistente con id \(id)"
        }
    }
}

public struct CatalogDB: Sendable {
    public let queue: DatabaseQueue
    /// Perfil de hardware aplicado a los PRAGMA de conexión (§2.2/§4). Por defecto Ligero,
    /// porque el target es MacBook Air M1 8 GB; mmap se reduce según §4 ("reducible en el perfil Ligero").
    public let tier: HardwareTier
    /// Caja de la caché de facetas + contador local de mutaciones (§7 M1; tipo `FacetBox` en
    /// CatalogQueries.swift). Se guarda por referencia: todas las copias del struct la comparten,
    /// y cada instancia de catálogo tiene su propia caja (los BD temporales de tests no se contaminan).
    let facetBox = FacetBox()

    public init(path: String, tier: HardwareTier = .lightweight) throws {
        self.tier = tier
        var config = Configuration()
        config.foreignKeysEnabled = true // §4 PRAGMA foreign_keys = ON (GRDB lo aplica al abrir la conexión, fuera de tx).
        // §4 journal_mode = WAL + synchronous = NORMAL se activan AQUÍ y fuera de toda transacción:
        // SQLite no permite cambiarlos dentro de una activa — deferred lanza "cannot change into wal
        // mode from within a transaction" e IMMEDIATE lo ignora en silencio dejando la BD en 'delete'
        // (sondeo 27-dic-2026). `config.journalMode = .wal` es el mecanismo oficial de GRDB: aplica
        // ambos PRAGMAs al abrir la única conexión de la cola y crea un WAL no vacío (#102/#1383). Si el
        // filesystem no soporta WAL, init lanza explícitamente en vez de degradar calladamente.
        config.journalMode = .wal
        queue = try DatabaseQueue(path: path, configuration: config)

        // Migración idempotente (todo IF NOT EXISTS): crea el esquema §4 completo si falta.
        try queue.write { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            for statement in Self.schemaStatements {
                try db.execute(sql: statement)
            }
        }
    }

    /// Catálogo temporal aislado para tests (fichero único; ":memory:" con pool de GRDB
    /// abriría conexiones separadas y cada una vería una BD vacía distinta).
    public static func makeTemporaryForTesting(tier: HardwareTier = .lightweight) throws -> CatalogDB {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnMacTests", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let path = dir.appendingPathComponent(UUID().uuidString + ".sqlite").path
        return try CatalogDB(path: path, tier: tier)
    }

    // MARK: - PRAGMAs de §4 (connection-scoped: se reaplican en cada operación)

    private static func pragmas(tier: HardwareTier) -> [String] {
        // §4: mmap_size = 134217728 (128 MB); reducible en el perfil Ligero.
        let mmap = tier == .lightweight ? "33554432" : "134217728" // 32 MiB en Ligero; resto §4 literal.
        return [
        // journal_mode y synchronous NO se re-aplican por operación: SQLite limita cambiarlos dentro
        // de una transacción activa (synchronous lanza error; journal_mode delete->wal FALLA EN SILENCIO
        // bajo IMMEDIATE y lanza error bajo deferred — sondeo 27-dic-2026, SQLite 3.53). GRDB los aplica
        // al abrir la conexión vía config.journalMode = .wal (setUpWALMode: WAL + synchronous NORMAL),
        // persistentes en la única conexión de la cola. Los 5 restantes sí son seguros por operación.
            "PRAGMA foreign_keys = ON",           // §4 literal
            "PRAGMA temp_store = MEMORY",         // §4 literal
            "PRAGMA busy_timeout = 15000",        // §4 literal
            "PRAGMA mmap_size = \(mmap)",
            "PRAGMA cache_size = -16000",         // §4: 16 MB en M1 8 GB (Windows usa -32000)
        ]
    }

    static func applyConnectionPragmas(_ db: Database, tier: HardwareTier) throws {
        for pragma in pragmas(tier: tier) { try db.execute(sql: pragma) }
    }

    /// Versión de datos del fichero (§7 M1: caché rápida de facetas por `PRAGMA data_version`).
    public func dataVersion() throws -> Int64 {
        try queue.read { db in
            try CatalogDB.applyConnectionPragmas(db, tier: tier)
            return (try Int64.fetchOne(db, sql: "PRAGMA data_version") ?? 0)
        }
    }

    // MARK: - DDL literal de §4 (docs/SATURN_MACOS_SWIFT_BLUEPRINT.md, bloque sql completo)
    // Sentencias tal cual el contrato; los comentarios del blueprint viven en los doc-comments
    // de arriba de cada grupo. Idempotente: todo IF NOT EXISTS (el FTS se crea siempre, igual
    // que `Catalog.ensure_fts()` de Windows + sus 3 triggers de sincronización).

    static let schemaStatements: [String] = [
        // Tabla base de archivos (catálogo principal).
        """
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY,
            path TEXT NOT NULL UNIQUE,
            hash TEXT,
            width INTEGER,
            height INTEGER,
            mtime REAL,
            added_at REAL,
            is_video INTEGER NOT NULL DEFAULT 0,
            in_trash INTEGER NOT NULL DEFAULT 0,
            trash_at REAL,
            favorite INTEGER NOT NULL DEFAULT 0,
            size INTEGER,
            duration REAL,
            trash_mtime_ns INTEGER,
            trash_size INTEGER,
            trash_hash TEXT,
            dir_path TEXT
        )
        """,

        // Personas y enlaces de rostro. bbox = JSON "[x1,y1,x2,y2]" en píxeles; time_ms -1 para fotos.
        """
        CREATE TABLE IF NOT EXISTS persons (
            id INTEGER PRIMARY KEY,
            name TEXT,
            created_at REAL,
            cover_file_id INTEGER,
            cover_bbox TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS face_links (
            id INTEGER PRIMARY KEY,
            file_id INTEGER NOT NULL REFERENCES files(id),
            bbox TEXT NOT NULL,
            time_ms INTEGER NOT NULL DEFAULT -1,
            person_id INTEGER REFERENCES persons(id),
            state TEXT NOT NULL DEFAULT 'auto',
            created_at REAL,
            UNIQUE(file_id, bbox, time_ms)
        )
        """,

        // Correcciones (pila durable de deshacer, Cmd+Z) y etiquetas.
        """
        CREATE TABLE IF NOT EXISTS corrections (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL,
            file_id INTEGER,
            person_id INTEGER,
            payload TEXT,
            created_at REAL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS file_tags (
            file_id INTEGER NOT NULL REFERENCES files(id),
            tag_id INTEGER NOT NULL REFERENCES tags(id),
            PRIMARY KEY (file_id, tag_id)
        )
        """,

        // Álbumes y su unión.
        """
        CREATE TABLE IF NOT EXISTS albums (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            cover_file_id INTEGER,
            created_at REAL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS album_files (
            album_id INTEGER NOT NULL REFERENCES albums(id),
            file_id INTEGER NOT NULL REFERENCES files(id),
            PRIMARY KEY (album_id, file_id)
        )
        """,

        // Embeddings Float32 little-endian L2-normalizados ('dino' | 'clip' | 'phash' | ...).
        """
        CREATE TABLE IF NOT EXISTS embeddings (
            file_id INTEGER NOT NULL REFERENCES files(id),
            kind TEXT NOT NULL,
            blob BLOB,
            PRIMARY KEY (file_id, kind)
        )
        """,

        // Análisis de biblioteca (categoría, top3, tags auto, calidad, rostros…).
        """
        CREATE TABLE IF NOT EXISTS analyses (
            file_id INTEGER PRIMARY KEY REFERENCES files(id),
            hash TEXT,
            category TEXT,
            top3 TEXT,
            auto_tags TEXT,
            decision TEXT,
            reasons TEXT,
            quality TEXT,
            n_faces INTEGER,
            face_labels TEXT,
            analyzed_at REAL
        )
        """,

        // Sugestiones de análisis incremental.
        """
        CREATE TABLE IF NOT EXISTS library_analysis_suggestions (
            file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
            label TEXT NOT NULL,
            score REAL NOT NULL,
            rank INTEGER NOT NULL,
            PRIMARY KEY (file_id, label)
        )
        """,

        // Estado incremental del análisis de biblioteca (lo crea core/library_analysis.py en Windows).
        """
        CREATE TABLE IF NOT EXISTS library_analysis_state (
            file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            signature TEXT NOT NULL,
            mtime_ns INTEGER NOT NULL,
            size INTEGER NOT NULL,
            PRIMARY KEY (file_id, kind)
        )
        """,

        // Duplicados: decides de conservación + huellas.
        """
        CREATE TABLE IF NOT EXISTS dup_keeps (
            file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
            path TEXT NOT NULL,
            hash TEXT,
            decided_at REAL NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS duplicate_fingerprints (
            file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
            signature TEXT NOT NULL,
            partial TEXT,
            full TEXT,
            visual BLOB,
            path TEXT NOT NULL
        )
        """,

        // Temáticas personalizadas y override por archivo.
        """
        CREATE TABLE IF NOT EXISTS custom_tematicas (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            created_at REAL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS file_tematica_override (
            file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
            tematica TEXT,
            updated_at REAL
        )
        """,

        // Carpetas vinculadas/excluidas y papelera/carpetas de usuario (gui_web/api_gestor.py).
        """
        CREATE TABLE IF NOT EXISTS linked_folders (
            path TEXT PRIMARY KEY,
            added_at REAL NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS excluded_folders (
            path TEXT PRIMARY KEY,
            excluded_at REAL NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS trashed_folders (
            path TEXT PRIMARY KEY,
            trashed_at REAL NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_folders (
            path TEXT PRIMARY KEY,
            created_at REAL NOT NULL
        )
        """,

        // Mejora IA: enlace hijo→padre y revisados.
        """
        CREATE TABLE IF NOT EXISTS enhanced_links (
            file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
            parent_file_id INTEGER REFERENCES files(id) ON DELETE SET NULL,
            profile TEXT NOT NULL,
            created_at REAL NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS file_revisado (
            file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
            reviewed_at REAL NOT NULL
        )
        """,

        // Búsqueda instantánea por ruta/nombre: FTS5 trigram (coincide con Windows; NO unicode61).
        // Se sincroniza con estos 3 triggers sobre `files`.
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
            path,
            tokenize='trigram'
        )
        """,
        """
        CREATE TRIGGER IF NOT EXISTS files_fts_ai AFTER INSERT ON files BEGIN
            INSERT INTO files_fts(rowid, path) VALUES (new.id, COALESCE(new.path, ''));
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS files_fts_ad AFTER DELETE ON files BEGIN
            DELETE FROM files_fts WHERE rowid = old.id;
        END
        """,
        """
        CREATE TRIGGER IF NOT EXISTS files_fts_au AFTER UPDATE OF path ON files BEGIN
            DELETE FROM files_fts WHERE rowid = old.id;
            INSERT INTO files_fts(rowid, path) VALUES (new.id, COALESCE(new.path, ''));
        END
        """,

        // Índices obligatorios (§4: garantizan < 10 ms en 100.000+ filas).
        "CREATE INDEX IF NOT EXISTS idx_files_trash_mtime_id ON files(in_trash, mtime, id)",
        "CREATE INDEX IF NOT EXISTS idx_files_trash_added ON files(in_trash, added_at)",
        "CREATE INDEX IF NOT EXISTS idx_files_trash_size_id ON files(in_trash, size, id)",
        "CREATE INDEX IF NOT EXISTS idx_files_trash_video_mtime ON files(in_trash, is_video, mtime)",
        "CREATE INDEX IF NOT EXISTS idx_files_trash_fav_mtime ON files(in_trash, favorite, mtime)",
        "CREATE INDEX IF NOT EXISTS idx_files_trash_at ON files(in_trash, trash_at)",
        "CREATE INDEX IF NOT EXISTS idx_files_trash_dir_mtime ON files(in_trash, dir_path, mtime)",
        "CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash)",
        "CREATE INDEX IF NOT EXISTS idx_face_links_person_state ON face_links(person_id, state, id)",
        "CREATE INDEX IF NOT EXISTS idx_face_links_person_file ON face_links(person_id, state, file_id)",
        "CREATE INDEX IF NOT EXISTS idx_face_links_state_file ON face_links(state, file_id)",
        "CREATE INDEX IF NOT EXISTS idx_file_tags_tag ON file_tags(tag_id)",
        "CREATE INDEX IF NOT EXISTS idx_album_files_file ON album_files(file_id)",
        "CREATE INDEX IF NOT EXISTS idx_corrections_kind_file ON corrections(kind, file_id)",
        "CREATE INDEX IF NOT EXISTS idx_analyses_category ON analyses(category)",
        "CREATE INDEX IF NOT EXISTS idx_override_tematica ON file_tematica_override(tematica)",
        "CREATE INDEX IF NOT EXISTS idx_embeddings_kind_file ON embeddings(kind, file_id)",
    ]
}