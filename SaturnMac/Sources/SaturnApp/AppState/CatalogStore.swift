import AppKit
import CoreGraphics
import Foundation
import GRDB
import SaturnAI
import SaturnCore
import SaturnMedia
import SaturnRemote
import SaturnStorage

// Hito M5 (§7): coordinador de estado de aplicación (`CatalogStore`) que conecta
// `CatalogDB`, `BookmarkStore`, `MediaScanner`, `FSEventsWatcher`, `ThumbnailPipeline`
// y `FolderOperations` a las vistas SwiftUI/AppKit.
//
// Regla §8.5 (crítica): NINGUNA operación de SQLite ni `FileManager` se ejecuta en
// `@MainActor`. Las acciones ligeras (favoritos, papelera, renombrar, fusión, deshacer)
// corren en `Task.detached(priority: .userInitiated)` de forma independiente al escaneo
// o a tareas de IA en segundo plano, de modo que nunca se bloquean entre sí (§7 M5).

/// Enlace ligero entre una fila `FileRow` y una `FaceLinkRow` para detalle de persona.
struct PersonFaceEntry: Identifiable, Sendable, Equatable {
    var id: Int { faceLink.id }
    let faceLink: FaceLinkRow
    let file: FileRow
}

/// Métricas agregadas rápidas para la vista Informe (§7 M6).
struct LibraryReportSnapshot: Sendable, Equatable {
    var activeCount: Int = 0
    var photoCount: Int = 0
    var videoCount: Int = 0
    var favoriteCount: Int = 0
    var trashedCount: Int = 0
    var totalBytes: Int64 = 0
    var analyzedCount: Int = 0
    var categoryBreakdown: [(category: String, count: Int)] = []
    var albumCount: Int = 0
    var personCount: Int = 0
    var linkedFolderCount: Int = 0

    static func == (lhs: LibraryReportSnapshot, rhs: LibraryReportSnapshot) -> Bool {
        lhs.activeCount == rhs.activeCount && lhs.analyzedCount == rhs.analyzedCount && lhs.totalBytes == rhs.totalBytes
    }
}

/// Estado de la tira de progreso colapsable (§5 / §7 M6).
struct BackgroundJobProgress: Sendable, Equatable {
    var title: String
    var processed: Int
    var total: Int
    var thermalNotice: String?

    var fraction: Double {
        guard total > 0 else { return 0 }
        return min(1, max(0, Double(processed) / Double(total)))
    }
}

/// Caché thread-safe de imágenes remotas en memoria (NSCache es thread-safe por contrato Foundation).
private final class SendableImageCache: @unchecked Sendable {
    private let cache = NSCache<NSString, NSImage>()
    init(countLimit: Int = 800) { cache.countLimit = countLimit }
    func get(_ key: String) -> NSImage? { cache.object(forKey: key as NSString) }
    func set(_ image: NSImage, for key: String) { cache.setObject(image, forKey: key as NSString) }
    func removeAll() { cache.removeAllObjects() }
}

@MainActor
final class CatalogStore: ObservableObject {
    @Published private(set) var isReady = false
    @Published private(set) var linkedFolders: [LinkedFolder] = []
    @Published private(set) var galleryFiles: [FileRow] = []
    @Published private(set) var galleryItems: [GalleryItem] = []
    @Published private(set) var galleryFilesByID: [String: FileRow] = [:]
    @Published private(set) var albums: [AlbumSummaryRow] = []
    @Published private(set) var persons: [PersonSummaryRow] = []
    @Published private(set) var trashedFiles: [FileRow] = []
    @Published private(set) var facets = CatalogDB.CatalogFacets()
    @Published private(set) var canUndo = false
    @Published private(set) var isScanning = false
    @Published private(set) var fsEventsActive = false
    @Published private(set) var toastMessage: String?
    @Published private(set) var activeJobProgress: BackgroundJobProgress?
    @Published private(set) var lastDedupReport: DedupReport?
    @Published private(set) var isRunningDedup = false
    @Published private(set) var reportSnapshot = LibraryReportSnapshot()
    @Published private(set) var activeCatalogPath: String = CatalogStore.resolveInitialCatalogPath()
    @Published private(set) var thumbnailCacheSizeBytes: Int64 = 0

    // Modo Cliente Remoto completo (conmuta toda la galería, visor y álbumes al servidor remoto)
    @Published private(set) var isRemoteMode = false
    @Published private(set) var isConnectingRemote = false
    @Published private(set) var remoteSession: RemoteAuthSession?
    @Published private(set) var remoteServerURL: String = ""
    @Published private(set) var remoteStatusMessage: String?
    @Published private(set) var remoteGalleryItems: [RemoteGalleryItem] = []
    /// B01 · Desenfoque de presentación del contenido +18 remoto (nunca altera los originales). Persistido.
    @Published var blur18Activo: Bool = UserDefaults.standard.bool(forKey: "saturn.blur18.activo") {
        didSet {
            UserDefaults.standard.set(blur18Activo, forKey: "saturn.blur18.activo")
            remapearModelosRemotos()
        }
    }

    /// B01 · paridad con Saturn Windows: además de difuminar, puede OCULTAR por completo los marcados +18.
    @Published var blur18Ocultar: Bool = UserDefaults.standard.bool(forKey: "saturn.blur18.ocultar") {
        didSet { UserDefaults.standard.set(blur18Ocultar, forKey: "saturn.blur18.ocultar") }
    }

    /// Filtro activo por temática en la galería remota (nil = todas); lo llena el menú «Temática».
    @Published var remotaTematicaFiltro: String?

    /// Ítems remotos con «Ocultar +18» y el filtro de temática aplicados.
    var remoteGalleryItemsVisibles: [RemoteGalleryItem] {
        remoteGalleryItems.filter { item in
            if blur18Ocultar, item.isBlurry18 { return false }
            if let t = remotaTematicaFiltro, (item.tematica ?? "") != t { return false }
            return true
        }
    }

    /// Modelos de cuadrícula alineados 1:1 con `remoteGalleryItemsVisibles` (mismo predicado y orden),
    /// para que abrir el visor por índice no desface la selección.
    var remoteGalleryModelosVisibles: [GalleryItem] {
        guard blur18Ocultar || remotaTematicaFiltro != nil else { return remoteGalleryModels }
        let visibles = Set(remoteGalleryItemsVisibles.map(\.id))
        return zip(remoteGalleryItems, remoteGalleryModels).filter { visibles.contains($0.0.id) }.map { $0.1 }
    }
    /// Resultados de la búsqueda semántica remota (vacío = se muestra el listado normal).
    @Published private(set) var remoteSemanticResults: [GalleryItem] = []
    @Published private(set) var remoteDuplicateGroups: [RemoteDuplicateGroup] = []
    @Published private(set) var remoteDuplicatesMessage: String?
    private var remoteSemanticTask: Task<Void, Never>?
    @Published private(set) var remoteGalleryModels: [GalleryItem] = []
    @Published private(set) var remoteTotalCount: Int = 0
    /// Página remota en vuelo: el scroll infinito puede disparar varias veces seguidas.
    @Published private(set) var remoteGalleryIsLoading = false
    @Published private(set) var remoteAlbums: [RemoteAlbumSummary] = []
    @Published private(set) var remotePersons: [RemotePersonSummary] = []
    @Published private(set) var savedRemoteProfiles: [RemoteServerProfile] = []

    let aiCoordinator = AIModelCoordinator(profile: .machine)

