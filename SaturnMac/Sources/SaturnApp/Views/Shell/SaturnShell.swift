import AppKit
import ImageIO
import SwiftUI
import UniformTypeIdentifiers
import SaturnCore
import SaturnDesign
import SaturnMedia
import SaturnStorage

// Shell principal 1:1 con Saturn Windows (`index.html` + `app.css` + `css/themes.css`):
//  - Arquitectura fiel de 3 columnas (`.col-side` | `.col-mid` | `.col-right`):
//    • En Aurora, Vaporwave, Neumorphism y Horror Neo: sidebar flotante `.glass`, barra
//      superior flotante `.glass`, área central DIRECTAMENTE sobre el fondo maestro (sin caja
//      opaca cubriendo la malla/rejilla/relieve) y panel derecho con tarjetas `.glass` flotantes.
//    • En HyperGlass (`rf-glass` / rustyfiles): hoja de cristal continua de borde a borde
//      (`padding = 0`, `gap = 0`, divisores arquitectónicos de 1 px), transparencia real del
//      escritorio (`NSVisualEffectView`), refracción perimetral -135° y lentes elevadas `ApplyLens`.

extension RGB {
    var color: Color { Color(red: r, green: g, blue: b) }
}

struct SaturnShell: View {
    var onUndo: (() -> Void)? = nil

    @StateObject private var store = CatalogStore()

    @AppStorage("saturn.theme.kind") private var storedKind: String = SaturnTheme.defaultSelection.kind.rawValue
    @AppStorage("saturn.theme.mode") private var storedMode: String = SaturnTheme.defaultSelection.mode.rawValue
    @AppStorage("saturn.hg.frost") private var hgFrost: Double = 0.25
    @AppStorage("saturn.hg.tint") private var hgTint: Double = 0.16
    @AppStorage("saturn.hg.refract") private var hgRefract: Double = 0.75
    @AppStorage("saturn.hg.veil") private var hgVeil: Double = 0.14
    @AppStorage("saturn.hg.liveDesktop") private var hgLiveDesktop: Bool = true

    @State private var isSidebarCollapsed = false
    @State private var isRightPanelVisible = false
    @State private var isAppearancePopoverPresented = false
    @State private var isShortcutsPresented = false
    @State private var pendingEnhanceURL: URL?
    @State private var pendingEnhanceFileId: Int?
    @State private var snapshotStarted = false

    @State private var history: [SidebarSection] = [.gallery]
    @State private var historyIndex = 0
    @State private var searchText = ""
    @FocusState private var searchFocused: Bool

    @State private var galleryMode: GalleryGridMode = .masonry
    @State private var galleryTileWidth: CGFloat = GalleryTilePreset.m.targetWidth
    @State private var selection: [String] = []

    @State private var viewerItems: [ViewerItemDetail] = []
    @State private var viewerInitialIndex: Int = 0
    @State private var isViewerPresented = false

    private var kindBinding: Binding<ThemeKind> {
        Binding(
            get: { ThemeKind(rawValue: storedKind) ?? SaturnTheme.defaultSelection.kind },
            set: { storedKind = $0.rawValue }
        )
    }

    private var modeBinding: Binding<AppearanceMode> {
        Binding(
            get: { AppearanceMode(rawValue: storedMode) ?? SaturnTheme.defaultSelection.mode },
            set: { storedMode = $0.rawValue }
        )
    }

    private var hgTuningBinding: Binding<HyperGlassTuning> {
        Binding(
            get: {
                HyperGlassTuning(
                    frost: hgFrost, tint: hgTint, refract: hgRefract,
                    veil: hgVeil, liveDesktop: hgLiveDesktop)
            },
            set: {
                hgFrost = $0.frost
                hgTint = $0.tint
                hgRefract = $0.refract
                hgVeil = $0.veil
                hgLiveDesktop = $0.liveDesktop
            }
        )
    }

    private var kind: ThemeKind { kindBinding.wrappedValue }
    private var mode: AppearanceMode { modeBinding.wrappedValue }
    private var palette: ThemePalette { ThemeSelection(kind: kind, mode: mode).palette }
    private var spec: SaturnThemeSpec {
        SaturnThemeSpec(kind: kind, mode: mode, palette: palette, hgTuning: hgTuningBinding.wrappedValue)
    }
    private var currentSection: SidebarSection { history[historyIndex] }
    private var canGoBack: Bool { historyIndex > 0 }
    private var canGoForward: Bool { historyIndex < history.count - 1 }
    private var undoEnabled: Bool { onUndo != nil || store.canUndo }

