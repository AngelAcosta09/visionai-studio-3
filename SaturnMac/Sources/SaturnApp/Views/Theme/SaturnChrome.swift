import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign

// Sistema visual fiel a Saturn Windows (`src/visionai/gui_web/web/app.css` + `css/themes.css`):
//  - Tokens completos por tema × modo (Aurora, Vaporwave, Neumorphism, Horror Neo, HyperGlass).
//  - Superficies `.glass`, relieves dual-light (Neumorphism / Horror Neo), sombras offset
//    neón (Vaporwave), hoja continua con lentes elevadas (HyperGlass) y fondo mesh animado.
//  - Orbe de Saturn con anillo inclinado, botones `.icon-btn`, `.chip`, `.pill` y slider propio
//    sin heredar jamás el color de acento genérico del sistema macOS.

struct SaturnThemeSpec {
    let kind: ThemeKind
    let mode: AppearanceMode
    let palette: ThemePalette

    var isDark: Bool { mode == .dark }
    var isNeumorphic: Bool { kind == .neumorphism || kind == .horrorNeo }
    var isVaporwave: Bool { kind == .vaporwave }
    var isHorror: Bool { kind == .horrorNeo }
    var isHyperGlass: Bool { kind == .hyperGlass }

    var outerPadding: CGFloat {
        switch kind {
        case .hyperGlass: return 0
        case .neumorphism, .horrorNeo: return 18
        case .aurora, .vaporwave: return 14
        }
    }

    var outerGap: CGFloat {
        kind == .hyperGlass ? 0 : 14
    }

    var cardRadius: CGFloat {
        switch kind {
        case .aurora: return 16
        case .vaporwave: return 4
        case .neumorphism: return 22
        case .horrorNeo: return 16
        case .hyperGlass: return 0
        }
    }

    var innerCardRadius: CGFloat {
        switch kind {
        case .vaporwave: return 4
        case .neumorphism: return 18
        case .horrorNeo: return 14
        case .aurora, .hyperGlass: return 14
        }
    }

    var controlRadius: CGFloat {
        kind == .vaporwave ? 4 : 999
    }

    var tileRadius: CGFloat {
        switch kind {
        case .vaporwave: return 4
        case .neumorphism: return 16
        case .aurora, .horrorNeo, .hyperGlass: return 12
        }
    }

