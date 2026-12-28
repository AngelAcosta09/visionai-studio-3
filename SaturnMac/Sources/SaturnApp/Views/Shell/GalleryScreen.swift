import AppKit
import CoreGraphics
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Galería principal fiel a Saturn Windows (`index.html` + `app.css`):
// cabecera `.greet` tematizada (título + subtítulo) + chips de filtro (`Todo`, `Fotos`,
// `Vídeos`, `Favoritos`) + barra `.galeria-tam` alineada a la derecha + `NSCollectionView`
// virtualizada (50.000 ítems demo o biblioteca SQLite real) + barra flotante `.selbar`.

enum DemoGallerySource {
    static let acceptanceCount = 50_000

    private static func nextRand(_ state: inout UInt64) -> Double {
        state = state &* 2862933555777941757 &+ 3037000493
        return Double(state >> 40) / 16_777_216.0
    }

    static func items(count: Int = acceptanceCount, seed: UInt64 = 0x5EEDA1) -> [GalleryItem] {
        var state = seed == 0 ? 1 : seed
        var result = [GalleryItem]()
        result.reserveCapacity(count)
        for index in 0..<count {
            let aspect: CGFloat
            if index % 23 == 0 {
                aspect = 1.6 + CGFloat(nextRand(&state)) * 0.9
            } else {
                aspect = 0.55 + CGFloat(nextRand(&state)) * 1.05
            }
            result.append(GalleryItem(id: "demo-\(index)", aspect: aspect))
        }
        return result
    }

    static let demoThumbnailLoader: GalleryThumbnailLoader = { item in
        ThumbnailBox(image: syntheticImage(forID: item.id, pixelSize: 96, aspect: item.aspect))
    }

    static func viewerDetail(for item: GalleryItem, index: Int, total: Int) -> ViewerItemDetail {
        let width = 1200
        let height = max(200, Int((CGFloat(width) * item.aspect).rounded()))
        var similars: [ViewerSimilarItem] = []
        if index + 1 < total {
            similars.append(ViewerSimilarItem(
                id: "demo-\(index + 1)", title: "demo-\(index + 1).jpg", similarity: 0.94, targetIndex: index + 1))
        }
        if index - 1 >= 0 {
            similars.append(ViewerSimilarItem(
                id: "demo-\(index - 1)", title: "demo-\(index - 1).jpg", similarity: 0.88, targetIndex: index - 1))
        }
        return ViewerItemDetail(
            id: item.id,
            title: "\(item.id).jpg",
            path: nil,
            url: nil,
            kind: item.isVideo ? .video : .photo,
            width: width,
            height: height,
            sizeBytes: width * height / 3,
            aspect: item.aspect,
            favorite: false,
            tematica: nil,
            faces: [],
            similarItems: similars
        )
    }

    private static func rgbComponents(hueDegrees: Double) -> (CGFloat, CGFloat, CGFloat) {
        let saturation = 0.35
        let brightness = 0.78
        let h = hueDegrees / 60.0
        let sector = Int(floor(h)) % 6
        let f = h - floor(h)
        let v = CGFloat(brightness)
        let p = CGFloat(brightness * (1 - saturation))
        let q = CGFloat(brightness * (1 - f * saturation))
        let t = CGFloat(brightness * (1 - (1 - f) * saturation))
        switch sector {
        case 0: return (v, t, p)
        case 1: return (q, v, p)
        case 2: return (p, v, t)
        case 3: return (p, q, v)
        case 4: return (t, p, v)
        default: return (v, p, q)
        }
    }

    private static func stableHue(_ id: String) -> Double {
        var hash: UInt64 = 0xcbf29ce484222325
        for byte in id.utf8 {
            hash ^= UInt64(byte)
            hash = hash &* 0x100000001b3
        }
        hash ^= hash >> 33
        hash = hash &* 0xff51afd7ed558ccd
        hash ^= hash >> 33
        return Double(hash % 360)
    }

    static func syntheticImage(forID id: String, pixelSize: Int = 64, aspect: CGFloat = 1) -> NSImage? {
        let w = max(32, pixelSize)
        let safeAspect = aspect.isFinite && aspect > 0 ? min(max(aspect, 0.25), 4.0) : 1.0
        let h = max(32, Int((CGFloat(w) * safeAspect).rounded()))
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                  data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        let (r, g, b) = rgbComponents(hueDegrees: stableHue(id))
        context.setFillColor(red: r, green: g, blue: b, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: w, height: h))
        guard let cgImage = context.makeImage() else { return nil }
        return NSImage(cgImage: cgImage, size: NSSize(width: w, height: h))
    }
}

private enum QuickGalleryFilter: String, CaseIterable, Identifiable {
    case all = "Todo"
    case photos = "Fotos"
    case videos = "Vídeos"
    case favorites = "Favoritos"

