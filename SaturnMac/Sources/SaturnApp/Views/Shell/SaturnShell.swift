import AppKit
import ImageIO
import SwiftUI
import UniformTypeIdentifiers
import SaturnCore
import SaturnDesign
import SaturnMedia
import SaturnStorage

// Hito M3/M4 (§7): shell nativo de macOS. Sidebar colapsable con las 9 secciones oficiales,
// barra superior con búsqueda (Cmd+K), apertura directa en visor (Cmd+O), selector de tema/modo,
// botón deshacer (Cmd+Z), historial de navegación por botones laterales del ratón y visor
// nativo de fotos/vídeos (`MediaViewerSheet`, M4).

/// Puente de color compartido por todas las vistas del Shell y el Visor de este módulo.
extension RGB {
    var color: Color { Color(red: r, green: g, blue: b) }
}

struct SaturnShell: View {
    /// Hook opcional de deshacer; si es nil, usa `store.performUndo()` (tabla `corrections` §4/§7 M5).
    var onUndo: (() -> Void)? = nil

    @StateObject private var store = CatalogStore()

    @State private var kind: ThemeKind = SaturnTheme.defaultSelection.kind
    @State private var mode: AppearanceMode = SaturnTheme.defaultSelection.mode
    /// Historial de navegación (Atrás/Adelante + botones laterales del ratón).
    @State private var history: [SidebarSection] = [.gallery]
    @State private var historyIndex = 0
    @State private var searchText = ""
    @FocusState private var searchFocused: Bool

    // Estado por vista de la galería (barra de tamaño independiente, §7 M3).
    @State private var galleryMode: GalleryGridMode = .masonry
    @State private var galleryTileWidth: CGFloat = GalleryTilePreset.m.targetWidth
    @State private var selection: [String] = []

    // Estado del visor nativo a pantalla completa (§7 M4).
    @State private var viewerItems: [ViewerItemDetail] = []
    @State private var viewerInitialIndex: Int = 0
    @State private var isViewerPresented = false

    private var palette: ThemePalette { ThemeSelection(kind: kind, mode: mode).palette }
    private var currentSection: SidebarSection { history[historyIndex] }
    private var canGoBack: Bool { historyIndex > 0 }
    private var canGoForward: Bool { historyIndex < history.count - 1 }
    private var undoEnabled: Bool { onUndo != nil || store.canUndo }

