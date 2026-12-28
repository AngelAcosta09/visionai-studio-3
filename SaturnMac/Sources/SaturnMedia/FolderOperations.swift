import Foundation
import SaturnStorage

// Hito M5 (§7): operaciones reales de carpetas y archivos en disco sincronizadas con `catalog.db`.
//
// Capacidades cubiertas (§7 M5):
//  - Crear carpeta en disco + registrar en `user_folders`.
//  - Renombrar carpeta en disco + actualizar prefijos en `files` (y FTS5), `linked_folders` y `user_folders`.
//  - Mover archivos o subcarpetas (`Cmd+arrastre`) en disco + SQLite.
//  - Agrupar elementos seleccionados en una nueva subcarpeta en disco + SQLite.
//  - Sacar a carpeta padre (`liftToParent`) en disco + SQLite.
//  - Vaciar papelera definitivamente (borrado en `catalog.db` y opcionalmente en disco).
//
// Trampa §8.5: toda operación aquí toca `FileManager` y SQLite; debe llamarse fuera de `@MainActor`.

public enum FolderOperationError: Error, CustomStringConvertible {
    case invalidName(String)
    case sourceMissing(URL)
    case destinationExists(URL)
    case cannotLiftAboveRoot(URL)
    case moveIntoSelf(URL, URL)

    public var description: String {
        switch self {
        case .invalidName(let n): return "Nombre de carpeta no válido: «\(n)»"
        case .sourceMissing(let u): return "No existe el origen en disco: \(u.path)"
        case .destinationExists(let u): return "Ya existe un elemento en destino: \(u.lastPathComponent)"
        case .cannotLiftAboveRoot(let u): return "No se puede sacar por encima de la raíz: \(u.path)"
        case .moveIntoSelf(let src, let dst): return "No se puede mover «\(src.lastPathComponent)» dentro de «\(dst.lastPathComponent)»"
        }
    }
}

/// Representación ligera de una subcarpeta en disco para la vista Carpetas (§7 M5).
public struct DiskFolderEntry: Identifiable, Sendable, Equatable, Hashable {
    public var id: String { path }
    public let path: String
    public let name: String
    public let url: URL

    public init(url: URL) {
        let std = url.standardizedFileURL
        self.url = std
        self.path = std.path
        self.name = std.lastPathComponent
    }
}

public struct FolderOperations: @unchecked Sendable {
    public let catalog: CatalogDB
    public let bookmarks: BookmarkStore?

    public init(catalog: CatalogDB, bookmarks: BookmarkStore? = nil) {
        self.catalog = catalog
        self.bookmarks = bookmarks
    }

    // MARK: - Validación de nombres

    public static func sanitizeFolderName(_ raw: String) throws -> String {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              trimmed != ".",
              trimmed != "..",
              !trimmed.contains("/"),
              !trimmed.contains(":"),
              !trimmed.contains("\0")
        else {
            throw FolderOperationError.invalidName(raw)
        }
        return trimmed
    }

    // MARK: - Operaciones reales en disco + SQLite

    /// Crea una subcarpeta en disco dentro de `parentURL` y la registra en `user_folders`.
    @discardableResult
    public func createFolder(named rawName: String, inside parentURL: URL) throws -> URL {
        let name = try Self.sanitizeFolderName(rawName)
        let parent = parentURL.standardizedFileURL
        let destination = parent.appendingPathComponent(name, isDirectory: true).standardizedFileURL

        try withScopedAccess(to: parent.path) { _ in
            guard !FileManager.default.fileExists(atPath: destination.path) else {
                throw FolderOperationError.destinationExists(destination)
            }
            try FileManager.default.createDirectory(at: destination, withIntermediateDirectories: false)
        }
        try catalog.registerUserFolder(path: destination.path)
        return destination
    }

    /// Renombra una carpeta en disco y actualiza atómicamente todas las rutas en `catalog.db`.
    @discardableResult
    public func renameFolder(at folderURL: URL, to rawNewName: String) throws -> URL {
        let newName = try Self.sanitizeFolderName(rawNewName)
        let source = folderURL.standardizedFileURL
        let parent = source.deletingLastPathComponent().standardizedFileURL
        let destination = parent.appendingPathComponent(newName, isDirectory: true).standardizedFileURL

        guard source.path != destination.path else { return source }
        try withScopedAccess(to: parent.path) { _ in
            guard FileManager.default.fileExists(atPath: source.path) else {
                throw FolderOperationError.sourceMissing(source)
            }
            guard !FileManager.default.fileExists(atPath: destination.path) else {
                throw FolderOperationError.destinationExists(destination)
            }
            try FileManager.default.moveItem(at: source, to: destination)
        }
        _ = try catalog.updatePathsAfterFolderMoveOrRename(from: source.path, to: destination.path)
        return destination
    }

