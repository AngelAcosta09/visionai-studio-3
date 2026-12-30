import Foundation
import GRDB
import SaturnStorage // CatalogDB (tabla linked_folders) — §7 M1

// Hito M2 (§7): vínculo de carpetas con Security-Scoped Bookmarks (trampa §8.6 del blueprint).
//
// Decisión de esquema — NUNCA se inventa DDL (§4 es literal):
//     CREATE TABLE IF NOT EXISTS linked_folders (path TEXT PRIMARY KEY, added_at REAL NOT NULL)
// La tabla NO tiene columna para el bookmark binario, así que los datos del security-scoped
// bookmark viven en un sidecar JSON fuera de catalog.db:
//     ~/Library/Application Support/Saturn/folder_bookmarks.json
// catalog.db queda 1:1 compatible con Saturn Windows (misma tabla, sin columnas extra).
//
// Trampa §8.5: todo aquí toca disco/SQLite — debe invocarse desde contexto en segundo plano,
// nunca @MainActor.

/// Literal SQL de cadena con el mismo escape que usa `CatalogSQL.quote` en SaturnStorage
/// (duplicar comillas simples). Definido una vez para todo el módulo SaturnMedia.
func saturnSQLLiteral(_ s: String) -> String {
    "'" + s.replacingOccurrences(of: "'", with: "''") + "'"
}

/// Fila de `linked_folders` enriquecida con su bookmark (si existe en el sidecar).
public struct LinkedFolder: Sendable, Equatable, Identifiable {
    public var id: String { path }
    /// Ruta absoluta normalizada (PRIMARY KEY de `linked_folders`).
    public let path: String
    public let addedAt: Double
    /// Bookmark security-scoped. Puede ser `nil` si el sidecar se perdió o la ruta nunca se
    /// vinculó con bookmark: los consumidores degradan al uso de la ruta en plano.
    public let bookmarkData: Data?

    public init(path: String, addedAt: Double, bookmarkData: Data? = nil) {
        self.path = path
        self.addedAt = addedAt
        self.bookmarkData = bookmarkData
    }
}

public enum BookmarkStoreError: Error, CustomStringConvertible {
    case sidecarUnreadable(URL, String)
    case bookmarkCreationFailed(URL, String)

    public var description: String {
        switch self {
        case .sidecarUnreadable(let url, let why):
            return "Sidecar de bookmarks ilegible en \(url.path): \(why)"
        case .bookmarkCreationFailed(let url, let why):
            return "No se pudo crear el security-scoped bookmark de \(url.path): \(why)"
        }
    }
}

/// Contenido del sidecar. `Data` se serializa como base64 por JSONEncoder (default).
struct FolderBookmarksSidecar: Codable, Sendable {
    var version: Int = 1
    var bookmarksByPath: [String: Data] = [:]
}

// Mismo criterio que MediaScanner: el catálogo opcional es un handle de colas GRDB y el
// sidecarURL un valor ⇒ @unchecked Sendable seguro para cruzar dominios de concurrencia.
public struct BookmarkStore: @unchecked Sendable {
    /// Catálogo opcional: si se provee, `link`/`unlink` también registran la fila en `linked_folders`.
    public let catalog: CatalogDB?
    public let sidecarURL: URL

    public init(catalog: CatalogDB?, sidecarURL: URL? = nil) {
        self.catalog = catalog
        self.sidecarURL = sidecarURL ?? BookmarkStore.defaultSidecarURL
    }