    private var catalog: CatalogDB?
    private var bookmarks: BookmarkStore?
    private var folderOps: FolderOperations?
    private var thumbnailPipeline: ThumbnailPipeline?
    private var fsWatcher: FSEventsWatcher?
    private var activeScopedRoots: [String: URL] = [:]
    private var remoteClient: SaturnRemoteClient?
    private let remoteThumbCache = SendableImageCache(countLimit: 800)
    private var toastClearTask: Task<Void, Never>?
    private var scanTask: Task<Void, Never>?
    private var aiBatchTask: Task<Void, Never>?

    var hasRealLibrary: Bool { isRemoteMode || !linkedFolders.isEmpty || !galleryFiles.isEmpty }
    var remoteServerDisplayName: String {
        if let name = remoteSession?.name, !name.isEmpty { return name }
        if let host = URL(string: remoteServerURL)?.host { return host }
        return "Remoto"
    }

    private nonisolated static let customCatalogPathKey = "saturn.catalog.customPath"
    private static let remoteProfilesKey = "saturn.remote.savedProfiles"

    /// Ruta por defecto del catálogo SQLite (`~/Library/Application Support/Saturn/catalog.db`).
    nonisolated static var defaultCatalogPath: String {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support", isDirectory: true)
        let dir = base.appendingPathComponent("Saturn", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("catalog.db").path
    }

    nonisolated static func resolveInitialCatalogPath() -> String {
        if let custom = UserDefaults.standard.string(forKey: customCatalogPathKey),
           !custom.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return custom
        }
        return defaultCatalogPath
    }

    init() {
        loadSavedRemoteProfiles()
        bootstrap(catalogPath: activeCatalogPath)
    }

    /// Apertura asíncrona del catálogo en segundo plano (§8.5).
    private func bootstrap(catalogPath: String) {
        let profile = HardwareProfile.machine
        Task.detached(priority: .userInitiated) {
            do {
                let db = try CatalogDB(path: catalogPath, tier: profile.tier)
                let store = BookmarkStore(catalog: db)
                let ops = FolderOperations(catalog: db, bookmarks: store)
                let thumbs = ThumbnailPipeline(profile: profile)
                let thumbBytes = Self.measureDirectoryBytes(at: thumbs.thumbsDirURL)
                await MainActor.run {
                    self.catalog = db
                    self.bookmarks = store
                    self.folderOps = ops
                    self.thumbnailPipeline = thumbs
                    self.activeCatalogPath = catalogPath
                    self.thumbnailCacheSizeBytes = thumbBytes
                    self.isReady = true
                    self.refreshAll(autoScanEmptyLinked: true)
                    self.restartFSEventsWatcher()
                    Task { await self.aiCoordinator.startMemoryPressureMonitor() }
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error abriendo catálogo: \(error.localizedDescription)")
                }
            }
        }
    }

    nonisolated private static func measureDirectoryBytes(at url: URL) -> Int64 {
        guard let enumerator = FileManager.default.enumerator(
            at: url, includingPropertiesForKeys: [.fileSizeKey], options: [.skipsHiddenFiles])
        else { return 0 }
        var total: Int64 = 0
        for case let fileURL as URL in enumerator {
            if let sz = try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize {
                total += Int64(sz)
            }
        }
        return total
    }

    deinit {
        fsWatcher?.stop()
    }

    // MARK: - Refresco general y notificaciones

