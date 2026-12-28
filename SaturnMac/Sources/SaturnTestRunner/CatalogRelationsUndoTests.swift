import Foundation
import GRDB
import SaturnStorage

// Aceptación M1 (§7): CRUD de álbumes, personas/rostros y temáticas (con el orden `.tematica`),
// más la pila de deshacer `corrections` — peek no destructivo, undo LIFO y filtro por kind.
enum CatalogRelationsUndoTests {

    private static func makeCatalog() throws -> CatalogDB {
        try CatalogDB.makeTemporaryForTesting()
    }

    // MARK: - Álbumes (DDL §4: name UNIQUE, album_files PK compuesta)

    static func testAlbumsIdempotentMembershipAndCoverPath() throws {
        let catalog = try makeCatalog()
        let album = try catalog.createAlbum(name: "Verano")
        try XCTAssertEqual(album, try catalog.createAlbum(name: "Verano")) // INSERT OR IGNORE + SELECT ⇒ mismo id

        let f1 = try catalog.insertFile(FileDraft(path: "/Fotos/uno.jpg", mtime: 30))
        let f2 = try catalog.insertFile(FileDraft(path: "/Fotos/dos.jpg", mtime: 20))
        let f3 = try catalog.insertFile(FileDraft(path: "/Fotos/tres.jpg", mtime: 10))

        try catalog.addToAlbum(albumId: album, fileIds: [f3, f1])
        try catalog.addToAlbum(albumId: album, fileIds: [f3, f2]) // re-ejecución idempotente (PK compuesta)
        try XCTAssertEqual(try catalog.albumFileIds(albumId: album), [f1, f2, f3].sorted()) // ORDER BY file_id ASC

        // Filtro por álbum compone con la papelera (§4 EXISTS sobre album_files).
        try catalog.moveToTrash(ids: [f2])
        var porAlbum = GalleryFilter()
        porAlbum.albumId = album
        try XCTAssertEqual(try catalog.listar(filter: porAlbum).map(\.id), [f1, f3])   // miembros sin papelera, mtime 30 > 10
        porAlbum.includeTrashed = true
        try XCTAssertEqual(try catalog.listar(filter: porAlbum).map(\.id), [f1, f2, f3]) // includeTrashed: mtime 30 > 20 > 10

        // Portada resuelta por LEFT JOIN (alias cover_path; NO es columna del DDL §4).
        try catalog.setAlbumCover(albumId: album, fileId: f3)
        try XCTAssertEqual(try catalog.listAlbums().first?.coverPath, "/Fotos/tres.jpg")
        try catalog.setAlbumCover(albumId: album, fileId: nil) // CatalogSQL.int(nil) = NULL
        try XCTAssertNil(try catalog.listAlbums().first?.coverPath)

        // Remoción parcial y orden de listado NOCASE por nombre.
        try catalog.removeFromAlbum(albumId: album, fileIds: [f1])
        try XCTAssertEqual(try catalog.albumFileIds(albumId: album), [f2, f3].sorted())
        _ = try catalog.createAlbum(name: "aviso") // 'a' < 'V' con COLLATE NOCASE (§4/GallerySort.name)
        try XCTAssertEqual(try catalog.listAlbums().map(\.name), ["aviso", "Verano"])
    }

    static func testAlbumNameUniquenessIsBinaryPerDDL() throws {
        let catalog = try makeCatalog()
        // El DDL §4 usa UNIQUE por defecto (collation BINARY): difieren de case, ids distintos.
        let upper = try catalog.createAlbum(name: "Verano")
        let lower = try catalog.createAlbum(name: "verano")
        try XCTAssertNotEqual(upper, lower)
        try XCTAssertEqual(try catalog.listAlbums().count, 2)
    }

    // MARK: - Personas y rostros (face_links UNIQUE(file_id, bbox, time_ms))

    private static func acceptedCount(_ catalog: CatalogDB, person id: Int) throws -> Int {
        guard let row = try catalog.listPersons().first(where: { $0.id == id }) else { return -1 }
        return row.acceptedFaceCount
    }

