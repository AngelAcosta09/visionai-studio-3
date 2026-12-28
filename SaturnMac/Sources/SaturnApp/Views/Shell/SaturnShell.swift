import AppKit
import ImageIO
import SwiftUI
import UniformTypeIdentifiers
import SaturnCore
import SaturnDesign
import SaturnMedia
import SaturnStorage

// Shell principal fiel a Saturn Windows (`index.html` + `app.css` + `css/themes.css`):
//  - Sin `NavigationSplitView` gris genérico de macOS ni acentos morados del sistema.
//  - Fondo maestro `SaturnWindowBackground` con los 5 temas (Aurora mesh, Vaporwave neon/grid,
//    Neumorphism dual-light, Horror Neo sangre/hueso y HyperGlass cristal continuo).
//  - Sidebar flotante `.col-side.glass` colapsable (orbe Saturn + 9 secciones con contadores +
//    tarjeta «Biblioteca local»), barra superior `.topbar.glass` (buscador Cmd+K, pill Local,
//    popover de Apariencia con los 5 swatches + Claro/Oscuro, Cmd+O, Cmd+Z y panel derecho).

extension RGB {
    var color: Color { Color(red: r, green: g, blue: b) }
}

struct SaturnShell: View {
    var onUndo: (() -> Void)? = nil

    @StateObject private var store = CatalogStore()

    @State private var kind: ThemeKind = SaturnTheme.defaultSelection.kind
    @State private var mode: AppearanceMode = SaturnTheme.defaultSelection.mode
    @State private var isSidebarCollapsed = false
    @State private var isRightPanelVisible = false
    @State private var isAppearancePopoverPresented = false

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

    private var palette: ThemePalette { ThemeSelection(kind: kind, mode: mode).palette }
    private var spec: SaturnThemeSpec { SaturnThemeSpec(kind: kind, mode: mode, palette: palette) }
    private var currentSection: SidebarSection { history[historyIndex] }
    private var canGoBack: Bool { historyIndex > 0 }
    private var canGoForward: Bool { historyIndex < history.count - 1 }
    private var undoEnabled: Bool { onUndo != nil || store.canUndo }

    var body: some View {
        let s = spec
        let p = s.palette

        ZStack {
            SaturnWindowBackground(spec: s)

            // Arquitectura de 3 zonas de Saturn Windows (.col-side | .col-mid | .col-right)
            HStack(spacing: s.outerGap) {
                sidebarPanel(s)
                    .frame(width: isSidebarCollapsed ? 68 : 224)

                VStack(spacing: s.isHyperGlass ? 0 : 12) {
                    topBar(s)
                    contentArea(s)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .clipShape(RoundedRectangle(cornerRadius: s.cardRadius, style: .continuous))
                        .saturnPanel(s)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)

                if isRightPanelVisible {
                    rightContextualPanel(s)
                        .frame(width: 268)
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }
            }
            // Margen superior libre para los botones semáforo con `.windowStyle(.hiddenTitleBar)`.
            .padding(.top, s.isHyperGlass ? 28 : max(32, s.outerPadding + 14))
            .padding(.horizontal, s.outerPadding)
            .padding(.bottom, s.outerPadding)
            .animation(.snappy(duration: 0.22), value: isSidebarCollapsed)
            .animation(.snappy(duration: 0.22), value: isRightPanelVisible)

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
                        Image(systemName: "info.circle.fill")
                            .foregroundStyle(p.acc1.color)
                        Text(toast)
                            .font(s.bodyFont(size: 12, weight: .medium))
                            .foregroundStyle(p.tx.color)
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 9)
                    .saturnPanel(s, radius: s.controlRadius)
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
        .tint(p.acc1.color)
        .preferredColorScheme(mode == .dark ? .dark : .light)
    }

    // MARK: - Sidebar flotante `.col-side.glass` fiel a Saturn Windows

