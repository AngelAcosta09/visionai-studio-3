import AppKit
import CoreGraphics
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnRemote
import SaturnStorage

// Galería principal fiel a Saturn Windows (`index.html` + `app.css`):
// cabecera `.greet` tematizada (título + subtítulo) + chips de filtro (`Todo`, `Fotos`,
// `Vídeos`, `Favoritos`) + barra `.galeria-tam` alineada a la derecha + `NSCollectionView`
// virtualizada (50.000 ítems demo o biblioteca SQLite real) + barra flotante `.selbar`.

enum DemoGallerySource {
    static let acceptanceCount = 50_000

    private static func nextRand(_ state: inout UInt64) -> Double {
        state = state &* 2862933555777941757 &+ 3037000493
        return Double(state >> 40) / 16_777_216.0
    }

    static func items(count: Int = acceptanceCount, seed: UInt64 = 0x5EEDA1) -> [GalleryItem] {
        var state = seed == 0 ? 1 : seed
        var result = [GalleryItem]()
        result.reserveCapacity(count)
        for index in 0..<count {
            let aspect: CGFloat
            if index % 23 == 0 {
                aspect = 1.6 + CGFloat(nextRand(&state)) * 0.9
            } else {
                aspect = 0.55 + CGFloat(nextRand(&state)) * 1.05
            }
            result.append(GalleryItem(id: "demo-\(index)", aspect: aspect))
        }
        return result
    }

    static let demoThumbnailLoader: GalleryThumbnailLoader = { item in
        ThumbnailBox(image: syntheticImage(forID: item.id, pixelSize: 96, aspect: item.aspect))
    }

    static func viewerDetail(for item: GalleryItem, index: Int, total: Int) -> ViewerItemDetail {
        let width = 1200
        let height = max(200, Int((CGFloat(width) * item.aspect).rounded()))
        var similars: [ViewerSimilarItem] = []
        if index + 1 < total {
            similars.append(ViewerSimilarItem(
                id: "demo-\(index + 1)", title: "demo-\(index + 1).jpg", similarity: 0.94, targetIndex: index + 1))
        }
        if index - 1 >= 0 {
            similars.append(ViewerSimilarItem(
                id: "demo-\(index - 1)", title: "demo-\(index - 1).jpg", similarity: 0.88, targetIndex: index - 1))
        }
        return ViewerItemDetail(
            id: item.id,
            title: "\(item.id).jpg",
            path: nil,
            url: nil,
            kind: item.isVideo ? .video : .photo,
            width: width,
            height: height,
            sizeBytes: width * height / 3,
            aspect: item.aspect,
            favorite: false,
            tematica: nil,
            faces: [],
            similarItems: similars
        )
    }

    private static func rgbComponents(hueDegrees: Double) -> (CGFloat, CGFloat, CGFloat) {
        let saturation = 0.35
        let brightness = 0.78
        let h = hueDegrees / 60.0
        let sector = Int(floor(h)) % 6
        let f = h - floor(h)
        let v = CGFloat(brightness)
        let p = CGFloat(brightness * (1 - saturation))
        let q = CGFloat(brightness * (1 - f * saturation))
        let t = CGFloat(brightness * (1 - (1 - f) * saturation))
        switch sector {
        case 0: return (v, t, p)
        case 1: return (q, v, p)
        case 2: return (p, v, t)
        case 3: return (p, q, v)
        case 4: return (t, p, v)
        default: return (v, p, q)
        }
    }

    private static func stableHue(_ id: String) -> Double {
        var hash: UInt64 = 0xcbf29ce484222325
        for byte in id.utf8 {
            hash ^= UInt64(byte)
            hash = hash &* 0x100000001b3
        }
        hash ^= hash >> 33
        hash = hash &* 0xff51afd7ed558ccd
        hash ^= hash >> 33
        return Double(hash % 360)
    }

    static func syntheticImage(forID id: String, pixelSize: Int = 64, aspect: CGFloat = 1) -> NSImage? {
        let w = max(32, pixelSize)
        let safeAspect = aspect.isFinite && aspect > 0 ? min(max(aspect, 0.25), 4.0) : 1.0
        let h = max(32, Int((CGFloat(w) * safeAspect).rounded()))
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                  data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        let (r, g, b) = rgbComponents(hueDegrees: stableHue(id))
        context.setFillColor(red: r, green: g, blue: b, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: w, height: h))
        guard let cgImage = context.makeImage() else { return nil }
        return NSImage(cgImage: cgImage, size: NSSize(width: w, height: h))
    }
}

