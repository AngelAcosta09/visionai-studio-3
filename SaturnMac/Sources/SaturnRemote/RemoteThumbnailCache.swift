import Foundation

/// Caché en disco de miniaturas remotas (`~/Library/Caches/Saturn/remote_thumbs/<servidor>/`).
/// La clave incluye el `mtime` del original, así que una foto modificada nunca muestra la antigua.
public struct RemoteThumbnailCache: Sendable {
    public static let defaultRoot = URL.cachesDirectory.appending(path: "Saturn/remote_thumbs", directoryHint: .isDirectory)

    public let directory: URL

    public init(serverURL: URL, root: URL = RemoteThumbnailCache.defaultRoot) {
        directory = root.appending(path: Self.fnv1aHex(serverURL.absoluteString), directoryHint: .isDirectory)
    }

    public func read(_ key: String) -> Data? {
        guard let data = try? Data(contentsOf: file(key)), !data.isEmpty else { return nil }
        return data
    }

    public func write(_ data: Data, for key: String) {
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try? data.write(to: file(key), options: .atomic)
    }

    /// Borra las más antiguas hasta quedar por debajo de `maxBytes`.
    public func prune(maxBytes: Int = 512 * 1024 * 1024) {
        let keys: Set<URLResourceKey> = [.fileSizeKey, .contentModificationDateKey]
        let fm = FileManager.default
        guard let files = try? fm.contentsOfDirectory(at: directory, includingPropertiesForKeys: Array(keys)) else { return }
        var entries = files.compactMap { url -> (URL, Int, Date)? in
            guard let v = try? url.resourceValues(forKeys: keys), let size = v.fileSize else { return nil }
            return (url, size, v.contentModificationDate ?? .distantPast)
        }
        var total = entries.reduce(0) { $0 + $1.1 }
        guard total > maxBytes else { return }
        entries.sort { $0.2 < $1.2 }
        for (url, size, _) in entries where total > maxBytes {
            if (try? fm.removeItem(at: url)) != nil { total -= size }
        }
    }

    private func file(_ key: String) -> URL { directory.appending(path: "\(key).jpg") }

    private static func fnv1aHex(_ value: String) -> String {
        var hash: UInt64 = 0xcbf2_9ce4_8422_2325
        for byte in value.lowercased().utf8 { hash = (hash ^ UInt64(byte)) &* 0x100_0000_01b3 }
        return String(hash, radix: 16)
    }
}
