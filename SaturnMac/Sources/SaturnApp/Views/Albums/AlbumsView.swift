import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Hito M5 (§7): vista de Álbumes con contenedor INTERNO (jamás redirige a Galería),
// barra de tamaño propia, selección múltiple, portada, creación/renombrado/borrado
// y adición/extracción de elementos del catálogo.

struct AlbumsView: View {
    @ObservedObject var store: CatalogStore
    let palette: ThemePalette
    var onOpenFilesInViewer: ([FileRow], Int) -> Void

    @State private var selectedAlbum: AlbumSummaryRow?
    @State private var albumFiles: [FileRow] = []
    @State private var galleryMode: GalleryGridMode = .masonry
    @State private var tileWidth: CGFloat = GalleryTilePreset.m.targetWidth
    @State private var selection: [String] = []

    @State private var isCreatingAlbum = false
    @State private var newAlbumName = ""
    @State private var renamingAlbum: AlbumSummaryRow?
    @State private var renameDraft = ""
    @State private var isAddingFilesSheet = false
    @State private var candidateSelection = Set<Int>()

    var body: some View {
        VStack(spacing: 0) {
            if let album = selectedAlbum {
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
                Label("Álbumes", systemImage: "square.grid.2x2")
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(palette.tx.color)
                Text("\(store.albums.count)")
                    .font(.caption.weight(.semibold))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                Spacer()
                Button(action: { isCreatingAlbum = true }) {
                    Label("Nuevo álbum", systemImage: "plus")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(Capsule().fill(palette.acc1.color))
                }
                .buttonStyle(.plain)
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
            ZStack {
                RoundedRectangle(cornerRadius: 10)
                    .fill(palette.mu.color.opacity(0.16))
                    .frame(height: 130)
                Image(systemName: "photo.on.rectangle.angled")
                    .font(.system(size: 32, weight: .light))
                    .foregroundStyle(palette.acc1.color)
            }

            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.name)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .lineLimit(1)
                    Text("\(album.fileCount) elementos")
                        .font(.system(size: 11))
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
        .background(
            RoundedRectangle(cornerRadius: 12)
                .fill(palette.mu.color.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 12)
                        .stroke(palette.mu.color.opacity(0.2), lineWidth: 1)
                )
        )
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

                SizeControlBar(mode: $galleryMode, tileWidth: $tileWidth)

                Button(action: {
                    candidateSelection = []
                    isAddingFilesSheet = true
                }) {
                    Label("Añadir", systemImage: "plus")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.acc1.color))
                }
                .buttonStyle(.plain)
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
                    selection: $selection,
                    thumbnailLoader: loader,
                    onActivateItem: { _, index in
                        onOpenFilesInViewer(albumFiles, index)
                    }
                )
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