    var surfaceFill: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color(red: 31/255, green: 28/255, blue: 50/255).opacity(0.62)
        case (.aurora, .light): return Color.white.opacity(0.62)
        case (.vaporwave, .dark): return Color(red: 23/255, green: 7/255, blue: 46/255).opacity(0.78)
        case (.vaporwave, .light): return Color.white.opacity(0.70)
        case (.neumorphism, .dark): return palette.appBg.color
        case (.neumorphism, .light): return palette.appBg.color
        case (.horrorNeo, .dark): return palette.appBg.color
        case (.horrorNeo, .light): return palette.appBg.color
        case (.hyperGlass, .dark): return Color(red: 24/255, green: 24/255, blue: 28/255).opacity(0.42)
        case (.hyperGlass, .light): return Color.white.opacity(0.64)
        }
    }

    var surfaceSoft: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color(red: 31/255, green: 28/255, blue: 50/255).opacity(0.45)
        case (.aurora, .light): return Color.white.opacity(0.50)
        case (.vaporwave, .dark): return Color(red: 1.0, green: 113/255, blue: 206/255).opacity(0.08)
        case (.vaporwave, .light): return Color.white.opacity(0.55)
        case (.neumorphism, .dark): return Color(red: 46/255, green: 50/255, blue: 58/255)
        case (.neumorphism, .light): return palette.appBg.color
        case (.horrorNeo, .dark): return Color(red: 36/255, green: 5/255, blue: 5/255)
        case (.horrorNeo, .light): return Color(red: 234/255, green: 226/255, blue: 216/255)
        case (.hyperGlass, .dark): return Color.white.opacity(0.065)
        case (.hyperGlass, .light): return Color.white.opacity(0.72)
        }
    }

    var borderColor: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color.white.opacity(0.14)
        case (.aurora, .light): return Color.white.opacity(0.72)
        case (.vaporwave, .dark): return Color(red: 1/255, green: 205/255, blue: 254/255).opacity(0.36)
        case (.vaporwave, .light): return Color(red: 185/255, green: 103/255, blue: 255/255).opacity(0.36)
        case (.neumorphism, _): return .clear
        case (.horrorNeo, .dark): return Color(red: 1.0, green: 80/255, blue: 80/255).opacity(0.10)
        case (.horrorNeo, .light): return Color.white.opacity(0.45)
        case (.hyperGlass, .dark): return Color.white.opacity(0.12)
        case (.hyperGlass, .light): return Color.black.opacity(0.09)
        }
    }

    var shadowDark: Color {
        switch (kind, mode) {
        case (.neumorphism, .dark): return Color(red: 21/255, green: 23/255, blue: 27/255)
        case (.neumorphism, .light): return Color(red: 184/255, green: 188/255, blue: 194/255)
        case (.horrorNeo, .dark): return Color(red: 5/255, green: 0, blue: 0)
        case (.horrorNeo, .light): return Color(red: 191/255, green: 178/255, blue: 164/255)
        case (.vaporwave, .dark): return Color(red: 1/255, green: 205/255, blue: 254/255).opacity(0.45)
        case (.vaporwave, .light): return Color(red: 11/255, green: 110/255, blue: 148/255).opacity(0.28)
        default: return Color.black.opacity(isDark ? 0.35 : 0.08)
        }
    }

    var shadowLight: Color {
        switch (kind, mode) {
        case (.neumorphism, .dark): return Color(red: 66/255, green: 73/255, blue: 87/255)
        case (.neumorphism, .light): return Color.white
        case (.horrorNeo, .dark): return Color(red: 58/255, green: 8/255, blue: 8/255)
        case (.horrorNeo, .light): return Color(red: 247/255, green: 242/255, blue: 234/255)
        case (.vaporwave, .dark): return Color(red: 1.0, green: 113/255, blue: 206/255).opacity(0.35)
        case (.vaporwave, .light): return Color(red: 194/255, green: 42/255, blue: 136/255).opacity(0.22)
        default: return Color.white.opacity(isDark ? 0.06 : 0.7)
        }
    }

    var greenDot: Color {
        switch (kind, mode) {
        case (.vaporwave, .dark): return Color(red: 5/255, green: 1.0, blue: 161/255)
        case (.horrorNeo, .dark): return Color(red: 1.0, green: 80/255, blue: 80/255)
        case (.horrorNeo, .light): return Color(red: 95/255, green: 122/255, blue: 90/255)
        default: return Color(red: 62/255, green: 207/255, blue: 106/255)
        }
    }

    var swatchColor: Color {
        switch kind {
        case .aurora: return Color(red: 183/255, green: 159/255, blue: 224/255)
        case .vaporwave: return Color(red: 1.0, green: 113/255, blue: 206/255)
        case .neumorphism: return Color(red: 157/255, green: 140/255, blue: 255/255)
        case .horrorNeo: return Color(red: 1.0, green: 80/255, blue: 80/255)
        case .hyperGlass: return Color(red: 210/255, green: 214/255, blue: 224/255)
        }
    }

    var nsAccentColor: NSColor {
        NSColor(
            srgbRed: palette.acc1.r,
            green: palette.acc1.g,
            blue: palette.acc1.b,
            alpha: 1.0)
    }

    /// Fuente de cuerpo según el tema (`themes.css`: JetBrains Mono en Vaporwave y Horror Neo).
    @MainActor
    func bodyFont(size: CGFloat, weight: Font.Weight = .regular) -> Font {
        if (isVaporwave || isHorror), let name = SaturnResources.jetBrainsMonoFontName {
            return .custom(name, size: size).weight(weight)
        }
        if isVaporwave || isHorror {
            return .system(size: size, weight: weight, design: .monospaced)
        }
        return .system(size: size, weight: weight, design: .default)
    }

    /// Fuente titular (`.greet h1`, `.logo`): Pirata One en Horror Neo, Space Grotesk en Vaporwave.
    @MainActor
    func displayFont(size: CGFloat, weight: Font.Weight = .bold) -> Font {
        if isHorror {
            if let name = SaturnResources.pirataFontName {
                return .custom(name, size: size + 8)
            }
            return .system(size: size + 2, weight: .bold, design: .serif)
        }
        if isVaporwave {
            if let name = SaturnResources.spaceGroteskFontName {
                return .custom(name, size: size + 2).weight(.bold)
            }
            return .system(size: size, weight: .bold, design: .rounded)
        }
        return .system(size: size, weight: weight, design: .default)
    }
}

// MARK: - Fondo maestro de ventana (los 5 temas × claro/oscuro fieles a CSS)

