import Foundation
import SaturnRemote

// Caché de vídeo remoto (fix del certificado autofirmado al reproducir vídeos del servidor LAN):
// AVFoundation no acepta el cert autofirmado, así que el store descarga vía la sesión confiable
// del cliente y reproduce desde `Caches/SaturnRemoteMedia`. Aquí se prueba la lógica pura:
// nombres deterministas por URL y poda por presupuesto. Sin red ni servidor.

enum M8RemoteMediaCacheTests {
    static var cases: [(String, () throws -> Void)] {
        [
        ("testFileNameEstable", {
            let url = URL(string: "https://192.168.68.77:8765/media/tok123/42")!
            try XCTAssertEqual(RemoteMediaCache.fileName(for: url), RemoteMediaCache.fileName(for: url))
        }),
        ("testFileNameDistingueHostYToken", {
            let a = URL(string: "https://h1/p/media/tokA/42")!
            let b = URL(string: "https://h2/p/media/tokA/42")!
            try XCTAssertNotEqual(RemoteMediaCache.fileName(for: a), RemoteMediaCache.fileName(for: b))
        }),
        ("testFileNameExtensionMinusculasYFallback", {
            let conExt = RemoteMediaCache.fileName(for: URL(string: "https://h/x/y.MOV")!)
            try XCTAssertTrue(conExt.hasSuffix(".mov"), "esperaba extensión en minúsculas, obtuve \(conExt)")
            let sinExt = RemoteMediaCache.fileName(for: URL(string: "https://h/media/tok/9")!)
            try XCTAssertTrue(sinExt.hasSuffix(".mp4"), "esperaba fallback .mp4, obtuve \(sinExt)")
        }),
        ("testPruneBorraLoMasViejoHastaPresupuesto", {
            let dir = FileManager.default.temporaryDirectory
                .appendingPathComponent("M8-prune-\(UUID().uuidString)", isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            defer { try? FileManager.default.removeItem(at: dir) }
            let fm = FileManager.default
            for (i, name) in ["viejo1.bin", "viejo2.bin", "nuevo.bin"].enumerated() {
                let f = dir.appendingPathComponent(name)
                try Data(repeating: 0x41, count: 512).write(to: f)
                try fm.setAttributes(
                    [.modificationDate: Date().addingTimeInterval(Double(i - 3))], ofItemAtPath: f.path)
            }
            // Total 1536 B, presupuesto 1024 → solo sale el más viejo (queda exacto en el límite).
            let removed = RemoteMediaCache.prune(directory: dir, budgetBytes: 1024, fileManager: fm)
            try XCTAssertEqual(removed, 1)
            try XCTAssertFalse(fm.fileExists(atPath: dir.appendingPathComponent("viejo1.bin").path))
            try XCTAssertTrue(fm.fileExists(atPath: dir.appendingPathComponent("nuevo.bin").path))
        }),
        ("testPruneNoTocaNadaCuandoCabe", {
            let dir = FileManager.default.temporaryDirectory
                .appendingPathComponent("M8-noop-\(UUID().uuidString)", isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            defer { try? FileManager.default.removeItem(at: dir) }
            try Data(repeating: 0x42, count: 128).write(to: dir.appendingPathComponent("a.bin"))
            try XCTAssertEqual(RemoteMediaCache.prune(directory: dir, budgetBytes: 1024), 0)
        }),
        ]
    }
}