import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnMedia
import SaturnRemote

// Vista nativa de Ajustes + hoja rápida de conexión a otro servidor Saturn.
// Permite conectar SaturnMac a cualquier servidor Saturn (PC Windows u otro equipo en LAN
// o Tailscale), elegir entre Solo local / Local + Servidor / Solo servidor, gestionar
// carpetas locales del Mac y ajustar apariencia.

struct SettingsScreen: View {
    let palette: ThemePalette
    @ObservedObject var appState: SaturnAppState
    @Binding var themeKind: ThemeKind
    @Binding var appearanceMode: AppearanceMode

    private var sourceModeBinding: Binding<GallerySourceMode> {
        Binding(
            get: { appState.sourceMode },
            set: { newMode in
                Task { await appState.setSourceMode(newMode) }
            }
        )
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Ajustes")
                        .font(.title2.weight(.bold))
                        .foregroundStyle(palette.tx.color)
                    Text("Conexión con otros servidores Saturn, modo de galería, carpetas locales y apariencia.")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                }

                remoteServerCard
                gallerySourceModeCard
                localFoldersCard
                appearanceAndHardwareCard
            }
            .padding(24)
            .frame(maxWidth: 860, alignment: .leading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    // MARK: - 1) Conexión a otro servidor Saturn

    private var remoteServerCard: some View {
        settingsCard(
            title: "Conectar con otro servidor Saturn",
            subtitle: "Conecta este Mac a tu PC u otro Saturn en red local (Wi-Fi/LAN) o Tailscale."
        ) {
            if let srv = appState.connectedServer {
                HStack(spacing: 12) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.title3)
                        .foregroundStyle(.green)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Conectado a \(srv.serverName)")
                            .font(.headline)
                            .foregroundStyle(palette.tx.color)
                        Text(connectedDetailText(srv))
                            .font(.caption)
                            .foregroundStyle(palette.mu.color)
                    }
                    Spacer()
                    Button("Actualizar") {
                        Task { await appState.refreshGallery() }
                    }
                    .buttonStyle(.bordered)
                    Button("Desconectar", role: .destructive) {
                        Task { await appState.disconnectServer() }
                    }
                    .buttonStyle(.bordered)
                }
                .padding(12)
                .background(
                    RoundedRectangle(cornerRadius: 10)
                        .fill(Color.green.opacity(0.10))
                        .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color.green.opacity(0.35), lineWidth: 1))
                )
            }

            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 10) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Dirección del servidor (IP o URL)")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(palette.mu.color)
                        TextField("http://192.168.1.50:8765", text: $appState.connectURLInput)
                            .textFieldStyle(.roundedBorder)
                    }
                    .frame(maxWidth: .infinity)

                    VStack(alignment: .leading, spacing: 4) {
                        Text("Clave / PIN")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(palette.mu.color)
                        SecureField("PIN de 6 dígitos", text: $appState.connectPINInput)
                            .textFieldStyle(.roundedBorder)
                    }
                    .frame(width: 180)
                }

                Toggle(
                    "Aceptar certificados HTTPS autofirmados en LAN / Tailscale",
                    isOn: $appState.connectAllowInsecureTLS
                )
                .font(.callout)
                .foregroundStyle(palette.tx.color)

                HStack(spacing: 10) {
                    Button {
                        Task {
                            await appState.connectToServer(
                                url: appState.connectURLInput,
                                pin: appState.connectPINInput,
                                allowInsecureTLS: appState.connectAllowInsecureTLS
                            )
                        }
                    } label: {
                        if appState.isConnectingRemote {
                            ProgressView().controlSize(.small)
                        } else {
                            Label("Conectar", systemImage: "link")
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(palette.acc1.color)
                    .disabled(appState.isConnectingRemote || appState.connectURLInput.trimmingCharacters(in: .whitespaces).isEmpty)

                    Button {
                        Task {
                            await appState.testConnection(
                                url: appState.connectURLInput,
                                allowInsecureTLS: appState.connectAllowInsecureTLS
                            )
                        }
                    } label: {
                        Label("Probar conexión", systemImage: "wifi")
                    }
                    .buttonStyle(.bordered)
                    .disabled(appState.isConnectingRemote || appState.connectURLInput.trimmingCharacters(in: .whitespaces).isEmpty)
                }

                if let msg = appState.testConnectionMessage {
                    Label(msg, systemImage: "checkmark.circle")
                        .font(.caption)
                        .foregroundStyle(.green)
                }
                if let err = appState.remoteError {
                    Label(err, systemImage: "exclamationmark.triangle.fill")
                        .font(.caption)
                        .foregroundStyle(.red)
                }
            }

            if !appState.savedProfiles.isEmpty {
                Divider()
                VStack(alignment: .leading, spacing: 8) {
                    Text("Servidores guardados")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.mu.color)
                    ForEach(appState.savedProfiles) { profile in
                        let isCurrent = appState.connectedServer?.baseURL.lowercased() == profile.baseURL.lowercased()
                        HStack(spacing: 10) {
                            Image(systemName: isCurrent ? "checkmark.circle.fill" : "server.rack")
                                .foregroundStyle(isCurrent ? .green : palette.acc1.color)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(profile.name)
                                    .font(.callout.weight(.medium))
                                    .foregroundStyle(palette.tx.color)
                                Text(profile.baseURL)
                                    .font(.caption.monospaced())
                                    .foregroundStyle(palette.mu.color)
                            }
                            Spacer()
                            if !isCurrent {
                                Button("Conectar") {
                                    Task { await appState.connectSavedProfile(profile) }
                                }
                                .buttonStyle(.borderedProminent)
                                .tint(palette.acc1.color)
                                .controlSize(.small)
                            }
                            Button(role: .destructive) {
                                Task { await appState.removeSavedProfile(profile) }
                            } label: {
                                Image(systemName: "trash")
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                            .help("Eliminar servidor guardado")
                        }
                        .padding(.vertical, 4)
                    }
                }
            }
        }
    }

    private func connectedDetailText(_ srv: RemoteConnectionSnapshot) -> String {
        var parts = [srv.baseURL]
        if let st = appState.remoteStatus {
            parts.append("\(st.fotos) fotos · \(st.videos) vídeos")
        }
        parts.append(srv.isReadOnly ? "Solo lectura" : "Edición permitida")
        return parts.joined(separator: " · ")
    }

    // MARK: - 2) Modo de galería (Solo local / Local + Servidor / Solo servidor)

    private var gallerySourceModeCard: some View {
        settingsCard(
            title: "Origen de la galería",
            subtitle: "Elige qué bibliotecas mostrar en la pestaña Galería (también puedes cambiarlo al instante desde la propia Galería)."
        ) {
            Picker("Origen de la galería", selection: sourceModeBinding) {
                ForEach(GallerySourceMode.allCases) { option in
                    Text(option.displayName).tag(option)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()

            VStack(alignment: .leading, spacing: 4) {
                Text("• Solo local: muestra únicamente las carpetas vinculadas de este Mac.")
                Text("• Local + Servidor: combina tu galería local del Mac y la del servidor Saturn conectado (etiquetadas como MAC / SRV).")
                Text("• Solo servidor: muestra únicamente la galería remota del servidor Saturn conectado.")
            }
            .font(.caption)
            .foregroundStyle(palette.mu.color)
        }
    }

    // MARK: - 3) Carpetas locales del Mac

    private var localFoldersCard: some View {
        settingsCard(
            title: "Carpetas locales del Mac",
            subtitle: "Vincula carpetas locales para verlas en modo «Solo local» o combinadas en «Local + Servidor»."
        ) {
            HStack(spacing: 10) {
                Button {
                    appState.pickAndAddLocalFolders()
                } label: {
                    Label("Añadir carpeta local…", systemImage: "folder.badge.plus")
                }
                .buttonStyle(.borderedProminent)
                .tint(palette.acc1.color)
                .disabled(appState.isScanningLocal)

                Button {
                    Task { await appState.rescanAllLocalFolders() }
                } label: {
                    Label("Reescanear", systemImage: "arrow.clockwise")
                }
                .buttonStyle(.bordered)
                .disabled(appState.isScanningLocal || appState.linkedFolders.isEmpty)

                if appState.isScanningLocal {
                    ProgressView().controlSize(.small)
                }
            }

            if let msg = appState.localScanStatus {
                Text(msg)
                    .font(.caption)
                    .foregroundStyle(palette.mu.color)
            }

            if appState.linkedFolders.isEmpty {
                Text("No hay carpetas locales vinculadas todavía.")
                    .font(.callout)
                    .foregroundStyle(palette.mu.color)
            } else {
                ForEach(appState.linkedFolders) { folder in
                    HStack(spacing: 10) {
                        Image(systemName: "folder")
                            .foregroundStyle(palette.acc1.color)
                        Text(folder.path)
                            .font(.caption.monospaced())
                            .foregroundStyle(palette.tx.color)
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Spacer()
                        Button("Desvincular", role: .destructive) {
                            Task { await appState.unlinkLocalFolder(path: folder.path) }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                    }
                }
            }
        }
    }

    // MARK: - 4) Apariencia y perfil de hardware

    private var appearanceAndHardwareCard: some View {
        settingsCard(
            title: "Apariencia y equipo",
            subtitle: "Perfil detectado automáticamente según la memoria unificada del Mac."
        ) {
            HStack(spacing: 16) {
                Picker("Tema", selection: $themeKind) {
                    ForEach(ThemeKind.allCases, id: \.self) { option in
                        Text(option.displayName).tag(option)
                    }
                }
                .frame(width: 220)

                Picker("Modo", selection: $appearanceMode) {
                    ForEach(AppearanceMode.allCases, id: \.self) { option in
                        Text(option.displayName).tag(option)
                    }
                }
                .pickerStyle(.segmented)
                .frame(width: 180)
            }

            let hw = appState.hardwareProfile
            let ramGB = Double(hw.detectedRAMBytes) / Double(1 << 30)
            Text(
                String(
                    format: "Perfil %@ · RAM detectada: %.0f GB · Techo local: %.1f GiB · Workers miniaturas: %d",
                    hw.tier.displayName, ramGB, hw.ramCeilingGiB, hw.thumbnailWorkers
                )
            )
            .font(.caption)
            .foregroundStyle(palette.mu.color)
        }
    }

    // MARK: - Contenedor visual reutilizable

    private func settingsCard<Content: View>(
        title: String,
        subtitle: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.headline)
                    .foregroundStyle(palette.tx.color)
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(palette.mu.color)
            }
            content()
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 14)
                .fill(palette.mu.color.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 14)
                        .stroke(palette.mu.color.opacity(0.22), lineWidth: 1)
                )
        )
    }
}