    var body: some View {
        let p = palette
        ZStack {
            NavigationSplitView {
                sidebar
            } detail: {
                VStack(spacing: 0) {
                    topBar(p)
                    Rectangle()
                        .fill(p.mu.color.opacity(0.25))
                        .frame(height: 1)
                    contentArea(p)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(themedBackground(p, hyperGlassVeil: 0.6))
                }
            }

            if isViewerPresented, !viewerItems.isEmpty {
                MediaViewerSheet(
                    items: $viewerItems,
                    initialIndex: viewerInitialIndex,
                    palette: p,
                    fallbackPhotoProvider: { detail in
                        DemoGallerySource.syntheticImage(
                            forID: detail.id, pixelSize: 960, aspect: detail.aspect)
                    },
                    onToggleFavorite: { detail in
                        if let fileId = detail.fileId {
                            store.setFavorite(fileId: fileId, favorite: detail.favorite)
                        }
                    },
                    onMoveToTrash: { detail in
                        if let fileId = detail.fileId {
                            store.moveToTrash(fileIds: [fileId])
                        }
                        removeFromViewer(detail)
                    },
                    onUpdateTematica: { detail, tematica in
                        if let fileId = detail.fileId {
                            store.updateTematica(fileId: fileId, tematica: tematica)
                        }
                    },
                    onAddManualFace: { detail, box in
                        if let fileId = detail.fileId {
                            store.addManualFace(fileId: fileId, box: box)
                        }
                    },
                    onClose: {
                        isViewerPresented = false
                    }
                )
                .transition(.opacity)
                .zIndex(10)
            }

            if let job = store.activeJobProgress {
                CollapsibleProgressStrip(
                    job: job,
                    palette: p,
                    onCancel: { store.cancelActiveBackgroundJob() }
                )
                .zIndex(15)
            }

            if let toast = store.toastMessage {
                VStack {
                    Spacer()
                    HStack(spacing: 8) {
                        Image(systemName: "info.circle.fill")
                            .foregroundStyle(p.acc1.color)
                        Text(toast)
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(p.tx.color)
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .background(
                        Capsule()
                            .fill(p.appBg.color.opacity(0.96))
                            .overlay(Capsule().stroke(p.acc1.color.opacity(0.5), lineWidth: 1))
                            .shadow(color: .black.opacity(0.28), radius: 10, y: 3)
                    )
                    .padding(.bottom, 18)
                }
                .allowsHitTesting(false)
                .transition(.move(edge: .bottom).combined(with: .opacity))
                .zIndex(20)
            }
        }
        .animation(.snappy(duration: 0.2), value: store.toastMessage)
        .background {
            MouseNavigationMonitor(onSideButton: handleSideButton)
                .frame(width: 0, height: 0)
        }
        // Los 5 temas tienen su propio claro/oscuro independiente del sistema (§5).
        .preferredColorScheme(mode == .dark ? .dark : .light)
    }

    // MARK: - Sidebar

    private var sidebar: some View {
        List(selection: sectionSelection) {
            ForEach(SidebarSection.allCases) { section in
                Label(section.title, systemImage: section.systemImage).tag(section)
            }
        }
        .listStyle(.sidebar)
    }

    /// Selección que alimenta al historial: elegir sección trunca el forward y empuja.
    private var sectionSelection: Binding<SidebarSection?> {
        Binding(
            get: { currentSection },
            set: { newValue in
                guard let newValue, newValue != currentSection else { return }
                if historyIndex < history.count - 1 {
                    history.removeSubrange((historyIndex + 1)...)
                }
                history.append(newValue)
                historyIndex = history.count - 1
            }
        )
    }

    // MARK: - Barra superior (§7 M3/M4: búsqueda, abrir en visor, apariencia, deshacer)

    private func topBar(_ p: ThemePalette) -> some View {
        HStack(spacing: 10) {
            navButton(p, "chevron.left", "Atrás", enabled: canGoBack) { historyIndex -= 1 }
            navButton(p, "chevron.right", "Adelante", enabled: canGoForward) { historyIndex += 1 }

            searchField(p)

            Spacer(minLength: 12)

            Button(action: openLocalMediaPanel) {
                Label("Abrir archivo", systemImage: "play.rectangle")
                    .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.plain)
            .foregroundStyle(p.tx.color)
            .padding(.horizontal, 9)
            .padding(.vertical, 5)
            .background(Capsule().fill(p.mu.color.opacity(0.14)))
            .help("Abrir fotos o vídeos reales en el visor (Cmd+O)")
            .keyboardShortcut("o", modifiers: .command)

            Button(action: {
                if let onUndo {
                    onUndo()
                } else {
                    store.performUndo()
                }
            }) {
                Image(systemName: "arrow.uturn.backward")
                    .font(.system(size: 13, weight: .medium))
            }
            .buttonStyle(.plain)
            .foregroundStyle(undoEnabled ? p.tx.color : p.mu.color.opacity(0.45))
            .disabled(!undoEnabled)
            .help("Deshacer (Cmd+Z)")
            .keyboardShortcut("z", modifiers: .command)

            appearanceMenu(p)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background {
            themedBackground(p, hyperGlassVeil: 0.28)
        }
    }

    private func navButton(
        _ p: ThemePalette, _ symbol: String, _ help: String, enabled: Bool, action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 12, weight: .semibold))
        }
        .buttonStyle(.plain)
        .foregroundStyle(enabled ? p.tx.color : p.mu.color.opacity(0.5))
        .disabled(!enabled)
        .help(help)
    }

    private func searchField(_ p: ThemePalette) -> some View {
        HStack(spacing: 6) {
            Button(action: { searchFocused = true }) {
                Image(systemName: "magnifyingglass")
                    .font(.system(size: 12))
            }
            .buttonStyle(.plain)
            .foregroundStyle(p.mu.color)
            .keyboardShortcut("k", modifiers: .command)

            TextField("Buscar en Saturn", text: $searchText)
                .textFieldStyle(.plain)
                .font(.system(size: 12))
                .focused($searchFocused)
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
        .background(Capsule().fill(p.mu.color.opacity(searchFocused ? 0.22 : 0.13)))
        .frame(width: 300)
    }

    private func appearanceMenu(_ p: ThemePalette) -> some View {
        Menu {
            Section("Tema") {
                ForEach(ThemeKind.allCases, id: \.self) { option in
                    Button(option.displayName) { kind = option }
                }
            }
            Section("Modo") {
                ForEach(AppearanceMode.allCases, id: \.self) { option in
                    Button(option.displayName) { mode = option }
                }
            }
        } label: {
            Label(ThemeSelection(kind: kind, mode: mode).displayName, systemImage: "circle.lefthalf.filled")
                .font(.system(size: 12))
        }
        .fixedSize()
        .foregroundStyle(p.tx.color)
    }

    // MARK: - Área de contenido y apertura del visor M4

    @ViewBuilder
    private func contentArea(_ p: ThemePalette) -> some View {
        switch currentSection {
        case .gallery:
            GalleryScreen(
                store: store,
                palette: p,
                mode: $galleryMode,
                tileWidth: $galleryTileWidth,
                selection: $selection,
                searchText: searchText,
                onOpenDemoInViewer: { items, index in
                    openGalleryItemsInViewer(items: items, startIndex: index)
                },
                onOpenFilesInViewer: { files, index in
                    openRealFilesInViewer(files: files, startIndex: index)
                })
        case .albums:
            AlbumsView(store: store, palette: p) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .people:
            PeopleView(store: store, palette: p) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .duplicates:
            DuplicatesView(store: store, palette: p) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .folders:
            FoldersView(store: store, palette: p) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .enhanceAI:
            EnhanceView(store: store, palette: p)
        case .trash:
            TrashView(store: store, palette: p)
        case .report:
            ReportView(store: store, palette: p)
        case .settings:
            SettingsView(
                store: store,
                selectedKind: $kind,
                selectedMode: $mode,
                palette: p
            ) { remoteDetails, startIdx in
                viewerItems = remoteDetails
                viewerInitialIndex = startIdx
                isViewerPresented = true
            }
        }
    }

    private func openRealFilesInViewer(files: [FileRow], startIndex: Int) {
        guard files.indices.contains(startIndex) else { return }
        let windowRadius = 100
        let lower = max(0, startIndex - windowRadius)
        let upper = min(files.count - 1, startIndex + windowRadius)
        let slice = Array(files[lower...upper])
        let targetIndex = startIndex - lower
        viewerItems = slice.map { CatalogStore.viewerDetail(from: $0) }
        viewerInitialIndex = targetIndex
        isViewerPresented = true

        let targetFileId = slice[targetIndex].id
        Task {
            let faces = await store.fetchViewerFaces(for: targetFileId)
            if viewerItems.indices.contains(targetIndex), viewerItems[targetIndex].fileId == targetFileId {
                viewerItems[targetIndex].faces = faces
            }
        }
    }

    /// Abre una ventana deslizante razonable alrededor del ítem elegido para el visor M4
    /// (evita materializar 50.000 `ViewerItemDetail` en memoria al abrir desde la demo).
    private func openGalleryItemsInViewer(items: [GalleryItem], startIndex: Int) {
        guard items.indices.contains(startIndex) else { return }
        let windowRadius = 100
        let lower = max(0, startIndex - windowRadius)
        let upper = min(items.count - 1, startIndex + windowRadius)
        let slice = Array(items[lower...upper])
        viewerItems = slice.enumerated().map { offset, item in
            DemoGallerySource.viewerDetail(for: item, index: offset, total: slice.count)
        }
        viewerInitialIndex = startIndex - lower
        isViewerPresented = true
    }

    /// Abre un `NSOpenPanel` nativo para inspeccionar fotos/vídeos reales (.MOV HEVC, .MP4,
    /// .HEIC, .JPG, etc.) directamente en `MediaViewerSheet` (aceptación M4 en dispositivo).
    private func openLocalMediaPanel() {
        let panel = NSOpenPanel()
        panel.title = "Abrir fotos o vídeos en Saturn"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = [.image, .movie, .video, .audiovisualContent]
        guard panel.runModal() == .OK, !panel.urls.isEmpty else { return }

        let urls = panel.urls
        Task.detached(priority: .userInitiated) {
            let built: [ViewerItemDetail] = urls.compactMap { url in
                Self.buildLocalViewerDetail(for: url)
            }
            await MainActor.run {
                guard !built.isEmpty else { return }
                viewerItems = built
                viewerInitialIndex = 0
                isViewerPresented = true
            }
        }
    }

    /// Extrae metadatos ligeros (cabecera ImageIO / tamaño) fuera del main actor (§8.5).
    private nonisolated static func buildLocalViewerDetail(for url: URL) -> ViewerItemDetail? {
        let std = url.standardizedFileURL
        let ext = "." + std.pathExtension.lowercased()
        let isVideoFlag = MediaExtensions.isVideo(ext: ext) ?? 0
        let kind: ViewerMediaKind = isVideoFlag == 1 ? .video : .photo
        let sizeBytes = (try? std.resourceValues(forKeys: [.fileSizeKey]).fileSize)

        var width: Int?
        var height: Int?
        var aspect: CGFloat = 1
        if kind == .photo {
            autoreleasepool {
                if let src = CGImageSourceCreateWithURL(std as CFURL, nil),
                   let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any] {
                    let w = (props[kCGImagePropertyPixelWidth] as? NSNumber)?.intValue
                    let h = (props[kCGImagePropertyPixelHeight] as? NSNumber)?.intValue
                    width = w
                    height = h
                    if let w, let h, w > 0, h > 0 {
                        aspect = CGFloat(h) / CGFloat(w)
                    }
                }
            }
        }

        return ViewerItemDetail(
            id: std.path,
            title: std.lastPathComponent,
            path: std.path,
            url: std,
            kind: kind,
            width: width,
            height: height,
            sizeBytes: sizeBytes,
            aspect: aspect
        )
    }

    private func removeFromViewer(_ detail: ViewerItemDetail) {
        viewerItems.removeAll { $0.id == detail.id }
        if viewerItems.isEmpty {
            isViewerPresented = false
        } else {
            viewerInitialIndex = min(viewerInitialIndex, viewerItems.count - 1)
        }
    }

    @ViewBuilder
    private func themedBackground(_ p: ThemePalette, hyperGlassVeil: Double) -> some View {
        let metrics = ThemeSurfaceMetrics.metrics(for: kind)
        if metrics.usesGlassBackdrop {
            ZStack {
                HyperGlassBackground()
                p.appBg.color.opacity(hyperGlassVeil)
            }
        } else if metrics.hasAmbientMesh {
            // Fondo ambiental distintivo (§5): mesh lavanda en Aurora, neón en Vaporwave,
            // viñeta carmesí en Horror Neo — manteniendo el contraste AA del texto intacto.
            ZStack {
                p.appBg.color
                RadialGradient(
                    colors: [p.acc1.color.opacity(mode == .dark ? 0.14 : 0.18), .clear],
                    center: .topLeading,
                    startRadius: 20,
                    endRadius: 560
                )
                RadialGradient(
                    colors: [p.acc2.color.opacity(mode == .dark ? 0.10 : 0.14), .clear],
                    center: .bottomTrailing,
                    startRadius: 30,
                    endRadius: 520
                )
            }
        } else {
            p.appBg.color
        }
    }

    /// Botones laterales del ratón: 3 = Atrás, 4 = Adelante (deshabilitados si el visor está encima).
    private func handleSideButton(_ buttonNumber: Int) {
        guard !isViewerPresented else { return }
        switch buttonNumber {
        case 3 where canGoBack: historyIndex -= 1
        case 4 where canGoForward: historyIndex += 1
        default: break
        }
    }
}