    static func testPersonOrderingRenameAndFaceConflictRelink() throws {
        let catalog = try makeCatalog()
        let ana = try catalog.createPerson(name: "Ana")
        let beto = try catalog.createPerson(name: nil) // name nullable (§4); COALESCE '' ordena primero

        var people = try catalog.listPersons()
        try XCTAssertEqual(people.map(\.id), [beto, ana]) // sin nombre → "" gana; luego "Ana" (NOCASE ASC)

        try catalog.renamePerson(id: beto, name: "Beto")
        people = try catalog.listPersons()
        try XCTAssertEqual(people.map(\.name), ["Ana", "Beto"]) // NOCASE: A < B

        let fA = try catalog.insertFile(FileDraft(path: "/Fotos/rostro_a.jpg", mtime: 10))
        try catalog.linkFace(fileId: fA, bboxJSON: "[10,20,30,40]", timeMs: -1, personId: ana, state: "accepted")
        try XCTAssertEqual(try acceptedCount(catalog, person: ana), 1)

        // Re-enlazar la MISMA caja (UNIQUE §4) actualiza persona/estado en vez de duplicar fila:
        // si el ON CONFLICT fallara y se insertara una segunda fila, Ana seguiría contando 1.
        try catalog.linkFace(fileId: fA, bboxJSON: "[10,20,30,40]", timeMs: -1, personId: beto, state: "rejected")
        try XCTAssertEqual(try acceptedCount(catalog, person: ana), 0) // la fila se movió a Beto/rejected
        try XCTAssertEqual(try acceptedCount(catalog, person: beto), 0)

        try catalog.linkFace(fileId: fA, bboxJSON: "[10,20,30,40]", timeMs: -1, personId: beto, state: "accepted")
        try XCTAssertEqual(try acceptedCount(catalog, person: beto), 1)

        // deletePerson desvincula a mano (person_id es REFERENCES sin cascade en el DDL §4).
        try catalog.deletePerson(id: beto)
        try XCTAssertFalse(try catalog.listPersons().contains { $0.id == beto })
        try XCTAssertEqual(try catalog.listPersons().map(\.id), [ana])
        // La caja queda re-enlazable tras la desvinculación (mismo UNIQUE, ahora sin persona).
        try catalog.linkFace(fileId: fA, bboxJSON: "[10,20,30,40]", timeMs: -1, personId: nil)
    }

    static func testListarByPersonOnlyAcceptedFaces() throws {
        let catalog = try makeCatalog()
        let ana = try catalog.createPerson(name: "Ana")
        let fA = try catalog.insertFile(FileDraft(path: "/Fotos/foto_a.jpg", mtime: 30)) // accepted
        let fB = try catalog.insertFile(FileDraft(path: "/Fotos/foto_b.jpg", mtime: 20)) // auto → no cuenta
        let fC = try catalog.insertFile(FileDraft(path: "/Fotos/foto_c.jpg", mtime: 10))

        try catalog.linkFace(fileId: fA, bboxJSON: "[1,1,2,2]", timeMs: -1, personId: ana, state: "accepted")
        try catalog.linkFace(fileId: fB, bboxJSON: "[3,3,4,4]", timeMs: -1, personId: ana, state: "auto")
        try catalog.linkFace(fileId: fC, bboxJSON: "[5,5,6,6]", timeMs: -1, personId: ana, state: "rejected") // rejected no cuenta

        var filter = GalleryFilter()
        filter.personId = ana
        try XCTAssertEqual(try catalog.listar(filter: filter).map(\.id), [fA]) // solo state='accepted' (§4)

        try catalog.linkFace(fileId: fB, bboxJSON: "[3,3,4,4]", timeMs: -1, personId: ana, state: "accepted")
        try XCTAssertEqual(try catalog.listar(filter: filter).map(\.id), [fA, fB]) // ON CONFLICT actualizó la fila; recientes primero
    }

