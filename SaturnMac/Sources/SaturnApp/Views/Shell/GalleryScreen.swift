import AppKit
import CoreGraphics
import SwiftUI
import SaturnDesign

// Hito M3 (§7): sección «Galería» — NSCollectionView virtualizada (Lote A de M3) con su barra
// de tamaño independiente y la barra flotante inferior de selección. La fuente de datos es
// DEMO por ahora: generador determinista, sin SQLite. El target SaturnApp solo depende de
// SaturnCore + SaturnDesign (§3); el cableado del catálogo real llegará al enlazar
// SaturnStorage/SaturnMedia (se añade esa dependencia en su momento).

/// Generador demo determinista para la aceptación de la galería (§7 M3: 50k ítems a 60 FPS).
enum DemoGallerySource {
    /// Contado con el que se hace la aceptación manual en Mac.
    static let acceptanceCount = 50_000

    // LCG sembrado: misma disposición en cada ejecución (capturas y medidas reproducibles).
    private static func nextRand(_ state: inout UInt64) -> Double {
        state = state &* 2862933555777941757 &+ 3037000493
        return Double(state >> 40) / 16_777_216.0 // [0, 1) con ~24 bits de entropía por tiro
    }

    static func items(count: Int = acceptanceCount, seed: UInt64 = 0x5EEDA1) -> [GalleryItem] {
        var state = seed == 0 ? 1 : seed
        var result = [GalleryItem]()
        result.reserveCapacity(count)
        for index in 0..<count {
            // Aspect (alto/ancho) del modelo de galería: banda normal y, cada 23, panorama.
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

    /// Loader de miniaturas sintéticas (64×64) generado fuera del main actor (§8.5): color
    /// determinista por id, da densidad visual a la aceptación de FPS sin archivos reales.
    static let demoThumbnailLoader: GalleryThumbnailLoader = { item in
        ThumbnailBox(image: syntheticImage(forID: item.id))
    }

    // HSV→RGB con saturación/brillo fijos; math pura (sin inicializadores NSColor cuya
    // opcionalidad habría que verificar contra el SDK). Devuelve componentes en [0, 1].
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

    /// Fold djb2 del id → matiz. El `hashValue` de Swift NO es estable entre lanzamientos;
    /// este sí, y mantiene las miniaturas demo idénticas en cada ejecución.
    private static func stableHue(_ id: String) -> Double {
        var hash: UInt64 = 5381
        for byte in id.utf8 {
            hash = (hash << 5) &+ hash &+ UInt64(byte)
        }
        return Double(hash % 360) / 360.0 * 360.0 // grados [0, 360)
    }

    private static func syntheticImage(forID id: String) -> NSImage? {
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(
                  data: nil, width: 64, height: 64, bitsPerComponent: 8, bytesPerRow: 0,
                  space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return nil }
        let (r, g, b) = rgbComponents(hueDegrees: stableHue(id))
        context.setFillColor(red: r, green: g, blue: b, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: 64, height: 64))
        guard let cgImage = context.makeImage() else { return nil }
        return NSImage(cgImage: cgImage, size: NSSize(width: 64, height: 64))
    }
}

/// Pantalla de la galería cableada al estado por vista (lo posee el Shell) más su barra flotante.
struct GalleryScreen: View {
    let palette: ThemePalette
    @Binding var mode: GalleryGridMode
    @Binding var tileWidth: CGFloat
    /// IDs seleccionados; la vista virtual escribe la selección de forma nativa (arrastre + Cmd/Shift).
    @Binding var selection: [String]

    // Datos demo generados una sola vez por proceso (static let): cambiar de sección no
    // los recalcula ni recarga la colección.
    private static let demoItems = DemoGallerySource.items()

    var body: some View {
        VStack(spacing: 0) {
            SizeControlBar(mode: $mode, tileWidth: $tileWidth)
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
            Rectangle()
                .fill(palette.mu.color.opacity(0.25))
                .frame(height: 1)
            VirtualGalleryView(
                items: Self.demoItems,
                mode: mode,
                tileWidth: tileWidth,
                selection: $selection,
                thumbnailLoader: DemoGallerySource.demoThumbnailLoader)
        }
        .overlay(alignment: .bottom) {
            if !selection.isEmpty {
                floatingBar
            }
        }
        .animation(.snappy, value: selection.count)
    }

    /// Barra flotante inferior (§7 M3): recuento de selección y acción limpiar. Las acciones
    /// reales (favorito, papelera…) se cablean con el catálogo en sus hitos.
    private var floatingBar: some View {
        HStack(spacing: 10) {
            Text("\(selection.count) seleccionados")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .monospacedDigit()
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
