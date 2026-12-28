import Foundation
import GRDB
import SaturnStorage

// Aceptación M1 (§7): listado paginado con filtros/órdenes, facetas cacheadas por la doble clave
// (PRAGMA data_version + generación local), búsqueda FTS5 trigram con fallback LIKE escapado
// y los presupuestos de rendimiento contra 20.000 filas sembradas.

enum CatalogQueryTests {

    private static func makeCatalog() throws -> CatalogDB {
        try CatalogDB.makeTemporaryForTesting()
    }

    // MARK: - Órdenes de `listar` (§7 M1)

    static func testListarSortsAllGalleryOrders() throws {
        let catalog = try makeCatalog()
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/Beta.jpg", mtime: 30, size: 200))    // id 1
        _ = try catalog.insertFile(FileDraft(path: "/fotos/alfa.jpg", mtime: 10, size: 300))    // id 2
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/gamma.jpg", mtime: 20, size: 100))   // id 3
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/epsilon.jpg", mtime: 40, size: 200)) // id 4 (empate de peso con Beta)

        try XCTAssertEqual(try catalog.listar(sort: .recent).map(\.path),
                       ["/Fotos/epsilon.jpg", "/Fotos/Beta.jpg", "/Fotos/gamma.jpg", "/fotos/alfa.jpg"])
        try XCTAssertEqual(try catalog.listar(sort: .old).map(\.path),
                       ["/fotos/alfa.jpg", "/Fotos/gamma.jpg", "/Fotos/Beta.jpg", "/Fotos/epsilon.jpg"])
        // COLLATE NOCASE (§4/GallerySort.name): alfa < Beta < epsilon < gamma ignorando mayúsculas.
        try XCTAssertEqual(try catalog.listar(sort: .name).map(\.path),
                       ["/fotos/alfa.jpg", "/Fotos/Beta.jpg", "/Fotos/epsilon.jpg", "/Fotos/gamma.jpg"])
        // size DESC con desempate id DESC (§4): alfa(300) → epsilon(id 4, 200) → Beta(id 1, 200) → gamma(100).
        try XCTAssertEqual(try catalog.listar(sort: .size).map(\.path),
                       ["/fotos/alfa.jpg", "/Fotos/epsilon.jpg", "/Fotos/Beta.jpg", "/Fotos/gamma.jpg"])
    }

    static func testPaginationCoversAllRowsExactlyOnce() throws {
        let catalog = try makeCatalog()
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/a.jpg", mtime: 10))
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/b.jpg", mtime: 20))
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/c.jpg", mtime: 30))
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/d.jpg", mtime: 40))

        let all = try catalog.listar(sort: .old)
        let page0 = try catalog.listar(sort: .old, limit: 2, offset: 0)
        let page1 = try catalog.listar(sort: .old, limit: 2, offset: 2)
        try XCTAssertEqual(page0.map(\.id) + page1.map(\.id), all.map(\.id)) // cobertura sin solapes ni huecos
        try XCTAssertEqual(try catalog.countFiles(), 4)

        // OFFSET más allá del final ⇒ vacío, no error (§4 LIMIT/OFFSET estándar SQLite).
        try XCTAssertTrue(try catalog.listar(sort: .old, limit: 2, offset: 10).isEmpty)
    }

    // MARK: - Filtros compuestos de `listar` (whereClauses §7 M1)

