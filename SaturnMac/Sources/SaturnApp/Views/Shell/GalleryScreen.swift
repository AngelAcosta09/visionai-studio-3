import AppKit
import CoreGraphics
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnRemote

// Sección «Galería» de SaturnMac:
//  - Selector de origen en barra superior: Solo local · Local + Servidor · Solo servidor
//  - Filtros rápidos (Favoritas, Vídeos, Fotos), orden, barra de tamaño independiente
//  - Conexión rápida inline si se elige un modo de servidor sin sesión activa
//  - Galería virtualizada NSCollectionView (local ImageIO + remoto HTTP con caché)

struct GalleryScreen: View {
    let palette: ThemePalette
    @ObservedObject var appState: SaturnAppState
    @Binding var mode: GalleryGridMode
    @Binding var tileWidth: CGFloat
    @Binding var selection: [String]
    var onOpenSettings: () -> Void

    private var sourceModeBinding: Binding<GallerySourceMode> {
        Binding(
            get: { appState.sourceMode },
            set: { newMode in
                Task { await appState.setSourceMode(newMode) }
            }
        )
    }

    var body: some View {
        VStack(spacing: 0) {
            sourceAndFilterBar
                .padding(.horizontal, 10)
                .padding(.top, 8)
                .padding(.bottom, 5)

            HStack(spacing: 10) {
                SizeControlBar(mode: $mode, tileWidth: $tileWidth)
                Spacer(minLength: 8)
                summaryLabel
            }
            .padding(.horizontal, 10)
            .padding(.bottom, 6)

            Rectangle()
                .fill(palette.mu.color.opacity(0.25))
                .frame(height: 1)

            if let err = appState.galleryError {
                inlineNotice(text: err, isError: true)
            } else if appState.sourceMode == .localAndServer && appState.connectedServer == nil && !appState.galleryItems.isEmpty {
                disconnectedCombinedBanner
            }

            if let scanMsg = appState.localScanStatus, appState.isScanningLocal {
                inlineNotice(text: scanMsg, isError: false)
            }

            galleryBody
        }
        .overlay(alignment: .bottom) {
            if !selection.isEmpty {
                floatingBar
            }
        }
        .animation(.snappy, value: selection.count)
    }

    // MARK: - Barra de origen (Local / Local + Servidor / Solo servidor) y filtros

