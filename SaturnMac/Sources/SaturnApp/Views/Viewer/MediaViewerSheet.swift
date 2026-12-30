import AppKit
import CoreGraphics
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnMedia

// Hito M4 (§7): visor nativo a pantalla completa de fotos y vídeos.
//
// Capacidades cubiertas (§7 M4):
//  - Fotos: zoom con trackpad (MagnifyGesture), rueda de ratón (`ViewerInputMonitor`),
//    doble clic (1× ↔ 2,5×), pan acotado a los bordes de la imagen y predecodificación
//    de vecinos ←/→ mediante `PhotoPredecoder` (ImageIO + autoreleasepool).
//  - Vídeos: `NativeVideoPlayerView` sobre `AVPlayer` + `AVPlayerLayer` (VideoToolbox),
//    seek suave coalescido, velocidad 0,5×–2×, volumen y pantalla completa.
//  - Panel lateral de detalles (metadatos, temática editable, personas/rostros con chips de
//    minutos clicables en vídeo, similares y acciones rápidas).
//  - `FaceOverlayView` SIEMPRE oculto por defecto (`showFaceBoxes = false`), con botón
//    «Mostrar recuadros», enfoque temporal al pulsar un minuto del vídeo y dibujo manual.

struct MediaViewerSheet: View {
    @Binding var items: [ViewerItemDetail]
    @State private var navigation: ViewerNavigationState
    let palette: ThemePalette
    /// Fallback sintético para ítems demo sin URL real en disco.
    var fallbackPhotoProvider: (@Sendable (ViewerItemDetail) -> NSImage?)? = nil
    /// Cargador de fotos remotas HTTP/HTTPS (con token Bearer).
    var remotePhotoLoader: ((URL) async -> NSImage?)? = nil
    /// Descarga un vídeo remoto vía sesión confiable al caché local; devuelve URL playable.
    var remoteVideoPreparer: ((URL) async -> URL?)? = nil
    /// Resuelve en el servidor la fuente óptima del vídeo (`/_api/video_src`): original o transcodificado.
    var remoteVideoSourceResolver: ((Int) async -> URL?)? = nil
    var onToggleFavorite: ((ViewerItemDetail) -> Void)? = nil
    var onMoveToTrash: ((ViewerItemDetail) -> Void)? = nil
    var onUpdateTematica: ((ViewerItemDetail, String?) -> Void)? = nil
    var onAddManualFace: ((ViewerItemDetail, ViewerFaceBox) -> Void)? = nil
    var onSendToEnhance: ((ViewerItemDetail) -> Void)? = nil
    var onClose: () -> Void

    @StateObject private var playerCore = VideoPlayerCore()
    @State private var photoPredecoder = PhotoPredecoder()

    @State private var loadedPhoto: NSImage?
    @State private var zoomState = ViewerZoomState()
    @State private var baseMagnification: CGFloat = 1.0
    @State private var basePanOffset: CGSize = .zero
    @State private var faceState = FaceOverlayState()
    @State private var showDetailsPanel = true
    @State private var tematicaDraft = ""
    @State private var stageViewportSize: CGSize = CGSize(width: 960, height: 640)
    @State private var photoLoadTask: Task<Void, Never>?

    init(
        items: Binding<[ViewerItemDetail]>,
        initialIndex: Int,
        palette: ThemePalette,
        fallbackPhotoProvider: (@Sendable (ViewerItemDetail) -> NSImage?)? = nil,
        remotePhotoLoader: ((URL) async -> NSImage?)? = nil,
        remoteVideoPreparer: ((URL) async -> URL?)? = nil,
        remoteVideoSourceResolver: ((Int) async -> URL?)? = nil,
        onToggleFavorite: ((ViewerItemDetail) -> Void)? = nil,
        onMoveToTrash: ((ViewerItemDetail) -> Void)? = nil,
        onUpdateTematica: ((ViewerItemDetail, String?) -> Void)? = nil,
        onAddManualFace: ((ViewerItemDetail, ViewerFaceBox) -> Void)? = nil,
        onSendToEnhance: ((ViewerItemDetail) -> Void)? = nil,
        onClose: @escaping () -> Void
    ) {
        self._items = items
        self._navigation = State(
            initialValue: ViewerNavigationState(currentIndex: initialIndex, totalCount: items.wrappedValue.count))
        self.palette = palette
        self.fallbackPhotoProvider = fallbackPhotoProvider
        self.remotePhotoLoader = remotePhotoLoader
        self.remoteVideoPreparer = remoteVideoPreparer
        self.remoteVideoSourceResolver = remoteVideoSourceResolver
        self.onToggleFavorite = onToggleFavorite
        self.onMoveToTrash = onMoveToTrash
        self.onUpdateTematica = onUpdateTematica
        self.onAddManualFace = onAddManualFace
        self.onSendToEnhance = onSendToEnhance
        self.onClose = onClose
    }