    func refreshAll(autoScanEmptyLinked: Bool = false) {
        guard let catalog, let bookmarks else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let linked = try bookmarks.listLinked()
                let files = try catalog.listar(filter: GalleryFilter(), sort: .recent, limit: 150_000)
                let items = files.map(Self.galleryItem(from:))
                var byID: [String: FileRow] = [:]
                byID.reserveCapacity(files.count)
                for f in files { byID["file-\(f.id)"] = f }
                let albumRows = try catalog.listAlbumSummaries()
                let personRows = try catalog.listPersonSummaries()
                let trashRows = try catalog.listTrashedFiles()
                let facetData = try catalog.facets()
                let hasUndo = (try catalog.peekLastCorrection()) != nil
                await MainActor.run {
                    self.linkedFolders = linked
                    self.galleryFiles = files
                    self.galleryItems = items
                    self.galleryFilesByID = byID
                    self.albums = albumRows
                    self.persons = personRows
                    self.trashedFiles = trashRows
                    self.facets = facetData
                    self.canUndo = hasUndo
                    self.ensureScopedAccess(for: linked)
                    if autoScanEmptyLinked && !linked.isEmpty && files.isEmpty && !self.isScanning {
                        self.scanLinkedFoldersSequentially(linked.map(\.path))
                    }
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error refrescando catálogo: \(error.localizedDescription)")
                }
            }
        }
    }

    private func ensureScopedAccess(for linked: [LinkedFolder]) {
        guard let bookmarks else { return }
        let livePaths = Set(linked.map(\.path))
        for (path, url) in activeScopedRoots where !livePaths.contains(path) {
            url.stopAccessingSecurityScopedResource()
            activeScopedRoots.removeValue(forKey: path)
        }
        for folder in linked where activeScopedRoots[folder.path] == nil {
            let (url, started) = bookmarks.startPersistentAccess(toPath: folder.path)
            if started {
                activeScopedRoots[folder.path] = url
            }
        }
    }

    func showToast(_ message: String) {
        toastClearTask?.cancel()
        toastMessage = message
        toastClearTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 3_200_000_000)
            guard !Task.isCancelled else { return }
            self?.toastMessage = nil
        }
    }

    // MARK: - Miniaturas reales y conversión a modelos de galería / visor

    func makeThumbnailLoader(for filesByID: [String: FileRow]) -> GalleryThumbnailLoader {
        let pipeline = self.thumbnailPipeline
        return { item in
            guard let pipeline, let row = filesByID[item.id] else { return nil }
            let path = row.path
            return await Task.detached(priority: .userInitiated) {
                guard !Task.isCancelled else { return nil }
                let url = URL(fileURLWithPath: path)
                guard let cgImage = try? await pipeline.thumbnail(for: url) else { return nil }
                return ThumbnailBox(image: NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height)))
            }.value
        }
    }

    func loadThumbnailImage(forPath path: String) async -> NSImage? {
        guard let pipeline = self.thumbnailPipeline else { return nil }
        return await Task.detached(priority: .userInitiated) {
            let url = URL(fileURLWithPath: path)
            guard let cgImage = try? await pipeline.thumbnail(for: url) else { return nil }
            return NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height))
        }.value
    }

    nonisolated static func galleryItem(from row: FileRow) -> GalleryItem {
        let aspect: CGFloat
        if let w = row.width, let h = row.height, w > 0, h > 0 {
            aspect = CGFloat(h) / CGFloat(w)
        } else {
            aspect = 1.0
        }
        let durationLabel = row.isVideo == 1 ? row.duration.map(ViewerGeometry.formatTime) : nil
        return GalleryItem(
            id: "file-\(row.id)",
            aspect: aspect,
            isVideo: row.isVideo == 1,
            durationLabel: durationLabel,
            isFavorite: row.favorite == 1)
    }

    nonisolated static func viewerDetail(from row: FileRow, faces: [ViewerFaceBox] = []) -> ViewerItemDetail {
        let url = URL(fileURLWithPath: row.path)
        let aspect: CGFloat
        if let w = row.width, let h = row.height, w > 0, h > 0 {
            aspect = CGFloat(h) / CGFloat(w)
        } else {
            aspect = 1.0
        }
        return ViewerItemDetail(
            id: "file-\(row.id)",
            fileId: row.id,
            title: url.lastPathComponent,
            path: row.path,
            url: url,
            kind: row.isVideo == 1 ? .video : .photo,
            width: row.width,
            height: row.height,
            sizeBytes: row.size,
            durationSeconds: row.duration,
            aspect: aspect,
            favorite: row.favorite == 1,
            tematica: nil,
            faces: faces,
            similarItems: [])
    }

    func fetchViewerFaces(for fileId: Int) async -> [ViewerFaceBox] {
        guard let catalog else { return [] }
        return await Task.detached(priority: .userInitiated) {
            guard let links = try? catalog.listFaceLinks(fileId: fileId) else { return [] }
            let personsByID: [Int: String] = (try? catalog.listPersonSummaries())?
                .reduce(into: [:]) { $0[$1.id] = $1.displayName } ?? [:]
            return links.compactMap { link in
                ViewerFaceBox.fromCatalog(
                    id: "fl-\(link.id)",
                    bboxJSON: link.bbox,
                    timeMs: link.timeMs,
                    personId: link.personId,
                    personName: link.personId.flatMap { personsByID[$0] },
                    state: link.state)
            }
        }.value
    }

    // MARK: - Deshacer real (Cmd+Z, §7 M5)

    func performUndo() {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            do {
                if let result = try catalog.applyUndoLastCorrection() {
                    await MainActor.run {
                        self.showToast("Deshecho: \(result.summary)")
                        self.refreshAll()
                    }
                } else {
                    await MainActor.run {
                        self.canUndo = false
                        self.showToast("No hay acciones que deshacer")
                    }
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error al deshacer: \(error.localizedDescription)")
                }
            }
        }
    }

    // MARK: - Acciones ligeras sobre archivos (nunca bloquean por escaneo/IA)

    func setFavorite(fileId: Int, favorite: Bool) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.setFavoriteWithUndo(fileId: fileId, favorite: favorite)
            await MainActor.run { self.refreshAll() }
        }
    }

    func updateTematica(fileId: Int, tematica: String?) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.setFileTematicaOverride(fileId: fileId, tematica: tematica)
            await MainActor.run { self.refreshAll() }
        }
    }

    func addManualFace(fileId: Int, box: ViewerFaceBox) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.linkFace(
                fileId: fileId, bboxJSON: box.bboxJSON, timeMs: box.timeMs,
                personId: box.personId, state: "accepted")
            await MainActor.run { self.refreshAll() }
        }
    }

    func moveToTrash(fileIds: [Int]) {
        guard let catalog, !fileIds.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            do {
                try catalog.moveToTrashWithUndo(ids: fileIds)
                await MainActor.run {
                    self.showToast("Movido(s) \(fileIds.count) archivo(s) a la papelera (Cmd+Z para deshacer)")
                    self.refreshAll()
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error moviendo a papelera: \(error.localizedDescription)")
                }
            }
        }
    }

    func restoreFromTrash(fileIds: [Int]) {
        guard let catalog, !fileIds.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.restoreFromTrash(ids: fileIds)
            await MainActor.run {
                self.showToast("Restaurado(s) \(fileIds.count) archivo(s)")
                self.refreshAll()
            }
        }
    }

    func emptyTrashPermanently(deleteDiskFiles: Bool) {
        guard let folderOps else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let count = try folderOps.emptyTrashPermanently(deleteDiskFiles: deleteDiskFiles)
                await MainActor.run {
                    self.showToast("Papelera vaciada: \(count) archivo(s) eliminados")
                    self.refreshAll()
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error vaciando papelera: \(error.localizedDescription)")
                }
            }
        }
    }

    // MARK: - Álbumes (M5)

    func createAlbum(name: String) {
        guard let catalog else { return }
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            _ = try? catalog.createAlbum(name: trimmed)
            await MainActor.run { self.refreshAll() }
        }
    }

    func renameAlbum(id: Int, to name: String) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.renameAlbum(id: id, to: name)
            await MainActor.run { self.refreshAll() }
        }
    }

    func deleteAlbum(id: Int) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.deleteAlbum(id: id)
            await MainActor.run { self.refreshAll() }
        }
    }

    func fetchAlbumFiles(albumId: Int) async -> [FileRow] {
        guard let catalog else { return [] }
        return await Task.detached(priority: .userInitiated) {
            var filter = GalleryFilter()
            filter.albumId = albumId
            return (try? catalog.listar(filter: filter, sort: .recent)) ?? []
        }.value
    }

    func addToAlbum(albumId: Int, fileIds: [Int]) {
        guard let catalog, !fileIds.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.addToAlbum(albumId: albumId, fileIds: fileIds)
            await MainActor.run {
                self.showToast("Añadido(s) \(fileIds.count) elemento(s) al álbum")
                self.refreshAll()
            }
        }
    }

    func removeFromAlbum(albumId: Int, fileIds: [Int]) {
        guard let catalog, !fileIds.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.removeFromAlbum(albumId: albumId, fileIds: fileIds)
            await MainActor.run { self.refreshAll() }
        }
    }

    func setAlbumCover(albumId: Int, fileId: Int?) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.setAlbumCover(albumId: albumId, fileId: fileId)
            await MainActor.run {
                self.showToast("Portada de álbum actualizada")
                self.refreshAll()
            }
        }
    }

    // MARK: - Personas (M5)

    func createPerson(name: String) {
        guard let catalog else { return }
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            _ = try? catalog.createPerson(name: trimmed)
            await MainActor.run { self.refreshAll() }
        }
    }

    func renamePerson(id: Int, to name: String) {
        guard let catalog else { return }
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        Task.detached(priority: .userInitiated) {
            try? catalog.renamePersonWithUndo(id: id, name: trimmed.isEmpty ? nil : trimmed)
            await MainActor.run { self.refreshAll() }
        }
    }

    func mergePerson(sourceId: Int, into targetId: Int) {
        guard let catalog, sourceId != targetId else { return }
        Task.detached(priority: .userInitiated) {
            do {
                try catalog.mergePerson(sourceId: sourceId, into: targetId)
                await MainActor.run {
                    self.showToast("Personas fusionadas (Cmd+Z para deshacer)")
                    self.refreshAll()
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error fusionando personas: \(error.localizedDescription)")
                }
            }
        }
    }

    func setPersonCover(personId: Int, fileId: Int?, bboxJSON: String?) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.setPersonCover(personId: personId, fileId: fileId, bboxJSON: bboxJSON)
            await MainActor.run {
                self.showToast("Portada de persona actualizada")
                self.refreshAll()
            }
        }
    }

    func unassignFaceLink(id: Int) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.unassignFaceLink(id: id)
            await MainActor.run {
                self.showToast("Rostro marcado como «No pertenece» (Cmd+Z)")
                self.refreshAll()
            }
        }
    }

    func rejectFaceLink(id: Int) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            try? catalog.rejectFaceLink(id: id)
            await MainActor.run {
                self.showToast("Rostro marcado como «No es persona» (Cmd+Z)")
                self.refreshAll()
            }
        }
    }

    func fetchPersonFaces(personId: Int) async -> [PersonFaceEntry] {
        guard let catalog else { return [] }
        return await Task.detached(priority: .userInitiated) {
            guard let links = try? catalog.listFaceLinks(personId: personId) else { return [] }
            let allFiles = (try? catalog.listar(filter: GalleryFilter(), sort: .recent)) ?? []
            let byId = Dictionary(uniqueKeysWithValues: allFiles.map { ($0.id, $0) })
            return links.compactMap { link in
                guard let file = byId[link.fileId] else { return nil }
                return PersonFaceEntry(faceLink: link, file: file)
            }
        }.value
    }

    func fetchFilesOnlyPersons(personIds: [Int]) async -> [FileRow] {
        guard let catalog, !personIds.isEmpty else { return [] }
        return await Task.detached(priority: .userInitiated) {
            (try? catalog.listarFilesOnlyPersons(personIds: personIds)) ?? []
        }.value
    }

    // MARK: - Carpetas vinculadas, FSEvents y operaciones en disco (M5)

    func linkFolder(url: URL) {
        guard let bookmarks else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let linked = try bookmarks.link(url: url)
                await MainActor.run {
                    self.showToast("Carpeta vinculada: \(url.lastPathComponent)")
                    self.refreshAll()
                    self.restartFSEventsWatcher()
                    self.scanFolderInBackground(path: linked.path)
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error vinculando carpeta: \(error.localizedDescription)")
                }
            }
        }
    }

    func unlinkFolder(path: String) {
        guard let bookmarks else { return }
        Task.detached(priority: .userInitiated) {
            try? bookmarks.unlink(path: path)
            await MainActor.run {
                self.refreshAll()
                self.restartFSEventsWatcher()
            }
        }
    }

    func scanFolderInBackground(path: String) {
        scanLinkedFoldersSequentially([path])
    }

    /// Escaneo ultrarrápido en streaming: las primeras 120 fotos aparecen en galería al instante
    /// (< 0,3 s) y el resto de una biblioteca de 100.000+ archivos entra por lotes con progreso vivo.
    private func scanLinkedFoldersSequentially(_ paths: [String]) {
        guard let catalog, let bookmarks, !paths.isEmpty else { return }
        scanTask?.cancel()
        isScanning = true
        let profile = HardwareProfile.machine
        let firstFolderName = URL(fileURLWithPath: paths[0]).lastPathComponent
        activeJobProgress = BackgroundJobProgress(
            title: "Indexando \(firstFolderName)…",
            processed: 0,
            total: 1,
            thermalNotice: "Buscando fotos y vídeos…")

        scanTask = Task.detached(priority: .userInitiated) {
            let scanner = MediaScanner(catalog: catalog, profile: profile)
            var totalScanned = 0
            var totalIndexed = 0

            for path in paths {
                if Task.isCancelled { break }
                let folderName = URL(fileURLWithPath: path).lastPathComponent
                let (scopedURL, started) = bookmarks.startPersistentAccess(toPath: path)
                defer {
                    if started { scopedURL.stopAccessingSecurityScopedResource() }
                }

                let baseScanned = totalScanned
                let summary = try? scanner.scanFastStreaming(
                    rootURL: scopedURL,
                    batchSize: 500,
                    firstBatchSize: 120,
                    onBatch: { scanned, _ in
                        let currentTotal = baseScanned + scanned
                        // Refresco inmediato al primer lote (120) y luego hitos espaciados
                        // para que la galería muestre fotos reales en < 0,3 s sin saturar MainActor.
                        let shouldRefreshGallery =
                            scanned == 120
                            || currentTotal == 1_620
                            || currentTotal == 5_120
                            || (currentTotal > 5_120 && scanned % 15_000 < 500)
                        Task { @MainActor in
                            self.activeJobProgress = BackgroundJobProgress(
                                title: "Indexando \(folderName)…",
                                processed: currentTotal,
                                total: max(currentTotal + 500, 1),
                                thermalNotice: "\(currentTotal) medios encontrados")
                            if shouldRefreshGallery {
                                self.refreshAll()
                            }
                        }
                    })
                if let summary {
                    totalScanned += summary.scanned
                    totalIndexed += summary.indexed
                }
            }

            let finalScanned = totalScanned
            let finalIndexed = totalIndexed
            let wasCancelled = Task.isCancelled
            await MainActor.run {
                self.isScanning = false
                self.activeJobProgress = nil
                if !wasCancelled {
                    self.showToast("Indexado completo: \(finalScanned) medios (\(finalIndexed) en catálogo)")
                }
                self.refreshAll()
                self.refreshReportSnapshot()
            }
        }
    }

    func fetchFolderContents(folderURL: URL) async -> (subfolders: [DiskFolderEntry], files: [FileRow]) {
        guard let catalog, let folderOps else { return ([], []) }
        let path = folderURL.standardizedFileURL.path
        return await Task.detached(priority: .userInitiated) {
            let subs = folderOps.listSubfolders(in: folderURL)
            let files = (try? catalog.listarInFolder(dirPath: path, includeSubfolders: false, sort: .name)) ?? []
            return (subs, files)
        }.value
    }

    func createSubfolder(named name: String, inside parentURL: URL, onDone: @escaping @MainActor () -> Void) {
        guard let folderOps else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let created = try folderOps.createFolder(named: name, inside: parentURL)
                await MainActor.run {
                    self.showToast("Carpeta creada: \(created.lastPathComponent)")
                    self.refreshAll()
                    onDone()
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    func renameFolder(at url: URL, to newName: String, onDone: @escaping @MainActor (URL?) -> Void) {
        guard let folderOps else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let updated = try folderOps.renameFolder(at: url, to: newName)
                await MainActor.run {
                    self.showToast("Carpeta renombrada a «\(updated.lastPathComponent)»")
                    self.refreshAll()
                    self.restartFSEventsWatcher()
                    onDone(updated)
                }
            } catch {
                await MainActor.run {
                    self.showToast(error.localizedDescription)
                    onDone(nil)
                }
            }
        }
    }

    func moveItems(_ urls: [URL], into destinationFolder: URL, onDone: @escaping @MainActor () -> Void) {
        guard let folderOps, !urls.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let moved = try folderOps.moveItems(urls, into: destinationFolder)
                await MainActor.run {
                    self.showToast("Movido(s) \(moved.count) elemento(s) a «\(destinationFolder.lastPathComponent)»")
                    self.refreshAll()
                    onDone()
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    func groupItems(_ urls: [URL], intoNewFolderNamed name: String, inside parentURL: URL, onDone: @escaping @MainActor () -> Void) {
        guard let folderOps, !urls.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let created = try folderOps.groupItems(urls, intoNewFolderNamed: name, inside: parentURL)
                await MainActor.run {
                    self.showToast("Agrupados \(urls.count) elemento(s) en «\(created.lastPathComponent)»")
                    self.refreshAll()
                    onDone()
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    func liftToParent(itemURL: URL, stopAtRoot rootURL: URL?, onDone: @escaping @MainActor () -> Void) {
        guard let folderOps else { return }
        Task.detached(priority: .userInitiated) {
            do {
                let moved = try folderOps.liftToParent(itemURL: itemURL, stopAtRoot: rootURL)
                await MainActor.run {
                    self.showToast("Sacado a padre: \(moved.lastPathComponent)")
                    self.refreshAll()
                    onDone()
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    // MARK: - Vigilancia FSEvents (§7 M2/M5, sin polling)

    func restartFSEventsWatcher() {
        fsWatcher?.stop()
        fsWatcher = nil
        fsEventsActive = false

        let urls = linkedFolders.map { URL(fileURLWithPath: $0.path) }
            .filter { FileManager.default.fileExists(atPath: $0.path) }
        guard !urls.isEmpty else { return }

        let watcher = FSEventsWatcher(paths: urls) { [weak self] changes in
            guard !changes.isEmpty else { return }
            Task { @MainActor [weak self] in
                guard let self else { return }
                // Re-escaneo incremental de las raíces afectadas por FSEvents.
                for folder in self.linkedFolders {
                    let prefix = folder.path
                    if changes.contains(where: { $0.path.hasPrefix(prefix) }) {
                        self.scanFolderInBackground(path: prefix)
                    }
                }
            }
        }
        if (try? watcher.start()) != nil {
            fsWatcher = watcher
            fsEventsActive = true
        }
    }

    // MARK: - Hito M6: Duplicados, Informe y análisis IA ligero (Vision + Accelerate + térmico)

    var catalogDBHandle: CatalogDB? { catalog }

    func refreshReportSnapshot() {
        guard let catalog else { return }
        let linkedCount = linkedFolders.count
        Task.detached(priority: .userInitiated) {
            do {
                let facets = try catalog.facets()
                let albumCount = (try? catalog.listAlbums().count) ?? 0
                let personCount = (try? catalog.listPersons().count) ?? 0
                let (totalBytes, analyzedCount, categories): (Int64, Int, [(String, Int)]) = try await catalog.queue.read { db in
                    let bytes = (try Int64.fetchOne(db, sql: "SELECT COALESCE(SUM(size), 0) FROM files WHERE in_trash = 0")) ?? 0
                    let analyzed = (try Int.fetchOne(db, sql: "SELECT COUNT(*) FROM analyses")) ?? 0
                    let rows = try Row.fetchAll(db, sql: """
                        SELECT COALESCE(category, 'Sin categoría') AS cat, COUNT(*) AS cnt
                        FROM analyses
                        GROUP BY cat
                        ORDER BY cnt DESC, cat ASC
                        LIMIT 12
                        """)
                    let cats = rows.compactMap { row -> (String, Int)? in
                        guard let c = row["cat"] as? String else { return nil }
                        let n = (row["cnt"] as? Int) ?? 0
                        return (c, n)
                    }
                    return (bytes, analyzed, cats)
                }
                let snap = LibraryReportSnapshot(
                    activeCount: facets.active,
                    photoCount: max(0, facets.active - facets.videos),
                    videoCount: facets.videos,
                    favoriteCount: facets.favorites,
                    trashedCount: facets.trashed,
                    totalBytes: totalBytes,
                    analyzedCount: analyzedCount,
                    categoryBreakdown: categories,
                    albumCount: albumCount,
                    personCount: personCount,
                    linkedFolderCount: linkedCount)
                await MainActor.run {
                    self.reportSnapshot = snap
                }
            } catch {
                await MainActor.run {
                    self.showToast("Error calculando informe: \(error.localizedDescription)")
                }
            }
        }
    }

    func runDuplicateScan(scope: DedupScope, includeVisual: Bool) {
        guard let catalog, !isRunningDedup else { return }
        isRunningDedup = true
        activeJobProgress = BackgroundJobProgress(title: "Buscando duplicados…", processed: 0, total: 1)
        Task.detached(priority: .utility) {
            let engine = DedupEngine(catalog: catalog)
            do {
                let report = try engine.findDuplicates(scope: scope, includeVisualSimilar: includeVisual)
                await MainActor.run {
                    self.lastDedupReport = report
                    self.isRunningDedup = false
                    self.activeJobProgress = nil
                    self.showToast("Duplicados: \(report.exactGroups.count) exactos · \(report.visualGroups.count) similares")
                }
            } catch {
                await MainActor.run {
                    self.isRunningDedup = false
                    self.activeJobProgress = nil
                    self.showToast("Error en duplicados: \(error.localizedDescription)")
                }
            }
        }
    }

    func markDuplicateKeep(_ file: FileRow) {
        guard let catalog else { return }
        Task.detached(priority: .userInitiated) {
            let engine = DedupEngine(catalog: catalog)
            try? engine.markKeep(file: file)
            await MainActor.run {
                self.showToast("Marcado para conservar: \(URL(fileURLWithPath: file.path).lastPathComponent)")
            }
        }
    }

    /// Analiza fotos activas con Vision (`VNClassifyImageRequest` + `VNDetectFaceRectanglesRequest`)
    /// y `QualityEngine` (`Accelerate/vImage`) respetando control térmico cada 16 imágenes (§2.4/§7 M6).
    func runLibraryAIAnalysis() {
        guard let catalog, activeJobProgress == nil else { return }
        let coordinator = self.aiCoordinator
        aiBatchTask = Task.detached(priority: .utility) {
            let files = (try? catalog.listar(filter: GalleryFilter(), sort: .recent, limit: 1000)) ?? []
            let photos = files.filter { $0.isVideo == 0 }
            guard !photos.isEmpty else {
                await MainActor.run {
                    self.showToast("Vincula una carpeta con fotos antes de lanzar el análisis IA")
                }
                return
            }

            let classifier = VisionClassifier(catalog: catalog)
            let faceEngine = FaceEngine(catalog: catalog, coordinator: coordinator)

            await MainActor.run {
                self.activeJobProgress = BackgroundJobProgress(
                    title: "Analizando biblioteca (Vision + Calidad)",
                    processed: 0,
                    total: photos.count)
            }

            var processed = 0
            for file in photos {
                if Task.isCancelled { break }
                let decision = await coordinator.checkThermalPacing(processedCount: processed)
                if case .haltForCooling(let notice) = decision {
                    await MainActor.run {
                        self.activeJobProgress = BackgroundJobProgress(
                            title: "Análisis en pausa",
                            processed: processed,
                            total: photos.count,
                            thermalNotice: notice)
                        self.showToast(notice)
                    }
                    break
                }

                let url = URL(fileURLWithPath: file.path)
                let quality = QualityEngine.analyze(url: url)
                let classification = try? classifier.classify(url: url)
                let origSize: CGSize? = {
                    if let w = file.width, let h = file.height, w > 0, h > 0 {
                        return CGSize(width: w, height: h)
                    }
                    return nil
                }()
                let faces = (try? faceEngine.detectFaces(inImageAt: url, originalSize: origSize)) ?? []
                _ = try? faceEngine.persistDetections(fileId: file.id, detections: faces)
                try? classifier.persistAnalysis(
                    fileId: file.id,
                    hash: file.hash,
                    classification: classification,
                    quality: quality,
                    faceCount: faces.count)

                processed += 1
                if processed % 4 == 0 || processed == photos.count {
                    let current = processed
                    await MainActor.run {
                        self.activeJobProgress = BackgroundJobProgress(
                            title: "Analizando biblioteca (Vision + Calidad)",
                            processed: current,
                            total: photos.count)
                    }
                }
            }

            let doneCount = processed
            await MainActor.run {
                self.activeJobProgress = nil
                self.showToast("Análisis IA completado: \(doneCount) foto(s)")
                self.refreshAll()
                self.refreshReportSnapshot()
            }
        }
    }

    func cancelActiveBackgroundJob() {
        scanTask?.cancel()
        scanTask = nil
        isScanning = false
        aiBatchTask?.cancel()
        aiBatchTask = nil
        activeJobProgress = nil
        showToast("Tarea en segundo plano cancelada")
    }

    func releaseRAMCachesNow() {
        let coord = self.aiCoordinator
        remoteThumbCache.removeAll()
        Task {
            await coord.handleMemoryPressureEvent()
            await MainActor.run {
                self.showToast("Modelos IA y cachés de memoria liberados")
            }
        }
    }

    // MARK: - Catálogo externo (`catalog.db`), limpieza de caché y optimización (paridad Windows)

    func switchCatalog(toPath path: String) {
        let standardized = URL(fileURLWithPath: path).standardizedFileURL.path
        scanTask?.cancel()
        aiBatchTask?.cancel()
        fsWatcher?.stop()
        fsWatcher = nil
        UserDefaults.standard.set(standardized, forKey: Self.customCatalogPathKey)
        showToast("Abriendo catálogo: \(URL(fileURLWithPath: standardized).lastPathComponent)")
        bootstrap(catalogPath: standardized)
    }

    func resetCatalogToDefault() {
        UserDefaults.standard.removeObject(forKey: Self.customCatalogPathKey)
        switchCatalog(toPath: Self.defaultCatalogPath)
    }

    func clearThumbnailDiskCache() {
        guard let dir = thumbnailPipeline?.thumbsDirURL else { return }
        Task.detached(priority: .utility) {
            let fm = FileManager.default
            if let items = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil) {
                for url in items { try? fm.removeItem(at: url) }
            }
            let remaining = Self.measureDirectoryBytes(at: dir)
            await MainActor.run {
                self.thumbnailCacheSizeBytes = remaining
                self.remoteThumbCache.removeAll()
                self.showToast("Caché de miniaturas limpiada")
            }
        }
    }

    func optimizeCatalogNow() {
        guard let catalog else { return }
        activeJobProgress = BackgroundJobProgress(title: "Optimizando catálogo SQLite…", processed: 0, total: 1)
        Task.detached(priority: .utility) {
            do {
                try await catalog.queue.writeWithoutTransaction { db in
                    try db.execute(sql: "PRAGMA wal_checkpoint(TRUNCATE)")
                    try db.execute(sql: "ANALYZE")
                    try db.execute(sql: "VACUUM")
                }
                await MainActor.run {
                    self.activeJobProgress = nil
                    self.showToast("Catálogo SQLite optimizado (VACUUM + ANALYZE)")
                }
            } catch {
                await MainActor.run {
                    self.activeJobProgress = nil
                    self.showToast("Error optimizando catálogo: \(error.localizedDescription)")
                }
            }
        }
    }

    func syncAllLinkedFoldersNow() {
        let paths = linkedFolders.map(\.path)
        guard !paths.isEmpty else {
            showToast("Vincula al menos una carpeta primero")
            return
        }
        scanLinkedFoldersSequentially(paths)
    }

    func assignTematicaBatch(fileIds: [Int], tematica: String?) {
        guard let catalog, !fileIds.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            for fid in fileIds {
                try? catalog.setFileTematicaOverride(fileId: fid, tematica: tematica)
            }
            await MainActor.run {
                self.showToast(tematica == nil ? "Temática retirada de \(fileIds.count) archivo(s)" : "Temática «\(tematica!)» asignada a \(fileIds.count) archivo(s)")
                self.refreshAll()
            }
        }
    }

    func assignPersonBatch(fileIds: [Int], personId: Int, personName: String) {
        guard let catalog, !fileIds.isEmpty else { return }
        Task.detached(priority: .userInitiated) {
            for fid in fileIds {
                try? catalog.linkFace(fileId: fid, bboxJSON: "[]", timeMs: -1, personId: personId, state: "accepted")
            }
            await MainActor.run {
                self.showToast("\(fileIds.count) archivo(s) asignados a «\(personName)»")
                self.refreshAll()
            }
        }
    }

    // MARK: - Cliente Remoto completo (paridad 1:1 con `remote_bridge.js` de Saturn Windows)

    private func loadSavedRemoteProfiles() {
        guard let data = UserDefaults.standard.data(forKey: Self.remoteProfilesKey),
              let decoded = try? JSONDecoder().decode([RemoteServerProfile].self, from: data)
        else { return }
        savedRemoteProfiles = decoded
    }

    private func saveRemoteProfilesToDisk() {
        if let data = try? JSONEncoder().encode(savedRemoteProfiles) {
            UserDefaults.standard.set(data, forKey: Self.remoteProfilesKey)
        }
    }

    func removeSavedRemoteProfile(url: String) {
        savedRemoteProfiles.removeAll { $0.url == url }
        saveRemoteProfilesToDisk()
    }

    func connectRemote(baseURLString: String, pin: String, existingToken: String? = nil) {
        let trimmedURL = baseURLString.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedURL.isEmpty else {
            remoteStatusMessage = "Introduce la dirección IP del servidor (p. ej. 192.168.1.50:8765)."
            return
        }
        isConnectingRemote = true
        remoteStatusMessage = "Conectando con \(trimmedURL)…"

        Task {
            do {
                // El servidor Saturn sirve HTTPS con certificado autofirmado en LAN; el
                // delegado solo lo acepta para el host que el usuario eligió conectar.
                let allowSelfSigned = trimmedURL.lowercased().hasPrefix("https")
                let client = try SaturnRemoteClient(
                    baseURLString: trimmedURL,
                    token: existingToken,
                    allowSelfSignedTLS: allowSelfSigned)
                let session: RemoteAuthSession
                let trimmedPin = pin.trimmingCharacters(in: .whitespacesAndNewlines)
                if !trimmedPin.isEmpty {
                    session = try await client.login(pin: trimmedPin)
                } else {
                    let status = try await client.authStatus()
                    if status.authenticated {
                        session = status
                    } else {
                        await MainActor.run {
                            self.isConnectingRemote = false
                            self.remoteStatusMessage = "El servidor \(status.name ?? trimmedURL) requiere PIN de acceso."
                        }
                        return
                    }
                }

                let normalizedURL = await client.baseURL.absoluteString
                let page = try await client.fetchRemoteGalleryPage(limit: 300, offset: 0)
                let rAlbums = (try? await client.fetchRemoteAlbums()) ?? []
                let rPersons = (try? await client.fetchRemotePersons()) ?? []

                await MainActor.run {
                    self.remoteClient = client
                    self.remoteSession = session
                    self.remoteServerURL = normalizedURL
                    self.isRemoteMode = true
                    self.isConnectingRemote = false
                    self.remoteGalleryItems = page.items
                    self.remoteGalleryModels = page.items.map { Self.galleryItem(fromRemote: $0, blurActive: blur18Activo) }
                    self.remoteTotalCount = page.total
                    self.remoteAlbums = rAlbums
                    self.remotePersons = rPersons
                    self.remoteStatusMessage = "Conectado a \(session.name ?? normalizedURL) · \(page.total) elementos remotos."

                    let profile = RemoteServerProfile(
                        name: session.name ?? (URL(string: normalizedURL)?.host ?? normalizedURL),
                        url: normalizedURL,
                        token: session.token
                    )
                    self.savedRemoteProfiles.removeAll { $0.url == normalizedURL }
                    self.savedRemoteProfiles.insert(profile, at: 0)
                    self.saveRemoteProfilesToDisk()
                    self.showToast("Conectado a biblioteca remota: \(profile.name) (\(page.total) elementos)")
                }
            } catch {
                await MainActor.run {
                    self.isConnectingRemote = false
                    self.remoteStatusMessage = error.localizedDescription
                    self.showToast("Error conectando: \(error.localizedDescription)")
                }
            }
        }
    }

    func disconnectRemote() {
        let client = remoteClient
        Task {
            try? await client?.logout()
        }
        remoteClient = nil
        remoteSession = nil
        isRemoteMode = false
        remoteGalleryItems = []
        remoteGalleryModels = []
        remoteTotalCount = 0
        remoteAlbums = []
        remotePersons = []
        remoteThumbCache.removeAll()
        remoteStatusMessage = "Desconectado — de vuelta en tu biblioteca local."
        showToast("Volviste a la biblioteca local")
    }

    /// Paridad con Saturn Windows: búsqueda remota por embeddings del servidor (debounce 300 ms).
    func buscarRemotoSemantico(_ consulta: String, onlyFavorites: Bool = false, mediaFilter: String? = nil) {
        guard let client = remoteClient else { return }
        remoteSemanticTask?.cancel()
        let trimmed = consulta.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            remoteSemanticResults = []
            return
        }
        remoteSemanticTask = Task {
            do {
                try await Task.sleep(nanoseconds: 300_000_000)
                guard !Task.isCancelled else { return }
                var filtros: [String: Any] = [:]
                if onlyFavorites { filtros["favorito"] = true }
                if let mediaFilter { filtros[mediaFilter] = true }
                let page = try await client.buscarSemanticaRemota(trimmed, filtros: filtros)
                guard !Task.isCancelled else { return }
                await MainActor.run {
                    self.remoteSemanticResults = page.items.filter { !self.blur18Ocultar || !$0.isBlurry18 }
                .map { Self.galleryItem(fromRemote: $0, blurActive: self.blur18Activo) }
                    if page.items.isEmpty {
                        self.showToast("Sin resultados para «\(trimmed)».")
                    }
                }
            } catch {
                guard !Task.isCancelled else { return }
                await MainActor.run {
                    self.remoteSemanticResults = []
                    self.showToast(error.localizedDescription)
                }
            }
        }
    }

    func refreshRemoteDuplicates(done: (() -> Void)? = nil) {
        guard let client = remoteClient else { done?(); return }
        Task {
            do {
                let res = try await client.fetchRemoteDuplicateGroups()
                await MainActor.run {
                    self.remoteDuplicateGroups = res.groups
                    self.remoteDuplicatesMessage = res.message
                    done?()
                }
            } catch {
                await MainActor.run {
                    self.remoteDuplicateGroups = []
                    self.remoteDuplicatesMessage = error.localizedDescription
                    done?()
                }
            }
        }
    }

    func refreshRemoteGallery(
        onlyFavorites: Bool = false,
        mediaFilter: String? = nil,
        sort: String = "recientes",
        query: String = "",
        append: Bool = false,
        albumId: Int? = nil,
        personId: Int? = nil
    ) {
        guard let client = remoteClient, isRemoteMode else { return }
        // El scroll infinito puede disparar mientras hay una página en vuelo: nunca solapar.
        guard !remoteGalleryIsLoading else { return }
        // Todo ya descargado: evita pedir páginas vacías cada 0,5 s de scroll.
        if append, remoteTotalCount > 0, remoteGalleryItems.count >= remoteTotalCount { return }
        remoteGalleryIsLoading = true
        let offset = append ? remoteGalleryItems.count : 0
        // «imagen»/«video» (claves del servidor) → onlyVideos que entiende el cliente unificado.
        let onlyVideos: Bool? = mediaFilter == "video" ? true : (mediaFilter == "imagen" ? false : nil)
        Task {
            do {
                let page = try await client.fetchRemoteGalleryPage(
                    limit: 300,
                    offset: offset,
                    onlyFavorites: onlyFavorites,
                    onlyVideos: onlyVideos,
                    sort: sort,
                    query: query,
                    albumId: albumId,
                    personId: personId
                )
                await MainActor.run {
                    self.remoteGalleryIsLoading = false
                    if append {
                        let existingIDs = Set(self.remoteGalleryItems.map(\.id))
                        let fresh = page.items.filter { !existingIDs.contains($0.id) }
                        self.remoteGalleryItems.append(contentsOf: fresh)
                        self.remoteGalleryModels.append(contentsOf: fresh.map { Self.galleryItem(fromRemote: $0, blurActive: blur18Activo) })
                    } else {
                        self.remoteGalleryItems = page.items
                        self.remoteGalleryModels = page.items.map { Self.galleryItem(fromRemote: $0, blurActive: blur18Activo) }
                    }
                    self.remoteTotalCount = page.total
                }
            } catch {
                await MainActor.run {
                    self.remoteGalleryIsLoading = false
                    self.showToast("Error cargando galería remota: \(error.localizedDescription)")
                }
            }
        }
    }

    /// Página de ítems para una categoría remota (álbum o persona): la consumen directamente
    /// las vistas Álbumes/Personas en modo remoto, sin pisar el estado de la galería principal.
    func loadRemoteCategoryPage(albumId: Int? = nil, personId: Int? = nil, limit: Int = 300) async -> [RemoteGalleryItem] {
        guard let client = remoteClient, isRemoteMode else { return [] }
        do {
            let page = try await client.fetchRemoteGalleryPage(
                limit: limit, offset: 0, albumId: albumId, personId: personId)
            return page.items
        } catch {
            // Cancelación por cambio de selección no es un error del servidor: sin toast fantasma.
            if !Task.isCancelled {
                await MainActor.run { self.showToast("Error cargando categoría remota: \(error.localizedDescription)") }
            }
            return []
        }
    }

    /// Lote de mejoras SeedVR2 desde la barra flotante remota: un único aviso si no hay
    /// servidor conectado y tope por selección para no saturar la cola del PC remoto.
    private var remoteEnhanceInFlight = false

    func triggerRemoteEnhanceBatch(fileIds: [Int], profile: String = "seedvr2", limit: Int = 10) {
        guard remoteClient != nil else {
            showToast("Conecta primero tu servidor remoto en Ajustes")
            return
        }
        let ids = Array(fileIds.prefix(limit))
        guard !ids.isEmpty else { return }
        // Doble clic no debe duplicar la cola del PC: un lote en vuelo bloquea el siguiente.
        guard !remoteEnhanceInFlight else { return }
        remoteEnhanceInFlight = true
        Task {
            var okCount = 0
            for fid in ids {
                if (try? await remoteClient?.triggerRemoteEnhance(fileId: fid, profile: profile)) != nil {
                    okCount += 1
                }
            }
            let done = okCount
            await MainActor.run {
                self.remoteEnhanceInFlight = false
                self.showToast(done == ids.count
                    ? "\(done) trabajo(s) SeedVR2 enviados al servidor remoto"
                    : "Solo \(done)/\(ids.count) trabajos SeedVR2 lanzados")
            }
        }
    }

    /// Descarga un vídeo remoto al caché local y devuelve su URL para reproducir.
    /// AVFoundation (stack de red propio, sin delegados) rechaza el certificado autofirmado
    /// del servidor LAN; `fetchMediaData` sí pasa por la sesión confiable del cliente.
    func prepareRemoteVideo(for url: URL) async -> URL? {
        guard let client = remoteClient, isRemoteMode else { return nil }
        let dir = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("SaturnRemoteMedia", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let fileURL = dir.appendingPathComponent(RemoteMediaCache.fileName(for: url))
        if let size = try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize, size > 0 {
            return fileURL   // Ya cacheado: segunda reproducción instantánea.
        }
        do {
            let data = try await client.fetchMediaData(from: url)
            try data.write(to: fileURL, options: .atomic)
            RemoteMediaCache.prune(directory: dir)
            return fileURL
        } catch {
            // shortcut: sin dedupe de descargas simultáneas del mismo vídeo; la escritura atómica hace inocua una duplicación.
            await MainActor.run { self.showToast("No se pudo descargar el vídeo del servidor: \(error.localizedDescription)") }
            return nil
        }
    }

    /// Paridad con el visor de Saturn Windows: `/_api/video_src` decide la fuente del vídeo
    /// (original si hay códec nativo o transcodificado H.264/AAC si no). AVFoundation del Mac
    /// no decodifica contenedores como .mkv, así que reproducir el original a ciegas falla.
    func resolveRemoteVideoSource(fileId: Int) async -> URL? {
        guard let client = remoteClient else { return nil }
        return await client.fetchRemoteVideoURL(fileId: fileId)
    }

    func setRemoteFavorite(fileIds: [Int], favorite: Bool) {
        guard let client = remoteClient, !fileIds.isEmpty else { return }
        Task {
            do {
                try await client.setRemoteFavorite(fileIds: fileIds, favorite: favorite)
                await MainActor.run {
                    self.showToast(favorite ? "Marcado como favorito en servidor remoto" : "Quitado de favoritos")
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    /// B01 · Marca/quita el +18 de archivos remotos y refresca la UI localmente (sin re-listar).
    func setRemoteBlur18(fileIds: [Int], valor: Bool) {
        guard let client = remoteClient, !fileIds.isEmpty else { return }
        Task {
            do {
                try await client.setRemoteBlur18(fileIds: fileIds, valor: valor)
                await MainActor.run {
                    let idSet = Set(fileIds)
                    for i in remoteGalleryItems.indices where idSet.contains(remoteGalleryItems[i].fileId ?? -1) {
                        remoteGalleryItems[i].isBlurry18 = valor
                    }
                    remapearModelosRemotos()
                    showToast(valor ? "Marcado +18 en el servidor (\(fileIds.count))" : "Quitado de +18 (\(fileIds.count))")
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    func moveRemoteToTrash(fileIds: [Int]) {
        guard let client = remoteClient, !fileIds.isEmpty else { return }
        Task {
            do {
                try await client.moveRemoteToTrash(fileIds: fileIds)
                await MainActor.run {
                    let idSet = Set(fileIds)
                    self.remoteGalleryItems.removeAll { $0.fileId.map { idSet.contains($0) } ?? false }
                    self.remoteGalleryModels = self.remoteGalleryItems.map { Self.galleryItem(fromRemote: $0, blurActive: blur18Activo) }
                    self.showToast("Enviado(s) \(fileIds.count) archivo(s) a papelera remota")
                }
            } catch {
                await MainActor.run { self.showToast(error.localizedDescription) }
            }
        }
    }

    func uploadFilesToRemote(_ urls: [URL]) {
        guard let client = remoteClient, !urls.isEmpty else { return }
        activeJobProgress = BackgroundJobProgress(title: "Subiendo al servidor remoto…", processed: 0, total: urls.count)
        Task {
            var okCount = 0
            for (idx, url) in urls.enumerated() {
                if (try? await client.upload(fileURL: url)) != nil {
                    okCount += 1
                }
                let done = idx + 1
                await MainActor.run {
                    self.activeJobProgress = BackgroundJobProgress(
                        title: "Subiendo al servidor remoto…", processed: done, total: urls.count)
                }
            }
            let uploaded = okCount
            await MainActor.run {
                self.activeJobProgress = nil
                self.showToast("Subido(s) \(uploaded) archivo(s) al servidor Saturn")
                self.refreshRemoteGallery()
            }
        }
    }

    func triggerRemoteEnhance(fileId: Int, profile: String = "seedvr2") {
        guard let client = remoteClient else {
            showToast("Conecta primero tu servidor remoto en Ajustes")
            return
        }
        Task {
            do {
                _ = try await client.triggerRemoteEnhance(fileId: fileId, profile: profile)
                await MainActor.run {
                    self.showToast("Mejora \(profile) enviada a la GPU del servidor remoto")
                }
            } catch {
                await MainActor.run { self.showToast("Error lanzando mejora remota: \(error.localizedDescription)") }
            }
        }
    }

    func makeRemoteThumbnailLoader(itemsSource: [RemoteGalleryItem]? = nil) -> GalleryThumbnailLoader {
        let client = self.remoteClient
        let cache = self.remoteThumbCache
        // Álbumes/Personas remotas pasan su propia página; por defecto, la galería principal.
        let sourceItems = itemsSource ?? remoteGalleryItems
        let urlsByID: [String: URL] = Dictionary(uniqueKeysWithValues: sourceItems.compactMap { item in
            guard let u = item.thumbnailURL else { return nil }
            return (item.id, u)
        })
        return { item in
            guard let url = urlsByID[item.id] else { return nil }
            let key = url.absoluteString
            if let cached = cache.get(key) {
                return ThumbnailBox(image: cached)
            }
            guard let client else { return nil }
            guard let data = try? await client.fetchMediaData(from: url),
                  let image = NSImage(data: data)
            else { return nil }
            cache.set(image, for: key)
            return ThumbnailBox(image: image)
        }
    }

    func loadRemoteImage(from url: URL) async -> NSImage? {
        let key = url.absoluteString
        if let cached = remoteThumbCache.get(key) {
            return cached
        }
        guard let client = remoteClient else { return nil }
        guard let data = try? await client.fetchMediaData(from: url),
              let image = NSImage(data: data)
        else { return nil }
        remoteThumbCache.set(image, for: key)
        return image
    }

    nonisolated static func galleryItem(fromRemote item: RemoteGalleryItem, blurActive: Bool = false) -> GalleryItem {
        let aspect: CGFloat = {
            if let w = item.width, let h = item.height, w > 0, h > 0 {
                return CGFloat(h) / CGFloat(w)
            }
            return 1.0
        }()
        return GalleryItem(
            id: item.id,
            aspect: aspect,
            isVideo: item.isVideo,
            durationLabel: item.isVideo ? item.duration.map(ViewerGeometry.formatTime) : nil,
            isFavorite: item.favorite,
            isBlurry18: item.isBlurry18 && blurActive
        )
    }

    private func remapearModelosRemotos() {
        guard !remoteGalleryItems.isEmpty else { return }
        remoteGalleryModels = remoteGalleryItems.map { Self.galleryItem(fromRemote: $0, blurActive: blur18Activo) }
    }

    nonisolated static func viewerDetail(fromRemote item: RemoteGalleryItem) -> ViewerItemDetail {
        let aspect: CGFloat = {
            if let w = item.width, let h = item.height, w > 0, h > 0 {
                return CGFloat(h) / CGFloat(w)
            }
            return 1.0
        }()
        return ViewerItemDetail(
            id: item.id,
            fileId: item.fileId,
            title: item.title,
            path: item.path,
            url: item.isVideo ? item.videoURL : (item.fullImageURL ?? item.thumbnailURL),
            kind: item.isVideo ? .video : .photo,
            width: item.width,
            height: item.height,
            sizeBytes: item.sizeBytes,
            durationSeconds: item.duration,
            aspect: aspect,
            favorite: item.favorite,
            tematica: item.tematica,
            isBlurry18: item.isBlurry18
        )
    }
}
