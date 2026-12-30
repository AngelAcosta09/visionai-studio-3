import AppKit
import SwiftUI
import UniformTypeIdentifiers
import SaturnCore
import SaturnDesign
import SaturnRemote

// Hito M7 (§6 y §7) + Paridad 1:1 Saturn Windows (`ajustes.js`):
//  - Tarjetas de los 5 temas + Calibración en vivo de HyperGlass.
//  - Cliente Remoto completo (conmuta toda la app al servidor Windows LAN / Tailscale + perfiles guardados + subida).
//  - Catálogo externo (`Elegir otro catalog.db…`), optimización SQLite (VACUUM) y limpieza de caché de miniaturas.
//  - Perfil Apple Silicon M1 8 GB.

struct SettingsView: View {
    @ObservedObject var store: CatalogStore
    @Binding var selectedKind: ThemeKind
    @Binding var selectedMode: AppearanceMode
    @Binding var hgTuning: HyperGlassTuning
    let spec: SaturnThemeSpec
    var onOpenGallery: () -> Void
    var onOpenRemoteItemsInViewer: ([ViewerItemDetail], Int) -> Void

    private var palette: ThemePalette { spec.palette }

    @AppStorage("saturn.remote.baseURL") private var remoteBaseURL = "http://192.168.68.72:8765"
    @AppStorage("saturn.hardware.override") private var hardwareOverride = "auto"
    @State private var remotePIN = ""

    private let hardware = HardwareProfile.machine

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                SaturnSectionTitle(
                    title: "Ajustes",
                    subtitle: "Apariencia, biblioteca remota/externa, cachés y privacidad.",
                    spec: spec
                )

