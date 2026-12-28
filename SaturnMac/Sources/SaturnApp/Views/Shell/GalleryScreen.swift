import AppKit
import CoreGraphics
import SwiftUI
import SaturnCore
import SaturnDesign

// Hito M3/M4 (§7): sección «Galería» — NSCollectionView virtualizada (M3) con barra de tamaño
// independiente, barra flotante inferior de selección y apertura directa del visor nativo (M4)
// mediante doble clic, Return/Espacio o el botón «Abrir visor».

/// Generador demo determinista para la aceptación de la galería (§7 M3: 50k ítems a 60 FPS).
enum DemoGallerySource {
    /// Conteo con el que se hace la aceptación manual en Mac.
    static let acceptanceCount = 50_000

    // LCG sembrado: misma disposición en cada ejecución (capturas y medidas reproducibles).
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

    /// Loader de miniaturas sintéticas generado fuera del main actor (§8.5): respeta el
    /// aspecto del ítem para dar densidad visual real a la aceptación de FPS.
    static let demoThumbnailLoader: GalleryThumbnailLoader = { item in
        ThumbnailBox(image: syntheticImage(forID: item.id, pixelSize: 96, aspect: item.aspect))
    }

    /// Construye un `ViewerItemDetail` ligero a partir de un `GalleryItem` demo para probar M4.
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

    /// Mezcla FNV-1a + avalancha para que ítems contiguos (`demo-0`, `demo-1`, `demo-2`…)
    /// obtengan matices bien diferenciados en la galería demo (djb2 dejaba vecinos casi iguales).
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

/// Pantalla de la galería cableada al estado por vista (lo posee el Shell) más su barra flotante.
struct GalleryScreen: View {
    let palette: ThemePalette
    @Binding var mode: GalleryGridMode
    @Binding var tileWidth: CGFloat
    /// IDs seleccionados; la vista virtual sincroniza selección bidireccionalmente con AppKit.
    @Binding var selection: [String]
    var searchText: String = ""
    var onOpenInViewer: (([GalleryItem], Int) -> Void)? = nil

    // Datos demo generados una sola vez por proceso (static let): cambiar de sección no
    // los recalcula ni recarga la colección.
    private static let demoItems = DemoGallerySource.items()

    private var visibleItems: [GalleryItem] {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return Self.demoItems }
        return Self.demoItems.filter { $0.id.localizedCaseInsensitiveContains(query) }
    }

    var body: some View {
        let items = visibleItems
        VStack(spacing: 0) {
            SizeControlBar(mode: $mode, tileWidth: $tileWidth)
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
            Rectangle()
                .fill(palette.mu.color.opacity(0.25))
                .frame(height: 1)
            VirtualGalleryView(
                items: items,
                mode: mode,
                tileWidth: tileWidth,
                selection: $selection,
                thumbnailLoader: DemoGallerySource.demoThumbnailLoader,
                onActivateItem: { _, index in
                    onOpenInViewer?(items, index)
                })
        }
        .overlay(alignment: .bottom) {
            if !selection.isEmpty {
                floatingBar(items: items)
            }
        }
        .animation(.snappy, value: selection.count)
    }

    /// Barra flotante inferior (§7 M3/M4): recuento de selección, abrir visor y limpiar.
    private func floatingBar(items: [GalleryItem]) -> some View {
        HStack(spacing: 10) {
            Text("\(selection.count) seleccionados")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .monospacedDigit()

            if let firstSelected = selection.first,
               let idx = items.firstIndex(where: { $0.id == firstSelected }) {
                Button(action: { onOpenInViewer?(items, idx) }) {
                    Label("Abrir visor", systemImage: "eye")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 4)
                        .background(Capsule().fill(palette.mu.color.opacity(0.22)))
                }
                .buttonStyle(.plain)
            }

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