struct SaturnWindowBackground: View {
    let spec: SaturnThemeSpec

    var body: some View {
        ZStack {
            if spec.isHyperGlass {
                HyperGlassBackground()
                spec.palette.appBg.color.opacity(spec.isDark ? 0.56 : 0.62)
                // Ondas acromáticas suaves de HyperGlass
                RadialGradient(
                    colors: [Color.white.opacity(spec.isDark ? 0.08 : 0.45), .clear],
                    center: UnitPoint(x: 0.24, y: 0.18), startRadius: 10, endRadius: 560)
                RadialGradient(
                    colors: [Color.white.opacity(spec.isDark ? 0.06 : 0.35), .clear],
                    center: UnitPoint(x: 0.82, y: 0.80), startRadius: 10, endRadius: 520)
            } else {
                spec.palette.appBg.color

                switch spec.kind {
                case .aurora:
                    auroraMesh
                case .vaporwave:
                    vaporwaveMeshAndGrid
                case .horrorNeo:
                    horrorVignette
                case .neumorphism, .hyperGlass:
                    EmptyView()
                }
            }
        }
        .ignoresSafeArea()
    }

    private var auroraMesh: some View {
        ZStack {
            if spec.isDark {
                RadialGradient(colors: [Color(red: 122/255, green: 92/255, blue: 205/255).opacity(0.55), .clear],
                               center: UnitPoint(x: 0.12, y: 0.18), startRadius: 10, endRadius: 540)
                RadialGradient(colors: [Color(red: 198/255, green: 98/255, blue: 146/255).opacity(0.45), .clear],
                               center: UnitPoint(x: 0.88, y: 0.10), startRadius: 10, endRadius: 480)
                RadialGradient(colors: [Color(red: 196/255, green: 136/255, blue: 84/255).opacity(0.36), .clear],
                               center: UnitPoint(x: 0.74, y: 0.90), startRadius: 10, endRadius: 560)
                RadialGradient(colors: [Color(red: 76/255, green: 112/255, blue: 200/255).opacity(0.46), .clear],
                               center: UnitPoint(x: 0.20, y: 0.92), startRadius: 10, endRadius: 480)
            } else {
                RadialGradient(colors: [Color(red: 233/255, green: 216/255, blue: 242/255).opacity(0.85), .clear],
                               center: UnitPoint(x: 0.12, y: 0.18), startRadius: 10, endRadius: 520)
                RadialGradient(colors: [Color(red: 247/255, green: 218/255, blue: 225/255).opacity(0.80), .clear],
                               center: UnitPoint(x: 0.88, y: 0.10), startRadius: 10, endRadius: 460)
                RadialGradient(colors: [Color(red: 251/255, green: 228/255, blue: 207/255).opacity(0.80), .clear],
                               center: UnitPoint(x: 0.74, y: 0.90), startRadius: 10, endRadius: 540)
                RadialGradient(colors: [Color(red: 220/255, green: 231/255, blue: 246/255).opacity(0.85), .clear],
                               center: UnitPoint(x: 0.20, y: 0.92), startRadius: 10, endRadius: 460)
            }
        }
    }

    private var vaporwaveMeshAndGrid: some View {
        ZStack {
            let op: Double = spec.isDark ? 0.30 : 0.18
            RadialGradient(colors: [Color(red: 1, green: 113/255, blue: 206/255).opacity(op), .clear],
                           center: UnitPoint(x: 0.14, y: 0.08), startRadius: 10, endRadius: 560)
            RadialGradient(colors: [Color(red: 1/255, green: 205/255, blue: 254/255).opacity(op * 0.8), .clear],
                           center: UnitPoint(x: 0.86, y: 0.10), startRadius: 10, endRadius: 500)
            RadialGradient(colors: [Color(red: 185/255, green: 103/255, blue: 1).opacity(op), .clear],
                           center: UnitPoint(x: 0.70, y: 0.92), startRadius: 10, endRadius: 560)
            // Scanlines + cuadrícula sutil Vaporwave (`themes.css`: .app::after)
            Canvas { ctx, size in
                let cyan = Color(red: 1/255, green: 205/255, blue: 254/255).opacity(spec.isDark ? 0.06 : 0.04)
                let pink = Color(red: 1, green: 113/255, blue: 206/255).opacity(spec.isDark ? 0.06 : 0.04)
                var y: CGFloat = 0
                while y < size.height {
                    ctx.fill(Path(CGRect(x: 0, y: y, width: size.width, height: 1)), with: .color(cyan))
                    y += 6
                }
                var x: CGFloat = 0
                while x < size.width {
                    ctx.fill(Path(CGRect(x: x, y: 0, width: 1, height: size.height)), with: .color(pink))
                    x += 44
                }
            }
            .allowsHitTesting(false)
        }
    }

