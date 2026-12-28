import Foundation
import SaturnCore
import SaturnMedia
import SaturnStorage

// Aceptación Hito M5 (§7): Álbumes, Personas (renombrar, fusionar, portada, «No pertenece»,
// «No es persona», «Solo estas personas…»), Carpetas reales en disco + SQLite (crear,
// renombrar, agrupar, mover, sacar a padre), Papelera + vaciado definitivo, `Cmd+Z` real
// y concurrencia de acciones ligeras sin bloqueo durante trabajo pesado en segundo plano.

enum M5OperationsTests {

    private static func makeTempDir(_ tag: String) throws -> URL {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("SaturnM5Tests-\(tag)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    // MARK: - 1. Álbumes: resumen con conteo/portada, renombrar con Cmd+Z y borrar

    static func testAlbumSummariesRenameUndoAndDelete() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let f1 = try catalog.insertFile(FileDraft(path: "/Fotos/playa1.jpg", mtime: 100))
        let f2 = try catalog.insertFile(FileDraft(path: "/Fotos/playa2.jpg", mtime: 200))
        let albumId = try catalog.createAlbum(name: "Vacaciones")
        try catalog.addToAlbum(albumId: albumId, fileIds: [f1, f2])

        let summaries = try catalog.listAlbumSummaries()
        try XCTAssertEqual(summaries.count, 1)
        try XCTAssertEqual(summaries[0].fileCount, 2)
        // Sin cover explícito, cae al archivo más reciente del álbum.
        try XCTAssertEqual(summaries[0].coverPath, "/Fotos/playa2.jpg")

        // Renombrar + Cmd+Z restaura el nombre anterior.
        try catalog.renameAlbum(id: albumId, to: "Verano 2026")
        try XCTAssertEqual(try catalog.listAlbumSummaries().first?.name, "Verano 2026")
        let undone = try XCTUnwrap(try catalog.applyUndoLastCorrection())
        try XCTAssertEqual(undone.kind, "album_rename")
        try XCTAssertEqual(try catalog.listAlbumSummaries().first?.name, "Vacaciones")

        // Borrar álbum poda `album_files` sin borrar los archivos del catálogo.
        try catalog.deleteAlbum(id: albumId)
        try XCTAssertTrue(try catalog.listAlbumSummaries().isEmpty)
        try XCTAssertEqual(try catalog.countFiles(), 2)
    }

    // MARK: - 2. Personas: renombrar, portada, fusionar y deshacer con Cmd+Z

    static func testPersonMergeAndRenameUndoRestoresState() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let f1 = try catalog.insertFile(FileDraft(path: "/Fotos/a.jpg", mtime: 10))
        let f2 = try catalog.insertFile(FileDraft(path: "/Fotos/b.jpg", mtime: 20))

        let ana = try catalog.createPerson(name: "Ana")
        let anaDup = try catalog.createPerson(name: "Ana duplicada")
        try catalog.linkFace(fileId: f1, bboxJSON: "[10,10,110,110]", personId: ana, state: "accepted")
        try catalog.linkFace(fileId: f2, bboxJSON: "[20,20,120,120]", personId: anaDup, state: "accepted")
        try catalog.setPersonCover(personId: anaDup, fileId: f2, bboxJSON: "[20,20,120,120]")

        // Renombrar con undo y deshacer.
        try catalog.renamePersonWithUndo(id: ana, name: "Ana M.")
        try XCTAssertEqual(try catalog.listPersonSummaries().first(where: { $0.id == ana })?.name, "Ana M.")
        _ = try catalog.applyUndoLastCorrection()
        try XCTAssertEqual(try catalog.listPersonSummaries().first(where: { $0.id == ana })?.name, "Ana")

        // Fusionar `anaDup` en `ana`: traslada rostros, hereda portada y borra origen.
        try catalog.mergePerson(sourceId: anaDup, into: ana)
        let afterMerge = try catalog.listPersonSummaries()
        try XCTAssertEqual(afterMerge.count, 1)
        try XCTAssertEqual(afterMerge[0].id, ana)
        try XCTAssertEqual(afterMerge[0].acceptedFaceCount, 2)
        try XCTAssertEqual(afterMerge[0].coverFileId, f2)

        // Cmd+Z deshace la fusión: recrea la persona origen y le devuelve su rostro.
        let undone = try XCTUnwrap(try catalog.applyUndoLastCorrection())
        try XCTAssertEqual(undone.kind, "person_merge")
        let afterUndo = try catalog.listPersonSummaries()
        try XCTAssertEqual(afterUndo.count, 2)
        try XCTAssertTrue(afterUndo.contains(where: { $0.name == "Ana duplicada" && $0.acceptedFaceCount == 1 }))
        try XCTAssertEqual(afterUndo.first(where: { $0.id == ana })?.acceptedFaceCount, 1)
    }

