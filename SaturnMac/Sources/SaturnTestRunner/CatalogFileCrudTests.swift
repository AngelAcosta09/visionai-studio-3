import Foundation
import GRDB
import SaturnStorage

// Aceptación M1 (§7): CRUD de `files` — alta, upsert que preserva el estado del usuario,
// papelera reversible con los snapshots trash_* del DDL §4 y borrado definitivo con poda manual.
enum CatalogFileCrudTests {

    private static func makeCatalog() throws -> CatalogDB {
        try CatalogDB.makeTemporaryForTesting()
    }

    /// Recupera una fila sea cual sea su estado de papelera (para asserts de snapshots/flags).
    private static func row(_ catalog: CatalogDB, id: Int) throws -> FileRow {
        var filter = GalleryFilter()
        filter.includeTrashed = true
        let rows = try catalog.listar(filter: filter)
        return try XCTUnwrap(rows.first { $0.id == id }, "fila \(id) no encontrada")
    }

    // §4 + sondeo 27-dic-2026: WAL se activa al abrir la conexión (config.journalMode = .wal);
    // el resto de PRAGMAs de §4 se re-aplican por operación sobre la conexión única de la cola.
    static func testInitAppliesWalAndSection4Pragmas() throws {
        let catalog = try makeCatalog()
        try XCTAssertEqual(catalog.tier, .lightweight) // perfil por defecto del target M1 8 GB (§2.2)

        let mode = try catalog.queue.read { db in try String.fetchOne(db, sql: "PRAGMA journal_mode") }
        try XCTAssertEqual(mode?.lowercased(), "wal", "journal_mode debe quedar en WAL (config.journalMode=.wal)")

        let fk = try catalog.queue.read { db in try Int64.fetchOne(db, sql: "PRAGMA foreign_keys") }
        try XCTAssertEqual(fk, 1) // §4 PRAGMA foreign_keys = ON (literal)

        let tempStore = try catalog.queue.read { db in try Int64.fetchOne(db, sql: "PRAGMA temp_store") }
        try XCTAssertEqual(tempStore, 2) // PRAGMA temp_store = MEMORY (§4 literal; 2 = memory)

        let busyTimeout = try catalog.queue.read { db in try Int64.fetchOne(db, sql: "PRAGMA busy_timeout") }
        try XCTAssertEqual(busyTimeout, 15000) // §4 literal

        let mmap = try catalog.queue.read { db in try Int64.fetchOne(db, sql: "PRAGMA mmap_size") }
        try XCTAssertEqual(mmap, 33_554_432) // §4: 128 MB reducibles → Ligero usa 32 MiB

        let cacheSize = try catalog.queue.read { db in try Int64.fetchOne(db, sql: "PRAGMA cache_size") }
        try XCTAssertEqual(cacheSize, -16000) // §4 para M1 8 GB (Windows usa -32000)
    }

    static func testInsertFileDefaultsAndPathResolution() throws {
        let catalog = try makeCatalog()
        let id = try catalog.insertFile(FileDraft(path: "/Fotos/minima.jpg", mtime: 1_700_000_000))
        try XCTAssertGreaterThan(id, 0)

        // Resolución de ruta (clave UNIQUE del DDL §4).
        try XCTAssertEqual(try catalog.fileId(path: "/Fotos/minima.jpg"), id)
        try XCTAssertNil(try catalog.fileId(path: "/Fotos/no_existe.jpg"))

        let r = try row(catalog, id: id)
        try XCTAssertEqual(r.path, "/Fotos/minima.jpg")
        // Defaults NOT NULL del DDL §4 y columnas opcionales a NULL.
        try XCTAssertEqual(r.isVideo, 0)
        try XCTAssertEqual(r.inTrash, 0)
        try XCTAssertEqual(r.favorite, 0)
        try XCTAssertNotNil(r.addedAt)      // nowLiteral() al insertar
        try XCTAssertNil(r.hash)
        try XCTAssertNil(r.trashAt)
        try XCTAssertNil(r.trashMtimeNs)
    }

    static func testFullDraftRoundTrip() throws {
        let catalog = try makeCatalog()
        let id = try catalog.insertFile(FileDraft(
            path: "/Fotos/2026/navidad.jpg", hash: "abc123", width: 4032, height: 3024,
            mtime: 1_700_000_000.5, isVideo: 0, size: 8_642_100, duration: nil, dirPath: "/Fotos/2026"))

        let r = try row(catalog, id: id)
        try XCTAssertEqual(r.path, "/Fotos/2026/navidad.jpg")
        try XCTAssertEqual(r.hash, "abc123")
        try XCTAssertEqual(r.width, 4032)
        try XCTAssertEqual(r.height, 3024)
        try XCTAssertEqual(r.mtime, 1_700_000_000.5) // valores representables exactos en Double
        try XCTAssertNil(r.duration)
        try XCTAssertEqual(r.size, 8_642_100)
        try XCTAssertEqual(r.dirPath, "/Fotos/2026")

        // Vídeo con duración REAL (§4 columna duration).
        let vid = try catalog.insertFile(FileDraft(
            path: "/Fotos/clips/atardecer.mov", mtime: 1_700_000_900.0, isVideo: 1, size: 55_000_000, duration: 62.5))
        let rv = try row(catalog, id: vid)
        try XCTAssertEqual(rv.isVideo, 1)
        try XCTAssertEqual(rv.duration, 62.5)
    }

