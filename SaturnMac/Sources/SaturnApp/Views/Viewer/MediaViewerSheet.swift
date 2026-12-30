import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign

// Visor nativo de fotos para SaturnMac:
//  - Muestra siempre la foto completa encajada en el espacio del visor (sin botón de pantalla completa).
//  - Controles de lupa (− / 100% / +) para acercar, alejar y restablecer.
//  - Zoom nativo con gestos de pellizco en trackpad (MagnifyGesture), rueda del ratón
//    (ScrollWheelZoomMonitor), doble clic (alterna 250% / 100%) y atajos + / − / 0.
//  - Arrastre suave (pan) cuando el zoom es > 100% y navegación ← / → / Esc.

struct MediaViewerOverlay: View {
    let palette: ThemePalette
    @ObservedObject var appState: SaturnAppState

    @State private var loadedImage: NSImage? = nil
    @State private var isLoading: Bool = false
    @State private var scale: CGFloat = 1.0
    @State private var gestureScale: CGFloat = 1.0
    @State private var offset: CGSize = .zero
    @State private var dragStartOffset: CGSize? = nil

    private let minScale: CGFloat = 1.0
    private let maxScale: CGFloat = 6.0

    private var currentEntry: UnifiedGalleryEntry? {
        guard let id = appState.activeViewerItemID else { return nil }
        return appState.entry(for: id)
    }

    private var currentIndex: Int? {
        guard let id = appState.activeViewerItemID else { return nil }
        return appState.galleryItems.firstIndex(where: { $0.id == id })
    }

    private var effectiveScale: CGFloat {
        min(maxScale, max(minScale, scale * gestureScale))
    }

