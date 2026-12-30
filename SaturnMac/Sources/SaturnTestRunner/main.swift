// SaturnTestRunner — harness nativo de aceptación (§7) que sustituye a `swift test`.
// Motivo (verificado en el MacBook Air, 28-dic-2026): sin Xcode instalado las CLT
// no proveen ni XCTest ni Swift Testing ('no such module' al compilar tests).
// Las suites y los gates de aceptación son los mismos; solo cambia el descubrimiento.
// Uso:  swift build && swift run SaturnTestRunner [filtro]
//       filtro = subcadena case-insensitive de "Clase/testNombre".
import Foundation

let saturnSuites: [(String, [(String, () throws -> Void)])] = [
    ("HardwareProfileTests", HardwareProfileTests.cases),
    ("ThemeTokensMathTests", ThemeTokensMathTests.cases),
    ("SaturnThemeTests", SaturnThemeTests.cases),
    ("CatalogFileCrudTests", CatalogFileCrudTests.cases),
    ("CatalogQueryTests", CatalogQueryTests.cases),
    ("CatalogPerformanceTests", CatalogPerformanceTests.cases),
    ("CatalogRelationsUndoTests", CatalogRelationsUndoTests.cases),
    ("SaturnMediaTests", SaturnMediaTests.cases), // Hito M2 (§7): escáner, bookmarks, FSEvents y miniaturas.
    ("GalleryGeometryTests", GalleryGeometryTests.cases), // Hito M3 (§7): geometría masonry/gridPerfect sin huecos.
    ("ViewerTests", ViewerTests.cases), // Hito M4 (§7): visor nativo, AVFoundation/VideoToolbox y FaceOverlay.
    ("M5OperationsTests", M5OperationsTests.cases), // Hito M5 (§7): álbumes, personas, carpetas en disco, papelera y Cmd+Z.
    ("SaturnAITests", SaturnAITests.cases), // Hito M6 (§7): AIModelCoordinator, QualityEngine, DedupEngine, VisionClassifier y FaceEngine.
    ("M7EnhanceRemoteTests", M7EnhanceRemoteTests.cases), // Hito M7 (§6/§7): EnhanceEngine Metal/tiles y SaturnRemoteClient.
    ("M8RemoteMediaCacheTests", M8RemoteMediaCacheTests.cases), // Caché de vídeo remoto: nombres deterministas y poda del fix TLS autofirmado.
    ("M9RemoteParityTests", M9RemoteParityTests.cases), // Paridad oleada: blur18_marcar, buscar_semantica y duplicados remotos.
]

let filter = CommandLine.arguments.dropFirst().first
var ran = 0
var failed = 0
for (suiteName, cases) in saturnSuites {
    for (testName, run) in cases {
        let id = "\(suiteName)/\(testName)"
        if let f = filter, !id.lowercased().contains(f.lowercased()) { continue }
        ran += 1
        let t0 = Date()
        do {
            try run()
            let ms = Date().timeIntervalSince(t0) * 1000
            print("ok \(id) (\(String(format: "%.1f", ms)) ms)")
        } catch is TestKitFailure {
            failed += 1  // el fallo ya lo imprimió TestKit con fichero:línea
        } catch {
            failed += 1
            print("  X [FAIL] \(id) — error lanzado: \(error)")
        }
    }
}
print("")
print(String(format: "Executed %d tests, %d failures.", ran, failed))
exit(failed == 0 ? 0 : 1)
