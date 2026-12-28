import CoreGraphics
import SwiftUI
import SaturnDesign

// Hito M3/M8 (§5 y DESIGN_SYSTEM.md §6): barra `.galeria-tam` fiel a Saturn Windows:
// toggle «Cuadrícula» | divisor 1 px | presets uniformes XS–XL (con lente HyperGlass,
// tallado cóncavo Neumorphism/Horror Neo o neón Vaporwave) | slider propio | lectura px.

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
                .fill(spec.dividerColor)
                .frame(width: 1, height: 16)

            // Presets segmentados uniformes XS…XL (§6 DESIGN_SYSTEM.md: min-width 30 px)
            HStack(spacing: 3) {
                ForEach(GalleryTilePreset.allCases) { preset in
                    let isOn = activePreset == preset
                    Button(action: { tileWidth = preset.targetWidth }) {
                        Text(preset.displayName)
                            .font(spec.bodyFont(size: 11, weight: isOn ? .bold : .medium))
                            .monospacedDigit()
                            .foregroundStyle(presetForeground(isOn: isOn))
                            .frame(minWidth: 30, minHeight: 24)
                            .background { presetBackground(isOn: isOn) }
                            .contentShape(RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous))
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(2)
            .background {
                if spec.isNeumorphic {
                    SaturnInsetSurface(spec: spec, radius: spec.controlRadius)
                } else {
                    let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                    shape.fill(spec.isHyperGlass ? (spec.isDark ? Color.white.opacity(0.06) : Color.white.opacity(0.46)) : spec.surfaceSoft)
                        .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                }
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

    private func presetForeground(isOn: Bool) -> Color {
        guard isOn else { return spec.palette.mu.color }
        if spec.isHyperGlass {
            return spec.isDark ? .white : Color(red: 17/255, green: 18/255, blue: 22/255)
        }
        if spec.isNeumorphic || spec.isVaporwave {
            return spec.palette.acc1.color
        }
        return spec.palette.accInk.color
    }

    @ViewBuilder
    private func presetBackground(isOn: Bool) -> some View {
        let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
        if isOn {
            if spec.isHyperGlass {
                SaturnHyperGlassLens(spec: spec, radius: spec.controlRadius)
            } else if spec.isNeumorphic {
                shape
                    .fill(spec.surfaceSoft)
                    .shadow(color: spec.shadowDark, radius: 3, x: 2, y: 2)
                    .shadow(color: spec.shadowLight, radius: 3, x: -2, y: -2)
            } else if spec.isVaporwave {
                shape.fill(spec.palette.acc1.color.opacity(0.20))
                    .overlay(shape.stroke(spec.palette.acc1.color, lineWidth: 1))
            } else {
                shape.fill(spec.palette.acc1.color)
            }
        }
    }
}