    static func testFiltersCompose() throws {
        let catalog = try makeCatalog()
        let photoA = try catalog.insertFile(FileDraft(path: "/Fotos/a.jpg", mtime: 50, size: 100))
        let videoB = try catalog.insertFile(FileDraft(path: "/Fotos/b.mp4", mtime: 60, isVideo: 1, size: 900))
        let favC = try catalog.insertFile(FileDraft(path: "/Fotos/c.jpg", mtime: 70))
        _ = try catalog.setFavorite(fileId: favC, favorite: true)
        let trashedD = try catalog.insertFile(FileDraft(path: "/Fotos/d.jpg", mtime: 80))
        try catalog.moveToTrash(ids: [trashedD])

        // Default oculta papelera; orden reciente por mtime.
        try XCTAssertEqual(try catalog.listar().map(\.path), ["/Fotos/c.jpg", "/Fotos/b.mp4", "/Fotos/a.jpg"])
        try XCTAssertEqual(try catalog.countFiles(), 3)

        // mediaType 0/1 sobre la columna is_video del DDL §4.
        var soloVideos = GalleryFilter()
        soloVideos.mediaType = 1
        try XCTAssertEqual(try catalog.listar(filter: soloVideos).map(\.id), [videoB])
        var soloFotos = GalleryFilter()
        soloFotos.mediaType = 0
        try XCTAssertEqual(try catalog.listar(filter: soloFotos).map(\.id), [favC, photoA]) // recientes primero

        // onlyFavorites (favorable=1 y no en papelera: facets usan la misma regla §4).
        var favs = GalleryFilter()
        favs.onlyFavorites = true
        try XCTAssertEqual(try catalog.listar(filter: favs).map(\.id), [favC])
        try XCTAssertEqual(try catalog.countFiles(filter: favs), 1)

        // includeTrashed re-introduce la fila tirada (mtime 80 → primera del reciente).
        var inclAll = GalleryFilter()
        inclAll.includeTrashed = true
        try XCTAssertEqual(try catalog.listar(filter: inclAll).map(\.id), [trashedD, favC, videoB, photoA])

        // albumId + includeTrashed componen (EXISTS sobre album_files del DDL §4).
        let album = try catalog.createAlbum(name: "Mix")
        try catalog.addToAlbum(albumId: album, fileIds: [videoB, trashedD])
        var porAlbum = GalleryFilter()
        porAlbum.albumId = album
        try XCTAssertEqual(try catalog.listar(filter: porAlbum).map(\.id), [videoB]) // D fuera (papelera)
        porAlbum.includeTrashed = true
        try XCTAssertEqual(try catalog.listar(filter: porAlbum).map(\.id), [trashedD, videoB])

        // category vía analyses (tabla del DDL §4; el escritor público llega en M6 — aquí siembra raw).
        try catalog.queue.write { db in
            try db.execute(sql: "INSERT INTO analyses(file_id, category) VALUES (\(photoA), 'playa')")
        }
        var porCategoria = GalleryFilter()
        porCategoria.category = "playa"
        try XCTAssertEqual(try catalog.listar(filter: porCategoria).map(\.id), [photoA])
    }

    // MARK: - Facetas cacheadas (doble clave §7 M1; patrón _gen_cat de Windows)

    static func testFacetsTrackOwnWritesDespiteDataVersion() throws {
        let catalog = try makeCatalog()
        let base = try catalog.facets()
        try XCTAssertEqual(base.active, 0); try XCTAssertEqual(base.favorites, 0)
        try XCTAssertEqual(base.videos, 0); try XCTAssertEqual(base.trashed, 0)

        let p1 = try catalog.insertFile(FileDraft(path: "/Fotos/a.jpg", mtime: 10))
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/b.mp4", mtime: 20, isVideo: 1))
        _ = try catalog.setFavorite(fileId: p1, favorite: true)

        // Escrituras del propio proceso: PRAGMA data_version NO las refleja (sondeo §8), así que
        // la generación local de FacetBox es la que invalida — estos asserts ejercitan justo eso.
        var f = try catalog.facets()
        try XCTAssertEqual(f.active, 2); try XCTAssertEqual(f.favorites, 1)
        try XCTAssertEqual(f.videos, 1); try XCTAssertEqual(f.trashed, 0)

        // Estabilidad sin mutaciones intermedias (ruta de caché).
        try XCTAssertEqual(try catalog.facets(), f)

        _ = try catalog.insertFile(FileDraft(path: "/Fotos/c.jpg", mtime: 30))
        try catalog.moveToTrash(ids: [p1]) // el favorable va a papelera → deja de contar como favorite
        f = try catalog.facets()
        try XCTAssertEqual(f.active, 2); try XCTAssertEqual(f.favorites, 0)
        try XCTAssertEqual(f.videos, 1); try XCTAssertEqual(f.trashed, 1)
    }

    /// Escritor EXTERNO (otra conexión sobre el mismo fichero): la invalidación recae en
    /// `PRAGMA data_version`, segunda clave de la caché (§7 M1; coherente con gui_web/api.py).
    static func testFacetsInvalidateOnExternalWriterCommit() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("SaturnMacTests", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let sharedPath = dir.appendingPathComponent(UUID().uuidString + ".sqlite").path

        let catalogA = try CatalogDB(path: sharedPath)
        let catalogB = try CatalogDB(path: sharedPath) // conexión independiente = escritor "externo" para A

        _ = try catalogA.insertFile(FileDraft(path: "/Fotos/uno.jpg", mtime: 1))
        try XCTAssertEqual(try catalogA.facets().active, 1) // el caché conserva generación y data_version

        _ = try catalogB.insertFile(FileDraft(path: "/Fotos/dos.jpg", mtime: 2)) // commit externo

        // A no ha mutado nada propio (su generación sigue igual): solo data_version puede invalidar.
        try XCTAssertEqual(try catalogA.facets().active, 2)
    }