    var body: some View {
        ZStack {
            Color.black.opacity(0.86)
                .ignoresSafeArea()
                .onTapGesture {
                    if effectiveScale <= 1.02 { appState.closeViewer() }
                }

            VStack(spacing: 0) {
                topViewerBar
                viewerCanvas
            }
            .background(
                RoundedRectangle(cornerRadius: 16)
                    .fill(Color(red: 0.06, green: 0.06, blue: 0.09))
                    .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.white.opacity(0.14), lineWidth: 1))
            )
            .clipShape(RoundedRectangle(cornerRadius: 16))
            .padding(16)
        }
        .background {
            ScrollWheelZoomMonitor { deltaY in
                let clamped = min(max(deltaY, -80), 80)
                let factor = exp(clamped * 0.014)
                applyScale(scale * factor)
            }
            .frame(width: 0, height: 0)
        }
        .task(id: appState.activeViewerItemID) {
            resetZoom()
            guard let entry = currentEntry else {
                loadedImage = nil
                return
            }
            isLoading = true
            loadedImage = nil
            let box = await appState.loadFullImage(for: entry)
            loadedImage = box?.image
            isLoading = false
        }
        // Atajos de teclado discretos
        .background {
            Group {
                Button("") { appState.closeViewer() }.keyboardShortcut(.escape, modifiers: [])
                Button("") { appState.stepViewer(by: -1) }.keyboardShortcut(.leftArrow, modifiers: [])
                Button("") { appState.stepViewer(by: 1) }.keyboardShortcut(.rightArrow, modifiers: [])
                Button("") { applyScale(scale * 1.35) }.keyboardShortcut("+", modifiers: [])
                Button("") { applyScale(scale * 1.35) }.keyboardShortcut("=", modifiers: [])
                Button("") { applyScale(scale / 1.35) }.keyboardShortcut("-", modifiers: [])
                Button("") { resetZoom() }.keyboardShortcut("0", modifiers: [])
            }
            .opacity(0)
            .frame(width: 0, height: 0)
        }
    }

    private var topViewerBar: some View {
        HStack(spacing: 10) {
            if let entry = currentEntry {
                Text(entry.name)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                    .truncationMode(.middle)
                if entry.origin == .remote {
                    Text("Servidor")
                        .font(.system(size: 10, weight: .bold))
                        .foregroundStyle(.white.opacity(0.9))
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(Color.white.opacity(0.16)))
                }
            }

            Spacer()

            if let idx = currentIndex, appState.galleryItems.count > 1 {
                Text("\(idx + 1) / \(appState.galleryItems.count)")
                    .font(.system(size: 11.5, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(.white.opacity(0.85))
            }

            Button {
                appState.closeViewer()
            } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 12, weight: .bold))
                    .foregroundStyle(.white)
                    .frame(width: 28, height: 28)
                    .background(Circle().fill(Color.white.opacity(0.14)))
            }
            .buttonStyle(.plain)
            .help("Cerrar (Esc)")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(Color.black.opacity(0.45))
    }

    private var viewerCanvas: some View {
        GeometryReader { geo in
            ZStack {
                if let img = loadedImage {
                    Image(nsImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .frame(maxWidth: geo.size.width - 24, maxHeight: geo.size.height - 24)
                        .scaleEffect(effectiveScale)
                        .offset(offset)
                        .gesture(
                            MagnifyGesture()
                                .onChanged { value in
                                    gestureScale = value.magnification
                                }
                                .onEnded { value in
                                    applyScale(scale * value.magnification, container: geo.size)
                                    gestureScale = 1.0
                                }
                        )
                        .simultaneousGesture(
                            DragGesture()
                                .onChanged { value in
                                    guard effectiveScale > 1.01 else { return }
                                    let base = dragStartOffset ?? offset
                                    dragStartOffset = base
                                    offset = clampedOffset(
                                        CGSize(
                                            width: base.width + value.translation.width,
                                            height: base.height + value.translation.height
                                        ),
                                        scale: effectiveScale,
                                        container: geo.size
                                    )
                                }
                                .onEnded { _ in
                                    dragStartOffset = nil
                                }
                        )
                        .onTapGesture(count: 2) {
                            withAnimation(.easeOut(duration: 0.16)) {
                                if scale > 1.05 {
                                    resetZoom()
                                } else {
                                    applyScale(2.5, container: geo.size)
                                }
                            }
                        }
                } else if isLoading {
                    ProgressView()
                        .controlSize(.large)
                        .tint(.white)
                } else {
                    VStack(spacing: 8) {
                        Image(systemName: "photo")
                            .font(.system(size: 36, weight: .light))
                            .foregroundStyle(.white.opacity(0.5))
                        Text("No se pudo cargar la imagen")
                            .font(.callout)
                            .foregroundStyle(.white.opacity(0.75))
                    }
                }

                // Flechas laterales Anterior / Siguiente
                HStack {
                    navArrow(symbol: "chevron.left", enabled: (currentIndex ?? 0) > 0) {
                        appState.stepViewer(by: -1)
                    }
                    Spacer()
                    navArrow(
                        symbol: "chevron.right",
                        enabled: currentIndex.map { $0 < appState.galleryItems.count - 1 } ?? false
                    ) {
                        appState.stepViewer(by: 1)
                    }
                }
                .padding(.horizontal, 14)

                // Controles flotantes de lupa (− / 100% / +)
                VStack {
                    Spacer()
                    zoomPill(container: geo.size)
                        .padding(.bottom, 14)
                }
            }
            .frame(width: geo.size.width, height: geo.size.height)
            .clipped()
        }
    }

    private func navArrow(symbol: String, enabled: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(.white.opacity(enabled ? 0.92 : 0.25))
                .frame(width: 38, height: 38)
                .background(Circle().fill(Color.black.opacity(enabled ? 0.55 : 0.22)))
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
    }

    private func zoomPill(container: CGSize) -> some View {
        let pct = Int((effectiveScale * 100).rounded())
        return HStack(spacing: 4) {
            Button {
                withAnimation(.easeOut(duration: 0.14)) { applyScale(scale / 1.35, container: container) }
            } label: {
                Image(systemName: "minus.magnifyingglass")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.white.opacity(effectiveScale <= minScale + 0.01 ? 0.35 : 0.94))
                    .frame(width: 30, height: 28)
            }
            .buttonStyle(.plain)
            .disabled(effectiveScale <= minScale + 0.01)
            .help("Alejar (− / rueda / pellizco)")

            Button {
                withAnimation(.easeOut(duration: 0.14)) { resetZoom() }
            } label: {
                Text("\(pct)%")
                    .font(.system(size: 11.5, weight: .semibold))
                    .monospacedDigit()
                    .foregroundStyle(.white)
                    .frame(minWidth: 46, minHeight: 28)
            }
            .buttonStyle(.plain)
            .help("Restablecer a foto completa (0)")

            Button {
                withAnimation(.easeOut(duration: 0.14)) { applyScale(scale * 1.35, container: container) }
            } label: {
                Image(systemName: "plus.magnifyingglass")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.white.opacity(effectiveScale >= maxScale - 0.01 ? 0.35 : 0.94))
                    .frame(width: 30, height: 28)
            }
            .buttonStyle(.plain)
            .disabled(effectiveScale >= maxScale - 0.01)
            .help("Acercar (+ / rueda / pellizco)")
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 3)
        .background(
            Capsule()
                .fill(Color.black.opacity(0.68))
                .overlay(Capsule().stroke(Color.white.opacity(0.22), lineWidth: 1))
        )
    }

    private func applyScale(_ target: CGFloat, container: CGSize = .zero) {
        let clamped = min(maxScale, max(minScale, target))
        if clamped <= 1.005 {
            resetZoom()
        } else {
            scale = clamped
            if container.width > 0 && container.height > 0 {
                offset = clampedOffset(offset, scale: clamped, container: container)
            }
        }
    }

    private func resetZoom() {
        scale = 1.0
        gestureScale = 1.0
        offset = .zero
        dragStartOffset = nil
    }

    private func clampedOffset(_ raw: CGSize, scale: CGFloat, container: CGSize) -> CGSize {
        guard scale > 1.01, container.width > 0, container.height > 0 else { return .zero }
        let maxX = max(0, (container.width * (scale - 1)) / 2 + 40)
        let maxY = max(0, (container.height * (scale - 1)) / 2 + 40)
        return CGSize(
            width: min(maxX, max(-maxX, raw.width)),
            height: min(maxY, max(-maxY, raw.height))
        )
    }
}

/// Monitor ligero de rueda del ratón / scroll del trackpad dentro del visor nativo.
private struct ScrollWheelZoomMonitor: NSViewRepresentable {
    var onScrollDelta: (CGFloat) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onScrollDelta: onScrollDelta) }

    func makeNSView(context: Context) -> NSView {
        context.coordinator.start()
        return NSView()
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        context.coordinator.onScrollDelta = onScrollDelta
    }

    func dismantleNSView(_ nsView: NSView, coordinator: Coordinator) {
        coordinator.stop()
    }

    final class Coordinator {
        var onScrollDelta: (CGFloat) -> Void
        private var monitor: Any?

        init(onScrollDelta: @escaping (CGFloat) -> Void) {
            self.onScrollDelta = onScrollDelta
        }

        func start() {
            guard monitor == nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
                guard let self else { return event }
                let dy = event.scrollingDeltaY
                if abs(dy) > 0.01 {
                    let norm = event.hasPreciseScrollingDeltas ? dy * 0.35 : dy * 4.0
                    self.onScrollDelta(norm)
                    return nil
                }
                return event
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