    var body: some View {
        let s = spec
        let p = s.palette

        ZStack {
            SaturnWindowBackground(spec: s)

            // Arquitectura compacta de 3 zonas de Saturn Windows (.col-side | .col-mid | .col-right)
            HStack(spacing: s.outerGap) {
                sidebarPanel(s)
                    .frame(width: isSidebarCollapsed ? 56 : 210)
                    .padding(.bottom, s.outerPadding)

                VStack(spacing: s.isHyperGlass ? 0 : 8) {
                    topBar(s)
                    contentArea(s)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(s.isHyperGlass ? s.hgContentFill : Color.clear)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)

                if isRightPanelVisible {
                    rightContextualPanel(s)
                        .frame(width: 280)
                        .padding(.bottom, s.outerPadding)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }
            }
            // Ignoramos la safe-area superior de `.hiddenTitleBar` para controlar el margen
            // exacto bajo los semáforos sin duplicar 30 pt + 32 pt de franja vacía.
            .padding(.top, s.isHyperGlass ? 0 : 30)
            .padding(.horizontal, s.outerPadding)
            .ignoresSafeArea(.container, edges: .top)
            .animation(.snappy(duration: 0.22), value: isSidebarCollapsed)
            .animation(.snappy(duration: 0.22), value: isRightPanelVisible)

            if s.isHyperGlass {
                HyperGlassPerimeterRefraction(spec: s)
                    .zIndex(5)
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
                    remotePhotoLoader: { url in
                        await store.loadRemoteImage(from: url)
                    },
                    remoteVideoPreparer: { url in
                        await store.prepareRemoteVideo(for: url)
                    },
                    remoteVideoSourceResolver: { fileId in
                        await store.resolveRemoteVideoSource(fileId: fileId)
                    },
                    onToggleFavorite: { detail in
                        if let fileId = detail.fileId {
                            if store.isRemoteMode {
                                store.setRemoteFavorite(fileIds: [fileId], favorite: detail.favorite)
                            } else {
                                store.setFavorite(fileId: fileId, favorite: detail.favorite)
                            }
                        }
                    },
                    onMoveToTrash: { detail in
                        if let fileId = detail.fileId {
                            if store.isRemoteMode {
                                store.moveRemoteToTrash(fileIds: [fileId])
                            } else {
                                store.moveToTrash(fileIds: [fileId])
                            }
                        }
                        removeFromViewer(detail)
                    },
                    onUpdateTematica: { detail, tematica in
                        if let fileId = detail.fileId, !store.isRemoteMode {
                            store.updateTematica(fileId: fileId, tematica: tematica)
                        }
                    },
                    onAddManualFace: { detail, box in
                        if let fileId = detail.fileId, !store.isRemoteMode {
                            store.addManualFace(fileId: fileId, box: box)
                        }
                    },
                    onSendToEnhance: { detail in
                        if let url = detail.url, url.isFileURL {
                            pendingEnhanceURL = url
                            pendingEnhanceFileId = detail.fileId
                            navigateTo(.enhanceAI)
                        } else if store.isRemoteMode, let remoteURL = detail.url {
                            // Foto de la biblioteca remota: el visor pasa su URL http y el
                            // fileId; EnhanceView carga la vista previa por HTTP y envía el
                            // trabajo SeedVR2 al servidor sin pasos intermedios.
                            pendingEnhanceURL = remoteURL
                            pendingEnhanceFileId = detail.fileId
                            navigateTo(.enhanceAI)
                        } else if let path = detail.path, FileManager.default.fileExists(atPath: path) {
                            pendingEnhanceURL = URL(fileURLWithPath: path)
                            pendingEnhanceFileId = detail.fileId
                            navigateTo(.enhanceAI)
                        }
                    },
                    onClose: {
                        isViewerPresented = false
                        viewerItems = []
                    }
                )
                .transition(.opacity)
                .zIndex(10)
            }

            if let job = store.activeJobProgress {
                CollapsibleProgressStrip(
                    job: job,
                    spec: s,
                    onCancel: { store.cancelActiveBackgroundJob() }
                )
                .zIndex(15)
            }

            if let toast = store.toastMessage {
                VStack {
                    Spacer()
                    HStack(spacing: 8) {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(s.greenDot)
                        Text(toast)
                            .font(s.bodyFont(size: 12.5, weight: .medium))
                            .foregroundStyle(p.tx.color)
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 10)
                    .saturnPanel(s, radius: s.innerCardRadius)
                    .padding(.bottom, 18)
                }
                .allowsHitTesting(false)
                .transition(.move(edge: .bottom).combined(with: .opacity))
                .zIndex(20)
            }
        }
        .animation(.snappy(duration: 0.2), value: store.toastMessage)
        .background {
            WindowGlassConfigurator(
                isHyperGlass: s.isHyperGlass,
                liveDesktop: s.hgTuning.liveDesktop,
                isDark: s.isDark,
                appBg: p.appBg
            )
            .frame(width: 0, height: 0)
            MouseNavigationMonitor(onSideButton: handleSideButton)
                .frame(width: 0, height: 0)
        }
        .tint(p.acc1.color)
        .preferredColorScheme(mode == .dark ? .dark : .light)
        .onReceive(NotificationCenter.default.publisher(for: .saturnAbrirArchivoVisor)) { _ in
            openLocalMediaPanel()
        }
        .onAppear {
            // Evitar que macOS dibuje el aro de foco sobre el buscador al abrir la app.
            DispatchQueue.main.async {
                searchFocused = false
                NSApp.keyWindow?.makeFirstResponder(nil)
            }
            if !snapshotStarted, let dir = ProcessInfo.processInfo.environment["SATURN_SNAPSHOT_DIR"], !dir.isEmpty {
                snapshotStarted = true
                Task { @MainActor in
                    await runThemeSnapshotSuite(outputDir: dir)
                }
            }
        }
    }

    /// Modo de autocaptura visual nativa (`SATURN_SNAPSHOT_DIR`): fotografía los 5 temas
    /// desde el propio `NSWindow.contentView` (sin permisos externos) para auditoría 1:1.
    @MainActor
    private func runThemeSnapshotSuite(outputDir: String) async {
        let fm = FileManager.default
        try? fm.createDirectory(atPath: outputDir, withIntermediateDirectories: true)
        let jobs: [(String, ThemeKind, AppearanceMode, SidebarSection, Bool)] = [
            ("mac_aurora_oscuro", .aurora, .dark, .gallery, true),
            ("mac_aurora_claro", .aurora, .light, .gallery, true),
            ("mac_vaporwave_oscuro", .vaporwave, .dark, .gallery, true),
            ("mac_neu_oscuro", .neumorphism, .dark, .gallery, true),
            ("mac_neu_claro", .neumorphism, .light, .gallery, true),
            ("mac_hneu_oscuro", .horrorNeo, .dark, .gallery, true),
            ("mac_hneu_claro", .horrorNeo, .light, .gallery, true),
            ("mac_hyperglass_oscuro_live", .hyperGlass, .dark, .gallery, true),
            ("mac_hyperglass_claro_live", .hyperGlass, .light, .gallery, true),
            ("mac_hyperglass_ajustes", .hyperGlass, .dark, .settings, false),
        ]
        try? await Task.sleep(nanoseconds: 800_000_000)
        for (name, th, md, sec, rightOpen) in jobs {
            storedKind = th.rawValue
            storedMode = md.rawValue
            isRightPanelVisible = rightOpen
            history = [sec]
            historyIndex = 0
            try? await Task.sleep(nanoseconds: 550_000_000)
            if let window = NSApp.windows.first(where: { $0.isVisible }),
               let contentView = window.contentView {
                contentView.layoutSubtreeIfNeeded()
                let bounds = contentView.bounds
                if let rep = contentView.bitmapImageRepForCachingDisplay(in: bounds) {
                    contentView.cacheDisplay(in: bounds, to: rep)
                    if let png = rep.representation(using: .png, properties: [:]) {
                        let url = URL(fileURLWithPath: outputDir).appendingPathComponent("\(name).png")
                        try? png.write(to: url)
                    }
                }
            }
        }
        // Restaurar Aurora oscuro o dejar HyperGlass según preferencia y salir limpio
        NSApp.terminate(nil)
    }

    // MARK: - Sidebar `.col-side` fiel a Saturn Windows

    private func sidebarPanel(_ s: SaturnThemeSpec) -> some View {
        VStack(alignment: isSidebarCollapsed ? .center : .leading, spacing: 8) {
            // Cabecera `.side-head`: al colapsar centramos el orbe (clic para expandir) sin apretarlo
            if isSidebarCollapsed {
                Button(action: { isSidebarCollapsed = false }) {
                    SaturnOrbView(spec: s, size: 20)
                        .frame(width: 38, height: 34)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Expandir barra lateral")
                .padding(.top, s.isHyperGlass ? 30 : 2)
            } else {
                HStack(spacing: 8) {
                    SaturnOrbView(spec: s, size: 20)
                    Text(s.isVaporwave ? "SATURN" : "Saturn")
                        .font(s.displayFont(size: s.isHorror ? 20 : 16, weight: .bold))
                        .foregroundStyle(s.palette.tx.color)
                        .shadow(
                            color: s.isVaporwave
                                ? s.palette.acc1.color.opacity(s.isDark ? 0.55 : 0.22)
                                : ((s.isHyperGlass && s.isDark) ? .black.opacity(0.45) : .clear),
                            radius: s.isVaporwave ? 8 : 2,
                            y: s.isHyperGlass ? 1 : 0
                        )
                    Spacer(minLength: 4)
                    Button(action: { isSidebarCollapsed = true }) {
                        Image(systemName: "chevron.left")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(s.palette.mu.color)
                            .frame(width: 24, height: 24)
                            .contentShape(Circle())
                    }
                    .buttonStyle(.plain)
                    .help("Colapsar barra lateral")
                }
                .padding(.horizontal, 8)
                .padding(.top, s.isHyperGlass ? 30 : 2)
            }

            // 9 secciones oficiales con contadores
            ScrollView(.vertical, showsIndicators: false) {
                VStack(spacing: 2) {
                    ForEach(SidebarSection.allCases) { section in
                        sidebarNavItem(section, spec: s)
                    }
                }
                .padding(.vertical, 2)
            }

            Spacer(minLength: 4)

            // Bloque inferior `.user`: Biblioteca local
            if !isSidebarCollapsed {
                HStack(spacing: 10) {
                    Image(systemName: "cylinder.split.1x2")
                        .font(.system(size: 15))
                        .foregroundStyle(s.palette.mu.color)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(store.isRemoteMode ? store.remoteServerDisplayName : "Biblioteca local")
                            .font(s.bodyFont(size: 12, weight: .semibold))
                            .foregroundStyle(s.palette.tx.color)
                        Text(
                            store.isRemoteMode
                                ? "\(store.remoteTotalCount) medios remotos"
                                : (store.hasRealLibrary
                                    ? "\(max(0, store.facets.active - store.facets.videos)) fotos · \(store.facets.videos) vídeos"
                                    : "Modo demo 50.000")
                        )
                        .font(s.bodyFont(size: 10))
                        .monospacedDigit()
                        .foregroundStyle(s.palette.mu.color)
                        .lineLimit(1)
                    }
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .background {
                    if s.isNeumorphic {
                        SaturnInsetSurface(spec: s, radius: 14)
                    } else if s.isHyperGlass {
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .fill(s.isDark ? Color.white.opacity(0.04) : Color.white.opacity(0.42))
                            .overlay(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .stroke(s.dividerColor, lineWidth: 1)
                            )
                    } else {
                        RoundedRectangle(cornerRadius: s.isVaporwave ? 4 : 14, style: .continuous)
                            .fill(s.surfaceSoft)
                            .overlay(
                                RoundedRectangle(cornerRadius: s.isVaporwave ? 4 : 14, style: .continuous)
                                    .stroke(s.borderColor.opacity(0.7), lineWidth: 1)
                            )
                    }
                }
            } else {
                Button(action: { isSidebarCollapsed = false }) {
                    Image(systemName: "chevron.right")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(s.palette.mu.color)
                        .frame(width: 34, height: 30)
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .help("Expandir barra lateral")
            }
        }
        .padding(.horizontal, isSidebarCollapsed ? 6 : 10)
        .padding(.vertical, 10)
        .frame(maxHeight: .infinity)
        .background {
            if s.isHyperGlass {
                s.hgSideFill
            }
        }
        .modifier(ConditionalPanelModifier(enabled: !s.isHyperGlass, spec: s))
        .overlay(alignment: .trailing) {
            if s.isHyperGlass {
                Rectangle().fill(s.dividerColor).frame(width: 1)
            }
        }
    }

    private func sidebarNavItem(_ section: SidebarSection, spec s: SaturnThemeSpec) -> some View {
        let isActive = currentSection == section
        let countText = navCount(for: section)
        let label = s.isVaporwave ? section.title.uppercased() : section.title
        let navRadius: CGFloat = s.isVaporwave ? 4 : (s.isNeumorphic || s.isHyperGlass ? 999 : 12)

        return Button(action: { navigateTo(section) }) {
            HStack(spacing: 10) {
                Image(systemName: section.systemImage)
                    .font(.system(size: 14, weight: isActive ? .semibold : .regular))
                    .foregroundStyle(
                        isActive
                            ? (s.isHyperGlass || s.isNeumorphic || s.isVaporwave ? s.palette.acc1.color : s.palette.tx.color)
                            : s.palette.mu.color
                    )
                    .frame(width: 20)

                if !isSidebarCollapsed {
                    Text(label)
                        .font(s.bodyFont(size: s.isVaporwave ? 11.5 : 13, weight: isActive ? .semibold : .medium))
                        .tracking(s.isVaporwave ? 1.5 : 0)
                        .foregroundStyle(navTextColor(isActive: isActive, spec: s))
                        .shadow(
                            color: (isActive && (s.isHorror || s.isVaporwave) && s.isDark)
                                ? s.palette.acc1.color.opacity(0.45)
                                : ((s.isHyperGlass && s.isDark) ? .black.opacity(0.42) : .clear),
                            radius: (s.isHyperGlass && s.isDark) ? 2 : 6,
                            y: (s.isHyperGlass && s.isDark) ? 1 : 0)
                        .lineLimit(1)

                    Spacer(minLength: 4)

                    if let countText {
                        Text(countText)
                            .font(s.bodyFont(size: 10.5, weight: section == .duplicates ? .bold : .medium))
                            .monospacedDigit()
                            .foregroundStyle(section == .duplicates ? s.palette.accInk.color : s.palette.mu.color)
                            .padding(.horizontal, section == .duplicates ? 6.5 : 0)
                            .padding(.vertical, section == .duplicates ? 2 : 0)
                            .background {
                                if section == .duplicates {
                                    Capsule().fill(s.palette.acc1.color)
                                }
                            }
                    }
                }
            }
            .padding(.horizontal, isSidebarCollapsed ? 8 : 12)
            .padding(.vertical, 8.5)
            .frame(maxWidth: .infinity, alignment: isSidebarCollapsed ? .center : .leading)
            .background {
                let shape = RoundedRectangle(cornerRadius: navRadius, style: .continuous)
                if isActive {
                    if s.isHyperGlass {
                        // Lente de cristal claro elevado (`ApplyLens` de `themes.css`)
                        SaturnHyperGlassLens(spec: s, radius: 999)
                    } else if s.isNeumorphic {
                        // Tallado cóncavo real (`nav a.on` en Neu y Horror Neo)
                        SaturnInsetSurface(spec: s, radius: 999)
                    } else if s.isVaporwave {
                        shape.fill(s.palette.acc1.color.opacity(s.isDark ? 0.14 : 0.12))
                            .overlay(shape.stroke(s.palette.acc1.color.opacity(0.55), lineWidth: 1))
                            .shadow(color: s.palette.acc1.color.opacity(s.isDark ? 0.35 : 0.22), radius: 8)
                    } else {
                        // Aurora `.pill1 → .pill2`
                        shape.fill(
                            LinearGradient(
                                colors: s.isDark
                                    ? [Color.white.opacity(0.14), s.palette.acc1.color.opacity(0.22)]
                                    : [Color.white, Color(red: 241/255, green: 234/255, blue: 251/255)],
                                startPoint: .topLeading, endPoint: .bottomTrailing
                            )
                        )
                        .overlay(shape.stroke(s.borderColor.opacity(0.8), lineWidth: 1))
                        .shadow(color: Color.black.opacity(s.isDark ? 0.18 : 0.06), radius: 6, y: 2)
                    }
                }
            }
            .contentShape(RoundedRectangle(cornerRadius: navRadius, style: .continuous))
        }
        .buttonStyle(.plain)
        .help(section.title)
    }

    private func navTextColor(isActive: Bool, spec s: SaturnThemeSpec) -> Color {
        guard isActive else { return s.palette.tx.color }
        if s.isHyperGlass {
            return s.isDark ? .white : Color(red: 17/255, green: 18/255, blue: 22/255)
        }
        if s.isNeumorphic {
            return s.palette.acc1.color
        }
        if s.isVaporwave {
            return s.isDark ? Color(red: 1, green: 217/255, blue: 242/255) : Color(red: 160/255, green: 37/255, blue: 112/255)
        }
        return s.palette.tx.color
    }

    private func navCount(for section: SidebarSection) -> String? {
        switch section {
        case .gallery:
            if store.isRemoteMode { return "\(store.remoteTotalCount)" }
            return store.hasRealLibrary ? "\(store.facets.active)" : "50k"
        case .albums:
            let n = store.isRemoteMode ? store.remoteAlbums.count : store.albums.count
            return n == 0 ? nil : "\(n)"
        case .people:
            let n = store.isRemoteMode ? store.remotePersons.count : store.persons.count
            return n == 0 ? nil : "\(n)"
        case .duplicates:
            guard let dup = store.lastDedupReport, dup.totalGroupCount > 0 else { return nil }
            return "\(dup.totalGroupCount)"
        case .folders: return store.linkedFolders.isEmpty ? nil : "\(store.linkedFolders.count)"
        case .trash: return store.trashedFiles.isEmpty ? nil : "\(store.trashedFiles.count)"
        default: return nil
        }
    }

    private func navigateTo(_ section: SidebarSection) {
        guard section != currentSection else { return }
        if historyIndex < history.count - 1 {
            history.removeSubrange((historyIndex + 1)...)
        }
        history.append(section)
        historyIndex = history.count - 1
    }

    // MARK: - Barra superior `.topbar` fiel a Saturn Windows

    private func topBar(_ s: SaturnThemeSpec) -> some View {
        HStack(spacing: 10) {
            SaturnIconButton(systemImage: "chevron.left", help: "Atrás", spec: s, isEnabled: canGoBack) {
                historyIndex -= 1
            }
            SaturnIconButton(systemImage: "chevron.right", help: "Adelante", spec: s, isEnabled: canGoForward) {
                historyIndex += 1
            }

            // `.search`: cóncavo en Neu/Horror, 10 px en HyperGlass, 4 px en Vaporwave, pill en Aurora
            HStack(spacing: 8) {
                Button(action: { searchFocused = true }) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 13))
                        .foregroundStyle(s.palette.mu.color)
                }
                .buttonStyle(.plain)
                .keyboardShortcut("k", modifiers: .command)

                TextField("Buscar por nombre, temática, persona…", text: $searchText)
                    .textFieldStyle(.plain)
                    .font(s.bodyFont(size: 13))
                    .foregroundStyle(s.palette.tx.color)
                    .focused($searchFocused)

                Text(s.isVaporwave ? "GLOBAL" : "Global")
                    .font(s.bodyFont(size: 10, weight: .semibold))
                    .tracking(s.isVaporwave ? 1.2 : 0)
                    .foregroundStyle(s.palette.mu.color)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(s.palette.mu.color.opacity(0.14)))

                Text("⌘K")
                    .font(s.bodyFont(size: 10.5, weight: .medium))
                    .foregroundStyle(s.palette.mu.color)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(
                        RoundedRectangle(cornerRadius: 5)
                            .fill(s.palette.mu.color.opacity(0.12))
                            .overlay(RoundedRectangle(cornerRadius: 5).stroke(s.borderColor.opacity(0.7), lineWidth: 1))
                    )
            }
            .padding(.horizontal, 14)
            .frame(height: s.isHyperGlass ? 36 : 40)
            .frame(maxWidth: .infinity)
            .background {
                if s.isNeumorphic {
                    SaturnInsetSurface(
                        spec: s,
                        radius: s.searchRadius,
                        ringColor: searchFocused ? s.palette.acc1.color : nil
                    )
                } else {
                    let shape = RoundedRectangle(cornerRadius: s.searchRadius, style: .continuous)
                    shape
                        .fill(s.isHyperGlass ? (s.isDark ? Color.white.opacity(0.055) : Color.white.opacity(0.58)) : s.surfaceSoft)
                        .overlay(
                            shape.stroke(
                                searchFocused ? s.palette.acc1.color : s.borderColor,
                                lineWidth: searchFocused ? 1.5 : 1
                            )
                        )
                }
            }

            // Pill `● Local` o `● Remoto: <PC>` (`#pillLocal`)
            Button(action: { navigateTo(.settings) }) {
                HStack(spacing: 6) {
                    Circle()
                        .fill(s.greenDot)
                        .frame(width: 6.5, height: 6.5)
                        .shadow(color: s.greenDot.opacity(0.75), radius: 4)
                    Text(
                        store.isRemoteMode
                            ? (s.isVaporwave ? "REMOTO: \(store.remoteServerDisplayName.uppercased())" : "Remoto: \(store.remoteServerDisplayName)")
                            : (s.isVaporwave ? "LOCAL" : "Local")
                    )
                        .font(s.bodyFont(size: 11, weight: .semibold))
                        .tracking(s.isVaporwave ? 1.2 : 0)
                        .foregroundStyle(s.palette.tx.color)
                        .lineLimit(1)
                }
                .padding(.horizontal, 11)
                .frame(height: 34)
                .background {
                    let shape = RoundedRectangle(cornerRadius: s.controlRadius, style: .continuous)
                    if s.isNeumorphic {
                        shape.fill(s.surfaceSoft)
                            .shadow(color: s.shadowDark, radius: 5, x: 3.5, y: 3.5)
                            .shadow(color: s.shadowLight, radius: 5, x: -3.5, y: -3.5)
                    } else {
                        shape.fill(s.surfaceSoft)
                            .overlay(shape.stroke(store.isRemoteMode ? s.greenDot.opacity(0.55) : s.borderColor, lineWidth: 1))
                    }
                }
                .contentShape(RoundedRectangle(cornerRadius: s.controlRadius, style: .continuous))
            }
            .buttonStyle(.plain)
            .help(store.isRemoteMode ? "Conectado a \(store.remoteServerURL) — pulsa para gestionar o desconectar" : "Servicio 100 % local — pulsa para conectar a una biblioteca remota o externa")

            SaturnIconButton(systemImage: "keyboard", help: "Atajos de teclado", spec: s, isActive: isShortcutsPresented) {
                isShortcutsPresented = true
            }
            .sheet(isPresented: $isShortcutsPresented) {
                shortcutsSheet(s)
            }

            // Popover consolidado de Apariencia (`#ddApariencia`: 5 swatches + botón único Claro/Oscuro)
            SaturnIconButton(
                systemImage: "paintpalette",
                help: "Apariencia: tema y modo",
                spec: s,
                isActive: isAppearancePopoverPresented
            ) {
                isAppearancePopoverPresented.toggle()
            }
            .popover(isPresented: $isAppearancePopoverPresented, arrowEdge: .bottom) {
                appearancePopover(s)
            }

            SaturnIconButton(
                systemImage: "arrow.uturn.backward",
                help: "Deshacer (Cmd+Z)",
                spec: s,
                isEnabled: undoEnabled
            ) {
                if let onUndo { onUndo() } else { store.performUndo() }
            }
            .keyboardShortcut("z", modifiers: .command)

            SaturnIconButton(
                systemImage: "sidebar.right",
                help: isRightPanelVisible ? "Ocultar panel derecho" : "Mostrar panel derecho",
                spec: s,
                isActive: isRightPanelVisible
            ) {
                isRightPanelVisible.toggle()
            }
        }
        .padding(.horizontal, s.isHyperGlass ? 14 : 10)
        .padding(.top, s.isHyperGlass ? 26 : 6)
        .padding(.bottom, 6)
        .frame(minHeight: s.isHyperGlass ? 48 : 46)
        .background {
            if s.isHyperGlass {
                s.hgBarFill
            }
        }
        .modifier(ConditionalPanelModifier(enabled: !s.isHyperGlass, spec: s))
        .overlay(alignment: .bottom) {
            if s.isHyperGlass {
                Rectangle().fill(s.dividerColor).frame(height: 1)
            }
        }
    }

    /// Popover `#popApariencia` fiel a `css/apariencia.css`: 5 swatches en gradiente + modo único.
    private func appearancePopover(_ s: SaturnThemeSpec) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("TEMA")
                .font(s.bodyFont(size: 10, weight: .bold))
                .tracking(1.2)
                .foregroundStyle(s.palette.mu.color)

            VStack(spacing: 3) {
                ForEach(ThemeKind.allCases, id: \.self) { option in
                    let previewSpec = SaturnThemeSpec(
                        kind: option, mode: mode, palette: SaturnTheme.palette(kind: option, mode: mode))
                    let isOn = option == kind
                    Button(action: { kindBinding.wrappedValue = option }) {
                        HStack(spacing: 10) {
                            Circle()
                                .fill(previewSpec.swatchGradient)
                                .frame(width: 18, height: 18)
                                .overlay(Circle().stroke(Color.white.opacity(0.45), lineWidth: 1))
                            Text(option.displayName)
                                .font(s.bodyFont(size: 13, weight: isOn ? .semibold : .regular))
                                .foregroundStyle(isOn ? s.palette.acc1.color : s.palette.tx.color)
                            Spacer()
                            if isOn {
                                Image(systemName: "checkmark")
                                    .font(.system(size: 11, weight: .bold))
                                    .foregroundStyle(s.palette.acc1.color)
                            }
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(
                            RoundedRectangle(cornerRadius: 9, style: .continuous)
                                .fill(isOn ? s.palette.acc1.color.opacity(0.14) : Color.clear)
                                .overlay(
                                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                                        .stroke(isOn ? s.palette.acc1.color.opacity(0.6) : .clear, lineWidth: 1.2)
                                )
                        )
                        .contentShape(RoundedRectangle(cornerRadius: 9, style: .continuous))
                    }
                    .buttonStyle(.plain)
                }
            }

            Divider().overlay(s.dividerColor)

            Text("MODO")
                .font(s.bodyFont(size: 10, weight: .bold))
                .tracking(1.2)
                .foregroundStyle(s.palette.mu.color)

            SaturnChipButton(
                title: mode == .dark ? "Oscuro · Cambiar a claro" : "Claro · Cambiar a oscuro",
                systemImage: mode == .dark ? "moon.fill" : "sun.max.fill",
                isActive: true,
                spec: s
            ) {
                modeBinding.wrappedValue = (mode == .dark) ? .light : .dark
            }

            if s.isHyperGlass {
                Divider().overlay(s.dividerColor)
                Text("CRISTAL EN VIVO")
                    .font(s.bodyFont(size: 10, weight: .bold))
                    .tracking(1.2)
                    .foregroundStyle(s.palette.mu.color)
                quickHGSlider("Escarcha", value: $hgFrost, spec: s)
                quickHGSlider("Tinte", value: $hgTint, spec: s)
                quickHGSlider("Velo", value: $hgVeil, spec: s)
                quickHGSlider("Refracción", value: $hgRefract, spec: s)
            }
        }
        .padding(14)
        .frame(width: 244)
        .background(s.palette.appBg.color)
    }

    private func quickHGSlider(_ label: String, value: Binding<Double>, spec s: SaturnThemeSpec) -> some View {
        let cg = Binding<CGFloat>(
            get: { CGFloat(value.wrappedValue) },
            set: { value.wrappedValue = Double($0) }
        )
        return VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(label)
                    .font(s.bodyFont(size: 11, weight: .medium))
                    .foregroundStyle(s.palette.tx.color)
                Spacer()
                Text("\(Int((value.wrappedValue * 100).rounded())) %")
                    .font(.system(size: 10.5, design: .monospaced))
                    .foregroundStyle(s.palette.mu.color)
            }
            SaturnThemedSlider(value: cg, range: 0...1, spec: s)
        }
    }

    // MARK: - Panel derecho contextual (`.col-right` fiel a `01-galeria.png`)

    private func rightContextualPanel(_ s: SaturnThemeSpec) -> some View {
        ScrollView(.vertical, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 14) {
                // Tarjeta 1: Etiquetas / Resumen
                VStack(alignment: .leading, spacing: 10) {
                    Text(s.isHorror || s.isVaporwave ? "RESUMEN" : "Resumen")
                        .font(s.bodyFont(size: s.isHorror ? 10 : 12.5, weight: .semibold))
                        .tracking(s.isHorror || s.isVaporwave ? 1.8 : 0)
                        .foregroundStyle(s.palette.mu.color)

                    HStack(alignment: .firstTextBaseline) {
                        Text("\(store.hasRealLibrary ? store.facets.active : 50_000)")
                            .font(s.displayFont(size: 22))
                            .monospacedDigit()
                            .foregroundStyle(s.palette.tx.color)
                        Text(store.hasRealLibrary ? "elementos" : "ítems demo")
                            .font(s.bodyFont(size: 11.5))
                            .foregroundStyle(s.palette.mu.color)
                        Spacer()
                    }

                    HStack(spacing: 0) {
                        // Tercios iguales con contenido a la izquierda: ritmo uniforme y
                        // coherente con el encabezado de la tarjeta (sin Spacers sueltos).
                        Label("\(store.facets.favorites)", systemImage: "heart.fill")
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Label("\(store.facets.videos)", systemImage: "film")
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Label("\(store.linkedFolders.count)", systemImage: "folder")
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .font(s.bodyFont(size: 11))
                    .monospacedDigit()
                    .foregroundStyle(s.palette.mu.color)
                }
                .padding(15)
                .frame(maxWidth: .infinity, alignment: .leading)
                .saturnPanel(s, radius: s.innerCardRadius)

                // Tarjeta 2: Categorías (con barras de progreso fieles a `01-galeria.png`)
                VStack(alignment: .leading, spacing: 10) {
                    Text(s.isHorror || s.isVaporwave ? "CATEGORÍAS" : "Categorías")
                        .font(s.bodyFont(size: s.isHorror ? 10 : 12.5, weight: .semibold))
                        .tracking(s.isHorror || s.isVaporwave ? 1.8 : 0)
                        .foregroundStyle(s.palette.mu.color)

                    if store.reportSnapshot.categoryBreakdown.isEmpty {
                        Text("Se rellenan al analizar la biblioteca con Apple Vision IA.")
                            .font(s.bodyFont(size: 11.5))
                            .foregroundStyle(s.palette.mu.color)
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        let maxCount = max(1, store.reportSnapshot.categoryBreakdown.map(\.count).max() ?? 1)
                        VStack(spacing: 8) {
                            ForEach(store.reportSnapshot.categoryBreakdown.prefix(8), id: \.category) { entry in
                                HStack(spacing: 8) {
                                    Text(entry.category)
                                        .font(s.bodyFont(size: 11.5, weight: .medium))
                                        .foregroundStyle(s.palette.tx.color)
                                        .lineLimit(1)
                                        .frame(width: 82, alignment: .leading)
                                    GeometryReader { geo in
                                        let ratio = CGFloat(entry.count) / CGFloat(maxCount)
                                        ZStack(alignment: .leading) {
                                            if s.isNeumorphic {
                                                SaturnInsetSurface(spec: s, radius: 999)
                                            } else {
                                                Capsule().fill(s.palette.mu.color.opacity(0.18))
                                            }
                                            Capsule()
                                                .fill(
                                                    LinearGradient(
                                                        colors: s.barGradientColors,
                                                        startPoint: .leading, endPoint: .trailing
                                                    )
                                                )
                                                .frame(width: max(6, geo.size.width * ratio))
                                        }
                                    }
                                    .frame(height: 8)
                                    Text("\(entry.count)")
                                        .font(s.bodyFont(size: 11))
                                        .monospacedDigit()
                                        .foregroundStyle(s.palette.mu.color)
                                        .frame(width: 34, alignment: .trailing)
                                }
                            }
                        }
                    }
                }
                .padding(15)
                .frame(maxWidth: .infinity, alignment: .leading)
                .saturnPanel(s, radius: s.innerCardRadius)

                // Tarjeta 3: Consejo / Acciones rápidas
                VStack(alignment: .leading, spacing: 8) {
                    Text(s.isHorror || s.isVaporwave ? "CONSEJO" : "Consejo")
                        .font(s.bodyFont(size: s.isHorror ? 10 : 12.5, weight: .semibold))
                        .tracking(s.isHorror || s.isVaporwave ? 1.8 : 0)
                        .foregroundStyle(s.palette.mu.color)

                    Text("Haz clic en una foto para ver el detalle o selecciona varias para acciones por lotes; todo es reversible con ⌘Z.")
                        .font(s.bodyFont(size: 11.5))
                        .foregroundStyle(s.palette.mu.color)
                        .fixedSize(horizontal: false, vertical: true)

                    Divider().overlay(s.dividerColor)

                    quickActionRow("Vincular carpeta", icon: "folder.badge.plus", spec: s) { navigateTo(.folders) }
                    quickActionRow("Buscar duplicados", icon: "doc.on.doc", spec: s) { navigateTo(.duplicates) }
                    quickActionRow("Analizar con Vision IA", icon: "sparkles", spec: s) { store.runLibraryAIAnalysis() }
                }
                .padding(15)
                .frame(maxWidth: .infinity, alignment: .leading)
                .saturnPanel(s, radius: s.innerCardRadius)
            }
            .padding(.horizontal, s.isHyperGlass ? 14 : 12)
            .padding(.vertical, s.isHyperGlass ? 14 : 10)
            .padding(.top, s.isHyperGlass ? 16 : 0)
        }
        .background(s.isHyperGlass ? s.hgSideFill : Color.clear)
        .overlay(alignment: .leading) {
            if s.isHyperGlass {
                Rectangle().fill(s.dividerColor).frame(width: 1)
            }
        }
        .onAppear { store.refreshReportSnapshot() }
    }

    private func quickActionRow(_ title: String, icon: String, spec s: SaturnThemeSpec, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Image(systemName: icon)
                    .font(.system(size: 12))
                    .foregroundStyle(s.palette.acc1.color)
                    .frame(width: 18)
                Text(title)
                    .font(s.bodyFont(size: 12, weight: .medium))
                    .foregroundStyle(s.palette.tx.color)
                    // Una sola línea siempre: las filas de acciones rápidas miden igual y
                    // los chevrones quedan alineados sin importar el largo del título.
                    .lineLimit(1)
                    .minimumScaleFactor(0.85)
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.system(size: 10))
                    .foregroundStyle(s.palette.mu.color)
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: s.isVaporwave ? 4 : 10, style: .continuous)
                    .fill(s.surfaceSoft)
            )
            .contentShape(RoundedRectangle(cornerRadius: s.isVaporwave ? 4 : 10, style: .continuous))
        }
        .buttonStyle(.plain)
    }

    // MARK: - Área de contenido (9/9 secciones activas)

    @ViewBuilder
    private func contentArea(_ s: SaturnThemeSpec) -> some View {
        switch currentSection {
        case .gallery:
            GalleryScreen(
                store: store,
                spec: s,
                mode: $galleryMode,
                tileWidth: $galleryTileWidth,
                selection: $selection,
                searchText: searchText,
                onOpenDemoInViewer: { items, index in
                    openGalleryItemsInViewer(items: items, startIndex: index)
                },
                onOpenFilesInViewer: { files, index in
                    openRealFilesInViewer(files: files, startIndex: index)
                },
                onOpenRemoteInViewer: { remoteDetails, index in
                    viewerItems = remoteDetails
                    viewerInitialIndex = index
                    isViewerPresented = true
                },
                onSendFileToEnhance: { file in
                    pendingEnhanceURL = URL(fileURLWithPath: file.path)
                    pendingEnhanceFileId = file.id
                    navigateTo(.enhanceAI)
                },
                onGoToFolders: {
                    navigateTo(.folders)
                })
        case .albums:
            AlbumsView(store: store, spec: s, onOpenRemoteInViewer: { details, index in
                viewerItems = details
                viewerInitialIndex = index
                isViewerPresented = true
            }) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .people:
            PeopleView(store: store, spec: s, onOpenRemoteInViewer: { details, index in
                viewerItems = details
                viewerInitialIndex = index
                isViewerPresented = true
            }) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .duplicates:
            DuplicatesView(store: store, spec: s) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .folders:
            FoldersView(store: store, spec: s) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .enhanceAI:
            EnhanceView(store: store, spec: s, initialURL: pendingEnhanceURL, initialFileId: pendingEnhanceFileId)
        case .trash:
            TrashView(store: store, spec: s)
        case .report:
            ReportView(store: store, spec: s)
        case .settings:
            SettingsView(
                store: store,
                selectedKind: kindBinding,
                selectedMode: modeBinding,
                hgTuning: hgTuningBinding,
                spec: s,
                onOpenGallery: { navigateTo(.gallery) }
            ) { remoteDetails, startIdx in
                viewerItems = remoteDetails
                viewerInitialIndex = startIdx
                isViewerPresented = true
            }
        }
    }

    private func shortcutsSheet(_ s: SaturnThemeSpec) -> some View {
        let rows: [(String, String)] = [
            ("⌘ K", "Enfocar barra de búsqueda global"),
            ("⌘ O", "Abrir foto o vídeo directamente en el visor"),
            ("⌘ Z", "Deshacer última acción (papelera, favorito, renombrar)"),
            ("Esc", "Cerrar visor"),
            ("← / →", "Foto o vídeo anterior / siguiente en el visor"),
            ("Espacio", "Reproducir / pausar vídeo"),
            ("F", "Marcar o quitar favorito en el visor"),
            ("B", "Mostrar u ocultar recuadros faciales"),
            ("+ / - / 0", "Acercar, alejar o restablecer zoom en fotos"),
            ("Botón lateral ratón", "Navegar atrás / adelante entre vistas"),
        ]
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label("Atajos de teclado", systemImage: "keyboard")
                    .font(s.displayFont(size: 18, weight: .bold))
                    .foregroundStyle(s.palette.tx.color)
                Spacer()
                SaturnChipButton(title: "Cerrar", isActive: true, spec: s, compact: true) {
                    isShortcutsPresented = false
                }
            }
            Divider().overlay(s.dividerColor)
            VStack(spacing: 8) {
                ForEach(rows, id: \.0) { shortcut, desc in
                    HStack {
                        Text(shortcut)
                            .font(.system(size: 11.5, weight: .semibold, design: .monospaced))
                            .foregroundStyle(s.palette.acc1.color)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 3)
                            .background(RoundedRectangle(cornerRadius: 6).fill(s.surfaceSoft))
                            .frame(width: 145, alignment: .leading)
                        Text(desc)
                            .font(s.bodyFont(size: 12.5))
                            .foregroundStyle(s.palette.tx.color)
                        Spacer()
                    }
                }
            }
        }
        .padding(18)
        .frame(width: 480)
        .background(s.palette.appBg.color)
    }

    // MARK: - Visor y helpers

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

    private func handleSideButton(_ buttonNumber: Int) {
        guard !isViewerPresented else { return }
        switch buttonNumber {
        case 3 where canGoBack: historyIndex -= 1
        case 4 where canGoForward: historyIndex += 1
        default: break
        }
    }
}