                remoteServerSection
                storageSection
                appearanceSection
                if selectedKind == .hyperGlass {
                    hyperGlassTuningSection
                }
                hardwareSection
            }
            .padding(16)
        }
    }

    // MARK: - 1. Cliente Remoto Saturn (conmuta toda la galería al servidor externo)

    private var remoteServerSection: some View {
        settingsCard(title: "Biblioteca remota — Servidor Saturn (LAN / Tailscale)", icon: "network") {
            if store.isRemoteMode, let session = store.remoteSession {
                HStack(spacing: 12) {
                    HStack(spacing: 7) {
                        Circle().fill(spec.greenDot).frame(width: 8, height: 8)
                        Text("Conectado a \(store.remoteServerDisplayName)")
                            .font(spec.bodyFont(size: 13, weight: .semibold))
                            .foregroundStyle(palette.tx.color)
                    }
                    Text("\(store.remoteTotalCount) elementos · \(session.soloLectura ? "Solo lectura" : "Edición + GPU remota")")
                        .font(spec.bodyFont(size: 11.5))
                        .foregroundStyle(palette.mu.color)
                    Spacer()
                }

                HStack(spacing: 8) {
                    SaturnChipButton(
                        title: "Ir a galería remota",
                        systemImage: "photo.on.rectangle",
                        isActive: true,
                        spec: spec,
                        action: onOpenGallery
                    )
                    if !session.soloLectura {
                        SaturnChipButton(
                            title: "Subir archivos al servidor…",
                            systemImage: "arrow.up.doc",
                            isActive: false,
                            spec: spec,
                            compact: true,
                            action: pickFilesToUpload
                        )
                    }
                    SaturnChipButton(
                        title: "Desconectar y volver a local",
                        systemImage: "xmark.circle",
                        isActive: false,
                        spec: spec,
                        compact: true
                    ) {
                        store.disconnectRemote()
                    }
                }

                HStack(spacing: 8) {
                    Toggle(isOn: $store.blur18Activo) {
                        Text("Desenfoque +18 en miniaturas (galería remota)")
                            .font(spec.bodyFont(size: 12))
                            .foregroundStyle(palette.tx.color)
                    }
                    .toggleStyle(.switch)
                    .controlSize(.small)
                    Spacer()
                }

                HStack(spacing: 8) {
                    Toggle(isOn: $store.blur18Ocultar) {
                        Text("Ocultar los marcados +18 (no mostrarlos en la galería)")
                            .font(spec.bodyFont(size: 12))
                            .foregroundStyle(palette.tx.color)
                    }
                    .toggleStyle(.switch)
                    .controlSize(.small)
                    Spacer()
                }
            } else {
                HStack(spacing: 10) {
                    TextField("Dirección IP o URL (p.ej. 192.168.68.72:8765 o Tailscale)", text: $remoteBaseURL)
                        .textFieldStyle(.plain)
                        .font(spec.bodyFont(size: 12))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background {
                            if spec.isNeumorphic {
                                SaturnInsetSurface(spec: spec, radius: 10)
                            } else {
                                RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                    .fill(spec.surfaceSoft)
                                    .overlay(
                                        RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                            .stroke(spec.borderColor, lineWidth: 1)
                                    )
                            }
                        }

                    SecureField("PIN", text: $remotePIN)
                        .textFieldStyle(.plain)
                        .font(spec.bodyFont(size: 12))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .frame(width: 115)
                        .background {
                            if spec.isNeumorphic {
                                SaturnInsetSurface(spec: spec, radius: 10)
                            } else {
                                RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                    .fill(spec.surfaceSoft)
                                    .overlay(
                                        RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                            .stroke(spec.borderColor, lineWidth: 1)
                                    )
                            }
                        }
                        .onSubmit { connectRemoteNow() }

                    SaturnChipButton(
                        title: store.isConnectingRemote ? "Conectando…" : "Conectar",
                        systemImage: "link",
                        isActive: true,
                        spec: spec
                    ) {
                        connectRemoteNow()
                    }
                    .opacity(store.isConnectingRemote ? 0.55 : 1)
                }

                if !store.savedRemoteProfiles.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Servidores guardados")
                            .font(spec.bodyFont(size: 11, weight: .semibold))
                            .foregroundStyle(palette.mu.color)
                        ForEach(store.savedRemoteProfiles) { profile in
                            HStack(spacing: 10) {
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(profile.name)
                                        .font(spec.bodyFont(size: 12, weight: .semibold))
                                        .foregroundStyle(palette.tx.color)
                                    Text(profile.url)
                                        .font(.system(size: 11, design: .monospaced))
                                        .foregroundStyle(palette.mu.color)
                                }
                                Spacer()
                                SaturnChipButton(title: "Conectar", isActive: true, spec: spec, compact: true) {
                                    remoteBaseURL = profile.url
                                    store.connectRemote(baseURLString: profile.url, pin: remotePIN, existingToken: profile.token)
                                }
                                SaturnIconButton(systemImage: "xmark", help: "Eliminar perfil", spec: spec) {
                                    store.removeSavedRemoteProfile(url: profile.url)
                                }
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 7)
                            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(spec.surfaceSoft))
                        }
                    }
                }
            }

            if let msg = store.remoteStatusMessage {
                Text(msg)
                    .font(spec.bodyFont(size: 11.5))
                    .foregroundStyle(palette.mu.color)
            }
        }
    }

    // MARK: - 2. Catálogo local / externo (`catalog.db`) + cachés + optimización

    private var storageSection: some View {
        settingsCard(title: "Catálogo y cachés (local o disco externo)", icon: "cylinder.split.1x2") {
            HStack(spacing: 8) {
                Text(store.activeCatalogPath)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.mu.color)
                    .textSelection(.enabled)
                    .lineLimit(1)
                    .truncationMode(.middle)
                Spacer()
                SaturnChipButton(
                    title: "Mostrar en Finder",
                    systemImage: "folder",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: store.activeCatalogPath)])
                }
            }

            HStack(spacing: 8) {
                SaturnChipButton(
                    title: "Abrir catalog.db externo…",
                    systemImage: "externaldrive.badge.plus",
                    isActive: true,
                    spec: spec,
                    compact: true,
                    action: pickExternalCatalogDB
                )
                if store.activeCatalogPath != CatalogStore.defaultCatalogPath {
                    SaturnChipButton(
                        title: "Volver al predeterminado",
                        systemImage: "arrow.uturn.backward",
                        isActive: false,
                        spec: spec,
                        compact: true
                    ) {
                        store.resetCatalogToDefault()
                    }
                }
                SaturnChipButton(
                    title: "Sincronizar carpetas",
                    systemImage: "arrow.triangle.2.circlepath",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    store.syncAllLinkedFoldersNow()
                }
                SaturnChipButton(
                    title: "Optimizar catálogo",
                    systemImage: "wrench.and.screwdriver",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    store.optimizeCatalogNow()
                }
                SaturnChipButton(
                    title: "Limpiar caché (\(formatBytes(store.thumbnailCacheSizeBytes)))",
                    systemImage: "trash",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    store.clearThumbnailDiskCache()
                }
            }

            Text("Carpetas vinculadas: \(store.linkedFolders.count) · Archivos indexados: \(store.facets.active)")
                .font(spec.bodyFont(size: 11.5))
                .monospacedDigit()
                .foregroundStyle(palette.mu.color)
        }
    }

    // MARK: - 3. Apariencia (tarjetas con franja degradada 1:1 con `10-ajustes` Windows)

    private var appearanceSection: some View {
        settingsCard(title: "Apariencia · Cinco temas en claro y oscuro", icon: "paintpalette") {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 185, maximum: 245), spacing: 12)], spacing: 12) {
                ForEach(ThemeKind.allCases, id: \.self) { kind in
                    let preview = SaturnTheme.palette(kind: kind, mode: selectedMode)
                    let previewSpec = SaturnThemeSpec(kind: kind, mode: selectedMode, palette: preview)
                    let isSelected = selectedKind == kind
                    Button(action: { selectedKind = kind }) {
                        VStack(alignment: .leading, spacing: 8) {
                            ZStack(alignment: .topTrailing) {
                                RoundedRectangle(cornerRadius: max(4, previewSpec.innerCardRadius - 6), style: .continuous)
                                    .fill(previewSpec.swatchGradient)
                                    .frame(height: 36)
                                if isSelected {
                                    Image(systemName: "checkmark.circle.fill")
                                        .font(.system(size: 14))
                                        .foregroundStyle(.white)
                                        .shadow(color: .black.opacity(0.45), radius: 3)
                                        .padding(6)
                                }
                            }

                            Text(previewSpec.isVaporwave ? kind.displayName.uppercased() : kind.displayName)
                                .font(previewSpec.displayFont(size: previewSpec.isHorror ? 15 : 13.5, weight: .bold))
                                .foregroundStyle(palette.tx.color)
                                .lineLimit(1)

                            Text(previewSpec.themeDescription)
                                .font(spec.bodyFont(size: 10.5))
                                .foregroundStyle(palette.mu.color)
                                .lineLimit(2)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(11)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background {
                            let shape = RoundedRectangle(cornerRadius: spec.innerCardRadius, style: .continuous)
                            shape
                                .fill(spec.surfaceSoft)
                                .overlay(
                                    shape.stroke(
                                        isSelected ? palette.acc1.color : spec.borderColor,
                                        lineWidth: isSelected ? 2 : 1
                                    )
                                )
                        }
                        .contentShape(RoundedRectangle(cornerRadius: spec.innerCardRadius, style: .continuous))
                    }
                    .buttonStyle(.plain)
                }
            }

            Divider().overlay(spec.dividerColor)

            HStack(spacing: 8) {
                Text("MODO")
                    .font(spec.bodyFont(size: 10.5, weight: .bold))
                    .tracking(1.0)
                    .foregroundStyle(palette.mu.color)
                ForEach(AppearanceMode.allCases, id: \.self) { m in
                    SaturnChipButton(
                        title: m.displayName,
                        systemImage: m == .dark ? "moon.fill" : "sun.max.fill",
                        isActive: selectedMode == m,
                        spec: spec,
                        compact: true
                    ) {
                        selectedMode = m
                    }
                }
                Spacer()
                SaturnChipButton(
                    title: "Carpeta temas custom",
                    systemImage: "folder",
                    isActive: false,
                    spec: spec,
                    compact: true,
                    action: openCustomThemesFolder
                )
            }
        }
    }

    // MARK: - 3b. Calibración en vivo de HyperGlass

    private var hyperGlassTuningSection: some View {
        settingsCard(title: "Calibración HyperGlass en vivo", icon: "sparkles") {
            HStack(spacing: 10) {
                SaturnChipButton(
                    title: hgTuning.liveDesktop ? "Cristal escritorio activo" : "Fondo ondas de estudio",
                    systemImage: hgTuning.liveDesktop ? "macwindow.on.rectangle" : "waveform.path",
                    isActive: hgTuning.liveDesktop,
                    spec: spec,
                    compact: true
                ) {
                    hgTuning.liveDesktop.toggle()
                }
                Spacer()
                SaturnChipButton(
                    title: "Restablecer",
                    systemImage: "arrow.counterclockwise",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    hgTuning = HyperGlassTuning()
                }
            }

            LazyVGrid(columns: [GridItem(.adaptive(minimum: 220), spacing: 16)], spacing: 12) {
                hgSlider("Escarcha / ondas", value: $hgTuning.frost)
                hgSlider("Tinte lateral y barra", value: $hgTuning.tint)
                hgSlider("Refracción perimetral (-135°)", value: $hgTuning.refract)
                hgSlider("Velo de contenido", value: $hgTuning.veil)
            }
        }
    }

    private func hgSlider(_ label: String, value: Binding<Double>) -> some View {
        let cg = Binding<CGFloat>(
            get: { CGFloat(value.wrappedValue) },
            set: { value.wrappedValue = Double($0) }
        )
        return VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(label)
                    .font(spec.bodyFont(size: 11.5, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                Spacer()
                Text("\(Int((value.wrappedValue * 100).rounded())) %")
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.mu.color)
            }
            SaturnThemedSlider(value: cg, range: 0...1, spec: spec)
        }
    }

    // MARK: - 4. Hardware Apple Silicon

    private var hardwareSection: some View {
        settingsCard(title: "Perfil de hardware Apple Silicon (§2.2)", icon: "cpu") {
            HStack(spacing: 8) {
                ForEach([
                    ("auto", "Automático"),
                    ("lightweight", "Ligero 1,8 GiB"),
                    ("balanced", "Equilibrado"),
                    ("remote", "Híbrido Remoto"),
                ], id: \.0) { id, label in
                    SaturnChipButton(
                        title: label,
                        isActive: hardwareOverride == id,
                        spec: spec,
                        compact: true
                    ) {
                        hardwareOverride = id
                    }
                }

                Spacer()

                SaturnChipButton(
                    title: "Liberar caché RAM",
                    systemImage: "memorychip",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    store.releaseRAMCachesNow()
                }
            }

            Text("Detectado: \(hardware.tier.displayName) · \(String(format: "%.0f GB", Double(hardware.detectedRAMBytes) / Double(1 << 30))) RAM unificada · Techo IA \(String(format: "%.1f GiB", hardware.ramCeilingGiB)) · \(hardware.aiWorkers) worker(s) IA · \(hardware.thumbnailWorkers) workers miniaturas.")
                .font(spec.bodyFont(size: 11.5))
                .foregroundStyle(palette.mu.color)
        }
    }

    private func settingsCard<Content: View>(
        title: String,
        icon: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Label(title, systemImage: icon)
                .font(spec.bodyFont(size: 14, weight: .semibold))
                .foregroundStyle(palette.tx.color)
            content()
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .saturnPanel(spec, radius: spec.innerCardRadius)
    }

    // MARK: - Acciones

    private func connectRemoteNow() {
        guard !store.isConnectingRemote else { return }
        store.connectRemote(baseURLString: remoteBaseURL, pin: remotePIN)
    }

    private func pickExternalCatalogDB() {
        let panel = NSOpenPanel()
        panel.title = "Elegir catálogo SQLite externo (catalog.db)"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [
            UTType(filenameExtension: "db") ?? .data,
            UTType(filenameExtension: "sqlite") ?? .data,
            UTType(filenameExtension: "sqlite3") ?? .data,
        ]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        store.switchCatalog(toPath: url.path)
    }

    private func pickFilesToUpload() {
        let panel = NSOpenPanel()
        panel.title = "Subir fotos o vídeos al servidor Saturn"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = [.image, .movie, .video, .audiovisualContent]
        guard panel.runModal() == .OK, !panel.urls.isEmpty else { return }
        store.uploadFilesToRemote(panel.urls)
    }

    private func openCustomThemesFolder() {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support", isDirectory: true)
        let dir = base.appendingPathComponent("Saturn/themes/custom", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(dir)
    }

    private func formatBytes(_ bytes: Int64) -> String {
        let b = Double(max(0, bytes))
        let gib = Double(1 << 30)
        let mib = Double(1 << 20)
        if b >= gib { return String(format: "%.2f GB", b / gib) }
        if b >= mib { return String(format: "%.1f MB", b / mib) }
        return "\(bytes / 1024) KB"
    }
}