    private var horrorVignette: some View {
        ZStack {
            if spec.isDark {
                RadialGradient(colors: [Color(red: 68/255, green: 0, blue: 0).opacity(0.45), .clear],
                               center: UnitPoint(x: 0.5, y: 0.28), startRadius: 10, endRadius: 560)
                RadialGradient(colors: [.clear, Color.black.opacity(0.65)],
                               center: .center, startRadius: 220, endRadius: 900)
            } else {
                RadialGradient(colors: [Color.white.opacity(0.45), .clear],
                               center: UnitPoint(x: 0.5, y: 0.25), startRadius: 10, endRadius: 520)
                RadialGradient(colors: [.clear, Color(red: 94/255, green: 74/255, blue: 64/255).opacity(0.28)],
                               center: .center, startRadius: 240, endRadius: 900)
            }
            if let grain = SaturnResources.grainImage {
                Image(nsImage: grain)
                    .resizable(resizingMode: .tile)
                    .opacity(spec.isDark ? 0.08 : 0.055)
                    .blendMode(spec.isDark ? .overlay : .multiply)
                    .allowsHitTesting(false)
            }
        }
    }
}

// MARK: - Modificador de superficie `.glass` fiel a los 5 temas

struct SaturnPanelSurface: ViewModifier {
    let spec: SaturnThemeSpec
    let radius: CGFloat

    func body(content: Content) -> some View {
        content
            .background {
                let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
                if spec.isNeumorphic {
                    // Relieve neumórfico dual-light (Neumorphism y Horror Neo)
                    shape
                        .fill(spec.surfaceFill)
                        .shadow(color: spec.shadowDark, radius: 10, x: 6, y: 6)
                        .shadow(color: spec.shadowLight, radius: 10, x: -6, y: -6)
                } else if spec.isVaporwave {
                    // Sombras offset duras rosa/cian de Vaporwave (`themes.css`)
                    shape
                        .fill(spec.surfaceFill)
                        .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        .shadow(color: spec.shadowDark, radius: 0, x: 3, y: 3)
                        .shadow(color: spec.shadowLight, radius: 0, x: -2, y: -2)
                } else {
                    // Cristal Aurora / HyperGlass con filo especular
                    shape
                        .fill(spec.surfaceFill)
                        .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        .shadow(color: spec.shadowDark, radius: spec.isHyperGlass ? 0 : 12, x: 0, y: 4)
                }
            }
    }
}

extension View {
    func saturnPanel(_ spec: SaturnThemeSpec, radius: CGFloat? = nil) -> some View {
        modifier(SaturnPanelSurface(spec: spec, radius: radius ?? spec.cardRadius))
    }
}

// MARK: - Orbe de Saturno (`.orb` con anillo inclinado)

struct SaturnOrbView: View {
    let spec: SaturnThemeSpec
    var size: CGFloat = 22

    private var orbColors: [Color] {
        switch (spec.kind, spec.mode) {
        case (.aurora, _):
            return [Color(red: 1, green: 246/255, blue: 251/255), spec.palette.acc1.color, spec.palette.acc2.color]
        case (.vaporwave, _):
            return [.white, Color(red: 1, green: 113/255, blue: 206/255), Color(red: 1/255, green: 205/255, blue: 254/255)]
        case (.horrorNeo, .dark):
            return [Color(red: 1, green: 138/255, blue: 138/255), Color(red: 1, green: 80/255, blue: 80/255), Color(red: 90/255, green: 0, blue: 0)]
        case (.horrorNeo, .light):
            return [Color(red: 245/255, green: 239/255, blue: 231/255), Color(red: 163/255, green: 18/255, blue: 32/255), Color(red: 74/255, green: 6/255, blue: 12/255)]
        case (.neumorphism, .dark):
            return [Color(red: 74/255, green: 80/255, blue: 92/255), Color(red: 46/255, green: 50/255, blue: 58/255)]
        case (.neumorphism, .light):
            return [.white, Color(red: 205/255, green: 210/255, blue: 220/255)]
        case (.hyperGlass, _):
            return [.white.opacity(0.95), spec.palette.acc1.color.opacity(0.85), spec.palette.acc2.color.opacity(0.9)]
        }
    }