// MARK: - Tira de progreso colapsable hacia el borde derecho (§5 DESIGN_SYSTEM.md)

private struct CollapsibleProgressStrip: View {
    let job: BackgroundJobProgress
    let palette: ThemePalette
    let onCancel: () -> Void
    @State private var isCollapsed = false

    var body: some View {
        VStack {
            HStack {
                Spacer()
                if isCollapsed {
                    Button(action: { isCollapsed = false }) {
                        HStack(spacing: 6) {
                            Image(systemName: "chevron.left")
                                .font(.system(size: 10, weight: .bold))
                            Text("\(Int((job.fraction * 100).rounded())) %")
                                .font(.system(size: 11, weight: .semibold))
                                .monospacedDigit()
                        }
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(Capsule().fill(palette.acc1.color))
                        .shadow(color: .black.opacity(0.28), radius: 8, y: 2)
                    }
                    .buttonStyle(.plain)
                    .help("Expandir progreso")
                } else {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 8) {
                            Image(systemName: "sparkles")
                                .font(.system(size: 11))
                                .foregroundStyle(palette.acc1.color)
                            Text(job.title)
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(palette.tx.color)
                                .lineLimit(1)
                            Spacer()
                            Button(action: { isCollapsed = true }) {
                                Image(systemName: "chevron.right")
                                    .font(.system(size: 10, weight: .bold))
                                    .foregroundStyle(palette.mu.color)
                            }
                            .buttonStyle(.plain)
                            .help("Colapsar hacia el borde derecho")
                            Button(action: onCancel) {
                                Image(systemName: "xmark")
                                    .font(.system(size: 10, weight: .bold))
                                    .foregroundStyle(palette.mu.color)
                            }
                            .buttonStyle(.plain)
                            .help("Cancelar tarea")
                        }

                        ProgressView(value: job.fraction)
                            .tint(palette.acc1.color)

                        HStack {
                            Text(job.thermalNotice ?? "\(job.processed) / \(job.total)")
                                .font(.system(size: 10, weight: .medium))
                                .monospacedDigit()
                                .foregroundStyle(palette.mu.color)
                            Spacer()
                            Text("\(Int((job.fraction * 100).rounded())) %")
                                .font(.system(size: 10, weight: .semibold))
                                .monospacedDigit()
                                .foregroundStyle(palette.tx.color)
                        }
                    }
                    .padding(12)
                    .frame(width: 260)
                    .background(
                        RoundedRectangle(cornerRadius: 14)
                            .fill(palette.appBg.color.opacity(0.96))
                            .overlay(RoundedRectangle(cornerRadius: 14).stroke(palette.acc1.color.opacity(0.45), lineWidth: 1))
                            .shadow(color: .black.opacity(0.32), radius: 12, y: 4)
                    )
                }
            }
            .padding(.top, 56)
            .padding(.trailing, 14)
            Spacer()
        }
        .animation(.snappy(duration: 0.2), value: isCollapsed)
    }
}

