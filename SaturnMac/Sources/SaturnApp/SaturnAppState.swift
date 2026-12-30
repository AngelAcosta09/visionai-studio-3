import AppKit
import Combine
import Foundation
import ImageIO
import SaturnCore
import SaturnMedia
import SaturnRemote
import SaturnStorage

// Coordinador central del estado de SaturnMac (@MainActor):
//  - Biblioteca local real (CatalogDB + BookmarkStore + MediaScanner + ThumbnailPipeline)
//  - Conexión a otro servidor Saturn en LAN / Tailscale (SaturnRemoteClient + perfiles guardados)
//  - 3 modos de origen de la galería: Solo local · Local + Servidor · Solo servidor
//
// Trampa §8.5 respetada: SQLite, escaneo de disco, decodificación de imágenes y red
// SIEMPRE corren fuera de @MainActor; solo structs Sendable cruzan hacia la UI.

@MainActor
final class SaturnAppState: ObservableObject {
    // MARK: - Origen de galería y filtros

    @Published var sourceMode: GallerySourceMode = .localOnly
    @Published var sort: UnifiedGallerySort = .recent
    @Published var onlyFavorites: Bool = false
    /// nil = todos; 0 = fotos; 1 = vídeos.
    @Published var mediaType: Int? = nil
    @Published var searchText: String = ""

    // MARK: - Estado de la galería unificada

    @Published var galleryItems: [GalleryItem] = []
    @Published var galleryReloadToken: Int = 0
    @Published var activeViewerItemID: String? = nil
    @Published var localTotal: Int = 0
    @Published var remoteTotal: Int = 0
    @Published var remoteLoadedCount: Int = 0
    @Published var isLoadingGallery: Bool = false
    @Published var isLoadingMoreRemote: Bool = false
    @Published var galleryError: String? = nil
    @Published var statusMessage: String? = nil

    // MARK: - Biblioteca local (Mac)

    @Published var linkedFolders: [LinkedFolder] = []
    @Published var isScanningLocal: Bool = false
    @Published var localScanStatus: String? = nil

    // MARK: - Servidor Saturn remoto

    @Published var savedProfiles: [SaturnServerProfile] = []
    @Published var connectedServer: RemoteConnectionSnapshot? = nil
    @Published var remoteStatus: RemoteStatusPayload? = nil
    @Published var isConnectingRemote: Bool = false
    @Published var remoteError: String? = nil
    @Published var testConnectionMessage: String? = nil
    @Published var showConnectSheet: Bool = false

    @Published var connectURLInput: String = ""
    @Published var connectPINInput: String = ""
    @Published var connectAllowInsecureTLS: Bool = true

    // MARK: - Dependencias thread-safe

    let hardwareProfile: HardwareProfile
    let remoteClient: SaturnRemoteClient
    let profileStore: RemoteServerProfileStore
    let thumbnailPipeline: ThumbnailPipeline

    private var catalog: CatalogDB?
    private var bookmarkStore: BookmarkStore?
    private var localEntries: [UnifiedGalleryEntry] = []
    private var remoteEntries: [UnifiedGalleryEntry] = []
    private var entriesById: [String: UnifiedGalleryEntry] = [:]
    private var loadGeneration: Int = 0
    private var didBootstrap: Bool = false
    private var searchTask: Task<Void, Never>?

    private static let remotePageSize = 500
    private static let localQueryLimit = 20_000

    init(
        hardwareProfile: HardwareProfile = .machine,
        profileStore: RemoteServerProfileStore = RemoteServerProfileStore()
    ) {
        self.hardwareProfile = hardwareProfile
        self.profileStore = profileStore
        self.remoteClient = SaturnRemoteClient(profile: hardwareProfile)
        self.thumbnailPipeline = ThumbnailPipeline(profile: hardwareProfile)
    }

    // MARK: - Arranque