    // MARK: - Búsqueda FTS5 trigram (§4 tokenize='trigram', NO unicode61) + fallback LIKE

    static func testSearchFtsTrigramSubstringCaseAndTrash() throws {
        let catalog = try makeCatalog()
        let playaId = try catalog.insertFile(FileDraft(path: "/Fotos/viaje/playa_01.jpg", mtime: 100))
        let montanaId = try catalog.insertFile(FileDraft(path: "/Fotos/viaje/montana_02.jpg", mtime: 200))
        _ = try catalog.insertFile(FileDraft(path: "/Docs/escaneo.png", mtime: 300))
        let vacacionesId = try catalog.insertFile(FileDraft(path: "/Fotos/foto_vacaciones.jpg", mtime: 50))

        // Substring vía índice trigram; orden por mtime DESC como fija CatalogQueries.search.
        try XCTAssertEqual(try catalog.search("viaje").map(\.id), [montanaId, playaId])

        // El tokenizer 'trigram' del DDL §4 pliega mayúsculas por defecto (case_sensitive ausente).
        try XCTAssertEqual(try catalog.search("PLAYA").map(\.id), [playaId])

        // Substring dentro de palabra (lo que unicode61 NO daría): "acion" ⊂ "vacaciones".
        try XCTAssertEqual(try catalog.search("acion").map(\.id), [vacacionesId])

        // Límite explícito (§7 M1: paginar resultados de búsqueda).
        try XCTAssertEqual(try catalog.search("viaje", limit: 1).map(\.id), [montanaId])

        // La papelera se excluye salvo filter.includeTrashed (mismo criterio que listar).
        try catalog.moveToTrash(ids: [montanaId])
        try XCTAssertEqual(try catalog.search("viaje").map(\.id), [playaId])
        var inclAll = GalleryFilter()
        inclAll.includeTrashed = true
        try XCTAssertEqual(try catalog.search("viaje", filter: inclAll).map(\.id), [montanaId, playaId])

        // Consultas vacías/blancas ⇒ sin resultados y sin lanzar (guard del fallback LIKE).
        try XCTAssertTrue(try catalog.search("").isEmpty)
        try XCTAssertTrue(try catalog.search("   ").isEmpty)
    }

    static func testSearchLikeFallbackEscapesMetacharacters() throws {
        let catalog = try makeCatalog()
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/mana.jpg", mtime: 10))
        // Pares reales vs. señuelo: sin escape, los metacaracteres actuarían como comodines.
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/a_b.jpg", mtime: 20)) // real para "_b"
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/ab.jpg", mtime: 30))  // señuelo (casa sin escape)
        let pctReal = try catalog.insertFile(FileDraft(path: "/Fotos/50%.jpg", mtime: 40))
        _ = try catalog.insertFile(FileDraft(path: "/Fotos/50X.jpg", mtime: 50)) // señuelo (casa sin escape)

        // Query de 2 chars ⇒ < 3 útiles → rama LIKE (ftsMatchTerm nil, §4 trigram no resuelve).
        try XCTAssertEqual(try catalog.search("an").map(\.path), ["/Fotos/mana.jpg"])
        try XCTAssertEqual(try catalog.search("_b").map(\.path), ["/Fotos/a_b.jpg"]) // escape real: el señuelo ab.jpg NO casa
        // Literal "%": el patrón escapado '%\%%' solo casa el "%" real, no el comodín del señuelo.
        try XCTAssertEqual(try catalog.search("0%").map(\.id), [pctReal])
    }

    // MARK: - Unit tests puros de CatalogSQL (escapado SQLite)