    /// Mismo directorio que usa `catalog.db` por defecto (SaturnStorage): Application Support/Saturn.
    public static var defaultSidecarURL: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("Saturn/folder_bookmarks.json")
    }

    // MARK: - Sidecar (leer / modificar / guardar atómicamente)

    func loadSidecar() throws -> FolderBookmarksSidecar {
        guard FileManager.default.fileExists(atPath: sidecarURL.path) else {
            return FolderBookmarksSidecar()
        }
        do {
            let data = try Data(contentsOf: sidecarURL)
            return try JSONDecoder().decode(FolderBookmarksSidecar.self, from: data)
        } catch {
            throw BookmarkStoreError.sidecarUnreadable(sidecarURL, error.localizedDescription)
        }
    }

    private func saveSidecar(_ sidecar: FolderBookmarksSidecar) throws {
        let dir = sidecarURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        do {
            let data = try encoder.encode(sidecar)
            // Escritura atómica (fichero temporal + replace): nunca deja un JSON a medias.
            try data.write(to: sidecarURL, options: [.atomic])
        } catch {
            throw BookmarkStoreError.sidecarUnreadable(sidecarURL, "escritura: \(error.localizedDescription)")
        }
    }

    // MARK: - Vincular / desvincular / listar

    /// Vincula una carpeta: crea el security-scoped bookmark (trampa §8.6), lo persiste en el
    /// sidecar y registra `linked_folders` si hay catálogo. Idempotente por ruta: re-vincular
    /// refresca el bookmark pero conserva el `added_at` original (INSERT OR IGNORE).
    @discardableResult
    public func link(url: URL) throws -> LinkedFolder {
        let normalized = url.standardizedFileURL.path
        let bookmark: Data
        do {
            bookmark = try url.bookmarkData(
                options: [.withSecurityScope],
                includingResourceValuesForKeys: nil,
                relativeTo: nil)
        } catch {
            throw BookmarkStoreError.bookmarkCreationFailed(url, error.localizedDescription)
        }

        var sidecar = try loadSidecar()
        sidecar.bookmarksByPath[normalized] = bookmark
        try saveSidecar(sidecar)

        let addedAt = Date().timeIntervalSince1970
        if let catalog {
            try catalog.queue.write { db in
                _ = try db.execute(sql: """
                    INSERT OR IGNORE INTO linked_folders(path, added_at) \
                    VALUES(\(saturnSQLLiteral(normalized)), \(addedAt))
                    """)
            }
        }
        return LinkedFolder(path: normalized, addedAt: addedAt, bookmarkData: bookmark)
    }

    /// Desvincula: borra el bookmark del sidecar y la fila de `linked_folders`. Idempotente.
    public func unlink(path: String) throws {
        let normalized = URL(fileURLWithPath: path).standardizedFileURL.path
        var sidecar = try loadSidecar()
        sidecar.bookmarksByPath.removeValue(forKey: normalized)
        try saveSidecar(sidecar)

        if let catalog {
            try catalog.queue.write { db in
                _ = try db.execute(sql: "DELETE FROM linked_folders WHERE path = \(saturnSQLLiteral(normalized))")
            }
        }
    }

    /// Carpetas vinculadas ordenadas por `added_at` (orden de vinculación).
    public func listLinked() throws -> [LinkedFolder] {
        let sidecar = try loadSidecar()
        guard let catalog else {
            return sidecar.bookmarksByPath.keys.sorted().map { path in
                LinkedFolder(path: path, addedAt: 0, bookmarkData: sidecar.bookmarksByPath[path])
            }
        }
        var result: [LinkedFolder] = []
        try catalog.queue.read { db in
            for row in try Row.fetchAll(db, sql: "SELECT path, added_at FROM linked_folders ORDER BY added_at") {
                let path = (row["path"] as? String) ?? ""
                let addedAt = (row["added_at"] as? Double) ?? 0
                result.append(LinkedFolder(path: path, addedAt: addedAt, bookmarkData: sidecar.bookmarksByPath[path]))
            }
        }
        return result
    }

    // MARK: - Acceso con scope de seguridad (trampa §8.6)

    /// Resuelve y abre el recurso security-scoped de una carpeta raíz para mantenerlo activo
    /// en memoria durante la sesión (evita releer `folder_bookmarks.json` en cada miniatura).
    /// Devuelve `(url, didStartAccess)`; el llamador debe llamar a `stopAccessingSecurityScopedResource()`
    /// cuando desvincule la carpeta o cierre la sesión si `didStartAccess == true`.
    public func startPersistentAccess(toPath path: String) -> (url: URL, started: Bool) {
        let normalized = URL(fileURLWithPath: path).standardizedFileURL.path
        var sidecar = (try? loadSidecar()) ?? FolderBookmarksSidecar()
        var stale = false
        guard let data = sidecar.bookmarksByPath[normalized] ?? sidecar.bookmarksByPath[path],
              let url = try? URL(
                  resolvingBookmarkData: data,
                  options: [.withSecurityScope],
                  relativeTo: nil,
                  bookmarkDataIsStale: &stale)
        else {
            return (URL(fileURLWithPath: normalized), false)
        }
        let started = url.startAccessingSecurityScopedResource()
        if stale, let refreshed = try? url.bookmarkData(
            options: [.withSecurityScope],
            includingResourceValuesForKeys: nil,
            relativeTo: nil
        ) {
            sidecar.bookmarksByPath[normalized] = refreshed
            try? saveSidecar(sidecar)
        }
        return (url, started)
    }

    /// Resuelve el bookmark de `path` (si existe) y envuelve `body` entre
    /// `startAccessingSecurityScopedResource()` / `stopAccessing…()`. Sin bookmark o sidecar
    /// ilegible degrada a la ruta en plano sin abortar: tras un reinicio de la app, el acceso
    /// security-scoped es lo que evita el "permiso denegado" clásico de macOS.
    public func withAccess<T>(toPath path: String, _ body: (URL) throws -> T) rethrows -> T {
        let normalized = URL(fileURLWithPath: path).standardizedFileURL.path
        var sidecar = (try? loadSidecar()) ?? FolderBookmarksSidecar()
        // SDK macOS 28 (Swift 6.3): bookmarkDataIsStale toma puntero inout a Bool.
        // `.withSecurityScope` es obligatorio al resolver bookmarks creados con ese alcance (§8.6).
        var stale = false
        guard let data = sidecar.bookmarksByPath[normalized] ?? sidecar.bookmarksByPath[path],
              let url = try? URL(
                  resolvingBookmarkData: data,
                  options: [.withSecurityScope],
                  relativeTo: nil,
                  bookmarkDataIsStale: &stale)
        else {
            return try body(URL(fileURLWithPath: normalized))
        }
        // El resultado se ignora a propósito: en builds de desarrollo sin sandbox el acceso ya
        // está concedido; start/stop son no-op inocuos y garantizan el caso sandbox (trampa §8.6).
        let started = url.startAccessingSecurityScopedResource()
        defer {
            if started { url.stopAccessingSecurityScopedResource() }
        }
        if stale, let refreshed = try? url.bookmarkData(
            options: [.withSecurityScope],
            includingResourceValuesForKeys: nil,
            relativeTo: nil
        ) {
            sidecar.bookmarksByPath[normalized] = refreshed
            try? saveSidecar(sidecar)
        }
        return try body(url)
    }

    /// Versión `async` de `withAccess(toPath:_:)` para operaciones asíncronas como
    /// `MediaScanner.scan(rootURL:)` o `ThumbnailPipeline.thumbnail(for:)`.
    public func withAccessAsync<T>(toPath path: String, _ body: (URL) async throws -> T) async rethrows -> T {
        let sidecar = (try? loadSidecar()) ?? FolderBookmarksSidecar()
        var stale = false
        guard let data = sidecar.bookmarksByPath[path],
              let url = try? URL(
                  resolvingBookmarkData: data,
                  options: [],
                  relativeTo: nil,
                  bookmarkDataIsStale: &stale)
        else {
            return try await body(URL(fileURLWithPath: path))
        }
        _ = url.startAccessingSecurityScopedResource()
        defer { url.stopAccessingSecurityScopedResource() }
        return try await body(url)
    }
}