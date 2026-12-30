import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnStorage
import SaturnRemote

// Hito M5 (§7): vista de Álbumes con contenedor INTERNO (jamás redirige a Galería),
// barra de tamaño propia, selección múltiple, portada, creación/renombrado/borrado
// y adición/extracción de elementos del catálogo.
// En modo remoto muestra los álbumes del servidor con el mismo patrón de contenedor interno.

struct AlbumsView: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec
    /// Apertura del visor para ítems remotos (álbumes/personas del servidor). Opcional:
    /// las construcciones que solo usan catálogo local no lo necesitan.
    var onOpenRemoteInViewer: (([ViewerItemDetail], Int) -> Void)? = nil
    var onOpenFilesInViewer: ([FileRow], Int) -> Void

    private var palette: ThemePalette { spec.palette }

    @State private var selectedAlbum: AlbumSummaryRow?
    @State private var albumFiles: [FileRow] = []
    @State private var galleryMode: GalleryGridMode = .masonry
    @State private var tileWidth: CGFloat = GalleryTilePreset.m.targetWidth
    @State private var mediaFiltro: QuickGalleryFilter = .all
    @State private var selection: [String] = []

    // Modo remoto: álbumes del servidor con detalle interno propio.
    @State private var selectedRemoteAlbum: RemoteAlbumSummary?
    @State private var remoteAlbumItems: [RemoteGalleryItem] = []
    @State private var isLoadingRemoteAlbum = false

    @State private var isCreatingAlbum = false
    @State private var newAlbumName = ""
    @State private var renamingAlbum: AlbumSummaryRow?
    @State private var renameDraft = ""
    @State private var isAddingFilesSheet = false
    @State private var candidateSelection = Set<Int>()

    var body: some View {
        VStack(spacing: 0) {
            if store.isRemoteMode {
                remoteAlbumsContainer
            } else if let album = selectedAlbum {
                albumInternalContainer(album)
            } else {
                albumsGridView
            }
        }
        .sheet(isPresented: $isCreatingAlbum) {
            namePromptSheet(
                title: "Nuevo álbum",
                placeholder: "Nombre del álbum",
                text: $newAlbumName,
                confirmLabel: "Crear"
            ) {
                store.createAlbum(name: newAlbumName)
                newAlbumName = ""
                isCreatingAlbum = false
            } onCancel: {
                newAlbumName = ""
                isCreatingAlbum = false
            }
        }
        .sheet(item: $renamingAlbum) { album in
            namePromptSheet(
                title: "Renombrar álbum",
                placeholder: "Nuevo nombre",
                text: $renameDraft,
                confirmLabel: "Guardar"
            ) {
                store.renameAlbum(id: album.id, to: renameDraft)
                if selectedAlbum?.id == album.id {
                    selectedAlbum?.name = renameDraft
                }
                renamingAlbum = nil
            } onCancel: {
                renamingAlbum = nil
            }
        }
        .sheet(isPresented: $isAddingFilesSheet) {
            addFilesToAlbumSheet
        }
        .onChange(of: store.albums) { _, updated in
            if let current = selectedAlbum {
                if let refreshed = updated.first(where: { $0.id == current.id }) {
                    selectedAlbum = refreshed
                    reloadAlbumFiles(albumId: refreshed.id)
                } else {
                    selectedAlbum = nil
                    albumFiles = []
                }
            }
        }
    }

    // MARK: - Índice de álbumes

    private var albumsGridView: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                SaturnSectionTitle(
                    title: "Álbumes",
                    subtitle: "\(store.albums.count) álbum(es) en tu biblioteca",
                    spec: spec
                )
                Spacer()
                SaturnChipButton(title: "Nuevo álbum", systemImage: "plus", isActive: true, spec: spec) {
                    isCreatingAlbum = true
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if store.albums.isEmpty {
                emptyAlbumsPlaceholder
            } else {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 200, maximum: 260), spacing: 14)], spacing: 14) {
                        ForEach(store.albums) { album in
                            albumCard(album)
                        }
                    }
                    .padding(16)
                }
            }
        }
    }

    private func albumCard(_ album: AlbumSummaryRow) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            AsyncFileThumbnailView(
                store: store,
                path: album.coverPath,
                fallbackSymbol: "photo.on.rectangle.angled",
                spec: spec,
                cornerRadius: spec.tileRadius
            )
            .frame(height: 144)

            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.name)
                        .font(spec.bodyFont(size: 13, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .lineLimit(1)
                    Text("\(album.fileCount) elementos")
                        .font(spec.bodyFont(size: 11))
                        .monospacedDigit()
                        .foregroundStyle(palette.mu.color)
                }
                Spacer()
                Menu {
                    Button("Renombrar") {
                        renameDraft = album.name
                        renamingAlbum = album
                    }
                    Button("Eliminar álbum", role: .destructive) {
                        store.deleteAlbum(id: album.id)
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                        .font(.system(size: 15))
                        .foregroundStyle(palette.mu.color)
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
            }
        }
        .padding(10)
        .saturnPanel(spec, radius: spec.innerCardRadius)
        .contentShape(Rectangle())
        .onTapGesture {
            openAlbum(album)
        }
    }

    private var emptyAlbumsPlaceholder: some View {
        VStack(spacing: 12) {
            Image(systemName: "square.grid.2x2")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text("Todavía no hay álbumes")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)
            Text("Crea un álbum para organizar tus fotos y vídeos sin moverlos de carpeta.")
                .font(.callout)
                .foregroundStyle(palette.mu.color)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 380)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
    }

    // MARK: - Contenedor interno del álbum (§7 M5: sin redirigir a Galería)

    private func albumInternalContainer(_ album: AlbumSummaryRow) -> some View {
        let galleryItems = albumFiles.map(CatalogStore.galleryItem(from:))
        let filesByID = Dictionary(uniqueKeysWithValues: albumFiles.map { ("file-\($0.id)", $0) })
        let loader = store.makeThumbnailLoader(for: filesByID)

        return VStack(spacing: 0) {
            HStack(spacing: 10) {
                Button(action: {
                    selectedAlbum = nil
                    albumFiles = []
                    selection = []
                }) {
                    Label("Álbumes", systemImage: "chevron.left")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                }
                .buttonStyle(.plain)

                Text(album.name)
                    .font(.headline)
                    .foregroundStyle(palette.tx.color)
                    .lineLimit(1)

                Text("\(albumFiles.count) elementos")
                    .font(.caption)
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)

                Spacer()

                SizeControlBar(mode: $galleryMode, tileWidth: $tileWidth, spec: spec)

                SaturnChipButton(title: "Añadir", systemImage: "plus", isActive: true, spec: spec, compact: true) {
                    candidateSelection = []
                    isAddingFilesSheet = true
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 9)

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if albumFiles.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "photo.badge.plus")
                        .font(.system(size: 36, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text("Este álbum está vacío")
                        .font(.headline)
                        .foregroundStyle(palette.tx.color)
                    Text("Pulsa «Añadir» para incluir elementos de tu catálogo.")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                VirtualGalleryView(
                    items: galleryItems,
                    mode: galleryMode,
                    tileWidth: tileWidth,
                    itemSpacing: 10,
                    tileCornerRadius: spec.tileRadius,
                    accentColor: spec.nsAccentColor,
                    selection: $selection,
                    thumbnailLoader: loader,
                    onActivateItem: { _, index in
                        onOpenFilesInViewer(albumFiles, index)
                    }
                )
                .padding(.horizontal, 16)
            }
        }
        .overlay(alignment: .bottom) {
            if !selection.isEmpty {
                albumSelectionBar(album: album, filesByID: filesByID)
            }
        }
        .animation(.snappy, value: selection.count)
    }

    private func albumSelectionBar(album: AlbumSummaryRow, filesByID: [String: FileRow]) -> some View {
        let selectedFileIds = selection.compactMap { filesByID[$0]?.id }
        return HStack(spacing: 10) {
            Text("\(selection.count) seleccionados")
                .font(.system(size: 12, weight: .medium))
                .monospacedDigit()
                .foregroundStyle(palette.tx.color)

            if let first = selectedFileIds.first {
                Button("Usar como portada") {
                    store.setAlbumCover(albumId: album.id, fileId: first)
                }
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(palette.tx.color)
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .background(Capsule().fill(palette.mu.color.opacity(0.2)))
            }

            Button("Quitar del álbum") {
                store.removeFromAlbum(albumId: album.id, fileIds: selectedFileIds)
                selection = []
                reloadAlbumFiles(albumId: album.id)
            }
            .buttonStyle(.plain)
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(palette.tx.color)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Capsule().fill(palette.mu.color.opacity(0.2)))

            Button("Limpiar") { selection = [] }
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(palette.accInk.color)
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .background(Capsule().fill(palette.acc1.color))
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            Capsule()
                .fill(palette.appBg.color.opacity(0.95))
                .overlay(Capsule().stroke(palette.mu.color.opacity(0.3), lineWidth: 1))
                .shadow(color: .black.opacity(0.25), radius: 8, y: 2)
        )
        .padding(.bottom, 14)
    }

    // MARK: - Sheets auxiliares

    private var addFilesToAlbumSheet: some View {
        VStack(spacing: 12) {
            HStack {
                Text("Añadir archivos al álbum")
                    .font(.headline)
                Spacer()
                Text("\(candidateSelection.count) elegidos")
                    .font(.caption)
                    .monospacedDigit()
                    .foregroundStyle(.secondary)
            }

            if store.galleryFiles.isEmpty {
                Text("Vincula una carpeta en la sección «Carpetas» para añadir archivos reales.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                List(store.galleryFiles.prefix(500), id: \.id) { file in
                    let isPicked = candidateSelection.contains(file.id)
                    HStack {
                        Image(systemName: isPicked ? "checkmark.circle.fill" : "circle")
                            .foregroundStyle(isPicked ? palette.acc1.color : palette.mu.color)
                        Image(systemName: file.isVideo == 1 ? "film" : "photo")
                            .foregroundStyle(.secondary)
                        Text(URL(fileURLWithPath: file.path).lastPathComponent)
                            .lineLimit(1)
                        Spacer()
                    }
                    .contentShape(Rectangle())
                    .onTapGesture {
                        if isPicked { candidateSelection.remove(file.id) } else { candidateSelection.insert(file.id) }
                    }
                }
            }

            HStack {
                Spacer()
                Button("Cancelar") { isAddingFilesSheet = false }
                Button("Añadir") {
                    if let album = selectedAlbum {
                        store.addToAlbum(albumId: album.id, fileIds: Array(candidateSelection))
                        reloadAlbumFiles(albumId: album.id)
                    }
                    isAddingFilesSheet = false
                }
                .disabled(candidateSelection.isEmpty)
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(16)
        .frame(width: 460, height: 420)
    }

    private func namePromptSheet(
        title: String,
        placeholder: String,
        text: Binding<String>,
        confirmLabel: String,
        onConfirm: @escaping () -> Void,
        onCancel: @escaping () -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(title).font(.headline)
            TextField(placeholder, text: text)
                .textFieldStyle(.roundedBorder)
                .onSubmit {
                    if !text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        onConfirm()
                    }
                }
            HStack {
                Spacer()
                Button("Cancelar", action: onCancel)
                Button(confirmLabel, action: onConfirm)
                    .disabled(text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .keyboardShortcut(.defaultAction)
            }
        }
        .padding(18)
        .frame(width: 340)
    }

    // MARK: - Modo remoto: álbumes del servidor

    @ViewBuilder
    private var remoteAlbumsContainer: some View {
        Group {
            if let album = selectedRemoteAlbum {
                remoteAlbumDetail(album)
            } else {
                remoteAlbumsIndex
            }
        }
        .task(id: selectedRemoteAlbum?.id) {
            guard let album = selectedRemoteAlbum else {
                remoteAlbumItems = []
                return
            }
            isLoadingRemoteAlbum = true
            selection = []
            let items = await store.loadRemoteCategoryPage(albumId: album.id)
            guard !Task.isCancelled else { return }
            isLoadingRemoteAlbum = false
            if selectedRemoteAlbum?.id == album.id { remoteAlbumItems = items }
        }
    }

    private var remoteAlbumsIndex: some View {
        VStack(alignment: .leading, spacing: 10) {
            SaturnSectionTitle(title: "Álbumes", spec: spec)
            Text(store.remoteAlbums.isEmpty
                 ? "Tu servidor aún no tiene álbumes."
                 : "\(store.remoteAlbums.count) álbum(es) en tu servidor remoto")
                .font(.callout)
                .foregroundStyle(palette.mu.color)

            if store.remoteAlbums.isEmpty {
                Spacer()
            } else {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 170), spacing: 12)], spacing: 12) {
                        ForEach(store.remoteAlbums, id: \.id) { album in
                            Button {
                                selectedRemoteAlbum = album
                            } label: {
                                VStack(alignment: .leading, spacing: 7) {
                                    remoteAlbumCover(album)
                                        .frame(height: 108)
                                        .clipShape(RoundedRectangle(cornerRadius: spec.innerCardRadius, style: .continuous))

                                    Text(album.name)
                                        .font(.subheadline.weight(.semibold))
                                        .foregroundStyle(palette.tx.color)
                                        .lineLimit(1)
                                    Text("\(album.count) elementos")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(palette.mu.color)
                                }
                                .padding(10)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(RoundedRectangle(cornerRadius: spec.innerCardRadius, style: .continuous).fill(spec.surfaceSoft))
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.vertical, 2)
                }
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    @ViewBuilder
    private func remoteAlbumCover(_ album: RemoteAlbumSummary) -> some View {
        ZStack {
            RoundedRectangle(cornerRadius: spec.innerCardRadius, style: .continuous)
                .fill(palette.mu.color.opacity(0.12))
            RemoteCachedImageView(url: album.coverThumbnailURL, store: store, fallbackSymbol: "square.grid.2x2", iconSize: 26)
                .foregroundStyle(palette.mu.color)
        }
    }

    /// Ítems del álbum remoto con «Ocultar +18» y el filtro Fotos/Vídeos aplicados; la
    /// cuadrícula, el loader de miniaturas y el visor comparten esta lista para no desfacear índices.
    private var remoteAlbumItemsFiltrados: [RemoteGalleryItem] {
        remoteAlbumItems.filter { item in
            if store.blur18Ocultar, item.isBlurry18 { return false }
            switch mediaFiltro {
            case .photos: return !item.isVideo
            case .videos: return item.isVideo
            default: return true
            }
        }
    }

    private func remoteAlbumDetail(_ album: RemoteAlbumSummary) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                SaturnChipButton(title: "Álbumes", systemImage: "chevron.left", isActive: false, spec: spec, compact: true) {
                    selectedRemoteAlbum = nil
                    remoteAlbumItems = []
                }
                Text(album.name)
                    .font(.headline)
                    .foregroundStyle(palette.tx.color)
                    .lineLimit(1)
                Text("\(album.count) elementos")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(palette.mu.color)
                Spacer()
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 9)

            HStack(spacing: 7) {
                ForEach([QuickGalleryFilter.all, .photos, .videos]) { option in
                    SaturnChipButton(
                        title: option.rawValue,
                        systemImage: option.icon,
                        isActive: mediaFiltro == option,
                        spec: spec,
                        compact: true
                    ) {
                        mediaFiltro = option
                    }
                }
                Spacer(minLength: 8)
                SizeControlBar(mode: $galleryMode, tileWidth: $tileWidth, spec: spec)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)

            if album.count > remoteAlbumItems.count && !remoteAlbumItems.isEmpty {
                Text("Mostrando los primeros \(remoteAlbumItems.count) de \(album.count). La galería carga el álbum completo.")
                    .font(.caption)
                    .foregroundStyle(palette.mu.color)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 14)
            }

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if isLoadingRemoteAlbum {
                VStack(spacing: 10) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Cargando álbum del servidor…")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if remoteAlbumItemsFiltrados.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "photo.on.rectangle.angled")
                        .font(.system(size: 36, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text("Nada que mostrar aquí")
                        .font(.headline)
                        .foregroundStyle(palette.tx.color)
                    Text("El álbum no tiene elementos visibles desde el servidor.")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                VirtualGalleryView(
                    items: remoteAlbumItemsFiltrados.map { CatalogStore.galleryItem(fromRemote: $0, blurActive: store.blur18Activo) },
                    mode: galleryMode,
                    tileWidth: tileWidth,
                    itemSpacing: 10,
                    tileCornerRadius: spec.tileRadius,
                    accentColor: spec.nsAccentColor,
                    selection: $selection,
                    thumbnailLoader: store.makeRemoteThumbnailLoader(itemsSource: remoteAlbumItemsFiltrados),
                    onActivateItem: { _, index in
                        // Contenedor interno también en remoto: el visor abre sobre la página
                        // del álbum sin salir de Álbumes.
                        let details = remoteAlbumItemsFiltrados.map(CatalogStore.viewerDetail(fromRemote:))
                        onOpenRemoteInViewer?(details, index)
                    }
                )
            }
        }
    }

    // MARK: - Carga

    private func openAlbum(_ album: AlbumSummaryRow) {
        selectedAlbum = album
        selection = []
        reloadAlbumFiles(albumId: album.id)
    }

    private func reloadAlbumFiles(albumId: Int) {
        Task {
            let files = await store.fetchAlbumFiles(albumId: albumId)
            albumFiles = files
        }
    }
}