    static func testCatalogSqlLiterals() throws {
        try XCTAssertEqual(CatalogSQL.int(nil), "NULL")
        try XCTAssertEqual(CatalogSQL.int(42), "42")
        try XCTAssertEqual(CatalogSQL.quote("O'Brien"), "'O''Brien'") // doblando '' (escape completo SQLite)
        try XCTAssertEqual(CatalogSQL.likeLiteral("%"), "'\\%'")      // metacarácter escapado, sin envolventes
        try XCTAssertEqual(CatalogSQL.likeContains("a_b"), "'%a\\_b%'") // solo los % envolventes son comodines

        try XCTAssertNil(CatalogSQL.ftsMatchTerm("ab"))  // < 3 caracteres útiles ⇒ cae a LIKE
        try XCTAssertNil(CatalogSQL.ftsMatchTerm("   "))
        try XCTAssertEqual(CatalogSQL.ftsMatchTerm("  viaje "), "\"viaje\"")            // trim + frase entre comillas
        try XCTAssertEqual(CatalogSQL.ftsMatchTerm("ab\"c"), "\"ab\"\"c\"")             // internas duplicadas
    }
}

// MARK: - Rendimiento §7 M1 (20.000 filas sembradas)

enum CatalogPerformanceTests {

    /// Objetivos de la §7 con 20.000 filas: primera página del galería < 10 ms y búsqueda FTS5 < 15 ms.
    /// Siembra vía INSERTs por lotes sobre la cola pública (40 statements × 500 filas); los triggers
    /// FTS fila-a-fila del DDL §4 mantienen files_fts sincronizado sin código extra.
    static func testListarAndFtsUnderBlueprintBudgets() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()

        var start = 0
        while start < 20_000 {
            let end = min(start + 500, 20_000)
            var values: [String] = []
            values.reserveCapacity(end - start)
            for i in start..<end {
                // Un 2 % de las rutas lleva el token "viaje" (400 coincidencias deterministas).
                let name = (i % 50 == 0) ? "viaje_\(i).jpg" : "pool_\(i).jpg"
                values.append("('/Fotos/pool/\(name)', \(Double(i)), \((i % 977) + 1), \(i % 5 == 0 ? 1 : 0))")
            }
            let sql = "INSERT INTO files(path, mtime, size, is_video) VALUES " + values.joined(separator: ", ")
            try catalog.queue.write { db in try db.execute(sql: sql) }
            start = end
        }
        try XCTAssertEqual(try catalog.countFiles(), 20_000)

        // Warm-up: la primera medición en frío mediría disco, no el plan de consulta (§4 índices).
        _ = try catalog.listar(limit: 120)
        var bestListar = Double.greatestFiniteMagnitude
        for _ in 0..<3 {
            let t0 = Date()
            _ = try catalog.listar(limit: 120)
            bestListar = min(bestListar, Date().timeIntervalSince(t0))
        }
        try XCTAssertLessThan(bestListar, 0.010, "listar(limit:120) sobre 20k debe ser < 10 ms (§7 M1); medido: " + String(format: "%.3f", bestListar * 1000) + " ms")

        _ = try catalog.search("viaje") // warm-up FTS
        var bestSearch = Double.greatestFiniteMagnitude
        for _ in 0..<3 {
            let t0 = Date()
            let hits = try catalog.search("viaje")
            bestSearch = min(bestSearch, Date().timeIntervalSince(t0))
            try XCTAssertEqual(hits.count, 400) // i % 50 == 0 para i en 0..<20_000
        }
        try XCTAssertLessThan(bestSearch, 0.015, "búsqueda FTS5 trigram debe ser < 15 ms (§7 M1); medido: " + String(format: "%.3f", bestSearch * 1000) + " ms")
    }
}


extension CatalogQueryTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testListarSortsAllGalleryOrders", CatalogQueryTests.testListarSortsAllGalleryOrders),
    ("testPaginationCoversAllRowsExactlyOnce", CatalogQueryTests.testPaginationCoversAllRowsExactlyOnce),
    ("testFiltersCompose", CatalogQueryTests.testFiltersCompose),
    ("testFacetsTrackOwnWritesDespiteDataVersion", CatalogQueryTests.testFacetsTrackOwnWritesDespiteDataVersion),
    ("testFacetsInvalidateOnExternalWriterCommit", CatalogQueryTests.testFacetsInvalidateOnExternalWriterCommit),
    ("testSearchFtsTrigramSubstringCaseAndTrash", CatalogQueryTests.testSearchFtsTrigramSubstringCaseAndTrash),
    ("testSearchLikeFallbackEscapesMetacharacters", CatalogQueryTests.testSearchLikeFallbackEscapesMetacharacters),
    ("testCatalogSqlLiterals", CatalogQueryTests.testCatalogSqlLiterals),
        ]
    }
}
extension CatalogPerformanceTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testListarAndFtsUnderBlueprintBudgets", CatalogPerformanceTests.testListarAndFtsUnderBlueprintBudgets),
        ]
    }
}
