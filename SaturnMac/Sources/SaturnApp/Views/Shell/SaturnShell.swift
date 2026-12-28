import AppKit
import SwiftUI
import SaturnDesign

// Hito M3 (§7): shell nativo de macOS. Sidebar colapsable con las 9 secciones oficiales,
// barra superior con búsqueda (Cmd+K), selector de tema/modo, botón deshacer (Cmd+Z) e
// historial de navegación por botones y botones laterales del ratón.
//
// Botones laterales del ratón: `otherMouseDown` llega como NSEvent con buttonNumber 3 =
// Atrás y 4 = Adelante (mapeo verificado contra tao #1434, probado en macOS 27 arm64, y la
// referencia de Apple en game-porting-toolkit). Nota: algunos drivers (p. ej. Logi Options+)
// envían estos botones como gestos de swipe en vez de eventos; la aceptación final se hace
// con ratón físico.

/// Puente de color compartido por todas las vistas del Shell de este módulo (era privado
/// en la demo M0).
extension RGB {
    var color: Color { Color(red: r, green: g, blue: b) }
}

struct SaturnShell: View {
    /// Hook de deshacer (§7): el cableado real llega con la integración del catálogo;
    /// mientras tanto se queda en nil y el botón aparece deshabilitado.
    var onUndo: (() -> Void)? = nil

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

    private var palette: ThemePalette { ThemeSelection(kind: kind, mode: mode).palette }
    private var currentSection: SidebarSection { history[historyIndex] }
    private var canGoBack: Bool { historyIndex > 0 }
    private var canGoForward: Bool { historyIndex < history.count - 1 }

    var body: some View {
        let p = palette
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
        // Monitor de tamaño cero siempre montado: los botones laterales del ratón
        // navegan el historial sea cual sea la vista o el tema activos.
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

    // MARK: - Barra superior (§7 M3: búsqueda, apariencia, deshacer)

    private func topBar(_ p: ThemePalette) -> some View {
        ZStack {
            themedBackground(p, hyperGlassVeil: 0.28)
            HStack(spacing: 10) {
                navButton(p, "chevron.left", "Atrás", enabled: canGoBack) { historyIndex -= 1 }
                navButton(p, "chevron.right", "Adelante", enabled: canGoForward) { historyIndex += 1 }

                searchField(p)

                Spacer(minLength: 12)

                Button(action: { onUndo?() }) {
                    Image(systemName: "arrow.uturn.backward")
                        .font(.system(size: 13, weight: .medium))
                }
                .buttonStyle(.plain)
                .foregroundStyle(p.tx.color)
                .disabled(onUndo == nil)
                .help("Deshacer (Cmd+Z)")
                .keyboardShortcut("z", modifiers: .command)

                appearanceMenu(p)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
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

    // MARK: - Área de contenido y navegación

    @ViewBuilder
    private func contentArea(_ p: ThemePalette) -> some View {
        switch currentSection {
        case .gallery:
            GalleryScreen(
                palette: p, mode: $galleryMode, tileWidth: $galleryTileWidth, selection: $selection)
        default:
            SectionPlaceholder(section: currentSection, palette: p)
        }
    }

    /// Fondo del área de contenido y de la barra superior: color sólido del tema salvo en
    /// HyperGlass (§5), donde el desenfoque NSVisualEffectView asoma a través del velo.
    @ViewBuilder
    private func themedBackground(_ p: ThemePalette, hyperGlassVeil: Double) -> some View {
        if kind == .hyperGlass {
            ZStack {
                HyperGlassBackground()
                p.appBg.color.opacity(hyperGlassVeil)
            }
        } else {
            p.appBg.color
        }
    }

    /// Botones laterales del ratón: 3 = Atrás, 4 = Adelante (verificado, ver cabecera).
    private func handleSideButton(_ buttonNumber: Int) {
        switch buttonNumber {
        case 3 where canGoBack: historyIndex -= 1
        case 4 where canGoForward: historyIndex += 1
        default: break
        }
    }
}

/// Placeholder para secciones que aún no tienen vista propia (§7 las asigna a hitos posteriores).
private struct SectionPlaceholder: View {
    let section: SidebarSection
    let palette: ThemePalette

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: section.systemImage)
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text(section.title)
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)
            if let hint = section.placeholderHint {
                Text(hint)
                    .font(.callout)
                    .foregroundStyle(palette.mu.color)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: 380)
            }
        }
        .padding(24)
    }
}

// MARK: - Soporte HyperGlass y ratón (§7 M3)

/// Glass para el tema HyperGlass (§5/§7). La ventana sigue opaca en este hito; cuando sea
/// translúcida (pase visual de rendimiento, M8) el desenfoque mostrará el escritorio detrás.
/// Mientras tanto degrada con elegancia: vibrancy sutil del material bajo el velo del tema.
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

/// Monitor de tamaño cero siempre montado en el shell (vía `.background`): captura los
/// botones laterales del ratón aunque el foco esté en otra vista. Los monitores locales de
/// NSEvent corren en el main thread, así que mutan el historial @State directamente.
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
                // 3 = Atrás, 4 = Adelante (mapeo verificado; ver cabecera del fichero).
                guard let handler = self?.handler else { return event }
                guard event.buttonNumber == 3 || event.buttonNumber == 4 else { return event }
                handler(event.buttonNumber)
                return nil // se traga: el botón ya quedó consumido por la navegación.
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