    private func sidebarPanel(_ s: SaturnThemeSpec) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            // Cabecera `.side-head`: Orbe Saturn + marca + botón colapsar
            HStack(spacing: 8) {
                SaturnOrbView(spec: s, size: 20)
                if !isSidebarCollapsed {
                    Text(s.isVaporwave ? "SATURN" : "Saturn")
                        .font(s.displayFont(size: s.isHorror ? 20 : 16, weight: .bold))
                        .foregroundStyle(s.palette.tx.color)
                        .shadow(color: s.isVaporwave ? s.palette.acc1.color.opacity(0.55) : .clear, radius: 8)
                    Spacer(minLength: 4)
                }
                Button(action: { isSidebarCollapsed.toggle() }) {
                    Image(systemName: isSidebarCollapsed ? "chevron.right" : "chevron.left")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(s.palette.mu.color)
                        .frame(width: 24, height: 24)
                }
                .buttonStyle(.plain)
                .help(isSidebarCollapsed ? "Expandir barra lateral" : "Colapsar barra lateral")
            }
            .padding(.horizontal, isSidebarCollapsed ? 6 : 8)
            .padding(.top, 4)

            // 9 secciones oficiales con contadores
            ScrollView(.vertical, showsIndicators: false) {
                VStack(spacing: 3) {
                    ForEach(SidebarSection.allCases) { section in
                        sidebarNavItem(section, spec: s)
                    }
                }
            }

            Spacer(minLength: 6)