    func bootstrap() async {
        guard !didBootstrap else { return }
        didBootstrap = true

        let prefs = profileStore.load()
        self.savedProfiles = prefs.profiles
        self.sourceMode = prefs.sourceMode
        if let active = prefs.activeProfile ?? prefs.profiles.first {
            self.connectURLInput = active.baseURL
            self.connectAllowInsecureTLS = active.allowInsecureTLS
        }

        // Abrir catálogo local fuera del MainActor (§8.5)
        let tier = hardwareProfile.tier
        let opened: (CatalogDB, BookmarkStore, [LinkedFolder])? = await Task.detached(priority: .userInitiated) {
            do {
                let dbURL = Self.defaultCatalogURL()
                try FileManager.default.createDirectory(
                    at: dbURL.deletingLastPathComponent(),
                    withIntermediateDirectories: true
                )
                let db = try CatalogDB(path: dbURL.path, tier: tier)
                let store = BookmarkStore(catalog: db)
                let folders = (try? store.listLinked()) ?? []
                return (db, store, folders)
            } catch {
                return nil
            }
        }.value

        if let (db, store, folders) = opened {
            self.catalog = db
            self.bookmarkStore = store
            self.linkedFolders = folders
        }

        // Reconexión silenciosa al último servidor activo si guarda token válido
        if let active = prefs.activeProfile, let token = active.token, !token.isEmpty {
            await reconnectSilently(profile: active, token: token)
        }

        await refreshGallery()
    }

