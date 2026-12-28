import CoreGraphics
import SwiftUI
import SaturnDesign

// Hito M3/M8 (§5 y DESIGN_SYSTEM.md §6): barra `.galeria-tam` fiel a Saturn Windows:
// toggle «Cuadrícula» (icono + texto) | divisor vertical 1 px | presets uniformes XS–XL
// tematizados | slider propio (sin acento morado de macOS) | lectura tabular en px.

struct SizeControlBar: View {
    @Binding var mode: GalleryGridMode
    @Binding var tileWidth: CGFloat
    var spec: SaturnThemeSpec = SaturnThemeSpec(
        kind: SaturnTheme.defaultSelection.kind,
        mode: SaturnTheme.defaultSelection.mode,
        palette: SaturnTheme.defaultSelection.palette)

    static let widthRange: ClosedRange<CGFloat> = 72...320

    private var activePreset: GalleryTilePreset {
        GalleryTilePreset.nearest(to: tileWidth)
    }

    var body: some View {
        HStack(spacing: 10) {
            SaturnChipButton(
                title: "Cuadrícula",
                systemImage: mode == .gridPerfect ? "square.grid.2x2.fill" : "square.grid.2x2",
                isActive: mode == .gridPerfect,
                spec: spec,
                compact: true
            ) {
                mode = (mode == .gridPerfect) ? .masonry : .gridPerfect
            }
            .help(mode == .gridPerfect ? "Cuadrícula 1:1 activa (pulsa para Proporción real)" : "Proporción real activa (pulsa para Cuadrícula 1:1)")

            Rectangle()
                .fill(spec.borderColor == .clear ? spec.palette.mu.color.opacity(0.28) : spec.borderColor)
                .frame(width: 1, height: 16)

            // Presets segmentados uniformes XS…XL (§6 DESIGN_SYSTEM.md: min-width 30 px)
            HStack(spacing: 3) {
                ForEach(GalleryTilePreset.allCases) { preset in
                    let isOn = activePreset == preset
                    Button(action: { tileWidth = preset.targetWidth }) {
                        Text(preset.displayName)
                            .font(spec.bodyFont(size: 11, weight: isOn ? .bold : .medium))
                            .monospacedDigit()
                            .foregroundStyle(
                                isOn
                                    ? (spec.isNeumorphic || spec.isVaporwave ? spec.palette.acc1.color : spec.palette.accInk.color)
                                    : spec.palette.mu.color
                            )
                            .frame(minWidth: 30, minHeight: 24)
                            .background {
                                let shape = RoundedRectangle(cornerRadius: spec.isVaporwave ? 4 : 999, style: .continuous)
                                if isOn {
                                    if spec.isNeumorphic {
                                        shape.fill(spec.palette.appBg.color)
                                            .overlay(shape.stroke(spec.palette.acc1.color.opacity(0.45), lineWidth: 1))
                                    } else if spec.isVaporwave {
                                        shape.fill(spec.palette.acc1.color.opacity(0.2))
                                            .overlay(shape.stroke(spec.palette.acc1.color, lineWidth: 1))
                                    } else {
                                        shape.fill(spec.palette.acc1.color)
                                    }
                                }
                            }
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(2)
            .background {
                let shape = RoundedRectangle(cornerRadius: spec.isVaporwave ? 4 : 999, style: .continuous)
                shape.fill(spec.surfaceSoft)
                    .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
            }

            SaturnThemedSlider(value: $tileWidth, range: Self.widthRange, spec: spec)
                .frame(width: 120)

            Text("\(Int(tileWidth.rounded())) px")
                .font(spec.bodyFont(size: 11, weight: .medium))
                .monospacedDigit()
                .foregroundStyle(spec.palette.mu.color)
                .frame(minWidth: 44, alignment: .trailing)
                .lineLimit(1)
        }
    }
}
