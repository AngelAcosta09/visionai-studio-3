import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnRemote

// Hito M7 (§6 y §7) + Paridad 1:1 Saturn Windows (`10-ajustes` + `themes.css` `.hg-tuning`):
//  - Tarjetas de los 5 temas con franja de degradado superior idéntica a Saturn Windows.
//  - Panel de calibración en vivo de HyperGlass (Escarcha, Tinte, Refracción, Velo y Cristal en vivo).
//  - Perfil Apple Silicon M1 8 GB, Cliente Remoto RTX 5070 Ti y catálogo local.

struct SettingsView: View {
    @ObservedObject var store: CatalogStore
    @Binding var selectedKind: ThemeKind
    @Binding var selectedMode: AppearanceMode
    @Binding var hgTuning: HyperGlassTuning
    let spec: SaturnThemeSpec
    var onOpenRemoteItemsInViewer: ([ViewerItemDetail], Int) -> Void

    private var palette: ThemePalette { spec.palette }

    @AppStorage("saturn.remote.baseURL") private var remoteBaseURL = "http://192.168.68.72:8765"
    @AppStorage("saturn.hardware.override") private var hardwareOverride = "auto"

    @State private var remotePIN = ""
    @State private var remoteClient: SaturnRemoteClient?
    @State private var remoteSession: RemoteAuthSession?
    @State private var remoteItems: [RemoteGalleryItem] = []
    @State private var remoteStatusText: String?
    @State private var isConnectingRemote = false

    private let hardware = HardwareProfile.machine

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                SaturnSectionTitle(
                    title: "Ajustes",
                    subtitle: "Apariencia, catálogo y privacidad. Todo se guarda en este equipo.",
                    spec: spec
                )