    nonisolated private static func defaultCatalogURL() -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("Saturn/catalog.db")
    }

    // MARK: - Cambio de modo de galería y filtros

    func setSourceMode(_ mode: GallerySourceMode) async {
        guard sourceMode != mode else { return }
        sourceMode = mode
        _ = try? profileStore.setSourceMode(mode)

        if mode.includesServer && connectedServer == nil {
            if let saved = savedProfiles.first(where: { ($0.token ?? "").isEmpty == false }),
               let token = saved.token {
                await reconnectSilently(profile: saved, token: token)
            }
        }
        await refreshGallery()
    }

    func setSort(_ newSort: UnifiedGallerySort) async {
        guard sort != newSort else { return }
        sort = newSort
        await refreshGallery()
    }

    func toggleFavoritesFilter() async {
        onlyFavorites.toggle()
        await refreshGallery()
    }

    func setMediaTypeFilter(_ type: Int?) async {
        mediaType = (mediaType == type) ? nil : type
        await refreshGallery()
    }

    func scheduleSearchRefresh() {
        searchTask?.cancel()
        searchTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 220_000_000)
            guard !Task.isCancelled, let self else { return }
            await self.refreshGallery()
        }
    }

    // MARK: - Conexión a otro servidor Saturn

    func testConnection(url rawURL: String, allowInsecureTLS: Bool) async {
        remoteError = nil
        testConnectionMessage = "Comprobando conexión…"
        do {
            let status = try await remoteClient.checkStatus(
                baseURL: rawURL,
                token: nil,
                allowInsecureTLS: allowInsecureTLS
            )
            let proto = (status.transporte ?? "http").uppercased()
            let perms = status.soloLectura ? "solo lectura" : "lectura y edición"
            testConnectionMessage = "Servidor «\(status.nombreServidor)» accesible (\(proto) · \(perms))."
        } catch {
            testConnectionMessage = nil
            remoteError = error.localizedDescription
        }
    }

    func connectToServer(url rawURL: String, pin: String, allowInsecureTLS: Bool) async {
        guard !isConnectingRemote else { return }
        isConnectingRemote = true
        remoteError = nil
        testConnectionMessage = nil
        defer { isConnectingRemote = false }

        do {
            let (snapshot, status) = try await remoteClient.connect(
                baseURL: rawURL,
                pin: pin,
                allowInsecureTLS: allowInsecureTLS
            )
            self.connectedServer = snapshot
            self.remoteStatus = status
            self.connectURLInput = snapshot.baseURL
            self.connectPINInput = ""
            self.connectAllowInsecureTLS = allowInsecureTLS

            let profile = SaturnServerProfile(
                name: snapshot.serverName,
                baseURL: snapshot.baseURL,
                token: snapshot.token,
                allowInsecureTLS: allowInsecureTLS,
                soloLectura: snapshot.isReadOnly,
                permiteBorrarDisco: snapshot.allowsDiskDelete,
                lastConnectedAt: Date().timeIntervalSince1970
            )
            if let prefs = try? profileStore.upsertProfile(profile, setActive: true) {
                self.savedProfiles = prefs.profiles
            }

            // Si el usuario estaba en «Solo local», al conectar un servidor pasamos a
            // «Local + Servidor» (si ya tiene biblioteca local) o «Solo servidor».
            if sourceMode == .localOnly {
                let targetMode: GallerySourceMode = localTotal > 0 ? .localAndServer : .serverOnly
                self.sourceMode = targetMode
                _ = try? profileStore.setSourceMode(targetMode)
            }

            self.showConnectSheet = false
            self.statusMessage = "Conectado con «\(snapshot.serverName)» (\(status.totalMediaCount) archivos)."
            await refreshGallery()
        } catch {
            self.remoteError = error.localizedDescription
        }
    }

    func connectSavedProfile(_ profile: SaturnServerProfile) async {
        connectURLInput = profile.baseURL
        connectAllowInsecureTLS = profile.allowInsecureTLS
        remoteError = nil

        if let token = profile.token, !token.isEmpty {
            isConnectingRemote = true
            defer { isConnectingRemote = false }
            do {
                let (snapshot, status) = try await remoteClient.reconnect(
                    baseURL: profile.baseURL,
                    token: token,
                    allowInsecureTLS: profile.allowInsecureTLS
                )
                self.connectedServer = snapshot
                self.remoteStatus = status
                var updated = profile
                updated.name = snapshot.serverName
                updated.soloLectura = snapshot.isReadOnly
                updated.permiteBorrarDisco = snapshot.allowsDiskDelete
                updated.lastConnectedAt = Date().timeIntervalSince1970
                if let prefs = try? profileStore.upsertProfile(updated, setActive: true) {
                    self.savedProfiles = prefs.profiles
                }
                if sourceMode == .localOnly {
                    let targetMode: GallerySourceMode = localTotal > 0 ? .localAndServer : .serverOnly
                    self.sourceMode = targetMode
                    _ = try? profileStore.setSourceMode(targetMode)
                }
                self.showConnectSheet = false
                self.statusMessage = "Conectado con «\(snapshot.serverName)»."
                await refreshGallery()
                return
            } catch {
                self.remoteError = error.localizedDescription
            }
        }

        // Si el token expiró o no existe, abrir la hoja con la URL ya rellena para meter el PIN.
        connectPINInput = ""
        showConnectSheet = true
    }

    func disconnectServer() async {
        let prevName = connectedServer?.serverName ?? "el servidor"
        await remoteClient.disconnect()
        connectedServer = nil
        remoteStatus = nil
        remoteEntries = []
        remoteTotal = 0
        remoteLoadedCount = 0
        remoteError = nil
        _ = try? profileStore.setActiveProfile(id: nil)
        statusMessage = "Desconectado de «\(prevName)»."
        await refreshGallery()
    }

    func removeSavedProfile(_ profile: SaturnServerProfile) async {
        if connectedServer?.baseURL.lowercased() == profile.baseURL.lowercased() {
            await disconnectServer()
        }
        if let prefs = try? profileStore.removeProfile(id: profile.id) {
            self.savedProfiles = prefs.profiles
        }
    }

    private func reconnectSilently(profile: SaturnServerProfile, token: String) async {
        do {
            let (snapshot, status) = try await remoteClient.reconnect(
                baseURL: profile.baseURL,
                token: token,
                allowInsecureTLS: profile.allowInsecureTLS
            )
            self.connectedServer = snapshot
            self.remoteStatus = status
            self.remoteError = nil
        } catch {
            self.connectedServer = nil
            self.remoteStatus = nil
            self.remoteError = "No se pudo reconectar automáticamente con «\(profile.name)»: \(error.localizedDescription)"
        }
    }

    // MARK: - Carpetas locales del Mac (NSOpenPanel + MediaScanner)

    func pickAndAddLocalFolders() {
        let panel = NSOpenPanel()
        panel.title = "Añadir carpetas locales a Saturn"
        panel.message = "Selecciona una o varias carpetas con fotos o vídeos en este Mac."
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = true
        panel.prompt = "Añadir"

        guard panel.runModal() == .OK, !panel.urls.isEmpty else { return }
        let chosen = panel.urls
        Task { await linkAndScanLocalFolders(chosen) }
    }

    func linkAndScanLocalFolders(_ urls: [URL]) async {
        guard let catalog, let bookmarkStore else { return }
        isScanningLocal = true
        localScanStatus = "Vinculando y escaneando \(urls.count) carpeta(s)…"
        defer { isScanningLocal = false }

        let profile = hardwareProfile
        let result: (folders: [LinkedFolder], indexed: Int, scanned: Int, errorMsg: String?) =
            await Task.detached(priority: .userInitiated) {
                var totalIndexed = 0
                var totalScanned = 0
                var firstError: String?
                let scanner = MediaScanner(catalog: catalog, profile: profile)
                for url in urls {
                    do {
                        let linked = try bookmarkStore.link(url: url)
                        let summary = try await bookmarkStore.withAccessAsync(toPath: linked.path) { resolved in
                            try await scanner.scan(rootURL: resolved)
                        }
                        totalIndexed += summary.indexed
                        totalScanned += summary.scanned
                    } catch {
                        if firstError == nil { firstError = error.localizedDescription }
                    }
                }
                let updatedFolders = (try? bookmarkStore.listLinked()) ?? []
                return (updatedFolders, totalIndexed, totalScanned, firstError)
            }.value

        self.linkedFolders = result.folders
        if let err = result.errorMsg {
            self.localScanStatus = "Escaneo parcial (\(result.indexed) nuevos): \(err)"
        } else {
            self.localScanStatus = "Escaneados \(result.scanned) archivos (\(result.indexed) nuevos o actualizados)."
        }
        await refreshGallery()
    }

    func rescanAllLocalFolders() async {
        guard let catalog, let bookmarkStore, !linkedFolders.isEmpty else { return }
        isScanningLocal = true
        localScanStatus = "Reescaneando carpetas locales…"
        defer { isScanningLocal = false }

        let folders = linkedFolders
        let profile = hardwareProfile
        let summary: (scanned: Int, indexed: Int) = await Task.detached(priority: .userInitiated) {
            let scanner = MediaScanner(catalog: catalog, profile: profile)
            var s = 0
            var i = 0
            for f in folders {
                if let res = try? await bookmarkStore.withAccessAsync(toPath: f.path, { resolved in
                    try await scanner.scan(rootURL: resolved)
                }) {
                    s += res.scanned
                    i += res.indexed
                }
            }
            return (s, i)
        }.value

        localScanStatus = "Biblioteca local al día: \(summary.scanned) revisados, \(summary.indexed) actualizados."
        await refreshGallery()
    }

    func unlinkLocalFolder(path: String) async {
        guard let bookmarkStore else { return }
        let updated: [LinkedFolder] = await Task.detached(priority: .userInitiated) {
            try? bookmarkStore.unlink(path: path)
            return (try? bookmarkStore.listLinked()) ?? []
        }.value
        self.linkedFolders = updated
        await refreshGallery()
    }

    // MARK: - Carga y fusión de la galería (Solo local / Local + Servidor / Solo servidor)

    func refreshGallery() async {
        loadGeneration += 1
        let gen = loadGeneration
        isLoadingGallery = true
        galleryError = nil

        let currentMode = sourceMode
        let currentSort = sort
        let currentQuery = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        let currentFav = onlyFavorites
        let currentMediaType = mediaType
        let db = catalog
        let serverConn = connectedServer

        async let localTask: (entries: [UnifiedGalleryEntry], total: Int) = Self.loadLocalEntries(
            catalog: db,
            enabled: currentMode.includesLocal,
            sort: currentSort,
            query: currentQuery,
            onlyFavorites: currentFav,
            mediaType: currentMediaType
        )

        async let remoteTask: (entries: [UnifiedGalleryEntry], total: Int, err: String?, authExpired: Bool) =
            Self.loadRemotePage(
                client: remoteClient,
                enabled: currentMode.includesServer && serverConn != nil,
                offset: 0,
                sort: currentSort,
                query: currentQuery,
                onlyFavorites: currentFav,
                mediaType: currentMediaType
            )

        let (localRes, remoteRes) = await (localTask, remoteTask)
        guard gen == loadGeneration else { return }

        if remoteRes.authExpired {
            self.connectedServer = nil
            self.remoteError = remoteRes.err
        }
        self.localEntries = localRes.entries
        self.localTotal = localRes.total
        self.remoteEntries = remoteRes.entries
        self.remoteTotal = remoteRes.total
        self.remoteLoadedCount = remoteRes.entries.count
        if let err = remoteRes.err {
            self.galleryError = err
        }

        rebuildMergedGallery()
        isLoadingGallery = false
    }

    func loadMoreRemote() async {
        guard sourceMode.includesServer,
              connectedServer != nil,
              !isLoadingMoreRemote,
              remoteLoadedCount < remoteTotal
        else { return }

        isLoadingMoreRemote = true
        defer { isLoadingMoreRemote = false }

        let gen = loadGeneration
        let page = await Self.loadRemotePage(
            client: remoteClient,
            enabled: true,
            offset: remoteEntries.count,
            sort: sort,
            query: searchText.trimmingCharacters(in: .whitespacesAndNewlines),
            onlyFavorites: onlyFavorites,
            mediaType: mediaType
        )
        guard gen == loadGeneration else { return }

        if page.authExpired {
            self.connectedServer = nil
            self.remoteError = page.err
        }
        if let err = page.err {
            galleryError = err
            return
        }
        let existingIDs = Set(remoteEntries.map(\.id))
        let fresh = page.entries.filter { !existingIDs.contains($0.id) }
        remoteEntries.append(contentsOf: fresh)
        remoteTotal = max(page.total, remoteEntries.count)
        remoteLoadedCount = remoteEntries.count
        rebuildMergedGallery()
    }

    private func rebuildMergedGallery() {
        let merged = UnifiedGalleryMerger.merge(
            local: localEntries,
            remote: remoteEntries,
            mode: sourceMode,
            sort: sort,
            query: searchText,
            onlyFavorites: onlyFavorites,
            mediaType: mediaType
        )

        let showOriginBadge = (sourceMode == .localAndServer)
        var map: [String: UnifiedGalleryEntry] = [:]
        map.reserveCapacity(merged.count)
        var uiItems: [GalleryItem] = []
        uiItems.reserveCapacity(merged.count)

        for entry in merged {
            map[entry.id] = entry
            uiItems.append(
                GalleryItem(
                    id: entry.id,
                    aspect: entry.aspect,
                    originBadge: showOriginBadge ? (entry.origin == .remote ? "SRV" : "MAC") : nil,
                    isVideo: entry.isVideo,
                    isFavorite: entry.isFavorite
                )
            )
        }

        self.entriesById = map
        self.galleryItems = uiItems
        self.galleryReloadToken &+= 1
    }

    nonisolated private static func loadLocalEntries(
        catalog: CatalogDB?,
        enabled: Bool,
        sort: UnifiedGallerySort,
        query: String,
        onlyFavorites: Bool,
        mediaType: Int?
    ) async -> (entries: [UnifiedGalleryEntry], total: Int) {
        guard enabled, let catalog else { return ([], 0) }
        return await Task.detached(priority: .userInitiated) {
            var filter = GalleryFilter()
            filter.onlyFavorites = onlyFavorites
            filter.mediaType = mediaType

            let dbSort: GallerySort = {
                switch sort {
                case .recent: return .recent
                case .old: return .old
                case .name: return .name
                case .size: return .size
                }
            }()

            let rows: [FileRow]
            let total: Int
            do {
                if !query.isEmpty {
                    let found = try catalog.search(query, filter: filter, limit: Self.localQueryLimit)
                    rows = found
                    total = found.count
                } else {
                    total = try catalog.countFiles(filter: filter)
                    rows = try catalog.listar(filter: filter, sort: dbSort, limit: Self.localQueryLimit, offset: 0)
                }
            } catch {
                return ([], 0)
            }

            let entries = rows.map { row in
                UnifiedGalleryEntry(
                    origin: .local,
                    sourceId: row.id,
                    name: URL(fileURLWithPath: row.path).lastPathComponent,
                    path: row.path,
                    width: row.width,
                    height: row.height,
                    mtime: row.mtime ?? row.addedAt ?? 0,
                    size: row.size ?? 0,
                    isVideo: row.isVideo == 1,
                    isFavorite: row.favorite == 1,
                    isBlur18: false,
                    category: nil,
                    remoteThumbnailURL: nil
                )
            }
            return (entries, total)
        }.value
    }

    nonisolated private static func loadRemotePage(
        client: SaturnRemoteClient,
        enabled: Bool,
        offset: Int,
        sort: UnifiedGallerySort,
        query: String,
        onlyFavorites: Bool,
        mediaType: Int?
    ) async -> (entries: [UnifiedGalleryEntry], total: Int, err: String?, authExpired: Bool) {
        guard enabled else { return ([], 0, nil, false) }
        do {
            let resp = try await client.listMedia(
                offset: offset,
                limit: Self.remotePageSize,
                sort: sort,
                query: query,
                onlyFavorites: onlyFavorites,
                mediaType: mediaType
            )
            let thumbsBase = await client.currentConnection?.thumbsBaseURL
            let entries = resp.items.map { $0.toUnifiedEntry(thumbsBaseURL: thumbsBase) }
            return (entries, resp.total, nil, false)
        } catch let err as SaturnRemoteError {
            let expired: Bool
            if case .authRequired = err { expired = true } else { expired = false }
            return ([], 0, err.localizedDescription, expired)
        } catch {
            return ([], 0, error.localizedDescription, false)
        }
    }

    // MARK: - Acciones sobre la selección (Local + Remoto unificados)

    func setFavoriteForSelection(_ selectedIDs: [String], favorite: Bool) async {
        let localIDs = selectedIDs.compactMap { entriesById[$0] }.filter { $0.origin == .local }.map(\.sourceId)
        let remoteIDs = selectedIDs.compactMap { entriesById[$0] }.filter { $0.origin == .remote }.map(\.sourceId)

        if !localIDs.isEmpty, let catalog {
            await Task.detached(priority: .userInitiated) {
                for id in localIDs { try? catalog.setFavorite(fileId: id, favorite: favorite) }
            }.value
        }
        if !remoteIDs.isEmpty && connectedServer != nil {
            do {
                try await remoteClient.setFavorite(fileIds: remoteIDs, favorite: favorite)
            } catch {
                galleryError = error.localizedDescription
            }
        }
        await refreshGallery()
    }

    func moveSelectionToTrash(_ selectedIDs: [String]) async {
        let localIDs = selectedIDs.compactMap { entriesById[$0] }.filter { $0.origin == .local }.map(\.sourceId)
        let remoteIDs = selectedIDs.compactMap { entriesById[$0] }.filter { $0.origin == .remote }.map(\.sourceId)

        if !localIDs.isEmpty, let catalog {
            await Task.detached(priority: .userInitiated) {
                try? catalog.moveToTrash(ids: localIDs)
            }.value
        }
        if !remoteIDs.isEmpty && connectedServer != nil {
            do {
                try await remoteClient.moveToTrash(fileIds: remoteIDs)
            } catch {
                galleryError = error.localizedDescription
            }
        }
        await refreshGallery()
    }

    // MARK: - Visor nativo con zoom (Local + Servidor)

    func entry(for id: String) -> UnifiedGalleryEntry? {
        entriesById[id]
    }

    func openViewer(for id: String) {
        guard entriesById[id] != nil else { return }
        activeViewerItemID = id
    }

    func closeViewer() {
        activeViewerItemID = nil
    }

    func stepViewer(by delta: Int) {
        guard let cur = activeViewerItemID,
              let idx = galleryItems.firstIndex(where: { $0.id == cur })
        else { return }
        let next = idx + delta
        guard galleryItems.indices.contains(next) else { return }
        activeViewerItemID = galleryItems[next].id
    }

    func loadFullImage(for entry: UnifiedGalleryEntry) async -> ThumbnailBox? {
        let client = self.remoteClient
        let bookmarks = self.bookmarkStore
        let linkedRoots = self.linkedFolders.map(\.path)
        let maxSide = self.hardwareProfile.tier == .lightweight ? 2560 : 3840

        switch entry.origin {
        case .local:
            let url = URL(fileURLWithPath: entry.path)
            let decode: @Sendable (URL) -> ThumbnailBox? = { fileURL in
                autoreleasepool {
                    guard let src = CGImageSourceCreateWithURL(fileURL as CFURL, nil) else { return nil }
                    let opts: [CFString: Any] = [
                        kCGImageSourceCreateThumbnailFromImageAlways: true,
                        kCGImageSourceCreateThumbnailWithTransform: true,
                        kCGImageSourceShouldCacheImmediately: false,
                        kCGImageSourceThumbnailMaxPixelSize: maxSide,
                    ]
                    guard let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary) else { return nil }
                    return ThumbnailBox(image: NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height)))
                }
            }
            return await Task.detached(priority: .userInitiated) {
                if let bookmarks, let root = linkedRoots.first(where: { entry.path.hasPrefix($0) }) {
                    return bookmarks.withAccess(toPath: root) { _ in decode(url) }
                }
                return decode(url)
            }.value

        case .remote:
            guard let data = try? await client.fetchFullImageData(
                for: entry.sourceId,
                fallbackThumbnailURL: entry.remoteThumbnailURL
            ) else { return nil }
            return await Task.detached(priority: .userInitiated) {
                autoreleasepool {
                    guard let src = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
                    let opts: [CFString: Any] = [
                        kCGImageSourceCreateThumbnailFromImageAlways: true,
                        kCGImageSourceCreateThumbnailWithTransform: true,
                        kCGImageSourceShouldCacheImmediately: false,
                        kCGImageSourceThumbnailMaxPixelSize: maxSide,
                    ]
                    let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary)
                        ?? CGImageSourceCreateImageAtIndex(src, 0, nil)
                    guard let cg else { return nil }
                    return ThumbnailBox(image: NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height)))
                }
            }.value
        }
    }

    // MARK: - Loader unificado de miniaturas (Local ImageIO + Remoto HTTP con caché)

    func makeThumbnailLoader() -> GalleryThumbnailLoader {
        let snapshot = self.entriesById
        let pipeline = self.thumbnailPipeline
        let client = self.remoteClient
        let bookmarks = self.bookmarkStore
        let linkedRoots = self.linkedFolders.map(\.path)

        return { item in
            guard let entry = snapshot[item.id] else { return nil }
            switch entry.origin {
            case .local:
                let url = URL(fileURLWithPath: entry.path)
                let cgImage: CGImage?
                if let bookmarks,
                   let root = linkedRoots.first(where: { entry.path.hasPrefix($0) }) {
                    cgImage = try? await bookmarks.withAccessAsync(toPath: root) { _ in
                        try await pipeline.thumbnail(for: url)
                    }
                } else {
                    cgImage = try? await pipeline.thumbnail(for: url)
                }
                guard let cgImage else { return nil }
                return ThumbnailBox(image: NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height)))

            case .remote:
                guard let data = try? await client.fetchThumbnailData(
                    for: entry.sourceId,
                    explicitURL: entry.remoteThumbnailURL
                ) else { return nil }
                let cgImage: CGImage? = autoreleasepool {
                    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
                    return CGImageSourceCreateImageAtIndex(source, 0, nil)
                }
                guard let cgImage else { return nil }
                return ThumbnailBox(image: NSImage(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height)))
            }
        }
    }
}