// MARK: - Soporte HyperGlass y ratón (§7 M3)

struct HyperGlassBackground: NSViewRepresentable {
    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        Self.applyGlass(to: view)
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        Self.applyGlass(to: nsView)
    }

    private static func applyGlass(to view: NSVisualEffectView) {
        view.material = .underWindowBackground
        view.blendingMode = .behindWindow
        view.state = .active
    }
}

struct MouseNavigationMonitor: NSViewRepresentable {
    var onSideButton: ((Int) -> Void)?

    func makeCoordinator() -> Coordinator {
        Coordinator(handler: onSideButton)
    }

    func makeNSView(context: Context) -> NSView {
        context.coordinator.start()
        return NSView()
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        context.coordinator.handler = onSideButton
    }

    static func dismantleNSView(_ nsView: NSView, coordinator: Coordinator) {
        coordinator.stop()
    }

    final class Coordinator {
        var handler: ((Int) -> Void)?
        private var monitor: Any?

        init(handler: ((Int) -> Void)?) {
            self.handler = handler
        }

        func start() {
            guard monitor == nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .otherMouseDown) { [weak self] event in
                guard let handler = self?.handler else { return event }
                guard event.buttonNumber == 3 || event.buttonNumber == 4 else { return event }
                handler(event.buttonNumber)
                return nil
            }
        }

        func stop() {
            if let monitor {
                NSEvent.removeMonitor(monitor)
                self.monitor = nil
            }
        }
    }
}