    // Comillas simples (escape doblando '' — no existen secuencias backslash en SQLite) y UTF-8.
    static func testQuotedPathsSurviveSqlEscaping() throws {
        let catalog = try makeCatalog()
        let tricky = "/Fotos/día de la ñ O'Brien.jpg"
        let id = try catalog.insertFile(FileDraft(path: tricky, mtime: 10))

        try XCTAssertEqual(try catalog.fileId(path: tricky), id) // resolución con la misma escapada
        try XCTAssertEqual(try row(catalog, id: id).path, tricky)

        // Upsert sobre la misma ruta ⇒ mismo id (conflicto UNIQUE resuelto, sin duplicar fila).
        let again = try catalog.upsertFile(FileDraft(path: tricky, mtime: 11))
        try XCTAssertEqual(again, id)
        try XCTAssertEqual(try catalog.countFiles(), 1)
    }

    // §7 M1: un re-escaneo NUNCA debe "des-marcar" estado del usuario ni pisar snapshots.
    static func testUpsertRefreshesMetadataPreservesUserState() throws {
        let catalog = try makeCatalog()
        let id = try catalog.insertFile(FileDraft(path: "/Fotos/x.jpg", hash: "aaa", width: 10, height: 20, mtime: 1000.0, size: 500))
        let addedBefore = try row(catalog, id: id).addedAt

        try catalog.setFavorite(fileId: id, favorite: true)
        try catalog.moveToTrash(ids: [id]) // snapshot: mtime 1000.0 s → 1e12 ns exactos en Int64

        // Re-escaneo con metadatos técnicos nuevos (contrato upsertFile §7 M2).
        let returned = try catalog.upsertFile(FileDraft(path: "/Fotos/x.jpg", hash: "bbb", width: 11, height: 21, mtime: 2000.0, size: 600))
        try XCTAssertEqual(returned, id)

        let r = try row(catalog, id: id)
        // Metadatos técnicos refrescados por ON CONFLICT DO UPDATE.
        try XCTAssertEqual(r.hash, "bbb")
        try XCTAssertEqual(r.width, 11)
        try XCTAssertEqual(r.height, 21)
        try XCTAssertEqual(r.mtime, 2000.0)
        try XCTAssertEqual(r.size, 600)
        // Estado de usuario y snapshots de papelera INTOCADOS.
        try XCTAssertEqual(r.favorite, 1)
        try XCTAssertEqual(r.inTrash, 1)
        try XCTAssertNotNil(r.trashAt)
        try XCTAssertEqual(r.trashMtimeNs, 1_000_000_000_000) // snapshot del mtime ORIGINAL al tirar
        try XCTAssertEqual(r.trashSize, 500)
        try XCTAssertEqual(r.trashHash, "aaa")
        try XCTAssertEqual(r.addedAt, addedBefore) // added_at solo se fija al insertar

        // Restaurar limpia snapshots pero conserva lo refrescado por el re-escaneo.
        try catalog.restoreFromTrash(ids: [id])
        let r2 = try row(catalog, id: id)
        try XCTAssertEqual(r2.inTrash, 0)
        try XCTAssertNil(r2.trashAt)
        try XCTAssertNil(r2.trashMtimeNs)
        try XCTAssertNil(r2.trashSize)
        try XCTAssertNil(r2.trashHash)
        try XCTAssertEqual(r2.mtime, 2000.0)
        try XCTAssertEqual(r2.favorite, 1) // favorite sobrevive el ciclo papelera (columnas ortogonales §4)
    }