    var id: String { rawValue }
    var icon: String {
        switch self {
        case .all: return "square.grid.2x2"
        case .photos: return "photo"
        case .videos: return "film"
        case .favorites: return "heart"
        }
    }
}

struct GalleryScreen: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec
    @Binding var mode: GalleryGridMode
    @Binding var tileWidth: CGFloat
    @Binding var selection: [String]
    var searchText: String = ""
    var onOpenDemoInViewer: (([GalleryItem], Int) -> Void)? = nil
    var onOpenFilesInViewer: (([FileRow], Int) -> Void)? = nil
    var onGoToFolders: (() -> Void)? = nil

    @State private var quickFilter: QuickGalleryFilter = .all
    @State private var sortOrder: GallerySort = .recent

    private static let demoItems = DemoGallerySource.items()

    private var filteredRealFiles: [FileRow] {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        let filtered = store.galleryFiles.filter { file in
            switch quickFilter {
            case .all: break
            case .photos: if file.isVideo == 1 { return false }
            case .videos: if file.isVideo == 0 { return false }
            case .favorites: if file.favorite == 0 { return false }
            }
            guard !query.isEmpty else { return true }
            return file.path.localizedCaseInsensitiveContains(query)
        }
        switch sortOrder {
        case .recent:
            return filtered.sorted { ($0.mtime ?? 0) > ($1.mtime ?? 0) }
        case .old:
            return filtered.sorted { ($0.mtime ?? 0) < ($1.mtime ?? 0) }
        case .name:
            return filtered.sorted {
                URL(fileURLWithPath: $0.path).lastPathComponent
                    .localizedCaseInsensitiveCompare(URL(fileURLWithPath: $1.path).lastPathComponent) == .orderedAscending
            }
        case .size:
            return filtered.sorted { ($0.size ?? 0) > ($1.size ?? 0) }
        case .tematica:
            return filtered
        }
    }

    private func sortLabel(_ s: GallerySort) -> String {
        switch s {
        case .recent: return "Reciente"
        case .old: return "Antigua"
        case .name: return "Nombre"
        case .size: return "Peso"
        case .tematica: return "Temática"
        }
    }

    private var visibleDemoItems: [GalleryItem] {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return Self.demoItems }
        return Self.demoItems.filter { $0.id.localizedCaseInsensitiveContains(query) }
    }

    var body: some View {
        let usingReal = store.hasRealLibrary
        let realFiles = usingReal ? filteredRealFiles : []
        let items: [GalleryItem] = usingReal
            ? realFiles.map(CatalogStore.galleryItem(from:))
            : visibleDemoItems
        let realByID = usingReal
            ? Dictionary(uniqueKeysWithValues: realFiles.map { ("file-\($0.id)", $0) })
            : [:]
        let loader: GalleryThumbnailLoader = usingReal
            ? store.makeThumbnailLoader(for: realByID)
            : DemoGallerySource.demoThumbnailLoader

        let hPad: CGFloat = spec.isHyperGlass ? 18 : 6
        VStack(spacing: 0) {
            // Cabecera `.greet` fiel a Saturn Windows
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    galleryTitleText
                    Text(
                        usingReal
                            ? "\(realFiles.count) elementos en tu biblioteca local"
                            : "Vista de demostración · 50.000 ítems virtualizados"
                    )
                    .font(spec.bodyFont(size: 12))
                    .foregroundStyle(spec.palette.mu.color)
                }
                Spacer()
                if !usingReal, let onGoToFolders {
                    SaturnChipButton(
                        title: "Vincular carpeta",
                        systemImage: "folder.badge.plus",
                        isActive: true,
                        spec: spec,
                        compact: true,
                        action: onGoToFolders
                    )
                }
            }
            .padding(.horizontal, hPad)
            .padding(.top, spec.isHyperGlass ? 14 : 6)
            .padding(.bottom, 8)

            // Fila de filtros + orden + barra `.galeria-tam` alineada a la derecha
            HStack(spacing: 8) {
                ForEach(QuickGalleryFilter.allCases) { f in
                    SaturnChipButton(
                        title: f.rawValue,
                        systemImage: f.icon,
                        isActive: quickFilter == f,
                        spec: spec,
                        compact: true
                    ) {
                        quickFilter = f
                    }
                }

                Menu {
                    ForEach([GallerySort.recent, .old, .name, .size], id: \.self) { option in
                        Button {
                            sortOrder = option
                        } label: {
                            if sortOrder == option {
                                Label(sortLabel(option), systemImage: "checkmark")
                            } else {
                                Text(sortLabel(option))
                            }
                        }
                    }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "arrow.up.arrow.down")
                            .font(.system(size: 10, weight: .semibold))
                        Text(spec.isVaporwave ? sortLabel(sortOrder).uppercased() : sortLabel(sortOrder))
                            .font(spec.bodyFont(size: 11, weight: .medium))
                            .tracking(spec.isVaporwave ? 1.2 : 0)
                    }
                    .foregroundStyle(spec.palette.tx.color)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5.5)
                    .background {
                        let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                        if spec.isNeumorphic {
                            shape.fill(spec.surfaceSoft)
                                .shadow(color: spec.shadowDark, radius: 5, x: 3.5, y: 3.5)
                                .shadow(color: spec.shadowLight, radius: 5, x: -3.5, y: -3.5)
                        } else {
                            shape.fill(spec.surfaceSoft)
                                .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        }
                    }
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("Orden de la galería")

                Spacer(minLength: 10)
                SizeControlBar(mode: $mode, tileWidth: $tileWidth, spec: spec)
            }
            .padding(.horizontal, hPad)
            .padding(.bottom, 10)

            VirtualGalleryView(
                items: items,
                mode: mode,
                tileWidth: tileWidth,
                itemSpacing: 10,
                tileCornerRadius: spec.tileRadius,
                accentColor: spec.nsAccentColor,
                selection: $selection,
                thumbnailLoader: loader,
                onActivateItem: { _, index in
                    if usingReal {
                        onOpenFilesInViewer?(realFiles, index)
                    } else {
                        onOpenDemoInViewer?(items, index)
                    }
                })
            .padding(.horizontal, hPad)
        }
        .overlay(alignment: .bottom) {
            if !selection.isEmpty {
                floatingBar(items: items, usingReal: usingReal, realFiles: realFiles, realByID: realByID)
            }
        }
        .animation(.snappy, value: selection.count)
    }

    @ViewBuilder
    private var galleryTitleText: some View {
        let title = spec.isVaporwave ? "GALERÍA" : "Galería"
        if spec.isVaporwave {
            Text(title)
                .font(spec.displayFont(size: 24))
                .foregroundStyle(
                    LinearGradient(
                        colors: [
                            Color(red: 1, green: 113/255, blue: 206/255),
                            Color(red: 185/255, green: 103/255, blue: 1),
                            Color(red: 1/255, green: 205/255, blue: 254/255),
                        ],
                        startPoint: .leading,
                        endPoint: .trailing
                    )
                )
                .shadow(color: spec.palette.acc1.color.opacity(0.45), radius: 8)
        } else if spec.isHorror {
            Text(title)
                .font(spec.displayFont(size: 26))
                .foregroundStyle(spec.palette.tx.color)
                .shadow(color: spec.isDark ? spec.palette.acc1.color.opacity(0.45) : .clear, radius: 10)
        } else {
            Text(title)
                .font(spec.displayFont(size: 22, weight: .bold))
                .foregroundStyle(spec.palette.tx.color)
        }
    }

    private func floatingBar(
        items: [GalleryItem],
        usingReal: Bool,
        realFiles: [FileRow],
        realByID: [String: FileRow]
    ) -> some View {
        let selectedRealIds = selection.compactMap { realByID[$0]?.id }

        return HStack(spacing: 8) {
            Text("\(selection.count) seleccionados")
                .font(spec.bodyFont(size: 12, weight: .semibold))
                .foregroundStyle(spec.palette.tx.color)
                .monospacedDigit()

            SaturnChipButton(title: "Todo", systemImage: "checkmark.circle", isActive: false, spec: spec, compact: true) {
                selection = Array(items.prefix(5000).map(\.id))
            }

            if let firstSelected = selection.first,
               let idx = items.firstIndex(where: { $0.id == firstSelected }) {
                SaturnChipButton(title: "Ver", systemImage: "eye", isActive: false, spec: spec, compact: true) {
                    if usingReal {
                        onOpenFilesInViewer?(realFiles, idx)
                    } else {
                        onOpenDemoInViewer?(items, idx)
                    }
                }
            }

            if usingReal, !selectedRealIds.isEmpty {
                SaturnChipButton(title: "Favorito", systemImage: "heart", isActive: false, spec: spec, compact: true) {
                    for fid in selectedRealIds {
                        store.setFavorite(fileId: fid, favorite: true)
                    }
                }

                if !store.albums.isEmpty {
                    Menu {
                        ForEach(store.albums) { album in
                            Button(album.name) {
                                store.addToAlbum(albumId: album.id, fileIds: selectedRealIds)
                            }
                        }
                    } label: {
                        Label("Álbum", systemImage: "square.grid.2x2")
                            .font(spec.bodyFont(size: 11, weight: .semibold))
                            .foregroundStyle(spec.palette.tx.color)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 5)
                            .background(RoundedRectangle(cornerRadius: spec.controlRadius).fill(spec.surfaceSoft))
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                }

                SaturnChipButton(title: "Papelera", systemImage: "trash", isActive: false, spec: spec, compact: true) {
                    store.moveToTrash(fileIds: selectedRealIds)
                    selection = []
                }
            }

            SaturnChipButton(title: "Limpiar", isActive: true, spec: spec, compact: true) {
                selection = []
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .saturnPanel(spec, radius: spec.controlRadius)
        .padding(.bottom, 16)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}