// MARK: - Hoja rápida para conectar desde la barra superior o la Galería

struct RemoteConnectSheet: View {
    let palette: ThemePalette
    @ObservedObject var appState: SaturnAppState
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Label("Conectar a otro servidor Saturn", systemImage: "server.rack")
                    .font(.headline)
                    .foregroundStyle(palette.tx.color)
                Spacer()
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "xmark")
                }
                .buttonStyle(.plain)
            }

            Text("Activa el «Servidor Saturn» en Ajustes de tu otro equipo y escribe aquí su IP/URL (LAN o Tailscale) y su PIN.")
                .font(.caption)
                .foregroundStyle(palette.mu.color)

            VStack(alignment: .leading, spacing: 8) {
                Text("Dirección del servidor")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(palette.mu.color)
                TextField("http://192.168.1.50:8765", text: $appState.connectURLInput)
                    .textFieldStyle(.roundedBorder)

                Text("Clave / PIN")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(palette.mu.color)
                SecureField("PIN", text: $appState.connectPINInput)
                    .textFieldStyle(.roundedBorder)

                Toggle("Aceptar certificado HTTPS autofirmado", isOn: $appState.connectAllowInsecureTLS)
                    .font(.caption)
            }

            if let msg = appState.testConnectionMessage {
                Label(msg, systemImage: "checkmark.circle")
                    .font(.caption)
                    .foregroundStyle(.green)
            }
            if let err = appState.remoteError {
                Label(err, systemImage: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(.red)
            }

            if !appState.savedProfiles.isEmpty {
                Divider()
                VStack(alignment: .leading, spacing: 6) {
                    Text("Servidores guardados")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.mu.color)
                    ForEach(appState.savedProfiles) { prof in
                        HStack {
                            VStack(alignment: .leading, spacing: 1) {
                                Text(prof.name).font(.caption.weight(.semibold))
                                Text(prof.baseURL).font(.caption2.monospaced()).foregroundStyle(palette.mu.color)
                            }
                            Spacer()
                            Button("Usar") {
                                Task { await appState.connectSavedProfile(prof) }
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
                        }
                    }
                }
            }

            HStack {
                Button("Probar") {
                    Task {
                        await appState.testConnection(
                            url: appState.connectURLInput,
                            allowInsecureTLS: appState.connectAllowInsecureTLS
                        )
                    }
                }
                .buttonStyle(.bordered)
                .disabled(appState.isConnectingRemote || appState.connectURLInput.trimmingCharacters(in: .whitespaces).isEmpty)

                Spacer()

                Button("Cancelar") { dismiss() }
                    .buttonStyle(.bordered)

                Button {
                    Task {
                        await appState.connectToServer(
                            url: appState.connectURLInput,
                            pin: appState.connectPINInput,
                            allowInsecureTLS: appState.connectAllowInsecureTLS
                        )
                    }
                } label: {
                    if appState.isConnectingRemote {
                        ProgressView().controlSize(.small)
                    } else {
                        Text("Conectar")
                    }
                }
                .buttonStyle(.borderedProminent)
                .tint(palette.acc1.color)
                .disabled(appState.isConnectingRemote || appState.connectURLInput.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 440)
    }
}