    // MARK: - Temáticas personalizadas + override por archivo (§4 tablas dedicated)

    static func testTematicaOverrideOrderingAndRemoval() throws {
        let catalog = try makeCatalog()
        let f1 = try catalog.insertFile(FileDraft(path: "/Fotos/uno.jpg", mtime: 10))
        let f2 = try catalog.insertFile(FileDraft(path: "/Fotos/dos.jpg", mtime: 20))
        let f3 = try catalog.insertFile(FileDraft(path: "/Fotos/tres.jpg", mtime: 30))
        let f4 = try catalog.insertFile(FileDraft(path: "/Fotos/cuatro.jpg", mtime: 40))

        let veranoId = try catalog.createTematica(name: "verano")
        try XCTAssertEqual(veranoId, try catalog.createTematica(name: "verano")) // UNIQUE + OR IGNORE ⇒ mismo id
        _ = try catalog.createTematica(name: "Navidad")
        // Listado NOCASE por nombre (§4/GallerySort.name): 'N' < 'v'.
        try XCTAssertEqual(try catalog.listTemáticasPublic().map(\.name), ["Navidad", "verano"])

        try catalog.setFileTematicaOverride(fileId: f1, tematica: "verano")
        try catalog.setFileTematicaOverride(fileId: f3, tematica: "Navidad")
        // Override fuera de custom_tematicas: COALESCE cae al texto crudo del override (orden .tematica).
        try catalog.setFileTematicaOverride(fileId: f4, tematica: "tema_huerfano")

        // Orden §7 M1: con temática primero (NOCASE ASC), sin temática al final por mtime DESC.
        try XCTAssertEqual(try catalog.listar(sort: .tematica).map(\.path),
                       ["/Fotos/tres.jpg",   // Navidad
                        "/Fotos/cuatro.jpg", // tema_huerfano ('N' < 't' < 'v' en BINARY)
                        "/Fotos/uno.jpg",    // verano
                        "/Fotos/dos.jpg"])   // NULL → grupo final

        // Empate de temática ⇒ desempate mtime DESC (GallerySort.tematica).
        try catalog.setFileTematicaOverride(fileId: f1, tematica: "Navidad") // upsert ON CONFLICT(file_id)
        try XCTAssertEqual(try catalog.listar(sort: .tematica).map(\.path),
                       ["/Fotos/tres.jpg", // Navidad, mtime 30
                        "/Fotos/uno.jpg",  // Navidad, mtime 10
                        "/Fotos/cuatro.jpg",
                        "/Fotos/dos.jpg"])

        // nil ⇒ DELETE de la fila override: f3 vuelve al grupo NULL (mtime DESC entre nulos).
        try catalog.setFileTematicaOverride(fileId: f3, tematica: nil)
        try XCTAssertEqual(try catalog.listar(sort: .tematica).map(\.path),
                       ["/Fotos/uno.jpg",    // Navidad (override movido arriba)
                        "/Fotos/cuatro.jpg", // tema_huerfano ('N' < 't')
                        "/Fotos/tres.jpg",   // NULL, mtime 30
                        "/Fotos/dos.jpg"])   // NULL, mtime 20
    }

    // MARK: - Pila de deshacer `corrections` (Cmd+Z; 1:1 con catalog.py de Windows)