    private var currentItem: ViewerItemDetail? {
        guard items.indices.contains(navigation.currentIndex) else { return nil }
        return items[navigation.currentIndex]
    }

    var body: some View {
        VStack(spacing: 0) {
            viewerTopBar
            Rectangle()
                .fill(palette.mu.color.opacity(0.25))
                .frame(height: 1)

            HStack(spacing: 0) {
                mediaStage
                    .frame(maxWidth: .infinity, maxHeight: .infinity)

                if showDetailsPanel, let item = currentItem {
                    Rectangle()
                        .fill(palette.mu.color.opacity(0.25))
                        .frame(width: 1)
                    detailsSidebar(for: item)
                        .frame(width: 300)
                }
            }
        }
        .background(palette.appBg.color)
        .background {
            ViewerInputMonitor(
                onKeyCommand: handleKeyCommand,
                onScrollZoom: handleWheelZoom
            )
            .frame(width: 0, height: 0)
        }
        .onAppear {
            loadCurrentMedia()
        }
        .onChange(of: navigation.currentIndex) { _, _ in
            loadCurrentMedia()
        }
        .onDisappear {
            photoLoadTask?.cancel()
            playerCore.cleanup()
            faceState.resetForMediaChange()
            let predecoder = photoPredecoder
            Task { await predecoder.evictAll() }
        }
    }

    // MARK: - Barra superior del visor