    private var sourceAndFilterBar: some View {
        HStack(spacing: 10) {
            Picker("Origen", selection: sourceModeBinding) {
                ForEach(GallerySourceMode.allCases) { option in
                    Text(option.displayName).tag(option)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()
            .help("Elige si quieres ver solo tu galería local, combinarla con el servidor Saturn o ver únicamente la del servidor.")

            Divider().frame(height: 16)

            filterChip(title: "Favoritas", systemImage: "heart.fill", active: appState.onlyFavorites) {
                Task { await appState.toggleFavoritesFilter() }
            }
            filterChip(title: "Vídeos", systemImage: "play.rectangle", active: appState.mediaType == 1) {
                Task { await appState.setMediaTypeFilter(1) }
            }
            filterChip(title: "Fotos", systemImage: "photo", active: appState.mediaType == 0) {
                Task { await appState.setMediaTypeFilter(0) }
            }

            Menu {
                ForEach(UnifiedGallerySort.allCases) { option in
                    Button {
                        Task { await appState.setSort(option) }
                    } label: {
                        if appState.sort == option {
                            Label(option.displayName, systemImage: "checkmark")
                        } else {
                            Text(option.displayName)
                        }
                    }
                }
            } label: {
                Label(appState.sort.displayName, systemImage: "arrow.up.arrow.down")
                    .font(.system(size: 11.5, weight: .medium))
            }
            .fixedSize()

            Spacer(minLength: 6)

            if appState.sourceMode.includesLocal {
                Button {
                    appState.pickAndAddLocalFolders()
                } label: {
                    Label("Añadir carpeta", systemImage: "folder.badge.plus")
                        .font(.system(size: 11.5, weight: .medium))
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }

            if appState.connectedServer == nil {
                Button {
                    appState.showConnectSheet = true
                } label: {
                    Label("Conectar Saturn", systemImage: "server.rack")
                        .font(.system(size: 11.5, weight: .semibold))
                }
                .buttonStyle(.borderedProminent)
                .tint(palette.acc1.color)
                .controlSize(.small)
            }

            Button {
                Task { await appState.refreshGallery() }
            } label: {
                Image(systemName: "arrow.clockwise")
                    .font(.system(size: 11.5, weight: .medium))
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
            .help("Actualizar galería")
            .disabled(appState.isLoadingGallery)
        }
    }

    private func filterChip(
        title: String, systemImage: String, active: Bool, action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Label(title, systemImage: systemImage)
                .font(.system(size: 11.5, weight: active ? .semibold : .medium))
                .foregroundStyle(active ? palette.accInk.color : palette.tx.color)
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(
                    Capsule().fill(active ? palette.acc1.color : palette.mu.color.opacity(0.14))
                )
        }
        .buttonStyle(.plain)
    }

    private var summaryLabel: some View {
        HStack(spacing: 6) {
            if appState.isLoadingGallery {
                ProgressView().controlSize(.small)
            }
            Text(summaryText)
                .font(.system(size: 11.5, weight: .medium))
                .foregroundStyle(palette.mu.color)
                .monospacedDigit()
                .lineLimit(1)
        }
    }

    private var summaryText: String {
        switch appState.sourceMode {
        case .localOnly:
            return "\(appState.localTotal) archivo\(appState.localTotal == 1 ? "" : "s") locales"
        case .serverOnly:
            if let srv = appState.connectedServer {
                if appState.remoteLoadedCount < appState.remoteTotal {
                    return "\(srv.serverName): \(appState.remoteLoadedCount) de \(appState.remoteTotal)"
                }
                return "\(srv.serverName): \(appState.remoteTotal) archivos"
            }
            return "Sin servidor conectado"
        case .localAndServer:
            if let srv = appState.connectedServer {
                return "\(appState.localTotal) locales · \(appState.remoteTotal) en \(srv.serverName)"
            }
            return "\(appState.localTotal) locales · servidor desconectado"
        }
    }

    // MARK: - Cuerpo principal de la galería

    @ViewBuilder
    private var galleryBody: some View {
        if appState.sourceMode == .serverOnly && appState.connectedServer == nil {
            serverNotConnectedEmptyState
        } else if appState.galleryItems.isEmpty && !appState.isLoadingGallery {
            emptyLibraryState
        } else {
            VStack(spacing: 0) {
                VirtualGalleryView(
                    items: appState.galleryItems,
                    mode: mode,
                    tileWidth: tileWidth,
                    reloadToken: appState.galleryReloadToken,
                    selection: $selection,
                    thumbnailLoader: appState.makeThumbnailLoader(),
                    onOpenItem: { id in appState.openViewer(for: id) }
                )

                if appState.sourceMode.includesServer && appState.remoteLoadedCount < appState.remoteTotal {
                    HStack(spacing: 10) {
                        Text("Mostrando \(appState.remoteLoadedCount) de \(appState.remoteTotal) archivos del servidor")
                            .font(.system(size: 11.5))
                            .foregroundStyle(palette.mu.color)
                            .monospacedDigit()
                        Button {
                            Task { await appState.loadMoreRemote() }
                        } label: {
                            if appState.isLoadingMoreRemote {
                                ProgressView().controlSize(.small)
                            } else {
                                Text("Cargar más (+500)")
                                    .font(.system(size: 11.5, weight: .semibold))
                            }
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .disabled(appState.isLoadingMoreRemote)
                    }
                    .padding(.vertical, 8)
                }
            }
        }
    }

    private var serverNotConnectedEmptyState: some View {
        VStack(spacing: 14) {
            Image(systemName: "server.rack")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text("Conecta con otro servidor Saturn")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)
            Text("Introduce la dirección LAN o Tailscale (por ejemplo http://192.168.1.50:8765) y el PIN de tu otro Saturn para ver su galería aquí.")
                .font(.callout)
                .foregroundStyle(palette.mu.color)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 440)

            HStack(spacing: 10) {
                Button {
                    appState.showConnectSheet = true
                } label: {
                    Label("Conectar ahora…", systemImage: "link")
                }
                .buttonStyle(.borderedProminent)
                .tint(palette.acc1.color)

                Button {
                    onOpenSettings()
                } label: {
                    Label("Abrir Ajustes", systemImage: "gearshape")
                }
                .buttonStyle(.bordered)
            }

            if !appState.savedProfiles.isEmpty {
                VStack(spacing: 6) {
                    Text("Servidores guardados")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.mu.color)
                    ForEach(appState.savedProfiles) { prof in
                        Button {
                            Task { await appState.connectSavedProfile(prof) }
                        } label: {
                            HStack(spacing: 8) {
                                Image(systemName: "server.rack")
                                Text(prof.name).fontWeight(.medium)
                                Text(prof.baseURL).foregroundStyle(palette.mu.color)
                            }
                            .font(.caption)
                        }
                        .buttonStyle(.bordered)
                    }
                }
                .padding(.top, 4)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
    }

    private var emptyLibraryState: some View {
        VStack(spacing: 14) {
            Image(systemName: appState.searchText.isEmpty ? "photo.stack" : "magnifyingglass")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text(appState.searchText.isEmpty ? "Tu galería está vacía" : "Sin resultados")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)
            Text(
                appState.searchText.isEmpty
                    ? "Añade una carpeta local de este Mac o conéctate a otro servidor Saturn en tu red local o Tailscale."
                    : "Prueba con otro término de búsqueda o limpia los filtros activos."
            )
            .font(.callout)
            .foregroundStyle(palette.mu.color)
            .multilineTextAlignment(.center)
            .frame(maxWidth: 440)

            HStack(spacing: 10) {
                Button {
                    appState.pickAndAddLocalFolders()
                } label: {
                    Label("Añadir carpeta local…", systemImage: "folder.badge.plus")
                }
                .buttonStyle(.borderedProminent)
                .tint(palette.acc1.color)

                Button {
                    appState.showConnectSheet = true
                } label: {
                    Label("Conectar a otro Saturn…", systemImage: "server.rack")
                }
                .buttonStyle(.bordered)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
    }

    private var disconnectedCombinedBanner: some View {
        HStack(spacing: 10) {
            Image(systemName: "wifi.slash")
                .foregroundStyle(palette.acc1.color)
            Text("Modo «Local + Servidor»: mostrando tu galería local. Conecta tu servidor Saturn para combinar ambas bibliotecas.")
                .font(.system(size: 12))
                .foregroundStyle(palette.tx.color)
            Spacer()
            Button("Conectar…") {
                appState.showConnectSheet = true
            }
            .buttonStyle(.borderedProminent)
            .tint(palette.acc1.color)
            .controlSize(.small)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(palette.acc1.color.opacity(0.12))
    }

    private func inlineNotice(text: String, isError: Bool) -> some View {
        HStack(spacing: 8) {
            Image(systemName: isError ? "exclamationmark.triangle.fill" : "info.circle.fill")
                .foregroundStyle(isError ? Color.red : palette.acc1.color)
            Text(text)
                .font(.system(size: 12))
                .foregroundStyle(palette.tx.color)
                .lineLimit(2)
            Spacer()
            if isError {
                Button("Reintentar") {
                    Task { await appState.refreshGallery() }
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 7)
        .background((isError ? Color.red : palette.acc1.color).opacity(0.12))
    }

    // MARK: - Barra flotante inferior de selección

    private var floatingBar: some View {
        HStack(spacing: 10) {
            Text("\(selection.count) seleccionado\(selection.count == 1 ? "" : "s")")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .monospacedDigit()

            Button {
                let ids = selection
                Task { await appState.setFavoriteForSelection(ids, favorite: true) }
            } label: {
                Label("Favorito", systemImage: "heart")
                    .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.bordered)
            .controlSize(.small)

            Button {
                let ids = selection
                selection = []
                Task { await appState.moveSelectionToTrash(ids) }
            } label: {
                Label("Papelera", systemImage: "trash")
                    .font(.system(size: 12, weight: .medium))
            }
            .buttonStyle(.bordered)
            .controlSize(.small)

            Button(action: { selection = [] }) {
                Text("Limpiar")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.accInk.color)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 4)
                    .background(Capsule().fill(palette.acc1.color))
            }
            .buttonStyle(.plain)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(
            Capsule()
                .fill(palette.appBg.color.opacity(0.95))
                .overlay(Capsule().stroke(palette.mu.color.opacity(0.3), lineWidth: 1))
                .shadow(color: .black.opacity(0.25), radius: 8, y: 2)
        )
        .padding(.bottom, 14)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}
