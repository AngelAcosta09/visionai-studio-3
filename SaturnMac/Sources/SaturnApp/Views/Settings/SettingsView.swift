import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnRemote

// Hito M7 (§6 y §7): vista «Ajustes» — selector visual de los 5 temas × claro/oscuro,
// carga de temas personalizados `.json` (§5), perfil de hardware M1 8 GB, carpetas vinculadas
// y conexión al Cliente Remoto Saturn (PC Windows RTX 5070 Ti por LAN / Tailscale) con
// exploración de galería remota y reproducción streaming directo en `AVPlayer`.

struct SettingsView: View {
    @ObservedObject var store: CatalogStore
    @Binding var selectedKind: ThemeKind
    @Binding var selectedMode: AppearanceMode
    let palette: ThemePalette
    var onOpenRemoteItemsInViewer: ([ViewerItemDetail], Int) -> Void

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
            VStack(alignment: .leading, spacing: 20) {
                Label("Ajustes", systemImage: "gearshape")
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(palette.tx.color)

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
            HStack(spacing: 10) {
                Text("Modo:")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(palette.mu.color)
                Picker("Modo", selection: $selectedMode) {
                    ForEach(AppearanceMode.allCases, id: \.self) { m in
                        Text(m.displayName).tag(m)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(width: 170)
                Spacer()
                Button("Abrir carpeta de temas custom") {
                    openCustomThemesFolder()
                }
                .buttonStyle(.plain)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(palette.acc1.color)
            }

            LazyVGrid(columns: [GridItem(.adaptive(minimum: 170, maximum: 220), spacing: 10)], spacing: 10) {
                ForEach(ThemeKind.allCases, id: \.self) { kind in
                    let preview = SaturnTheme.palette(kind: kind, mode: selectedMode)
                    let isSelected = selectedKind == kind
                    Button(action: { selectedKind = kind }) {
                        VStack(alignment: .leading, spacing: 8) {
                            HStack(spacing: 6) {
                                Circle().fill(preview.appBg.color).frame(width: 16, height: 16)
                                    .overlay(Circle().stroke(preview.tx.color.opacity(0.4), lineWidth: 1))
                                Circle().fill(preview.acc1.color).frame(width: 16, height: 16)
                                Circle().fill(preview.acc2.color).frame(width: 16, height: 16)
                                Spacer()
                                if isSelected {
                                    Image(systemName: "checkmark.circle.fill")
                                        .foregroundStyle(palette.acc1.color)
                                }
                            }
                            Text(kind.displayName)
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(preview.tx.color)
                            Text("Contraste WCAG AA ≥ 4,5:1")
                                .font(.system(size: 10))
                                .foregroundStyle(preview.mu.color)
                        }
                        .padding(10)
                        .background(
                            RoundedRectangle(cornerRadius: 10)
                                .fill(preview.appBg.color)
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10)
                                        .stroke(isSelected ? palette.acc1.color : preview.mu.color.opacity(0.3), lineWidth: isSelected ? 2 : 1)
                                )
                        )
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    // MARK: - 2. Hardware y perfil M1 8 GB (§2.2)

    private var hardwareSection: some View {
        settingsCard(title: "Perfil de hardware Apple Silicon (§2.2)", icon: "cpu") {
            HStack(spacing: 12) {
                Text("Perfil:")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(palette.mu.color)
                Picker("Perfil", selection: $hardwareOverride) {
                    Text("Automático (\(hardware.tier.displayName))").tag("auto")
                    Text("Ligero (1,8 GiB)").tag("lightweight")
                    Text("Equilibrado (3,5 GiB)").tag("balanced")
                    Text("Completo (6,0 GiB)").tag("full")
                    Text("Híbrido Remoto (≤ 350 MB)").tag("remote")
                }
                .labelsHidden()
                .frame(maxWidth: 260)

                Spacer()

                Button(action: { store.releaseRAMCachesNow() }) {
                    Label("Liberar caché RAM", systemImage: "memorychip")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.mu.color.opacity(0.18)))
                }
                .buttonStyle(.plain)
            }

            Text("Detectado: \(String(format: "%.0f GB", Double(hardware.detectedRAMBytes) / Double(1 << 30))) RAM unificada · Techo IA \(String(format: "%.1f GiB", hardware.ramCeilingGiB)) · \(hardware.aiWorkers) worker(s) IA · \(hardware.thumbnailWorkers) workers miniaturas.")
                .font(.caption)
                .foregroundStyle(palette.mu.color)
        }
    }

    // MARK: - 3. Cliente Remoto Saturn (PC RTX 5070 Ti vía LAN / Tailscale, §6 y §7 M7)

    private var remoteServerSection: some View {
        settingsCard(title: "Cliente Remoto Saturn — PC RTX 5070 Ti (§6)", icon: "network") {
            HStack(spacing: 10) {
                TextField("URL del servidor (p.ej. http://192.168.68.72:8765)", text: $remoteBaseURL)
                    .textFieldStyle(.roundedBorder)
                SecureField("PIN", text: $remotePIN)
                    .textFieldStyle(.roundedBorder)
                    .frame(width: 110)

                Button(action: connectToRemoteServer) {
                    Label(isConnectingRemote ? "Conectando…" : "Conectar", systemImage: "link")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(Capsule().fill(palette.acc1.color))
                }
                .buttonStyle(.plain)
                .disabled(isConnectingRemote || remoteBaseURL.trimmingCharacters(in: .whitespaces).isEmpty)

                if remoteSession?.authenticated == true {
                    Button("Desconectar") { disconnectRemote() }
                        .buttonStyle(.plain)
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(palette.mu.color)
                }
            }

            if let session = remoteSession, session.authenticated {
                HStack(spacing: 10) {
                    Label("Conectado como \(session.name ?? "Saturn")", systemImage: "checkmark.circle.fill")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.acc1.color)
                    Text(session.soloLectura ? "Solo lectura" : "Lectura y escritura")
                        .font(.caption)
                        .foregroundStyle(palette.mu.color)
                    Spacer()
                    Button(action: loadRemoteGalleryPreview) {
                        Label("Cargar galería remota", systemImage: "photo.on.rectangle")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(palette.accInk.color)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 4)
                            .background(Capsule().fill(palette.acc2.color))
                    }
                    .buttonStyle(.plain)
                }
            }

            if let remoteStatusText {
                Text(remoteStatusText)
                    .font(.caption)
                    .foregroundStyle(palette.mu.color)
            }

            if !remoteItems.isEmpty {
                Divider().overlay(palette.mu.color.opacity(0.2))
                Text("Elementos remotos (\(remoteItems.count)) — clic para reproducir por streaming:")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(palette.mu.color)
                VStack(spacing: 4) {
                    ForEach(Array(remoteItems.prefix(20).enumerated()), id: \.element.id) { idx, item in
                        Button(action: { openRemoteInViewer(startIndex: idx) }) {
                            HStack(spacing: 8) {
                                Image(systemName: item.isVideo ? "play.circle.fill" : "photo")
                                    .foregroundStyle(palette.acc1.color)
                                Text(item.title)
                                    .font(.system(size: 12))
                                    .foregroundStyle(palette.tx.color)
                                    .lineLimit(1)
                                Spacer()
                                Text(item.isVideo ? "Streaming" : "Remoto")
                                    .font(.system(size: 10, weight: .medium))
                                    .foregroundStyle(palette.mu.color)
                            }
                            .padding(.horizontal, 8)
                            .padding(.vertical, 5)
                            .background(RoundedRectangle(cornerRadius: 6).fill(palette.mu.color.opacity(0.08)))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    // MARK: - 4. Catálogo y carpetas

    private var storageSection: some View {
        settingsCard(title: "Catálogo local (`catalog.db`)", icon: "cylinder.split.1x2") {
            HStack {
                Text(CatalogStore.defaultCatalogPath)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundStyle(palette.mu.color)
                    .textSelection(.enabled)
                Spacer()
                Button("Mostrar en Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: CatalogStore.defaultCatalogPath)])
                }
                .buttonStyle(.plain)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(palette.acc1.color)
            }
            Text("Carpetas vinculadas: \(store.linkedFolders.count) · Archivos indexados: \(store.facets.active)")
                .font(.caption)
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
                .font(.headline)
                .foregroundStyle(palette.tx.color)
            content()
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 14)
                .fill(palette.mu.color.opacity(0.08))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(palette.mu.color.opacity(0.2), lineWidth: 1))
        )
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
