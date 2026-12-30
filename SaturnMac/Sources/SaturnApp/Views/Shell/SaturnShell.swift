import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnRemote

// Shell nativo de macOS: sidebar colapsable con las 9 secciones oficiales, barra superior
// con búsqueda (Cmd+K), indicador/menú de conexión con servidor Saturn, selector de origen
// (Solo local / Local + Servidor / Solo servidor), apariencia, deshacer (Cmd+Z) e historial
// con botones laterales del ratón.

/// Puente de color compartido por todas las vistas del Shell de este módulo.
extension RGB {
    var color: Color { Color(red: r, green: g, blue: b) }
}

struct SaturnShell: View {
    var onUndo: (() -> Void)? = nil

    @StateObject private var appState = SaturnAppState()
    @State private var kind: ThemeKind = SaturnTheme.defaultSelection.kind
    @State private var mode: AppearanceMode = SaturnTheme.defaultSelection.mode
    @State private var history: [SidebarSection] = [.gallery]
    @State private var historyIndex = 0
    @FocusState private var searchFocused: Bool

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
        .background {
            MouseNavigationMonitor(onSideButton: handleSideButton)
                .frame(width: 0, height: 0)
        }
        .preferredColorScheme(mode == .dark ? .dark : .light)
        .sheet(isPresented: $appState.showConnectSheet) {
            RemoteConnectSheet(palette: p, appState: appState)
        }
        .overlay {
            if appState.activeViewerItemID != nil {
                MediaViewerOverlay(palette: p, appState: appState)
                    .transition(.opacity)
            }
        }
        .animation(.easeOut(duration: 0.16), value: appState.activeViewerItemID != nil)
        .task {
            await appState.bootstrap()
        }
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

    private func navigate(to section: SidebarSection) {
        guard section != currentSection else { return }
        if historyIndex < history.count - 1 {
            history.removeSubrange((historyIndex + 1)...)
        }
        history.append(section)
        historyIndex = history.count - 1
    }

    private var sectionSelection: Binding<SidebarSection?> {
        Binding(
            get: { currentSection },
            set: { newValue in
                guard let newValue else { return }
                navigate(to: newValue)
            }
        )
    }

    // MARK: - Barra superior

    private func topBar(_ p: ThemePalette) -> some View {
        ZStack {
            themedBackground(p, hyperGlassVeil: 0.28)
            HStack(spacing: 10) {
                navButton(p, "chevron.left", "Atrás", enabled: canGoBack) { historyIndex -= 1 }
                navButton(p, "chevron.right", "Adelante", enabled: canGoForward) { historyIndex += 1 }

                searchField(p)

                Spacer(minLength: 12)

                serverStatusControl(p)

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

    private func serverStatusControl(_ p: ThemePalette) -> some View {
        Menu {
            if let srv = appState.connectedServer {
                Text("Conectado a \(srv.serverName)")
                Text(srv.baseURL)
                Divider()
            }
            Section("Origen de galería") {
                ForEach(GallerySourceMode.allCases) { option in
                    Button {
                        Task { await appState.setSourceMode(option) }
                    } label: {
                        if appState.sourceMode == option {
                            Label(option.displayName, systemImage: "checkmark")
                        } else {
                            Label(option.displayName, systemImage: option.systemImage)
                        }
                    }
                }
            }
            Divider()
            Button {
                appState.showConnectSheet = true
            } label: {
                Label(
                    appState.connectedServer == nil ? "Conectar a otro Saturn…" : "Cambiar servidor Saturn…",
                    systemImage: "link"
                )
            }
            Button {
                navigate(to: .settings)
            } label: {
                Label("Ajustes de servidor…", systemImage: "gearshape")
            }
            if appState.connectedServer != nil {
                Button(role: .destructive) {
                    Task { await appState.disconnectServer() }
                } label: {
                    Label("Desconectar", systemImage: "wifi.slash")
                }
            }
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(appState.connectedServer != nil ? Color.green : p.mu.color.opacity(0.6))
                    .frame(width: 7, height: 7)
                Text(serverPillTitle)
                    .font(.system(size: 11.5, weight: .semibold))
                    .lineLimit(1)
            }
            .foregroundStyle(p.tx.color)
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Capsule().fill(p.mu.color.opacity(0.15)))
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .help("Estado de conexión con otro servidor Saturn y modo de galería")
    }

    private var serverPillTitle: String {
        if let srv = appState.connectedServer {
            return "\(srv.serverName) · \(appState.sourceMode.shortLabel)"
        }
        return "Local · Conectar"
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

            TextField("Buscar en Saturn", text: $appState.searchText)
                .textFieldStyle(.plain)
                .font(.system(size: 12))
                .focused($searchFocused)
                .onChange(of: appState.searchText) { _, _ in
                    appState.scheduleSearchRefresh()
                }

            if !appState.searchText.isEmpty {
                Button {
                    appState.searchText = ""
                    Task { await appState.refreshGallery() }
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .font(.system(size: 11))
                        .foregroundStyle(p.mu.color)
                }
                .buttonStyle(.plain)
            }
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
                palette: p,
                appState: appState,
                mode: $galleryMode,
                tileWidth: $galleryTileWidth,
                selection: $selection,
                onOpenSettings: { navigate(to: .settings) }
            )
        case .settings:
            SettingsScreen(
                palette: p,
                appState: appState,
                themeKind: $kind,
                appearanceMode: $mode
            )
        default:
            SectionPlaceholder(section: currentSection, palette: p)
        }
    }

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

    private func handleSideButton(_ buttonNumber: Int) {
        switch buttonNumber {
        case 3 where canGoBack: historyIndex -= 1
        case 4 where canGoForward: historyIndex += 1
        default: break
        }
    }
}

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

// MARK: - Soporte HyperGlass y ratón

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

    func dismantleNSView(_ nsView: NSView, coordinator: Coordinator) {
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
