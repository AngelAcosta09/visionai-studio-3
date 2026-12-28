import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnRemote

// Hito M7 (§6 y §7) + Paridad 1:1 Saturn Windows: vista «Ajustes» con tarjetas de los
// 5 temas mostrando su tipografía/radio real, chips de modo Claro/Oscuro (sin Picker
// genérico de macOS), perfil Apple Silicon y Cliente Remoto RTX 5070 Ti.

struct SettingsView: View {
    @ObservedObject var store: CatalogStore
    @Binding var selectedKind: ThemeKind
    @Binding var selectedMode: AppearanceMode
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
                    subtitle: "Apariencia, hardware Apple Silicon y servidor remoto",
                    spec: spec
                )

                appearanceSection
                hardwareSection
                remoteServerSection
                storageSection
            }
            .padding(18)
        }
    }

    // MARK: - 1. Apariencia (5 temas × claro/oscuro + temas custom JSON §5)

    private var appearanceSection: some View {
        settingsCard(title: "Apariencia y temas oficiales (§5)", icon: "paintpalette") {
            HStack(spacing: 8) {
                Text("Modo:")
                    .font(spec.bodyFont(size: 12, weight: .medium))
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

            LazyVGrid(columns: [GridItem(.adaptive(minimum: 175, maximum: 230), spacing: 12)], spacing: 12) {
                ForEach(ThemeKind.allCases, id: \.self) { kind in
                    let preview = SaturnTheme.palette(kind: kind, mode: selectedMode)
                    let previewSpec = SaturnThemeSpec(kind: kind, mode: selectedMode, palette: preview)
                    let isSelected = selectedKind == kind
                    Button(action: { selectedKind = kind }) {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(spacing: 6) {
                                Circle().fill(preview.appBg.color).frame(width: 15, height: 15)
                                    .overlay(Circle().stroke(preview.tx.color.opacity(0.4), lineWidth: 1))
                                Circle().fill(preview.acc1.color).frame(width: 15, height: 15)
                                Circle().fill(preview.acc2.color).frame(width: 15, height: 15)
                                Spacer()
                                if isSelected {
                                    Image(systemName: "checkmark.circle.fill")
                                        .foregroundStyle(preview.acc1.color)
                                }
                            }
                            Text(previewSpec.isVaporwave ? kind.displayName.uppercased() : kind.displayName)
                                .font(previewSpec.displayFont(size: previewSpec.isHorror ? 15 : 13, weight: .bold))
                                .foregroundStyle(preview.tx.color)
                                .lineLimit(1)
                            Text("WCAG AA ≥ 4,5:1")
                                .font(previewSpec.bodyFont(size: 10))
                                .foregroundStyle(preview.mu.color)
                        }
                        .padding(12)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background {
                            let shape = RoundedRectangle(cornerRadius: previewSpec.innerCardRadius, style: .continuous)
                            shape
                                .fill(preview.appBg.color)
                                .overlay(
                                    shape.stroke(
                                        isSelected ? palette.acc1.color : preview.mu.color.opacity(0.28),
                                        lineWidth: isSelected ? 2 : 1
                                    )
                                )
                        }
                    }
                    .buttonStyle(.plain)
                }
            }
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
                    .background(
                        RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                            .fill(spec.surfaceSoft)
                            .overlay(
                                RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                    .stroke(spec.borderColor, lineWidth: 1)
                            )
                    )

                SecureField("PIN", text: $remotePIN)
                    .textFieldStyle(.plain)
                    .font(spec.bodyFont(size: 12))
                    .foregroundStyle(palette.tx.color)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 7)
                    .frame(width: 110)
                    .background(
                        RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                            .fill(spec.surfaceSoft)
                            .overlay(
                                RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                    .stroke(spec.borderColor, lineWidth: 1)
                            )
                    )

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
                Divider().overlay(spec.borderColor)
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