    /// Mueve archivos o subcarpetas dentro de `destinationFolder` (usado por `Cmd+arrastre` y agrupación).
    @discardableResult
    public func moveItems(_ sourceURLs: [URL], into destinationFolder: URL) throws -> [URL] {
        let destDir = destinationFolder.standardizedFileURL
        var moved: [URL] = []

        for rawSource in sourceURLs {
            let source = rawSource.standardizedFileURL
            let target = destDir.appendingPathComponent(source.lastPathComponent).standardizedFileURL
            guard source.path != target.path else {
                moved.append(source)
                continue
            }
            var isDirObj: ObjCBool = false
            guard FileManager.default.fileExists(atPath: source.path, isDirectory: &isDirObj) else {
                throw FolderOperationError.sourceMissing(source)
            }
            let isDir = isDirObj.boolValue
            if isDir && (destDir.path == source.path || destDir.path.hasPrefix(source.path + "/")) {
                throw FolderOperationError.moveIntoSelf(source, destDir)
            }

            try withScopedAccess(to: destDir.path) { _ in
                guard !FileManager.default.fileExists(atPath: target.path) else {
                    throw FolderOperationError.destinationExists(target)
                }
                try FileManager.default.moveItem(at: source, to: target)
            }

            if isDir {
                _ = try catalog.updatePathsAfterFolderMoveOrRename(from: source.path, to: target.path)
            } else {
                try catalog.updateFileLocation(oldPath: source.path, newPath: target.path)
            }
            moved.append(target)
        }
        return moved
    }

    /// Agrupa una selección de archivos/subcarpetas dentro de una nueva subcarpeta en `parentURL`.
    @discardableResult
    public func groupItems(_ sourceURLs: [URL], intoNewFolderNamed name: String, inside parentURL: URL) throws -> URL {
        let folder = try createFolder(named: name, inside: parentURL)
        _ = try moveItems(sourceURLs, into: folder)
        return folder
    }

    /// «Sacar a padre» (§7 M5): sube un archivo o carpeta un nivel hacia la carpeta padre en disco + SQLite.
    @discardableResult
    public func liftToParent(itemURL: URL, stopAtRoot rootURL: URL? = nil) throws -> URL {
        let source = itemURL.standardizedFileURL
        let currentParent = source.deletingLastPathComponent().standardizedFileURL
        let grandParent = currentParent.deletingLastPathComponent().standardizedFileURL

        if let rootURL {
            let rootPath = rootURL.standardizedFileURL.path
            if currentParent.path == rootPath || !grandParent.path.hasPrefix(rootPath) {
                throw FolderOperationError.cannotLiftAboveRoot(source)
            }
        }
        guard grandParent.path != currentParent.path else {
            throw FolderOperationError.cannotLiftAboveRoot(source)
        }
        let results = try moveItems([source], into: grandParent)
        return results.first ?? source
    }

    /// Lista subcarpetas directas visibles dentro de `folderURL` ordenadas por nombre.
    public func listSubfolders(in folderURL: URL) -> [DiskFolderEntry] {
        let folder = folderURL.standardizedFileURL
        return withScopedAccess(to: folder.path) { scopedURL in
            let keys: [URLResourceKey] = [.isDirectoryKey, .isHiddenKey]
            guard let urls = try? FileManager.default.contentsOfDirectory(
                at: scopedURL, includingPropertiesForKeys: keys, options: [.skipsHiddenFiles]
            ) else { return [] }
            return urls.compactMap { url -> DiskFolderEntry? in
                guard let vals = try? url.resourceValues(forKeys: Set(keys)),
                      vals.isDirectory == true
                else { return nil }
                return DiskFolderEntry(url: url)
            }
            .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
        }
    }

    /// Vaciado definitivo de la papelera (§7 M5): borra filas `in_trash = 1` de `catalog.db`
    /// y, si `deleteDiskFiles == true`, mueve los archivos a la Papelera de macOS (o elimina).
    @discardableResult
    public func emptyTrashPermanently(deleteDiskFiles: Bool) throws -> Int {
        let trashed = try catalog.listTrashedFiles()
        guard !trashed.isEmpty else { return 0 }
        let ids = trashed.map(\.id)
        if deleteDiskFiles {
            for file in trashed {
                let url = URL(fileURLWithPath: file.path)
                if FileManager.default.fileExists(atPath: url.path) {
                    try? FileManager.default.removeItem(at: url)
                }
            }
        }
        try catalog.deleteFiles(ids: ids)
        return ids.count
    }

    // MARK: - Helper security-scoped

    private func withScopedAccess<T>(to path: String, _ body: (URL) throws -> T) rethrows -> T {
        if let bookmarks {
            return try bookmarks.withAccess(toPath: path, body)
        }
        return try body(URL(fileURLWithPath: path))
    }
}