                appearanceSection
                if selectedKind == .hyperGlass {
                    hyperGlassTuningSection
                }
                hardwareSection
                remoteServerSection
                storageSection
            }
            .padding(18)
        }
    }

    // MARK: - 1. Apariencia (tarjetas con franja degradada 1:1 con `10-ajustes` Windows)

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

    // MARK: - 1b. Calibración en vivo de HyperGlass (`themes.css` `.hg-tuning`)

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

    // MARK: - 2. Hardware y perfil M1 8 GB (§2.2)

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

    // MARK: - 3. Cliente Remoto Saturn (PC RTX 5070 Ti vía LAN / Tailscale, §6 y §7 M7)

    private var remoteServerSection: some View {
        settingsCard(title: "Cliente Remoto Saturn — PC RTX 5070 Ti (§6)", icon: "network") {
            HStack(spacing: 10) {
                TextField("URL del servidor (p.ej. http://192.168.68.72:8765)", text: $remoteBaseURL)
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
                    .frame(width: 110)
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

                SaturnChipButton(
                    title: isConnectingRemote ? "Conectando…" : "Conectar",
                    systemImage: "link",
                    isActive: true,
                    spec: spec
                ) {
                    guard !isConnectingRemote, !remoteBaseURL.trimmingCharacters(in: .whitespaces).isEmpty else { return }
                    connectToRemoteServer()
                }
                .opacity((isConnectingRemote || remoteBaseURL.trimmingCharacters(in: .whitespaces).isEmpty) ? 0.55 : 1)

                if remoteSession?.authenticated == true {
                    SaturnChipButton(title: "Desconectar", isActive: false, spec: spec, compact: true) {
                        disconnectRemote()
                    }
                }
            }

            if let session = remoteSession, session.authenticated {
                HStack(spacing: 10) {
                    Label("Conectado como \(session.name ?? "Saturn")", systemImage: "checkmark.circle.fill")
                        .font(spec.bodyFont(size: 12, weight: .semibold))
                        .foregroundStyle(palette.acc1.color)
                    Text(session.soloLectura ? "Solo lectura" : "Lectura y escritura")
                        .font(spec.bodyFont(size: 11))
                        .foregroundStyle(palette.mu.color)
                    Spacer()
                    SaturnChipButton(
                        title: "Cargar galería remota",
                        systemImage: "photo.on.rectangle",
                        isActive: true,
                        spec: spec,
                        compact: true,
                        action: loadRemoteGalleryPreview
                    )
                }
            }

            if let remoteStatusText {
                Text(remoteStatusText)
                    .font(spec.bodyFont(size: 11.5))
                    .foregroundStyle(palette.mu.color)
            }

            if !remoteItems.isEmpty {
                Divider().overlay(spec.dividerColor)
                Text("Elementos remotos (\(remoteItems.count)) — clic para reproducir por streaming:")
                    .font(spec.bodyFont(size: 11, weight: .semibold))
                    .foregroundStyle(palette.mu.color)
                VStack(spacing: 4) {
                    ForEach(Array(remoteItems.prefix(20).enumerated()), id: \.element.id) { idx, item in
                        Button(action: { openRemoteInViewer(startIndex: idx) }) {
                            HStack(spacing: 8) {
                                Image(systemName: item.isVideo ? "play.circle.fill" : "photo")
                                    .foregroundStyle(palette.acc1.color)
                                Text(item.title)
                                    .font(spec.bodyFont(size: 12))
                                    .foregroundStyle(palette.tx.color)
                                    .lineLimit(1)
                                Spacer()
                                Text(item.isVideo ? "Streaming" : "Remoto")
                                    .font(spec.bodyFont(size: 10, weight: .medium))
                                    .foregroundStyle(palette.mu.color)
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(spec.surfaceSoft))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    // MARK: - 4. Catálogo y carpetas

    private var storageSection: some View {
        settingsCard(title: "Catálogo local (catalog.db)", icon: "cylinder.split.1x2") {
            HStack {
                Text(CatalogStore.defaultCatalogPath)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.mu.color)
                    .textSelection(.enabled)
                Spacer()
                SaturnChipButton(
                    title: "Mostrar en Finder",
                    systemImage: "folder",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: CatalogStore.defaultCatalogPath)])
                }
            }
            Text("Carpetas vinculadas: \(store.linkedFolders.count) · Archivos indexados: \(store.facets.active)")
                .font(spec.bodyFont(size: 11.5))
                .monospacedDigit()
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

    // MARK: - Acciones remotas

    private func connectToRemoteServer() {
        isConnectingRemote = true
        remoteStatusText = "Conectando con \(remoteBaseURL)…"
        let urlStr = remoteBaseURL
        let pin = remotePIN
        Task {
            do {
                let client = try SaturnRemoteClient(baseURLString: urlStr)
                let session: RemoteAuthSession
                if pin.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    session = try await client.authStatus()
                } else {
                    session = try await client.login(pin: pin)
                }
                await MainActor.run {
                    remoteClient = client
                    remoteSession = session
                    isConnectingRemote = false
                    remoteStatusText = session.authenticated
                        ? "Sesión remota activa."
                        : "Servidor accesible pero requiere PIN de acceso."
                }
            } catch {
                await MainActor.run {
                    isConnectingRemote = false
                    remoteStatusText = error.localizedDescription
                }
            }
        }
    }

    private func disconnectRemote() {
        let client = remoteClient
        Task {
            try? await client?.logout()
            await MainActor.run {
                remoteClient = nil
                remoteSession = nil
                remoteItems = []
                remoteStatusText = "Desconectado del servidor remoto."
            }
        }
    }

    private func loadRemoteGalleryPreview() {
        guard let client = remoteClient else { return }
        remoteStatusText = "Consultando /_api/listar…"
        Task {
            do {
                let items = try await client.fetchRemoteGallery(limit: 120, offset: 0)
                await MainActor.run {
                    remoteItems = items
                    remoteStatusText = "Cargados \(items.count) elementos remotos."
                }
            } catch {
                await MainActor.run {
                    remoteStatusText = error.localizedDescription
                }
            }
        }
    }

    private func openRemoteInViewer(startIndex: Int) {
        let details: [ViewerItemDetail] = remoteItems.map { item in
            ViewerItemDetail(
                id: item.id,
                fileId: item.fileId,
                title: item.title,
                path: item.path,
                url: item.isVideo ? item.videoURL : item.thumbnailURL,
                kind: item.isVideo ? .video : .photo,
                width: item.width,
                height: item.height,
                durationSeconds: item.duration,
                aspect: {
                    if let w = item.width, let h = item.height, w > 0, h > 0 {
                        return CGFloat(h) / CGFloat(w)
                    }
                    return 1
                }()
            )
        }
        onOpenRemoteItemsInViewer(details, startIndex)
    }

    private func openCustomThemesFolder() {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory()).appendingPathComponent("Library/Application Support", isDirectory: true)
        let dir = base.appendingPathComponent("Saturn/themes/custom", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(dir)
    }
}