    static func testCorrectionStackPeekUndoLifoByKind() throws {
        let catalog = try makeCatalog()

        // Pila vacía: peek y undo devuelven nil sin lanzar.
        try XCTAssertNil(try catalog.peekLastCorrection())
        try XCTAssertNil(try catalog.undoLastCorrection())

        let f = try catalog.insertFile(FileDraft(path: "/Fotos/cara.jpg", mtime: 10))
        let p = try catalog.createPerson(name: "Ana")
        let jsonFA = "{\"bbox\":\"[1,2,3,4]\",\"motivo\":\"duplicada ñ\"}" // UTF-8 + comillas internas

        let faId = try catalog.recordCorrection(kind: "face_assign", fileId: f, personId: p, payloadJSON: jsonFA)
        let frId = try catalog.recordCorrection(kind: "face_reject", fileId: f)
        let pmId = try catalog.recordCorrection(kind: "person_merge", personId: p, payloadJSON: "{\"from\":2,\"to\":1}")
        let fr2Id = try catalog.recordCorrection(kind: "face_reject", fileId: f)

        // rowid ascendente (inserción simple, sin concurrent writers en el test).
        try XCTAssertLessThan(faId, frId); try XCTAssertLessThan(frId, pmId); try XCTAssertLessThan(pmId, fr2Id)

        // peek NO destructivo, siempre el último global (ORDER BY id DESC LIMIT 1).
        try XCTAssertEqual(try catalog.peekLastCorrection()?.id, fr2Id)
        try XCTAssertEqual(try catalog.peekLastCorrection()?.kind, "face_reject")
        try XCTAssertNil(try catalog.peekLastCorrection()?.payload) // columnas opcionales NULL decodifican nil

        // undo global ⇒ LIFO estricto.
        let poppedFR2 = try catalog.undoLastCorrection()
        try XCTAssertEqual(poppedFR2?.id, fr2Id)
        try XCTAssertEqual(poppedFR2?.kind, "face_reject")

        // peek filtrado por kind (§7 M1: deshacer solo el último de una clase).
        let pmPeek = try catalog.peekLastCorrection(kind: "person_merge")
        try XCTAssertEqual(pmPeek?.id, pmId)
        try XCTAssertEqual(pmPeek?.payload, "{\"from\":2,\"to\":1}")
        try XCTAssertNil(pmPeek?.fileId) // person_merge no lleva file_id

        // undo por kind salta los ya extraídos: el face_reject restante es el original (frId).
        let poppedFR = try catalog.undoLastCorrection(kind: "face_reject")
        try XCTAssertEqual(poppedFR?.id, frId)
        try XCTAssertEqual(poppedFR?.fileId, f)

        // Global ahora es person_merge; su undo devuelve el payload crudo EXACTO (TEXT §4).
        try XCTAssertEqual(try catalog.peekLastCorrection()?.id, pmId)
        let poppedPM = try catalog.undoLastCorrection()
        try XCTAssertEqual(poppedPM?.id, pmId)
        let poppedFA = try catalog.undoLastCorrection(kind: "face_assign")
        try XCTAssertEqual(poppedFA?.payload, jsonFA) // roundtrip UTF-8 + comillas escapadas ''→raw
        try XCTAssertEqual(poppedFA?.fileId, f)
        try XCTAssertEqual(poppedFA?.personId, p)

        // Pila agotada ⇒ nil en ambos modos (peek no resurrecta nada).
        try XCTAssertNil(try catalog.peekLastCorrection())
        try XCTAssertNil(try catalog.undoLastCorrection(kind: "face_reject"))
    }
}


extension CatalogRelationsUndoTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testAlbumsIdempotentMembershipAndCoverPath", CatalogRelationsUndoTests.testAlbumsIdempotentMembershipAndCoverPath),
    ("testAlbumNameUniquenessIsBinaryPerDDL", CatalogRelationsUndoTests.testAlbumNameUniquenessIsBinaryPerDDL),
    ("testPersonOrderingRenameAndFaceConflictRelink", CatalogRelationsUndoTests.testPersonOrderingRenameAndFaceConflictRelink),
    ("testListarByPersonOnlyAcceptedFaces", CatalogRelationsUndoTests.testListarByPersonOnlyAcceptedFaces),
    ("testTematicaOverrideOrderingAndRemoval", CatalogRelationsUndoTests.testTematicaOverrideOrderingAndRemoval),
    ("testCorrectionStackPeekUndoLifoByKind", CatalogRelationsUndoTests.testCorrectionStackPeekUndoLifoByKind),
        ]
    }
}