            // Bloque inferior `.user`: Biblioteca local
            if !isSidebarCollapsed {
                HStack(spacing: 10) {
                    Image(systemName: "cylinder.split.1x2")
                        .font(.system(size: 16))
                        .foregroundStyle(s.palette.acc1.color)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Biblioteca local")
                            .font(s.bodyFont(size: 12, weight: .semibold))
                            .foregroundStyle(s.palette.tx.color)
                        Text(
                            store.hasRealLibrary
                                ? "\(store.facets.active) elementos · \(store.linkedFolders.count) carpeta(s)"
                                : "Modo demo 50.000"
                        )
                        .font(s.bodyFont(size: 10))
                        .monospacedDigit()
                        .foregroundStyle(s.palette.mu.color)
                        .lineLimit(1)
                    }
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 9)
                .background {
                    let shape = RoundedRectangle(cornerRadius: s.innerCardRadius, style: .continuous)
                    shape.fill(s.isNeumorphic ? s.palette.appBg.color : s.surfaceSoft)
                        .overlay(shape.stroke(s.borderColor, lineWidth: s.isNeumorphic ? 0 : 1))
                        .shadow(color: s.isNeumorphic ? s.shadowDark.opacity(0.8) : .clear, radius: 3, x: 2, y: 2)
                }
            }
        }
        .padding(.horizontal, isSidebarCollapsed ? 8 : 12)
        .padding(.vertical, 14)
        .frame(maxHeight: .infinity)
        .saturnPanel(s)
        .overlay(alignment: .trailing) {
            if s.isHyperGlass {
                Rectangle().fill(s.borderColor).frame(width: 1)
            }
        }
    }

    private func sidebarNavItem(_ section: SidebarSection, spec s: SaturnThemeSpec) -> some View {
        let isActive = currentSection == section
        let countText = navCount(for: section)
        let label = s.isVaporwave ? section.title.uppercased() : section.title

        return Button(action: { navigateTo(section) }) {
            HStack(spacing: 10) {
                Image(systemName: section.systemImage)
                    .font(.system(size: 14, weight: isActive ? .semibold : .regular))
                    .foregroundStyle(isActive ? s.palette.acc1.color : s.palette.mu.color)
                    .frame(width: 20)

                if !isSidebarCollapsed {
                    Text(label)
                        .font(s.bodyFont(size: s.isVaporwave ? 11.5 : 13, weight: isActive ? .semibold : .medium))
                        .tracking(s.isVaporwave ? 1.0 : 0)
                        .foregroundStyle(
                            isActive
                                ? (s.isNeumorphic || s.isVaporwave ? s.palette.acc1.color : s.palette.tx.color)
                                : s.palette.tx.color
                        )
                        .shadow(
                            color: (isActive && (s.isHorror || s.isVaporwave) && s.isDark)
                                ? s.palette.acc1.color.opacity(0.45) : .clear,
                            radius: 6)
                        .lineLimit(1)

                    Spacer(minLength: 4)

                    if let countText {
                        Text(countText)
                            .font(s.bodyFont(size: 10.5, weight: .semibold))
                            .monospacedDigit()
                            .foregroundStyle(section == .duplicates ? s.palette.accInk.color : s.palette.mu.color)
                            .padding(.horizontal, section == .duplicates ? 6 : 0)
                            .padding(.vertical, section == .duplicates ? 2 : 0)
                            .background {
                                if section == .duplicates {
                                    Capsule().fill(s.palette.acc1.color)
                                }
                            }
                    }
                }
            }
            .padding(.horizontal, isSidebarCollapsed ? 8 : 11)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: isSidebarCollapsed ? .center : .leading)
            .background {
                let shape = RoundedRectangle(cornerRadius: s.isVaporwave ? 4 : 12, style: .continuous)
                if isActive {
                    if s.isNeumorphic {
                        shape.fill(s.palette.appBg.color)
                            .overlay(shape.stroke(s.palette.acc1.color.opacity(0.32), lineWidth: 1))
                            .shadow(color: s.shadowDark.opacity(0.85), radius: 3, x: 2, y: 2)
                    } else if s.isVaporwave {
                        shape.fill(s.palette.acc1.color.opacity(0.16))
                            .overlay(shape.stroke(s.palette.acc1.color.opacity(0.65), lineWidth: 1))
                            .shadow(color: s.palette.acc1.color.opacity(0.35), radius: 8)
                    } else {
                        shape.fill(
                            LinearGradient(
                                colors: [s.palette.acc1.color.opacity(0.24), s.palette.acc2.color.opacity(0.14)],
                                startPoint: .topLeading,
                                endPoint: .bottomTrailing
                            )
                        )
                        .overlay(shape.stroke(s.palette.acc1.color.opacity(0.32), lineWidth: 1))
                    }
                }
            }
        }
        .buttonStyle(.plain)
        .help(section.title)
    }

    private func navCount(for section: SidebarSection) -> String? {
        switch section {
        case .gallery: return store.hasRealLibrary ? "\(store.facets.active)" : "50k"
        case .albums: return store.albums.isEmpty ? nil : "\(store.albums.count)"
        case .people: return store.persons.isEmpty ? nil : "\(store.persons.count)"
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

    // MARK: - Barra superior flotante `.topbar.glass` fiel a Saturn Windows

    private func topBar(_ s: SaturnThemeSpec) -> some View {
        HStack(spacing: 10) {
            SaturnIconButton(systemImage: "chevron.left", help: "Atrás", spec: s, isEnabled: canGoBack) {
                historyIndex -= 1
            }
            SaturnIconButton(systemImage: "chevron.right", help: "Adelante", spec: s, isEnabled: canGoForward) {
                historyIndex += 1
            }

            // `.search` pill con `Global` y `Cmd+K`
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
                    .font(s.bodyFont(size: 12.5))
                    .foregroundStyle(s.palette.tx.color)
                    .focused($searchFocused)

                Text(s.isVaporwave ? "GLOBAL" : "Global")
                    .font(s.bodyFont(size: 10, weight: .semibold))
                    .foregroundStyle(s.palette.mu.color)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(s.palette.mu.color.opacity(0.14)))

                Text("⌘K")
                    .font(s.bodyFont(size: 10, weight: .medium))
                    .foregroundStyle(s.palette.mu.color)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 2)
                    .background(RoundedRectangle(cornerRadius: 5).fill(s.palette.mu.color.opacity(0.12)))
            }
            .padding(.horizontal, 14)
            .frame(height: 36)
            .frame(maxWidth: .infinity)
            .background {
                let shape = RoundedRectangle(cornerRadius: s.controlRadius, style: .continuous)
                shape.fill(s.isNeumorphic ? s.palette.appBg.color : s.surfaceSoft)
                    .overlay(
                        shape.stroke(
                            searchFocused ? s.palette.acc1.color : s.borderColor,
                            lineWidth: searchFocused ? 1.5 : 1
                        )
                    )
                    .shadow(color: s.isNeumorphic ? s.shadowDark.opacity(0.7) : .clear, radius: 3, x: 2, y: 2)
            }

            // Pill `● Local` (fiel a `#pillLocal`)
            Button(action: { navigateTo(.settings) }) {
                HStack(spacing: 6) {
                    Circle()
                        .fill(s.greenDot)
                        .frame(width: 7, height: 7)
                        .shadow(color: s.greenDot.opacity(0.7), radius: 4)
                    Text(s.isVaporwave ? "LOCAL" : "Local")
                        .font(s.bodyFont(size: 11, weight: .semibold))
                        .foregroundStyle(s.palette.tx.color)
                }
                .padding(.horizontal, 11)
                .frame(height: 32)
                .background {
                    let shape = RoundedRectangle(cornerRadius: s.controlRadius, style: .continuous)
                    shape.fill(s.surfaceSoft)
                        .overlay(shape.stroke(s.borderColor, lineWidth: 1))
                }
            }
            .buttonStyle(.plain)
            .help("Servicio 100 % local — pulsa para configurar Cliente Remoto")

            SaturnIconButton(systemImage: "play.rectangle", help: "Abrir archivo en visor (Cmd+O)", spec: s) {
                openLocalMediaPanel()
            }
            .keyboardShortcut("o", modifiers: .command)

            // Popover consolidado de Apariencia (`#ddApariencia`: 5 swatches + toggle Claro/Oscuro)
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
        .padding(.horizontal, 14)
        .padding(.vertical, 9)
        .saturnPanel(s)
        .overlay(alignment: .bottom) {
            if s.isHyperGlass {
                Rectangle().fill(s.borderColor).frame(height: 1)
            }
        }
    }

    /// Popover `#popApariencia` de Saturn Windows: 5 swatches de tema + botón único Claro/Oscuro.
    private func appearancePopover(_ s: SaturnThemeSpec) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("TEMA")
                .font(s.bodyFont(size: 10, weight: .bold))
                .tracking(1.2)
                .foregroundStyle(s.palette.mu.color)

            VStack(spacing: 5) {
                ForEach(ThemeKind.allCases, id: \.self) { option in
                    let previewSpec = SaturnThemeSpec(
                        kind: option, mode: mode, palette: SaturnTheme.palette(kind: option, mode: mode))
                    let isOn = option == kind
                    Button(action: { kind = option }) {
                        HStack(spacing: 10) {
                            Circle()
                                .fill(previewSpec.swatchColor)
                                .frame(width: 12, height: 12)
                                .overlay(Circle().stroke(Color.white.opacity(0.5), lineWidth: 1))
                            Text(option.displayName)
                                .font(s.bodyFont(size: 12.5, weight: isOn ? .semibold : .regular))
                                .foregroundStyle(isOn ? s.palette.acc1.color : s.palette.tx.color)
                            Spacer()
                            if isOn {
                                Image(systemName: "checkmark")
                                    .font(.system(size: 11, weight: .bold))
                                    .foregroundStyle(s.palette.acc1.color)
                            }
                        }
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(
                            RoundedRectangle(cornerRadius: 8)
                                .fill(isOn ? s.palette.acc1.color.opacity(0.16) : Color.clear)
                        )
                    }
                    .buttonStyle(.plain)
                }
            }

            Divider().overlay(s.borderColor)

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
                mode = (mode == .dark) ? .light : .dark
            }
        }
        .padding(14)
        .frame(width: 230)
        .background(s.palette.appBg.color)
    }

    // MARK: - Panel derecho contextual (`.col-right` de Saturn Windows)

    private func rightContextualPanel(_ s: SaturnThemeSpec) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                // Tarjeta Resumen rápido
                VStack(alignment: .leading, spacing: 10) {
                    Text("RESUMEN")
                        .font(s.bodyFont(size: 10.5, weight: .bold))
                        .tracking(1.0)
                        .foregroundStyle(s.palette.mu.color)

                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(store.hasRealLibrary ? store.facets.active : 50_000)")
                                .font(s.displayFont(size: 22))
                                .monospacedDigit()
                                .foregroundStyle(s.palette.tx.color)
                            Text(store.hasRealLibrary ? "elementos activos" : "ítems demo")
                                .font(s.bodyFont(size: 11))
                                .foregroundStyle(s.palette.mu.color)
                        }
                        Spacer()
                        Image(systemName: "photo.stack")
                            .font(.system(size: 20))
                            .foregroundStyle(s.palette.acc1.color)
                    }

                    // Barra temática de estado
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Capsule().fill(s.palette.mu.color.opacity(0.2))
                            Capsule()
                                .fill(
                                    LinearGradient(
                                        colors: [s.palette.acc1.color, s.palette.acc2.color],
                                        startPoint: .leading, endPoint: .trailing
                                    )
                                )
                                .frame(width: geo.size.width * (store.hasRealLibrary ? 0.72 : 0.35))
                        }
                    }
                    .frame(height: 6)

                    HStack {
                        Text("Favoritos: \(store.facets.favorites)")
                        Spacer()
                        Text("Vídeos: \(store.facets.videos)")
                    }
                    .font(s.bodyFont(size: 11))
                    .monospacedDigit()
                    .foregroundStyle(s.palette.mu.color)
                }
                .padding(14)
                .saturnPanel(s, radius: s.innerCardRadius)

                // Tarjeta Acciones rápidas
                VStack(alignment: .leading, spacing: 8) {
                    Text("ACCIONES RÁPIDAS")
                        .font(s.bodyFont(size: 10.5, weight: .bold))
                        .tracking(1.0)
                        .foregroundStyle(s.palette.mu.color)

                    quickActionRow("Vincular carpeta", icon: "folder.badge.plus", spec: s) { navigateTo(.folders) }
                    quickActionRow("Abrir foto o vídeo", icon: "play.rectangle", spec: s) { openLocalMediaPanel() }
                    quickActionRow("Buscar duplicados", icon: "doc.on.doc", spec: s) { navigateTo(.duplicates) }
                    quickActionRow("Analizar con Vision IA", icon: "sparkles", spec: s) { store.runLibraryAIAnalysis() }
                }
                .padding(14)
                .saturnPanel(s, radius: s.innerCardRadius)

                // Tarjeta Hardware M1
                VStack(alignment: .leading, spacing: 6) {
                    Text("HARDWARE M1")
                        .font(s.bodyFont(size: 10.5, weight: .bold))
                        .tracking(1.0)
                        .foregroundStyle(s.palette.mu.color)
                    let hw = HardwareProfile.machine
                    Text("Perfil \(hw.tier.displayName) · techo \(String(format: "%.1f GiB", hw.ramCeilingGiB))")
                        .font(s.bodyFont(size: 11.5, weight: .medium))
                        .foregroundStyle(s.palette.tx.color)
                    Text("Neural Engine activo · 1 modelo CoreML máximo")
                        .font(s.bodyFont(size: 10.5))
                        .foregroundStyle(s.palette.mu.color)
                }
                .padding(14)
                .saturnPanel(s, radius: s.innerCardRadius)
            }
            .padding(2)
        }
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
                Spacer()
                Image(systemName: "chevron.right")
                    .font(.system(size: 10))
                    .foregroundStyle(s.palette.mu.color)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(
                RoundedRectangle(cornerRadius: s.isVaporwave ? 4 : 10, style: .continuous)
                    .fill(s.surfaceSoft)
            )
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
                onGoToFolders: {
                    navigateTo(.folders)
                })
        case .albums:
            AlbumsView(store: store, spec: s) { files, index in
                openRealFilesInViewer(files: files, startIndex: index)
            }
        case .people:
            PeopleView(store: store, spec: s) { files, index in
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
            EnhanceView(store: store, spec: s)
        case .trash:
            TrashView(store: store, spec: s)
        case .report:
            ReportView(store: store, spec: s)
        case .settings:
            SettingsView(
                store: store,
                selectedKind: $kind,
                selectedMode: $mode,
                spec: s
            ) { remoteDetails, startIdx in
                viewerItems = remoteDetails
                viewerInitialIndex = startIdx
                isViewerPresented = true
            }
        }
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
                                            colors: [palette.acc1.color, palette.acc2.color],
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
