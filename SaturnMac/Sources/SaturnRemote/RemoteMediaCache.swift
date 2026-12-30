import Foundation

// Caché de vídeo remoto descargado: AVFoundation no acepta certificados autofirmados del
// servidor LAN, así que el store descarga vía `fetchMediaData` (sesión confiable) y reproduce
// desde disco. Este helper es puro para poder testearlo en SaturnTestRunner sin servidor.

public enum RemoteMediaCache {
    /// Nombre de fichero determinista y sin colisiones reales para una URL de media
    /// (hash FNV-64 sobre la URL completa: estable entre lanzamientos, incluye host y token).
    public static func fileName(for url: URL, fallbackExtension: String = "mp4") -> String {
        var h: UInt64 = 1469598103587135929
        for byte in url.absoluteString.utf8 {
            h ^= UInt64(byte)
            h = h &* 1099511628211
        }
        let ext = url.pathExtension.isEmpty ? fallbackExtension : url.pathExtension.lowercased()
        return String(format: "%016llx.%@", h, ext)
    }

    /// Borra los ficheros más antiguos del directorio hasta respetar `budgetBytes`.
    /// shortcut: presupuesto fijo 400 MB; subir si el usuario guarda vídeos largos con disco sobrado.
    @discardableResult
    public static func prune(
        directory: URL,
        budgetBytes: Int64 = 400 * 1024 * 1024,
        fileManager: FileManager = .default
    ) -> Int {
        let urls = (try? fileManager.contentsOfDirectory(at: directory, includingPropertiesForKeys: [.fileSizeKey, .contentModificationDateKey])) ?? []
        var entries: [(url: URL, size: Int64, date: Date)] = []
        for u in urls {
            let vals = try? u.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
            entries.append((u, Int64(vals?.fileSize ?? 0), vals?.contentModificationDate ?? .distantPast))
        }
        let total = entries.reduce(Int64(0)) { $0 + $1.size }
        guard total > budgetBytes else { return 0 }
        var removed = 0
        var remaining = total
        for entry in entries.sorted(by: { $0.date < $1.date }) where remaining > budgetBytes {
            try? fileManager.removeItem(at: entry.url)
            remaining -= entry.size
            removed += 1
        }
        return removed
    }
}