    // MARK: - 3. «No pertenece», «No es persona» (con Cmd+Z) y «Solo estas personas…»

    static func testPersonFaceActionsAndOnlyThesePersonsFilter() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        let fSoloAna = try catalog.insertFile(FileDraft(path: "/Fotos/solo_ana.jpg", mtime: 10))
        let fAnaLuis = try catalog.insertFile(FileDraft(path: "/Fotos/ana_luis.jpg", mtime: 20))
        let fTodos = try catalog.insertFile(FileDraft(path: "/Fotos/todos.jpg", mtime: 30))

        let ana = try catalog.createPerson(name: "Ana")
        let luis = try catalog.createPerson(name: "Luis")
        let carlos = try catalog.createPerson(name: "Carlos")

        try catalog.linkFace(fileId: fSoloAna, bboxJSON: "[1,1,50,50]", personId: ana, state: "accepted")
        try catalog.linkFace(fileId: fAnaLuis, bboxJSON: "[1,1,50,50]", personId: ana, state: "accepted")
        try catalog.linkFace(fileId: fAnaLuis, bboxJSON: "[60,1,110,50]", personId: luis, state: "accepted")
        try catalog.linkFace(fileId: fTodos, bboxJSON: "[1,1,50,50]", personId: ana, state: "accepted")
        try catalog.linkFace(fileId: fTodos, bboxJSON: "[60,1,110,50]", personId: luis, state: "accepted")
        try catalog.linkFace(fileId: fTodos, bboxJSON: "[120,1,170,50]", personId: carlos, state: "accepted")

        // «Solo estas personas…»: [Ana] ⇒ solo `fSoloAna`.
        let soloAna = try catalog.listarFilesOnlyPersons(personIds: [ana])
        try XCTAssertEqual(soloAna.map(\.id), [fSoloAna])

        // «Solo estas personas…»: [Ana, Luis] ⇒ solo `fAnaLuis` (excluye `fTodos` donde está Carlos).
        let soloAnaLuis = try catalog.listarFilesOnlyPersons(personIds: [ana, luis])
        try XCTAssertEqual(soloAnaLuis.map(\.id), [fAnaLuis])

        // «No pertenece» (`unassignFaceLink`) + Cmd+Z.
        let carlosLinks = try catalog.listFaceLinks(personId: carlos)
        try XCTAssertEqual(carlosLinks.count, 1)
        try catalog.unassignFaceLink(id: carlosLinks[0].id)
        try XCTAssertTrue(try catalog.listFaceLinks(personId: carlos).isEmpty)
        // Ahora `fTodos` solo tiene a Ana y Luis aceptados.
        try XCTAssertEqual(Set(try catalog.listarFilesOnlyPersons(personIds: [ana, luis]).map(\.id)), Set([fAnaLuis, fTodos]))

        // Deshacer devuelve a Carlos y `fTodos` vuelve a quedar fuera de [Ana, Luis].
        _ = try catalog.applyUndoLastCorrection()
        try XCTAssertEqual(try catalog.listarFilesOnlyPersons(personIds: [ana, luis]).map(\.id), [fAnaLuis])