    private var viewerTopBar: some View {
        HStack(spacing: 10) {
            Button(action: closeViewer) {
                Label("Cerrar", systemImage: "xmark")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                    .padding(.horizontal, 11)
                    .padding(.vertical, 6)
                    .background(Capsule().fill(palette.mu.color.opacity(0.18)))
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .fixedSize()
            .help("Cerrar visor (Esc)")

            if let item = currentItem {
                VStack(alignment: .leading, spacing: 1) {
                    Text(item.title)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text(navigation.positionLabel)
                        .font(.system(size: 11))
                        .monospacedDigit()
                        .foregroundStyle(palette.mu.color)
                }
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            } else {
                Spacer(minLength: 12)
            }

            if currentItem?.kind == .photo {
                photoZoomControls
            }

            // En la barra superior usamos botones compactos para no duplicar las píldoras
            // del panel derecho y dejar más espacio al título del archivo.
            if !showDetailsPanel {
                Button(action: { faceState.toggleUserBoxes() }) {
                    Label(
                        faceState.effectiveShowBoxes ? "Ocultar recuadros" : "Mostrar recuadros",
                        systemImage: faceState.effectiveShowBoxes ? "faceid" : "viewfinder"
                    )
                    .font(.system(size: 12, weight: .medium))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(
                        Capsule().fill(
                            faceState.effectiveShowBoxes ? palette.acc1.color : palette.mu.color.opacity(0.16))
                    )
                    .foregroundStyle(faceState.effectiveShowBoxes ? palette.accInk.color : palette.tx.color)
                    .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .fixedSize()
                .help("Mostrar u ocultar recuadros faciales (B)")

                Button(action: { faceState.setDrawingManualBox(!faceState.isDrawingManualBox) }) {
                    Label("Marcar rostro", systemImage: "plus.viewfinder")
                        .font(.system(size: 12, weight: .medium))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(
                            Capsule().fill(
                                faceState.isDrawingManualBox ? palette.acc2.color : palette.mu.color.opacity(0.16))
                        )
                        .foregroundStyle(faceState.isDrawingManualBox ? palette.accInk.color : palette.tx.color)
                        .contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .fixedSize()
                .help("Trazar manualmente una caja facial sobre el medio")
            }

            if let item = currentItem {
                Button(action: { toggleFavoriteForCurrent() }) {
                    Image(systemName: item.favorite ? "heart.fill" : "heart")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(item.favorite ? palette.acc1.color : palette.tx.color)
                        .frame(width: 28, height: 28)
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .help("Favorito (F)")
            }

            Button(action: toggleWindowFullscreen) {
                Image(systemName: "arrow.up.left.and.arrow.down.right")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(palette.tx.color)
                    .frame(width: 28, height: 28)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .help("Pantalla completa")

            Button(action: { showDetailsPanel.toggle() }) {
                Image(systemName: "sidebar.right")
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(showDetailsPanel ? palette.acc1.color : palette.tx.color)
                    .frame(width: 28, height: 28)
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .help("Mostrar u ocultar panel de detalles")
        }
        .padding(.horizontal, 14)
        // Margen superior libre bajo la franja de arrastre y semáforos de `.hiddenTitleBar`:
        // garantiza que «Cerrar» y toda la barra reciban clics sin ser interceptados por macOS.
        .padding(.top, 30)
        .padding(.bottom, 8)
        .background(palette.appBg.color)
    }

    private var photoZoomControls: some View {
        HStack(spacing: 6) {
            Button(action: { adjustZoom(factor: 0.8) }) {
                Image(systemName: "minus.magnifyingglass")
                    .font(.system(size: 13))
            }
            .buttonStyle(.plain)
            .foregroundStyle(palette.tx.color)
            .help("Alejar (-)")

            Button(action: { zoomState.reset() }) {
                Text(zoomState.percentageLabel)
                    .font(.system(size: 11, weight: .semibold))
                    .monospacedDigit()
                    .frame(minWidth: 42)
            }
            .buttonStyle(.plain)
            .foregroundStyle(palette.tx.color)
            .help("Ajustar a ventana (0)")

            Button(action: { adjustZoom(factor: 1.25) }) {
                Image(systemName: "plus.magnifyingglass")
                    .font(.system(size: 13))
            }
            .buttonStyle(.plain)
            .foregroundStyle(palette.tx.color)
            .help("Acercar (+)")
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 4)
        .background(Capsule().fill(palette.mu.color.opacity(0.14)))
    }

    // MARK: - Escenario principal (foto o vídeo + flechas ←/→)

    private var mediaStage: some View {
        ZStack {
            Color.black

            if let item = currentItem {
                switch item.kind {
                case .photo:
                    photoStage(for: item)
                case .video:
                    NativeVideoPlayerView(
                        playerCore: playerCore,
                        item: item,
                        palette: palette,
                        faceState: $faceState,
                        onToggleFullscreen: toggleWindowFullscreen,
                        onSelectFaceBox: { box in
                            faceState.selectedBoxID = box.id
                        },
                        onCreateManualBox: { x1, y1, x2, y2, timeMs in
                            addManualFace(x1: x1, y1: y1, x2: x2, y2: y2, timeMs: timeMs)
                        }
                    )
                }
            } else {
                Text("Sin elemento seleccionado")
                    .foregroundStyle(palette.mu.color)
            }

            // Flechas flotantes Anterior / Siguiente (§7 M4)
            HStack {
                if navigation.canGoPrevious {
                    navChevronButton("chevron.left", help: "Anterior (←)") { goPrevious() }
                }
                Spacer()
                if navigation.canGoNext {
                    navChevronButton("chevron.right", help: "Siguiente (→)") { goNext() }
                }
            }
            .padding(.horizontal, 14)
        }
    }

    private func navChevronButton(_ symbol: String, help: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 18, weight: .semibold))
                .foregroundStyle(palette.tx.color)
                .frame(width: 38, height: 38)
                .background(
                    Circle()
                        .fill(palette.appBg.color.opacity(0.76))
                        .overlay(Circle().stroke(palette.mu.color.opacity(0.35), lineWidth: 1))
                )
        }
        .buttonStyle(.plain)
        .help(help)
    }

    private func photoStage(for item: ViewerItemDetail) -> some View {
        GeometryReader { geo in
            let imageSize = resolvedPhotoPixelSize(for: item)
            let baseFit = ViewerGeometry.aspectFitRect(contentSize: imageSize, in: geo.size)
            let transformedDisplayRect = CGRect(
                x: baseFit.midX - (baseFit.width * zoomState.scale) * 0.5 + zoomState.offset.width,
                y: baseFit.midY - (baseFit.height * zoomState.scale) * 0.5 + zoomState.offset.height,
                width: baseFit.width * zoomState.scale,
                height: baseFit.height * zoomState.scale
            )

            ZStack(alignment: .topLeading) {
                Color.black
                    .contentShape(Rectangle())

                if let image = loadedPhoto {
                    Image(nsImage: image)
                        .resizable()
                        .interpolation(.high)
                        .frame(width: transformedDisplayRect.width, height: transformedDisplayRect.height)
                        .offset(x: transformedDisplayRect.minX, y: transformedDisplayRect.minY)
                        .onTapGesture(count: 2) {
                            if !faceState.isDrawingManualBox {
                                withAnimation(.snappy(duration: 0.18)) {
                                    zoomState.toggleDoubleClickZoom(viewport: geo.size, contentRect: baseFit)
                                }
                            }
                        }
                } else {
                    ProgressView()
                        .controlSize(.regular)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }

                FaceOverlayView(
                    faces: item.faces,
                    mediaKind: .photo,
                    currentTimeMs: -1,
                    imageSize: imageSize,
                    displayRect: transformedDisplayRect,
                    palette: palette,
                    state: $faceState,
                    onSelectBox: { box in faceState.selectedBoxID = box.id },
                    onCreateManualBox: { x1, y1, x2, y2 in
                        addManualFace(x1: x1, y1: y1, x2: x2, y2: y2, timeMs: -1)
                    }
                )
            }
            .clipped()
            .simultaneousGesture(
                MagnifyGesture()
                    .onChanged { value in
                        guard !faceState.isDrawingManualBox else { return }
                        zoomState.setScale(
                            baseMagnification * value.magnification,
                            viewport: geo.size,
                            contentRect: baseFit)
                    }
                    .onEnded { _ in
                        baseMagnification = zoomState.scale
                    }
            )
            .simultaneousGesture(
                DragGesture(minimumDistance: 2)
                    .onChanged { value in
                        guard !faceState.isDrawingManualBox, zoomState.isZoomed else { return }
                        let proposed = CGSize(
                            width: basePanOffset.width + value.translation.width,
                            height: basePanOffset.height + value.translation.height)
                        zoomState.offset = ViewerZoomState.clampOffset(
                            proposed, scale: zoomState.scale, viewport: geo.size, contentRect: baseFit)
                    }
                    .onEnded { _ in
                        basePanOffset = zoomState.offset
                    }
            )
            .onAppear { stageViewportSize = geo.size }
            .onChange(of: geo.size) { _, newSize in
                stageViewportSize = newSize
                let fit = ViewerGeometry.aspectFitRect(contentSize: imageSize, in: newSize)
                zoomState.offset = ViewerZoomState.clampOffset(
                    zoomState.offset, scale: zoomState.scale, viewport: newSize, contentRect: fit)
                basePanOffset = zoomState.offset
            }
        }
    }

    // MARK: - Panel lateral de detalles (§7 M4)

    private func detailsSidebar(for item: ViewerItemDetail) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                detailsSectionHeader("Detalles", icon: item.kind == .video ? "film" : "photo")
                VStack(alignment: .leading, spacing: 6) {
                    metaRow("Tipo", item.kind == .video ? "Vídeo" : "Fotografía")
                    if let res = item.formattedResolution {
                        metaRow("Resolución", res)
                    } else if item.kind == .video, playerCore.naturalSize.width > 0, playerCore.naturalSize.height > 0 {
                        metaRow("Resolución", "\(Int(playerCore.naturalSize.width.rounded())) × \(Int(playerCore.naturalSize.height.rounded())) px")
                    }
                    if let size = item.formattedSize {
                        metaRow("Tamaño", size)
                    }
                    if item.kind == .video {
                        let dur = playerCore.durationSeconds > 0
                            ? ViewerGeometry.formatTime(playerCore.durationSeconds)
                            : item.formattedDuration
                        if let dur {
                            metaRow("Duración", dur)
                        }
                    }
                    if let path = item.path {
                        metaRow("Ruta", path)
                    }
                }

                Divider().overlay(palette.mu.color.opacity(0.25))

                // Temática (§7 M4)
                detailsSectionHeader("Temática", icon: "tag")
                HStack(spacing: 6) {
                    TextField("Sin temática", text: $tematicaDraft)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 5)
                        .background(
                            RoundedRectangle(cornerRadius: 6)
                                .fill(palette.mu.color.opacity(0.14))
                        )
                        .onSubmit { commitTematica() }

                    Button("Guardar") { commitTematica() }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: .semibold))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.acc1.color))
                        .foregroundStyle(palette.accInk.color)
                }

                Divider().overlay(palette.mu.color.opacity(0.25))

                // Personas y rostros + chips de minutos en vídeo (§5 y §7 M4)
                detailsSectionHeader("Personas y rostros", icon: "person.2")
                HStack(spacing: 8) {
                    Button(action: { faceState.toggleUserBoxes() }) {
                        Label(
                            faceState.effectiveShowBoxes ? "Ocultar" : "Mostrar recuadros",
                            systemImage: "faceid"
                        )
                        .font(.system(size: 11, weight: .semibold))
                    }
                    .buttonStyle(.plain)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 5)
                    .background(
                        Capsule().fill(
                            faceState.effectiveShowBoxes ? palette.acc1.color : palette.mu.color.opacity(0.16))
                    )
                    .foregroundStyle(faceState.effectiveShowBoxes ? palette.accInk.color : palette.tx.color)

                    Button(action: { faceState.setDrawingManualBox(!faceState.isDrawingManualBox) }) {
                        Label("Marcar rostro", systemImage: "plus.viewfinder")
                            .font(.system(size: 11, weight: .semibold))
                    }
                    .buttonStyle(.plain)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 5)
                    .background(
                        Capsule().fill(
                            faceState.isDrawingManualBox ? palette.acc2.color : palette.mu.color.opacity(0.16))
                    )
                    .foregroundStyle(faceState.isDrawingManualBox ? palette.accInk.color : palette.tx.color)
                }

                let activeFaces = item.faces.filter { $0.state != "rejected" }
                if activeFaces.isEmpty {
                    Text("Sin rostros registrados. Usa «Marcar rostro» para trazar uno manualmente.")
                        .font(.caption)
                        .foregroundStyle(palette.mu.color)
                } else {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(activeFaces) { box in
                            faceRow(box, isVideo: item.kind == .video)
                        }
                    }
                }

                // Chips de minutos clicables en vídeo (§7 M4: enfoque temporal)
                let videoChips = FaceOverlayState.videoTimestamps(from: item.faces)
                if item.kind == .video && !videoChips.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Minutos detectados")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(palette.mu.color)
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 110), spacing: 6)], alignment: .leading, spacing: 6) {
                            ForEach(videoChips) { chip in
                                Button(action: { focusVideoFace(chip) }) {
                                    HStack(spacing: 4) {
                                        Image(systemName: "clock")
                                            .font(.system(size: 10))
                                        Text(chip.formattedTimestamp ?? "0:00")
                                            .font(.system(size: 11, weight: .semibold))
                                            .monospacedDigit()
                                        Text(chip.displayLabel)
                                            .font(.system(size: 11))
                                            .lineLimit(1)
                                    }
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 4)
                                    .background(
                                        Capsule().fill(
                                            faceState.temporaryFocusBoxID == chip.id
                                                ? palette.acc1.color
                                                : palette.mu.color.opacity(0.18))
                                    )
                                    .foregroundStyle(
                                        faceState.temporaryFocusBoxID == chip.id
                                            ? palette.accInk.color
                                            : palette.tx.color
                                    )
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                }

                Divider().overlay(palette.mu.color.opacity(0.25))

                // Similares (§7 M4)
                detailsSectionHeader("Similares", icon: "square.on.square")
                if item.similarItems.isEmpty {
                    Text("Sin elementos similares calculados todavía.")
                        .font(.caption)
                        .foregroundStyle(palette.mu.color)
                } else {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(item.similarItems) { sim in
                            Button(action: {
                                if let target = sim.targetIndex {
                                    navigation.goTo(target)
                                }
                            }) {
                                HStack {
                                    Image(systemName: "photo")
                                        .font(.system(size: 11))
                                        .foregroundStyle(palette.acc1.color)
                                    Text(sim.title)
                                        .font(.system(size: 12))
                                        .foregroundStyle(palette.tx.color)
                                        .lineLimit(1)
                                    Spacer()
                                    Text(sim.similarityPercentageLabel)
                                        .font(.system(size: 11, weight: .medium))
                                        .monospacedDigit()
                                        .foregroundStyle(palette.mu.color)
                                }
                                .padding(.horizontal, 8)
                                .padding(.vertical, 5)
                                .background(
                                    RoundedRectangle(cornerRadius: 6)
                                        .fill(palette.mu.color.opacity(0.12))
                                )
                            }
                            .buttonStyle(.plain)
                            .disabled(sim.targetIndex == nil)
                        }
                    }
                }

                Divider().overlay(palette.mu.color.opacity(0.25))

                // Acciones (§7 M4)
                detailsSectionHeader("Acciones", icon: "slider.horizontal.3")
                VStack(alignment: .leading, spacing: 8) {
                    actionButton(
                        title: item.favorite ? "Quitar de favoritos" : "Marcar como favorito",
                        symbol: item.favorite ? "heart.slash" : "heart"
                    ) {
                        toggleFavoriteForCurrent()
                    }

                    if item.kind == .photo, let onSendToEnhance {
                        actionButton(title: "Mejorar con IA", symbol: "sparkles") {
                            closeViewer()
                            onSendToEnhance(item)
                        }
                    }

                    if let url = item.url, url.isFileURL {
                        actionButton(title: "Mostrar en Finder", symbol: "folder") {
                            NSWorkspace.shared.activateFileViewerSelecting([url])
                        }
                    }

                    actionButton(title: "Mover a papelera", symbol: "trash") {
                        onMoveToTrash?(item)
                    }
                }
            }
            .padding(14)
        }
        .background(palette.appBg.color)
    }

    private func detailsSectionHeader(_ title: String, icon: String) -> some View {
        Label(title, systemImage: icon)
            .font(.system(size: 12, weight: .semibold))
            .foregroundStyle(palette.tx.color)
    }

    private func metaRow(_ label: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: 8) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(palette.mu.color)
                .frame(width: 72, alignment: .leading)
            Text(value)
                .font(.system(size: 11))
                .foregroundStyle(palette.tx.color)
                .textSelection(.enabled)
                .lineLimit(3)
        }
    }

    private func faceRow(_ box: ViewerFaceBox, isVideo: Bool) -> some View {
        Button(action: {
            if isVideo && box.timeMs >= 0 {
                focusVideoFace(box)
            } else {
                faceState.focusTemporarily(boxID: box.id)
            }
        }) {
            HStack(spacing: 8) {
                Image(systemName: box.isManual ? "viewfinder.circle" : "person.crop.circle")
                    .font(.system(size: 12))
                    .foregroundStyle(palette.acc1.color)
                Text(box.displayLabel)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(palette.tx.color)
                    .lineLimit(1)
                Spacer()
                if let ts = box.formattedTimestamp {
                    Text(ts)
                        .font(.system(size: 11))
                        .monospacedDigit()
                        .foregroundStyle(palette.mu.color)
                }
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .fill(
                        faceState.selectedBoxID == box.id
                            ? palette.acc1.color.opacity(0.2)
                            : palette.mu.color.opacity(0.11))
            )
        }
        .buttonStyle(.plain)
    }

    private func actionButton(title: String, symbol: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Image(systemName: symbol)
                    .font(.system(size: 12, weight: .medium))
                    .frame(width: 16)
                Text(title)
                    .font(.system(size: 12, weight: .medium))
                Spacer()
            }
            .foregroundStyle(palette.tx.color)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(
                RoundedRectangle(cornerRadius: 7)
                    .fill(palette.mu.color.opacity(0.14))
            )
        }
        .buttonStyle(.plain)
    }

    // MARK: - Carga, predecodificación de vecinos y acciones

    private func loadCurrentMedia() {
        photoLoadTask?.cancel()
        zoomState.reset()
        baseMagnification = 1.0
        basePanOffset = .zero
        // Invariante §5 / §7 M4: los recuadros faciales SIEMPRE arrancan ocultos al abrir
        // cualquier foto o vídeo o al cambiar de elemento.
        faceState.resetForMediaChange()

        guard let item = currentItem else {
            loadedPhoto = nil
            playerCore.cleanup()
            return
        }
        tematicaDraft = item.tematica ?? ""

        switch item.kind {
        case .video:
            loadedPhoto = nil
            let resolver = remoteVideoSourceResolver
            let preparer = remoteVideoPreparer
            let sourceURL = item.url
            let fileId = item.fileId
            if let resolver, let fileId {
                // Paridad con el visor web de Saturn: la fuente la decide `/_api/video_src`
                // (original o transcodificado H.264/AAC); AVFoundation no decodifica .mkv y compañía.
                photoLoadTask = Task {
                    guard let source = await resolver(fileId) ?? sourceURL, !Task.isCancelled else { return }
                    if !source.isFileURL, let preparer {
                        // AVFoundation rechaza el certificado autofirmado del servidor LAN: pasamos por caché local.
                        guard let localURL = await preparer(source), !Task.isCancelled else { return }
                        playerCore.load(url: localURL, autoPlay: true)
                    } else {
                        playerCore.load(url: source, autoPlay: true)
                    }
                }
            } else if let url = sourceURL, !url.isFileURL, let preparer {
                // AVFoundation rechaza el certificado autofirmado del servidor LAN (su stack de
                // red no usa delegados): descargar vía sesión confiable y reproducir de caché.
                photoLoadTask = Task {
                    guard let localURL = await preparer(url), !Task.isCancelled else { return }
                    playerCore.load(url: localURL, autoPlay: true)
                }
            } else if let url = sourceURL {
                playerCore.load(url: url, autoPlay: true)
            } else {
                playerCore.pause()
            }
        case .photo:
            playerCore.pause()
            loadedPhoto = nil
            let predecoder = photoPredecoder
            let fallback = fallbackPhotoProvider
            let remoteLoader = remotePhotoLoader
            photoLoadTask = Task {
                if let url = item.url, url.isFileURL,
                   let cgImage = await predecoder.image(for: url) {
                    guard !Task.isCancelled else { return }
                    let size = NSSize(width: cgImage.width, height: cgImage.height)
                    loadedPhoto = NSImage(cgImage: cgImage, size: size)
                } else if let url = item.url, !url.isFileURL, let remoteLoader,
                          let img = await remoteLoader(url) {
                    guard !Task.isCancelled else { return }
                    loadedPhoto = img
                } else if let fallback {
                    let img = await Task.detached(priority: .userInitiated) {
                        fallback(item)
                    }.value
                    guard !Task.isCancelled else { return }
                    loadedPhoto = img
                }
            }
        }

        // Precargar fotos vecinas (← / →) en segundo plano (§7 M4).
        let neighborPhotoURLs: [URL] = navigation.neighborIndices(radius: 1).compactMap { idx in
            guard items.indices.contains(idx) else { return nil }
            let neighbor = items[idx]
            guard neighbor.kind == .photo, let url = neighbor.url, url.isFileURL else { return nil }
            return url
        }
        if !neighborPhotoURLs.isEmpty {
            let predecoder = photoPredecoder
            Task { await predecoder.prefetch(urls: neighborPhotoURLs) }
        }
    }

    private func resolvedPhotoPixelSize(for item: ViewerItemDetail) -> CGSize {
        if let loadedPhoto, loadedPhoto.size.width > 0, loadedPhoto.size.height > 0 {
            return loadedPhoto.size
        }
        return item.effectivePixelSize
    }

    private func goPrevious() {
        _ = navigation.goPrevious()
    }

    private func goNext() {
        _ = navigation.goNext()
    }

    private func closeViewer() {
        faceState.resetForMediaChange()
        playerCore.cleanup()
        onClose()
    }

    private func focusVideoFace(_ box: ViewerFaceBox) {
        faceState.focusTemporarily(boxID: box.id)
        if box.timeMs >= 0 {
            playerCore.seek(toSeconds: Double(box.timeMs) / 1000.0, exact: true)
        }
    }

    private func toggleFavoriteForCurrent() {
        guard items.indices.contains(navigation.currentIndex) else { return }
        items[navigation.currentIndex].favorite.toggle()
        onToggleFavorite?(items[navigation.currentIndex])
    }

    private func commitTematica() {
        guard items.indices.contains(navigation.currentIndex) else { return }
        let cleaned = tematicaDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        let value: String? = cleaned.isEmpty ? nil : cleaned
        items[navigation.currentIndex].tematica = value
        onUpdateTematica?(items[navigation.currentIndex], value)
    }

    private func addManualFace(x1: Double, y1: Double, x2: Double, y2: Double, timeMs: Int) {
        guard items.indices.contains(navigation.currentIndex) else { return }
        let box = ViewerFaceBox(
            id: "manual-\(UUID().uuidString)",
            x1: x1, y1: y1, x2: x2, y2: y2,
            timeMs: timeMs,
            personId: nil,
            personName: nil,
            state: "accepted",
            isManual: true)
        items[navigation.currentIndex].faces.append(box)
        faceState.focusTemporarily(boxID: box.id)
        onAddManualFace?(items[navigation.currentIndex], box)
    }

    private func adjustZoom(factor: CGFloat) {
        guard let item = currentItem, item.kind == .photo else { return }
        let fit = ViewerGeometry.aspectFitRect(
            contentSize: resolvedPhotoPixelSize(for: item), in: stageViewportSize)
        withAnimation(.snappy(duration: 0.12)) {
            zoomState.zoomBy(factor: factor, viewport: stageViewportSize, contentRect: fit)
            baseMagnification = zoomState.scale
            basePanOffset = zoomState.offset
        }
    }

    private func handleWheelZoom(_ deltaY: CGFloat) {
        guard let item = currentItem, item.kind == .photo, !faceState.isDrawingManualBox else { return }
        let factor: CGFloat = deltaY > 0 ? 1.12 : 0.89
        let fit = ViewerGeometry.aspectFitRect(
            contentSize: resolvedPhotoPixelSize(for: item), in: stageViewportSize)
        zoomState.zoomBy(factor: factor, viewport: stageViewportSize, contentRect: fit)
        baseMagnification = zoomState.scale
        basePanOffset = zoomState.offset
    }

    private func handleKeyCommand(_ command: ViewerKeyCommand) {
        switch command {
        case .escape:
            if faceState.isDrawingManualBox {
                faceState.setDrawingManualBox(false)
            } else {
                closeViewer()
            }
        case .previous: goPrevious()
        case .next: goNext()
        case .togglePlayPause:
            if currentItem?.kind == .video {
                playerCore.togglePlayPause()
            }
        case .zoomIn: adjustZoom(factor: 1.25)
        case .zoomOut: adjustZoom(factor: 0.8)
        case .zoomReset:
            zoomState.reset()
            baseMagnification = 1.0
            basePanOffset = .zero
        case .toggleFavorite: toggleFavoriteForCurrent()
        case .toggleFaceBoxes: faceState.toggleUserBoxes()
        }
    }

    private func toggleWindowFullscreen() {
        NSApp.keyWindow?.toggleFullScreen(nil)
    }
}