    var body: some View {
        ZStack {
            Circle()
                .fill(
                    RadialGradient(
                        colors: orbColors,
                        center: UnitPoint(x: 0.32, y: 0.28),
                        startRadius: 1,
                        endRadius: size * 0.72
                    )
                )
                .frame(width: size, height: size)
                .shadow(color: spec.palette.acc1.color.opacity(0.45), radius: 5)

            Ellipse()
                .stroke(spec.palette.acc1.color.opacity(0.85), lineWidth: 1.5)
                .frame(width: size * 1.55, height: size * 0.42)
                .rotationEffect(.degrees(-18))
        }
        .frame(width: size * 1.55, height: size)
    }
}

// MARK: - Controles tematizados (`.chip`, `.icon-btn`, slider propio sin acento macOS)

struct SaturnChipButton: View {
    let title: String
    var systemImage: String? = nil
    let isActive: Bool
    let spec: SaturnThemeSpec
    var compact: Bool = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                if let systemImage {
                    Image(systemName: systemImage)
                        .font(.system(size: compact ? 10 : 11, weight: .semibold))
                }
                Text(spec.isVaporwave ? title.uppercased() : title)
                    .font(spec.bodyFont(size: compact ? 11 : 12, weight: isActive ? .semibold : .medium))
                    .tracking(spec.isVaporwave ? 1.1 : 0)
                    .lineLimit(1)
            }
            .foregroundStyle(foregroundColor)
            .padding(.horizontal, compact ? 9 : 11)
            .padding(.vertical, compact ? 5 : 6)
            .fixedSize(horizontal: true, vertical: false)
            .background { backgroundShape }
            .contentShape(RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous))
        }
        .buttonStyle(.plain)
    }

    private var foregroundColor: Color {
        if isActive {
            if spec.isNeumorphic || spec.isVaporwave {
                return spec.palette.acc1.color
            }
            return spec.palette.accInk.color
        }
        return spec.palette.tx.color
    }

    @ViewBuilder
    private var backgroundShape: some View {
        let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
        if isActive {
            if spec.isNeumorphic {
                // Cóncavo/hundido con halo de acento (`themes.css`: .chip.on)
                shape
                    .fill(spec.palette.appBg.color)
                    .overlay(shape.stroke(spec.palette.acc1.color.opacity(0.45), lineWidth: 1.25))
                    .shadow(color: spec.shadowDark.opacity(0.75), radius: 2, x: 2, y: 2)
            } else if spec.isVaporwave {
                shape
                    .fill(spec.palette.acc1.color.opacity(0.18))
                    .overlay(shape.stroke(spec.palette.acc1.color, lineWidth: 1))
                    .shadow(color: spec.palette.acc1.color.opacity(0.45), radius: 8)
            } else {
                shape
                    .fill(
                        LinearGradient(
                            colors: [spec.palette.acc1.color, spec.palette.acc2.color],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .shadow(color: spec.palette.acc1.color.opacity(0.32), radius: 6, y: 2)
            }
        } else {
            if spec.isNeumorphic {
                shape
                    .fill(spec.surfaceSoft)
                    .shadow(color: spec.shadowDark, radius: 4, x: 3, y: 3)
                    .shadow(color: spec.shadowLight, radius: 4, x: -3, y: -3)
            } else {
                shape
                    .fill(spec.surfaceSoft)
                    .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
            }
        }
    }
}

struct SaturnIconButton: View {
    let systemImage: String
    let help: String
    let spec: SaturnThemeSpec
    var isActive: Bool = false
    var isEnabled: Bool = true
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(
                    !isEnabled
                        ? spec.palette.mu.color.opacity(0.42)
                        : (isActive ? spec.palette.acc1.color : spec.palette.tx.color)
                )
                .frame(width: 32, height: 32)
                .background {
                    let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                    if spec.isNeumorphic {
                        shape
                            .fill(isActive ? spec.palette.appBg.color : spec.surfaceSoft)
                            .overlay(shape.stroke(isActive ? spec.palette.acc1.color.opacity(0.45) : .clear, lineWidth: 1))
                            .shadow(color: spec.shadowDark, radius: isActive ? 1 : 4, x: 2, y: 2)
                            .shadow(color: spec.shadowLight, radius: isActive ? 1 : 4, x: -2, y: -2)
                    } else {
                        shape
                            .fill(isActive ? spec.palette.acc1.color.opacity(0.20) : spec.surfaceSoft)
                            .overlay(shape.stroke(isActive ? spec.palette.acc1.color : spec.borderColor, lineWidth: 1))
                    }
                }
        }
        .buttonStyle(.plain)
        .disabled(!isEnabled)
        .help(help)
    }
}