    static func testTrashSnapshotRestoreAndIdempotence() throws {
        let catalog = try makeCatalog()
        let f1 = try catalog.insertFile(FileDraft(path: "/Fotos/con_mtime.jpg", hash: "s1", mtime: 1000.0, size: 700))
        let f2 = try catalog.insertFile(FileDraft(path: "/Fotos/sin_mtime.jpg")) // mtime NULL → snapshot NULL

        try catalog.setFavorite(fileId: f2, favorite: true) // favorite NO lo toca la papelera
        try catalog.moveToTrash(ids: [f1, f2])

        let r1 = try row(catalog, id: f1)
        try XCTAssertEqual(r1.inTrash, 1)
        try XCTAssertNotNil(r1.trashAt)
        try XCTAssertEqual(r1.trashMtimeNs, 1_000_000_000_000) // 1000.0 s → ns exactos (representable)
        try XCTAssertEqual(r1.trashSize, 700)
        try XCTAssertEqual(r1.trashHash, "s1")

        let r2 = try row(catalog, id: f2)
        try XCTAssertEqual(r2.inTrash, 1)
        try XCTAssertNotNil(r2.trashAt)
        try XCTAssertNil(r2.trashMtimeNs) // mtime NULL al tirar → snapshot NULL (rama guard del código)
        try XCTAssertNil(r2.trashSize)

        // El listado por defecto oculta la papelera; includeTrashed la incluye.
        try XCTAssertTrue(try catalog.listar().isEmpty) // ambos en papelera: el listado por defecto los oculta (§4)
        var inclAll = GalleryFilter()
        inclAll.includeTrashed = true
        try XCTAssertEqual(Set(try catalog.listar(filter: inclAll).map(\.id)), Set([f1, f2]))

        // Idempotencia: re-tirar NO sobrescribe el snapshot (solo actúa sobre in_trash = 0).
        let firstTrashAt = r1.trashAt
        try catalog.moveToTrash(ids: [f1])
        try XCTAssertEqual(try row(catalog, id: f1).trashAt, firstTrashAt)

        // Restaurar: snapshots a NULL, flags a 0, metadatos técnicos intactos.
        try catalog.restoreFromTrash(ids: [f1, f2])
        let back1 = try row(catalog, id: f1)
        try XCTAssertEqual(back1.inTrash, 0)
        try XCTAssertNil(back1.trashAt)
        try XCTAssertNil(back1.trashMtimeNs)
        try XCTAssertEqual(back1.mtime, 1000.0) // la restauración no toca columnas técnicas vivas
        let back2 = try row(catalog, id: f2)
        try XCTAssertEqual(back2.favorite, 1)   // el favorite pre-papelera sobrevive restore
    }

    // §4 literal: face_links/album_files/embeddings/analyses referencian files(id) SIN cascade
    // → deleteFiles los poda a mano; con foreign_keys = ON cualquier olvido reventaría en FK.
    static func testDeleteFilesPrunesChildrenAndFreesUniquePath() throws {
        let catalog = try makeCatalog()
        let f1 = try catalog.insertFile(FileDraft(path: "/Fotos/a.jpg", mtime: 10))
        let f2 = try catalog.insertFile(FileDraft(path: "/Fotos/b.jpg", mtime: 20))

        let album = try catalog.createAlbum(name: "Mix")
        try catalog.addToAlbum(albumId: album, fileIds: [f1, f2])
        let person = try catalog.createPerson(name: "Ana")
        try catalog.linkFace(fileId: f1, bboxJSON: "[1,2,3,4]", timeMs: -1, personId: person, state: "accepted")

        // No debe lanzar (poda manual + CASCADE nativo del DDL para el resto de hijas).
        try catalog.deleteFiles(ids: [f1])

        try XCTAssertNil(try catalog.fileId(path: "/Fotos/a.jpg"))
        try XCTAssertEqual(try catalog.albumFileIds(albumId: album), [f2]) // poda en album_files verificable
        try XCTAssertNotNil(try catalog.fileId(path: "/Fotos/b.jpg"))     // la hermana sobrevive

        // Borrado definitivo libera la ruta UNIQUE: re-escaneo ⇒ id NUEVO (no recuperación blanda).
        let f1b = try catalog.insertFile(FileDraft(path: "/Fotos/a.jpg", mtime: 30))
        try XCTAssertGreaterThan(f1b, 0)
        try XCTAssertNotEqual(f1b, f1)

        // Guards no-op sin lanzar (ids vacíos e inexistentes).
        try catalog.deleteFiles(ids: [])
        try catalog.deleteFiles(ids: [999_999])
    }
}


extension CatalogFileCrudTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testInitAppliesWalAndSection4Pragmas", CatalogFileCrudTests.testInitAppliesWalAndSection4Pragmas),
    ("testInsertFileDefaultsAndPathResolution", CatalogFileCrudTests.testInsertFileDefaultsAndPathResolution),
    ("testFullDraftRoundTrip", CatalogFileCrudTests.testFullDraftRoundTrip),
    ("testQuotedPathsSurviveSqlEscaping", CatalogFileCrudTests.testQuotedPathsSurviveSqlEscaping),
    ("testUpsertRefreshesMetadataPreservesUserState", CatalogFileCrudTests.testUpsertRefreshesMetadataPreservesUserState),
    ("testTrashSnapshotRestoreAndIdempotence", CatalogFileCrudTests.testTrashSnapshotRestoreAndIdempotence),
    ("testDeleteFilesPrunesChildrenAndFreesUniquePath", CatalogFileCrudTests.testDeleteFilesPrunesChildrenAndFreesUniquePath),
        ]
    }
}