// MARK: - Monitor de teclado y rueda de ratón para el visor

private enum ViewerKeyCommand {
    case escape, previous, next, togglePlayPause
    case zoomIn, zoomOut, zoomReset
    case toggleFavorite, toggleFaceBoxes
}

private struct ViewerInputMonitor: NSViewRepresentable {
    var onKeyCommand: (ViewerKeyCommand) -> Void
    var onScrollZoom: (CGFloat) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onKeyCommand: onKeyCommand, onScrollZoom: onScrollZoom)
    }

    func makeNSView(context: Context) -> NSView {
        context.coordinator.start()
        return NSView()
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        context.coordinator.onKeyCommand = onKeyCommand
        context.coordinator.onScrollZoom = onScrollZoom
    }

    static func dismantleNSView(_ nsView: NSView, coordinator: Coordinator) {
        coordinator.stop()
    }

    @MainActor
    final class Coordinator {
        var onKeyCommand: (ViewerKeyCommand) -> Void
        var onScrollZoom: (CGFloat) -> Void
        private var keyMonitor: Any?
        private var scrollMonitor: Any?

        init(
            onKeyCommand: @escaping (ViewerKeyCommand) -> Void,
            onScrollZoom: @escaping (CGFloat) -> Void
        ) {
            self.onKeyCommand = onKeyCommand
            self.onScrollZoom = onScrollZoom
        }

        func start() {
            guard keyMonitor == nil else { return }
            keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                let keyCode = event.keyCode
                let mappedCommand = Self.mapKey(event)
                let consumed = MainActor.assumeIsolated { () -> Bool in
                    guard let self else { return false }
                    // No interceptar atajos de letra mientras el usuario escribe en un TextField.
                    if let responder = NSApp.keyWindow?.firstResponder, responder is NSTextView {
                        if keyCode == 53 { // Esc sale del campo / visor
                            self.onKeyCommand(.escape)
                            return true
                        }
                        return false
                    }
                    if let cmd = mappedCommand {
                        self.onKeyCommand(cmd)
                        return true
                    }
                    return false
                }
                return consumed ? nil : event
            }
            scrollMonitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
                // Rueda de ratón con Cmd o rueda discreta (no trackpad en scroll de barra lateral).
                let hasZoomIntent = event.modifierFlags.contains(.command) || !event.hasPreciseScrollingDeltas
                let deltaY = event.scrollingDeltaY
                guard hasZoomIntent && abs(deltaY) > 0.1 else { return event }
                let consumed = MainActor.assumeIsolated { () -> Bool in
                    guard let self else { return false }
                    self.onScrollZoom(deltaY)
                    return true
                }
                return consumed ? nil : event
            }
        }

        func stop() {
            if let keyMonitor {
                NSEvent.removeMonitor(keyMonitor)
                self.keyMonitor = nil
            }
            if let scrollMonitor {
                NSEvent.removeMonitor(scrollMonitor)
                self.scrollMonitor = nil
            }
        }

        private nonisolated static func mapKey(_ event: NSEvent) -> ViewerKeyCommand? {
            switch event.keyCode {
            case 53: return .escape       // Esc
            case 123: return .previous    // ←
            case 124: return .next        // →
            case 49: return .togglePlayPause // Espacio
            default: break
            }
            guard !event.modifierFlags.contains(.command) else { return nil }
            switch event.charactersIgnoringModifiers?.lowercased() {
            case "+", "=": return .zoomIn
            case "-", "_": return .zoomOut
            case "0": return .zoomReset
            case "f": return .toggleFavorite
            case "b": return .toggleFaceBoxes
            default: return nil
            }
        }
    }
}