/// Slider propio tematizado (`.gt-range` de `app.css`): pista 4 px pintada con `acc1` y
/// pulgar circular `acc2` — nunca usa el azul/morado del sistema macOS.
struct SaturnThemedSlider: View {
    @Binding var value: CGFloat
    let range: ClosedRange<CGFloat>
    let spec: SaturnThemeSpec

    private var progress: CGFloat {
        let span = max(0.0001, range.upperBound - range.lowerBound)
        return max(0, min(1, (value - range.lowerBound) / span))
    }

    var body: some View {
        GeometryReader { geo in
            let w = max(1, geo.size.width)
            let thumbSize: CGFloat = 15
            let usable = max(1, w - thumbSize)
            let xPos = progress * usable

            ZStack(alignment: .leading) {
                Capsule()
                    .fill(spec.palette.mu.color.opacity(0.24))
                    .frame(height: 4)
                Capsule()
                    .fill(
                        LinearGradient(
                            colors: [spec.palette.acc1.color, spec.palette.acc2.color],
                            startPoint: .leading,
                            endPoint: .trailing
                        )
                    )
                    .frame(width: max(4, xPos + thumbSize * 0.5), height: 4)

                Circle()
                    .fill(spec.palette.acc1.color)
                    .frame(width: thumbSize, height: thumbSize)
                    .overlay(Circle().stroke(spec.palette.appBg.color.opacity(0.85), lineWidth: 2))
                    .shadow(color: spec.palette.acc1.color.opacity(0.45), radius: 4)
                    .offset(x: xPos)
            }
            .frame(height: 24)
            .contentShape(Rectangle())
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { drag in
                        let pct = max(0, min(1, (drag.location.x - thumbSize * 0.5) / usable))
                        value = range.lowerBound + pct * (range.upperBound - range.lowerBound)
                    }
            )
        }
        .frame(height: 24)
    }
}

/// Cabecera `.greet` reutilizable en todas las secciones (Pirata One en Horror Neo,
/// gradiente rosa→cian en Vaporwave, display limpio en Aurora/Neumorphism/HyperGlass).
struct SaturnSectionTitle: View {
    let title: String
    var subtitle: String? = nil
    let spec: SaturnThemeSpec

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            if spec.isVaporwave {
                Text(title.uppercased())
                    .font(spec.displayFont(size: 24))
                    .foregroundStyle(
                        LinearGradient(
                            colors: [
                                Color(red: 1, green: 113/255, blue: 206/255),
                                Color(red: 185/255, green: 103/255, blue: 1),
                                Color(red: 1/255, green: 205/255, blue: 254/255),
                            ],
                            startPoint: .leading, endPoint: .trailing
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
            if let subtitle {
                Text(subtitle)
                    .font(spec.bodyFont(size: 12))
                    .foregroundStyle(spec.palette.mu.color)
            }
        }
    }
}

/// Miniatura real asíncrona desde `ThumbnailPipeline` (ImageIO/AVFoundation fuera de `@MainActor`)
/// para tarjetas de Álbumes, Personas, Carpetas, Duplicados y Papelera.
struct AsyncFileThumbnailView: View {
    @ObservedObject var store: CatalogStore
    let path: String?
    let fallbackSymbol: String
    let spec: SaturnThemeSpec
    var cornerRadius: CGFloat? = nil

    @State private var loadedImage: NSImage?

    var body: some View {
        let rad = cornerRadius ?? spec.tileRadius
        ZStack {
            RoundedRectangle(cornerRadius: rad, style: .continuous)
                .fill(spec.surfaceSoft)
            if let img = loadedImage {
                Image(nsImage: img)
                    .resizable()
                    .scaledToFill()
            } else {
                Image(systemName: fallbackSymbol)
                    .font(.system(size: 24, weight: .light))
                    .foregroundStyle(spec.palette.acc1.color.opacity(0.8))
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: rad, style: .continuous))
        .task(id: path) {
            guard let path, !path.isEmpty else {
                loadedImage = nil
                return
            }
            loadedImage = await store.loadThumbnailImage(forPath: path)
        }
    }
}
