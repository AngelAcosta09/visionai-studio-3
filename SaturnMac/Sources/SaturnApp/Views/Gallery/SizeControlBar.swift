import CoreGraphics
import SwiftUI

// Hito M3 (§7): barra de tamaño compacta e independiente por vista (cada sección
// que ofrezca galería mantiene su propio estado de disposición y tamaño).
// Contenido: toggle de cuadrícula, presets segmentados XS…XL, slider fino y
// lectura tabular del ancho actual.

struct SizeControlBar: View {
    @Binding var mode: GalleryGridMode
    /// Ancho de celda compartido entre presets y slider (una sola verdad).
    @Binding var tileWidth: CGFloat

    /// Rango del slider fino; los presets caen dentro (XS 96 … XL 256).
    static let widthRange: ClosedRange<CGFloat> = 72...320

    /// Bind del segmented de presets: el estado real es continuo (`tileWidth`);
    /// elegir un preset lo ajusta a su valor canónico y mover el slider sigue al más cercano.
    private var presetBinding: Binding<GalleryTilePreset> {
        Binding(
            get: { GalleryTilePreset.nearest(to: tileWidth) },
            set: { newValue in tileWidth = newValue.targetWidth }
        )
    }

    var body: some View {
        HStack(spacing: 12) {
            Picker("Disposición", selection: $mode) {
                ForEach(GalleryGridMode.allCases, id: \.self) { option in
                    Text(option.displayName).tag(option)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()

            Picker("Tamaño", selection: presetBinding) {
                ForEach(GalleryTilePreset.allCases, id: \.self) { preset in
                    Text(preset.displayName).tag(preset)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()

            // Slider fino: mismo estado que los presets, sin pasos discretos.
            Slider(value: $tileWidth, in: Self.widthRange)
                .frame(width: 140)

            // Lectura tabular (cifras de ancho fijo, §7 M3).
            Text("\(Int(tileWidth.rounded())) pt")
                .font(.system(size: 11, weight: .medium))
                .monospacedDigit()
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
    }
}