private struct ConditionalPanelModifier: ViewModifier {
    let enabled: Bool
    let spec: SaturnThemeSpec

    func body(content: Content) -> some View {
        if enabled {
            content.saturnPanel(spec)
        } else {
            content
        }
    }
}

// MARK: - Tira de progreso colapsable hacia el borde derecho (§5 DESIGN_SYSTEM.md)

private struct CollapsibleProgressStrip: View {
    let job: BackgroundJobProgress
    let spec: SaturnThemeSpec
    let onCancel: () -> Void
    @State private var isCollapsed = false

    private var palette: ThemePalette { spec.palette }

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
                                .font(spec.bodyFont(size: 11, weight: .semibold))
                                .monospacedDigit()
                        }
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 11)
                        .padding(.vertical, 7)
                        .background(
                            RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                                .fill(palette.acc1.color)
                        )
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
                                .font(spec.bodyFont(size: 12, weight: .semibold))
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

                        GeometryReader { geo in
                            ZStack(alignment: .leading) {
                                Capsule().fill(palette.mu.color.opacity(0.2))
                                Capsule()
                                    .fill(
                                        LinearGradient(
                                            colors: spec.barGradientColors,
                                            startPoint: .leading,
                                            endPoint: .trailing
                                        )
                                    )
                                    .frame(width: max(6, geo.size.width * CGFloat(max(0, min(1, job.fraction)))))
                            }
                        }
                        .frame(height: 6)

                        HStack {
                            Text(job.thermalNotice ?? "\(job.processed) / \(job.total)")
                                .font(spec.bodyFont(size: 10, weight: .medium))
                                .monospacedDigit()
                                .foregroundStyle(palette.mu.color)
                            Spacer()
                            Text("\(Int((job.fraction * 100).rounded())) %")
                                .font(spec.bodyFont(size: 10, weight: .semibold))
                                .monospacedDigit()
                                .foregroundStyle(palette.tx.color)
                        }
                    }
                    .padding(12)
                    .frame(width: 265)
                    .saturnPanel(spec, radius: spec.innerCardRadius)
                }
            }
            .padding(.top, 76)
            .padding(.trailing, 16)
            Spacer()
        }
        .animation(.snappy(duration: 0.2), value: isCollapsed)
    }
}

// MARK: - Botones laterales de ratón (Atrás / Adelante)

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

extension Notification.Name {
    /// Puente menú → shell para «Abrir archivo en visor» (⌘O); el botón de la barra se eliminó.
    static let saturnAbrirArchivoVisor = Notification.Name("saturn.abrirArchivoVisor")
}