enum QuickGalleryFilter: String, CaseIterable, Identifiable {
    case all = "Todo"
    case photos = "Fotos"
    case videos = "Vídeos"
    case favorites = "Favoritos"

    var id: String { rawValue }
    var icon: String {
        switch self {
        case .all: return "square.grid.2x2"
        case .photos: return "photo"
        case .videos: return "film"
        case .favorites: return "heart"
        }
    }
}

struct GalleryScreen: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec
    @Binding var mode: GalleryGridMode
    @Binding var tileWidth: CGFloat
    @Binding var selection: [String]
    var searchText: String = ""
    var onOpenDemoInViewer: (([GalleryItem], Int) -> Void)? = nil
    var onOpenFilesInViewer: (([FileRow], Int) -> Void)? = nil
    var onOpenRemoteInViewer: (([ViewerItemDetail], Int) -> Void)? = nil
    var onSendFileToEnhance: ((FileRow) -> Void)? = nil
    var onGoToFolders: (() -> Void)? = nil

    @State private var quickFilter: QuickGalleryFilter = .all
    @State private var sortOrder: GallerySort = .recent
    @State private var isTematicaSheetPresented = false
    @State private var tematicaInputDraft = ""
    @State private var semanticSearchActive = false

    private static let demoItems = DemoGallerySource.items()

    private var filteredRealFiles: [FileRow] {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        // Camino rápido O(1): `CatalogDB.listar` ya entrega los archivos ordenados por reciente.
        if quickFilter == .all && query.isEmpty && sortOrder == .recent {
            return store.galleryFiles
        }
        let filtered: [FileRow]
        if quickFilter == .all && query.isEmpty {
            filtered = store.galleryFiles
        } else {
            filtered = store.galleryFiles.filter { file in
                switch quickFilter {
                case .all: break
                case .photos: if file.isVideo == 1 { return false }
                case .videos: if file.isVideo == 0 { return false }
                case .favorites: if file.favorite == 0 { return false }
                }
                guard !query.isEmpty else { return true }
                return file.path.localizedCaseInsensitiveContains(query)
            }
        }
        switch sortOrder {
        case .recent:
            return filtered
        case .old:
            return filtered.sorted { ($0.mtime ?? 0) < ($1.mtime ?? 0) }
        case .name:
            return filtered.sorted {
                URL(fileURLWithPath: $0.path).lastPathComponent
                    .localizedCaseInsensitiveCompare(URL(fileURLWithPath: $1.path).lastPathComponent) == .orderedAscending
            }
        case .size:
            return filtered.sorted { ($0.size ?? 0) > ($1.size ?? 0) }
        case .tematica:
            return filtered
        }
    }

    private func sortLabel(_ s: GallerySort) -> String {
        switch s {
        case .recent: return "Reciente"
        case .old: return "Antigua"
        case .name: return "Nombre"
        case .size: return "Peso"
        case .tematica: return "Temática"
        }
    }

    private var visibleDemoItems: [GalleryItem] {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return Self.demoItems }
        return Self.demoItems.filter { $0.id.localizedCaseInsensitiveContains(query) }
    }

    private func remoteSortKey(_ s: GallerySort) -> String {
        switch s {
        case .recent: return "recientes"
        case .old: return "antiguas"
        case .name: return "nombre"
        case .size: return "peso"
        case .tematica: return "tematica"
        }
    }

    private func triggerRemoteQuery(append: Bool = false) {
        guard store.isRemoteMode else { return }
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        if semanticSearchActive {
            // Búsqueda IA (CLIP del servidor): una sola página, sin paginado por lotes.
            guard !append else { return }
            let mediaFilter: String? = quickFilter == .photos ? "imagen" : (quickFilter == .videos ? "video" : nil)
            store.buscarRemotoSemantico(query, onlyFavorites: quickFilter == .favorites, mediaFilter: mediaFilter)
            return
        }
        let mediaFilter: String? = switch quickFilter {
        case .photos: "imagen"
        case .videos: "video"
        default: nil
        }
        store.refreshRemoteGallery(
            onlyFavorites: quickFilter == .favorites,
            mediaFilter: mediaFilter,
            sort: remoteSortKey(sortOrder),
            query: searchText,
            append: append
        )
    }

    /// Temáticas presentes en los ítems remotos ya cargados (el menú «Temática» filtra por ellas).
    private var remoteTematicasDisponibles: [String] {
        Array(Set(store.remoteGalleryItems.compactMap { item in
            guard let t = item.tematica?.trimmingCharacters(in: .whitespaces), !t.isEmpty else { return nil }
            return t
        })).sorted()
    }

    var body: some View {
        let isRemote = store.isRemoteMode
        let usingReal = !isRemote && store.hasRealLibrary
        let isDefaultView = quickFilter == .all && searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && sortOrder == .recent
        let realFiles = usingReal ? (isDefaultView ? store.galleryFiles : filteredRealFiles) : []
        let items: [GalleryItem] = {
            if isRemote {
                let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
                if semanticSearchActive, !q.isEmpty { return store.remoteSemanticResults }
                return store.remoteGalleryModelosVisibles
            }
            if usingReal { return isDefaultView ? store.galleryItems : realFiles.map(CatalogStore.galleryItem(from:)) }
            return visibleDemoItems
        }()
        let realByID = usingReal ? store.galleryFilesByID : [:]
        let loader: GalleryThumbnailLoader = {
            if isRemote { return store.makeRemoteThumbnailLoader() }
            if usingReal { return store.makeThumbnailLoader(for: realByID) }
            return DemoGallerySource.demoThumbnailLoader
        }()

        let hPad: CGFloat = spec.isHyperGlass ? 12 : 2
        VStack(spacing: 0) {
            // Fila única y compacta de filtros + orden + tamaño (igual que `01-galeria.png`
            // de Saturn Windows, sin desperdiciar 65 px en una cabecera redundante).
            HStack(spacing: 7) {
                ForEach(QuickGalleryFilter.allCases) { f in
                    SaturnChipButton(
                        title: f.rawValue,
                        systemImage: f.icon,
                        isActive: quickFilter == f,
                        spec: spec,
                        compact: true
                    ) {
                        quickFilter = f
                    }
                }

                if isRemote {
                    SaturnChipButton(
                        title: "Búsqueda IA",
                        systemImage: "text.magnifyingglass",
                        isActive: semanticSearchActive,
                        spec: spec,
                        compact: true
                    ) {
                        semanticSearchActive.toggle()
                        triggerRemoteQuery(append: false)
                    }
                }

                Menu {
                    ForEach([GallerySort.recent, .old, .name, .size, .tematica], id: \.self) { option in
                        Button {
                            sortOrder = option
                        } label: {
                            if sortOrder == option {
                                Label(sortLabel(option), systemImage: "checkmark")
                            } else {
                                Text(sortLabel(option))
                            }
                        }
                    }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "arrow.up.arrow.down")
                            .font(.system(size: 10, weight: .semibold))
                        Text(spec.isVaporwave ? sortLabel(sortOrder).uppercased() : sortLabel(sortOrder))
                            .font(spec.bodyFont(size: 11, weight: .medium))
                            .tracking(spec.isVaporwave ? 1.2 : 0)
                    }
                    .foregroundStyle(spec.palette.tx.color)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5.5)
                    .background {
                        let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                        if spec.isNeumorphic {
                            shape.fill(spec.surfaceSoft)
                                .shadow(color: spec.shadowDark, radius: 5, x: 3.5, y: 3.5)
                                .shadow(color: spec.shadowLight, radius: 5, x: -3.5, y: -3.5)
                        } else {
                            shape.fill(spec.surfaceSoft)
                                .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        }
                    }
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("Orden de la galería")

                if isRemote, sortOrder == .tematica {
                    Menu {
                        Button("Todas las temáticas") { store.remotaTematicaFiltro = nil }
                        ForEach(remoteTematicasDisponibles, id: \.self) { tema in
                            Button(tema) { store.remotaTematicaFiltro = tema }
                        }
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "tag")
                                .font(.system(size: 10, weight: .semibold))
                            Text(store.remotaTematicaFiltro ?? "Temática")
                                .lineLimit(1)
                        }
                        .foregroundStyle(spec.palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5.5)
                        .background {
                            let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                            if spec.isNeumorphic {
                                shape.fill(spec.surfaceSoft)
                                    .shadow(color: spec.shadowDark, radius: 5, x: 3.5, y: 3.5)
                                    .shadow(color: spec.shadowLight, radius: 5, x: -3.5, y: -3.5)
                            } else {
                                shape.fill(spec.surfaceSoft)
                                    .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                            }
                        }
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                    .help("Dividir la galería por temática")
                }

                if !isRemote, !usingReal, let onGoToFolders {
                    SaturnChipButton(
                        title: "Vincular carpeta",
                        systemImage: "folder.badge.plus",
                        isActive: false,
                        spec: spec,
                        compact: true,
                        action: onGoToFolders
                    )
                }

                Spacer(minLength: 8)
                SizeControlBar(mode: $mode, tileWidth: $tileWidth, spec: spec)
            }
            .padding(.horizontal, hPad)
            .padding(.top, spec.isHyperGlass ? 8 : 2)
            .padding(.bottom, 8)

            VirtualGalleryView(
                items: items,
                mode: mode,
                tileWidth: tileWidth,
                itemSpacing: 8,
                tileCornerRadius: spec.tileRadius,
                accentColor: spec.nsAccentColor,
                selection: $selection,
                thumbnailLoader: loader,
                onActivateItem: { _, index in
                    if isRemote {
                        let details = store.remoteGalleryItemsVisibles.map(CatalogStore.viewerDetail(fromRemote:))
                        onOpenRemoteInViewer?(details, index)
                    } else if usingReal {
                        onOpenFilesInViewer?(realFiles, index)
                    } else {
                        onOpenDemoInViewer?(items, index)
                    }
                },
                onLoadMoreReached: {
                    guard store.isRemoteMode else { return }
                    triggerRemoteQuery(append: true)
                })
            .padding(.horizontal, hPad)
        }
        .overlay(alignment: .bottom) {
            if !selection.isEmpty {
                floatingBar(items: items, isRemote: isRemote, usingReal: usingReal, realFiles: realFiles, realByID: realByID)
            }
        }
        .onChange(of: quickFilter) { _, _ in
            if store.isRemoteMode { triggerRemoteQuery(append: false) }
        }
        .onChange(of: sortOrder) { _, nuevo in
            if nuevo != .tematica { store.remotaTematicaFiltro = nil }
            if store.isRemoteMode { triggerRemoteQuery(append: false) }
        }
        .onChange(of: searchText) { _, _ in
            if store.isRemoteMode { triggerRemoteQuery(append: false) }
        }
        .sheet(isPresented: $isTematicaSheetPresented) {
            let selectedRealIds = selection.compactMap { realByID[$0]?.id }
            VStack(alignment: .leading, spacing: 12) {
                Text("Asignar temática a \(selectedRealIds.count) elemento(s)")
                    .font(.headline)
                TextField("Ej. Viajes, Retratos, Eventos…", text: $tematicaInputDraft)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit {
                        let trimmed = tematicaInputDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                        if !trimmed.isEmpty {
                            store.assignTematicaBatch(fileIds: selectedRealIds, tematica: trimmed)
                        }
                        tematicaInputDraft = ""
                        isTematicaSheetPresented = false
                    }
                HStack {
                    Button("Quitar temática") {
                        store.assignTematicaBatch(fileIds: selectedRealIds, tematica: nil)
                        tematicaInputDraft = ""
                        isTematicaSheetPresented = false
                    }
                    Spacer()
                    Button("Cancelar") {
                        tematicaInputDraft = ""
                        isTematicaSheetPresented = false
                    }
                    Button("Guardar") {
                        let trimmed = tematicaInputDraft.trimmingCharacters(in: .whitespacesAndNewlines)
                        if !trimmed.isEmpty {
                            store.assignTematicaBatch(fileIds: selectedRealIds, tematica: trimmed)
                        }
                        tematicaInputDraft = ""
                        isTematicaSheetPresented = false
                    }
                    .buttonStyle(.borderedProminent)
                }
            }
            .padding(18)
            .frame(width: 340)
        }
        .animation(.snappy, value: selection.count)
    }

    private func floatingBar(
        items: [GalleryItem],
        isRemote: Bool,
        usingReal: Bool,
        realFiles: [FileRow],
        realByID: [String: FileRow]
    ) -> some View {
        let selectedRealIds = selection.compactMap { realByID[$0]?.id }
        let selRemoteItems: [RemoteGalleryItem] = isRemote
            ? store.remoteGalleryItems.filter { selection.contains($0.id) }
            : []
        let selectedRemoteIds = selRemoteItems.compactMap(\.fileId)
        let allSelectedAre18 = !selRemoteItems.isEmpty && selRemoteItems.allSatisfy(\.isBlurry18)

        return HStack(spacing: 7) {
            Text("\(selection.count) sel.")
                .font(spec.bodyFont(size: 11.5, weight: .semibold))
                .foregroundStyle(spec.palette.tx.color)
                .monospacedDigit()

            SaturnChipButton(title: "Todo", systemImage: "checkmark.circle", isActive: false, spec: spec, compact: true) {
                selection = Array(items.prefix(5000).map(\.id))
            }

            if let firstSelected = selection.first,
               let idx = items.firstIndex(where: { $0.id == firstSelected }) {
                SaturnChipButton(title: "Ver", systemImage: "eye", isActive: false, spec: spec, compact: true) {
                    if isRemote {
                        let details = store.remoteGalleryItemsVisibles.map(CatalogStore.viewerDetail(fromRemote:))
                        onOpenRemoteInViewer?(details, idx)
                    } else if usingReal {
                        onOpenFilesInViewer?(realFiles, idx)
                    } else {
                        onOpenDemoInViewer?(items, idx)
                    }
                }
            }

            if isRemote, !selectedRemoteIds.isEmpty {
                SaturnChipButton(title: "Favorito", systemImage: "heart", isActive: false, spec: spec, compact: true) {
                    store.setRemoteFavorite(fileIds: selectedRemoteIds, favorite: true)
                }
                SaturnChipButton(title: "Mejorar IA", systemImage: "sparkles", isActive: false, spec: spec, compact: true) {
                    // SeedVR2 nativo en remoto: la selección entra a la cola del servidor.
                    store.triggerRemoteEnhanceBatch(fileIds: selectedRemoteIds)
                }
                SaturnChipButton(title: allSelectedAre18 ? "Quitar +18" : "+18", systemImage: "eye.slash", isActive: false, spec: spec, compact: true) {
                    // B01 · marca manual en el servidor; el desenfoque local solo afecta a la presentación.
                    store.setRemoteBlur18(fileIds: selectedRemoteIds, valor: !allSelectedAre18)
                }
                SaturnChipButton(title: "Papelera", systemImage: "trash", isActive: false, spec: spec, compact: true) {
                    store.moveRemoteToTrash(fileIds: selectedRemoteIds)
                    selection = []
                }
            } else if usingReal, !selectedRealIds.isEmpty {
                SaturnChipButton(title: "Favorito", systemImage: "heart", isActive: false, spec: spec, compact: true) {
                    for fid in selectedRealIds {
                        store.setFavorite(fileId: fid, favorite: true)
                    }
                }

                SaturnChipButton(title: "Temática", systemImage: "tag", isActive: false, spec: spec, compact: true) {
                    isTematicaSheetPresented = true
                }

                if !store.albums.isEmpty {
                    Menu {
                        ForEach(store.albums) { album in
                            Button(album.name) {
                                store.addToAlbum(albumId: album.id, fileIds: selectedRealIds)
                            }
                        }
                    } label: {
                        Label("Álbum", systemImage: "square.grid.2x2")
                            .font(spec.bodyFont(size: 11, weight: .semibold))
                            .foregroundStyle(spec.palette.tx.color)
                            .padding(.horizontal, 9)
                            .padding(.vertical, 5)
                            .background(RoundedRectangle(cornerRadius: spec.controlRadius).fill(spec.surfaceSoft))
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                }

                if !store.persons.isEmpty {
                    Menu {
                        ForEach(store.persons) { person in
                            Button(person.displayName) {
                                store.assignPersonBatch(fileIds: selectedRealIds, personId: person.id, personName: person.displayName)
                            }
                        }
                    } label: {
                        Label("Persona", systemImage: "person.2")
                            .font(spec.bodyFont(size: 11, weight: .semibold))
                            .foregroundStyle(spec.palette.tx.color)
                            .padding(.horizontal, 9)
                            .padding(.vertical, 5)
                            .background(RoundedRectangle(cornerRadius: spec.controlRadius).fill(spec.surfaceSoft))
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                }

                if let firstPhoto = selection.compactMap({ realByID[$0] }).first(where: { $0.isVideo == 0 }),
                   let onSendFileToEnhance {
                    SaturnChipButton(title: "Mejorar IA", systemImage: "sparkles", isActive: false, spec: spec, compact: true) {
                        onSendFileToEnhance(firstPhoto)
                    }
                }

                SaturnChipButton(title: "Papelera", systemImage: "trash", isActive: false, spec: spec, compact: true) {
                    store.moveToTrash(fileIds: selectedRealIds)
                    selection = []
                }
            }

            SaturnChipButton(title: "Limpiar", isActive: true, spec: spec, compact: true) {
                selection = []
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 7)
        .saturnPanel(spec, radius: spec.controlRadius)
        .padding(.bottom, 14)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}