        // «No es persona» (`rejectFaceLink`) + Cmd+Z.
        try catalog.rejectFaceLink(id: carlosLinks[0].id)
        try XCTAssertTrue(try catalog.listFaceLinks(personId: carlos).isEmpty)
        _ = try catalog.applyUndoLastCorrection()
        try XCTAssertEqual(try catalog.listFaceLinks(personId: carlos).count, 1)
    }

    // MARK: - 4. Operaciones reales de carpetas en disco + SQLite (§7 M5)

    static func testFolderOperationsReflectInDiskAndCatalog() throws {
        let root = try makeTempDir("folders")
        defer { try? FileManager.default.removeItem(at: root) }

        let catalog = try CatalogDB.makeTemporaryForTesting()
        let ops = FolderOperations(catalog: catalog)

        // Crear dos archivos reales en la raíz.
        let aURL = root.appendingPathComponent("foto_a.jpg").standardizedFileURL
        let bURL = root.appendingPathComponent("foto_b.jpg").standardizedFileURL
        try Data("a".utf8).write(to: aURL)
        try Data("b".utf8).write(to: bURL)
        _ = try catalog.insertFile(FileDraft(path: aURL.path, mtime: 10, dirPath: root.standardizedFileURL.path))
        _ = try catalog.insertFile(FileDraft(path: bURL.path, mtime: 20, dirPath: root.standardizedFileURL.path))

        // 1) Agrupar en nueva carpeta «Viaje».
        let viajeURL = try ops.groupItems([aURL, bURL], intoNewFolderNamed: "Viaje", inside: root)
        try XCTAssertTrue(FileManager.default.fileExists(atPath: viajeURL.appendingPathComponent("foto_a.jpg").path))
        try XCTAssertFalse(FileManager.default.fileExists(atPath: aURL.path))
        try XCTAssertEqual(try catalog.listarInFolder(dirPath: viajeURL.path).count, 2)

        // 2) Renombrar «Viaje» → «Viaje_Japon» (debe reflejarse en disco, `files` y búsqueda FTS5).
        let japonURL = try ops.renameFolder(at: viajeURL, to: "Viaje_Japon")
        try XCTAssertTrue(FileManager.default.fileExists(atPath: japonURL.appendingPathComponent("foto_b.jpg").path))
        try XCTAssertFalse(FileManager.default.fileExists(atPath: viajeURL.path))
        try XCTAssertEqual(try catalog.listarInFolder(dirPath: japonURL.path).count, 2)
        try XCTAssertEqual(try catalog.search("Viaje_Japon").count, 2)

        // 3) «Sacar a padre»: mueve `foto_a.jpg` de vuelta a `root`.
        let movedBack = try ops.liftToParent(
            itemURL: japonURL.appendingPathComponent("foto_a.jpg"), stopAtRoot: root)
        try XCTAssertEqual(movedBack.standardizedFileURL.path, aURL.path)
        try XCTAssertTrue(FileManager.default.fileExists(atPath: aURL.path))
        try XCTAssertEqual(try catalog.listarInFolder(dirPath: japonURL.path).count, 1)
        try XCTAssertEqual(try catalog.listarInFolder(dirPath: root.path).count, 1)

        // 4) Crear subcarpeta «Destino» y mover `foto_a.jpg` dentro (simula Cmd+arrastre).
        let destinoURL = try ops.createFolder(named: "Destino", inside: root)
        _ = try ops.moveItems([aURL], into: destinoURL)
        try XCTAssertTrue(FileManager.default.fileExists(atPath: destinoURL.appendingPathComponent("foto_a.jpg").path))
        try XCTAssertEqual(try catalog.listarInFolder(dirPath: destinoURL.path).count, 1)
        try XCTAssertEqual(ops.listSubfolders(in: root).map(\.name), ["Destino", "Viaje_Japon"])
    }

    // MARK: - 5. Papelera reversible, Cmd+Z y vaciado definitivo

    static func testTrashMoveUndoAndPermanentEmpty() throws {
        let root = try makeTempDir("trash")
        defer { try? FileManager.default.removeItem(at: root) }

        let catalog = try CatalogDB.makeTemporaryForTesting()
        let ops = FolderOperations(catalog: catalog)

        let fURL = root.appendingPathComponent("borrar.jpg").standardizedFileURL
        try Data("img".utf8).write(to: fURL)
        let fid = try catalog.insertFile(FileDraft(path: fURL.path, mtime: 10, dirPath: root.standardizedFileURL.path))

        // Mover a papelera con undo + restaurar con Cmd+Z.
        try catalog.moveToTrashWithUndo(ids: [fid])
        try XCTAssertEqual(try catalog.listTrashedFiles().count, 1)
        let undone = try XCTUnwrap(try catalog.applyUndoLastCorrection())
        try XCTAssertEqual(undone.kind, "trash_move")
        try XCTAssertTrue(try catalog.listTrashedFiles().isEmpty)

        // Volver a mover a papelera y vaciar definitivamente (incluyendo disco).
        try catalog.moveToTrashWithUndo(ids: [fid])
        let removedCount = try ops.emptyTrashPermanently(deleteDiskFiles: true)
        try XCTAssertEqual(removedCount, 1)
        try XCTAssertTrue(try catalog.listTrashedFiles().isEmpty)
        try XCTAssertEqual(try catalog.countFiles(), 0)
        try XCTAssertFalse(FileManager.default.fileExists(atPath: fURL.path))
    }

    // MARK: - 6. Acciones ligeras concurrentes sin bloqueo durante carga pesada (§7 M5)

    static func testLightActionsNeverBlockDuringBackgroundHeavyWork() throws {
        let catalog = try CatalogDB.makeTemporaryForTesting()
        var ids: [Int] = []
        for i in 0..<200 {
            ids.append(try catalog.insertFile(FileDraft(path: "/Fotos/lote_\(i).jpg", mtime: Double(i))))
        }

        let heavyDone = DispatchSemaphore(value: 0)
        let heavyStarted = DispatchSemaphore(value: 0)

        // Simula una tarea pesada en segundo plano (escaneo / inferencia CPU + lecturas).
        DispatchQueue.global(qos: .utility).async {
            heavyStarted.signal()
            var acc = 0
            for round in 0..<15 {
                _ = try? catalog.listar(limit: 100)
                for n in 0..<50_000 { acc &+= (n ^ round) }
            }
            _ = acc
            heavyDone.signal()
        }

        _ = heavyStarted.wait(timeout: .now() + 5)

        // Mientras corre el trabajo pesado, las acciones ligeras deben responder de inmediato.
        let t0 = Date()
        for idx in 0..<10 {
            try catalog.setFavoriteWithUndo(fileId: ids[idx], favorite: true)
        }
        let elapsedMS = Date().timeIntervalSince(t0) * 1000
        _ = heavyDone.wait(timeout: .now() + 15)

        try XCTAssertLessThan(elapsedMS, 500, "10 acciones ligeras tardaron \(elapsedMS) ms")
        try XCTAssertEqual(try catalog.facets().favorites, 10)
    }
}

extension M5OperationsTests {
    static var cases: [(String, () throws -> Void)] {
        [
            ("testAlbumSummariesRenameUndoAndDelete", M5OperationsTests.testAlbumSummariesRenameUndoAndDelete),
            ("testPersonMergeAndRenameUndoRestoresState", M5OperationsTests.testPersonMergeAndRenameUndoRestoresState),
            ("testPersonFaceActionsAndOnlyThesePersonsFilter", M5OperationsTests.testPersonFaceActionsAndOnlyThesePersonsFilter),
            ("testFolderOperationsReflectInDiskAndCatalog", M5OperationsTests.testFolderOperationsReflectInDiskAndCatalog),
            ("testTrashMoveUndoAndPermanentEmpty", M5OperationsTests.testTrashMoveUndoAndPermanentEmpty),
            ("testLightActionsNeverBlockDuringBackgroundHeavyWork", M5OperationsTests.testLightActionsNeverBlockDuringBackgroundHeavyWork),
        ]
    }
}
