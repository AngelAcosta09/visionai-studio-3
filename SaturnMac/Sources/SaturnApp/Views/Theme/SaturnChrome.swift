import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign

// Sistema visual 1:1 con Saturn Windows (`src/visionai/gui_web/web/app.css` + `css/themes.css`):
//  - Aurora: malla de 6 radiales vivos + cristal translúcido `.glass` con filo superior especular.
//  - Vaporwave: fondo #0D0221 / #F7F2FB + scanlines/rejilla en toda la ventana + tarjetas 4 px
//    con sombra dura desplazada en 2 colores (+3 cian / -3 rosa) + tipografía Space Grotesk / Mono.
//  - Neumorphism: monocromo #26292F / #E0E5EC sin bordes, doble luz exterior convexa y tallado
//    cóncavo real (`shadow(.inner)`) en buscador, elemento activo y barra de progreso.
//  - Horror Neo: sangre profunda #1A0000 / hueso #E4DCD2 + grano real `grain.jpg` + viñeta +
//    relieve dual convexo/cóncavo + blackletter Pirata One + JetBrains Mono.
//  - HyperGlass (fiel a `rf-glass` / rustyfiles en `themes.css`): hoja continua sin burbujas,
//    transparencia acromática real del escritorio (`NSVisualEffectView` + `isOpaque = false`),
//    ondas de seda monocromas, refracción perimetral -135°, lentes de cristal claro elevado
//    (`ApplyLens`) y 5 controles de calibración en vivo.

struct HyperGlassTuning: Equatable {
    var frost: Double = 0.25      // 0% = cristal totalmente nítido (sin blur); 100% = escarcha acrílica densa
    var tint: Double = 0.16       // 0% = sin tinte; 100% = obsidiana / platino 85%
    var refract: Double = 0.75    // 0% = sin bisel; 100% = refracción perimetral -135° + brillo de lentes
    var veil: Double = 0.14       // 0% = lienzo central 100% transparente; 100% = 90% sólido
    var liveDesktop: Bool = true  // Cristal real detrás de la ventana (.behindWindow + .containerBackground(.clear))
}

struct SaturnThemeSpec {
    let kind: ThemeKind
    let mode: AppearanceMode
    let palette: ThemePalette
    var hgTuning: HyperGlassTuning = HyperGlassTuning()

    var isDark: Bool { mode == .dark }
    var isNeumorphic: Bool { kind == .neumorphism || kind == .horrorNeo }
    var isVaporwave: Bool { kind == .vaporwave }
    var isHorror: Bool { kind == .horrorNeo }
    var isHyperGlass: Bool { kind == .hyperGlass }

    var outerPadding: CGFloat {
        switch kind {
        case .hyperGlass: return 0
        case .neumorphism, .horrorNeo: return 10
        case .aurora, .vaporwave: return 10
        }
    }

    var outerGap: CGFloat {
        switch kind {
        case .hyperGlass: return 0
        case .neumorphism, .horrorNeo: return 10
        case .aurora, .vaporwave: return 10
        }
    }

    var cardRadius: CGFloat {
        switch kind {
        case .aurora: return 16
        case .vaporwave: return 4
        case .neumorphism: return 24
        case .horrorNeo: return 16
        case .hyperGlass: return 0
        }
    }

    var innerCardRadius: CGFloat {
        switch kind {
        case .vaporwave: return 4
        case .neumorphism: return 20
        case .horrorNeo: return 16
        case .aurora: return 16
        case .hyperGlass: return 12
        }
    }

    var controlRadius: CGFloat {
        kind == .vaporwave ? 4 : 999
    }

    var searchRadius: CGFloat {
        switch kind {
        case .vaporwave: return 4
        case .hyperGlass: return 10
        default: return 999
        }
    }

    var tileRadius: CGFloat {
        switch kind {
        case .vaporwave: return 4
        case .neumorphism: return 16
        case .aurora: return 14
        case .horrorNeo, .hyperGlass: return 12
        }
    }

    // MARK: - Superficies (exactas a `app.css` y `css/themes.css`)

    var surfaceFill: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color(red: 31/255, green: 28/255, blue: 50/255).opacity(0.56)
        case (.aurora, .light): return Color.white.opacity(0.58)
        case (.vaporwave, .dark): return Color(red: 23/255, green: 7/255, blue: 46/255).opacity(0.68)
        case (.vaporwave, .light): return Color.white.opacity(0.68)
        case (.neumorphism, _): return palette.appBg.color
        case (.horrorNeo, _): return palette.appBg.color
        case (.hyperGlass, .dark): return Color.white.opacity(0.055)
        case (.hyperGlass, .light): return Color.white.opacity(0.46)
        }
    }

    var surfaceSoft: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color(red: 31/255, green: 28/255, blue: 50/255).opacity(0.38)
        case (.aurora, .light): return Color.white.opacity(0.42)
        case (.vaporwave, .dark): return Color(red: 1, green: 113/255, blue: 206/255).opacity(0.055)
        case (.vaporwave, .light): return Color.white.opacity(0.50)
        case (.neumorphism, .dark): return Color(red: 46/255, green: 50/255, blue: 58/255)
        case (.neumorphism, .light): return palette.appBg.color
        case (.horrorNeo, .dark): return Color(red: 36/255, green: 5/255, blue: 5/255)
        case (.horrorNeo, .light): return Color(red: 234/255, green: 226/255, blue: 216/255)
        case (.hyperGlass, .dark): return Color.white.opacity(0.068)
        case (.hyperGlass, .light): return Color.white.opacity(0.56)
        }
    }

    /// Fondos arquitectónicos dedicados de HyperGlass (`--hg-side-bg`, `--hg-bar-bg`, `--hg-content-bg`)
    /// con rango completo 0 % → 90 % para que cada deslizador cambie el aspecto de inmediato.
    var hgSideFill: Color {
        let a = hgTuning.liveDesktop ? (hgTuning.tint * 0.65) : (0.15 + hgTuning.tint * 0.72)
        return isDark
            ? Color(red: 16/255, green: 16/255, blue: 20/255).opacity(a)
            : Color(red: 244/255, green: 245/255, blue: 248/255).opacity(a)
    }

    var hgBarFill: Color {
        let a = hgTuning.liveDesktop ? (hgTuning.tint * 0.72) : (0.20 + hgTuning.tint * 0.72)
        return isDark
            ? Color(red: 14/255, green: 14/255, blue: 18/255).opacity(a)
            : Color.white.opacity(a)
    }

    var hgContentFill: Color {
        let a = hgTuning.liveDesktop ? (hgTuning.veil * 0.90) : (0.12 + hgTuning.veil * 0.80)
        return isDark
            ? Color(red: 12/255, green: 12/255, blue: 16/255).opacity(a)
            : Color.white.opacity(a)
    }

    var borderColor: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color.white.opacity(0.14)
        case (.aurora, .light): return Color.white.opacity(0.68)
        case (.vaporwave, .dark): return Color(red: 1/255, green: 205/255, blue: 254/255).opacity(0.32)
        case (.vaporwave, .light): return Color(red: 185/255, green: 103/255, blue: 255/255).opacity(0.34)
        case (.neumorphism, _): return .clear
        case (.horrorNeo, .dark): return .clear
        case (.horrorNeo, .light): return Color.white.opacity(0.50)
        case (.hyperGlass, .dark): return Color.white.opacity(0.11)
        case (.hyperGlass, .light): return Color.black.opacity(0.09)
        }
    }

    var dividerColor: Color {
        switch (kind, mode) {
        case (.hyperGlass, .dark): return Color.white.opacity(0.085)
        case (.hyperGlass, .light): return Color.black.opacity(0.08)
        case (.neumorphism, .dark): return Color.black.opacity(0.32)
        case (.neumorphism, .light): return Color(red: 184/255, green: 188/255, blue: 194/255).opacity(0.35)
        case (.horrorNeo, .dark): return Color.black.opacity(0.55)
        case (.horrorNeo, .light): return Color(red: 120/255, green: 100/255, blue: 90/255).opacity(0.25)
        default: return borderColor.opacity(0.8)
        }
    }

    var insetHighlight: Color {
        switch (kind, mode) {
        case (.aurora, .dark): return Color.white.opacity(0.09)
        case (.aurora, .light): return Color.white.opacity(0.65)
        case (.hyperGlass, .dark): return Color.white.opacity(0.14)
        case (.hyperGlass, .light): return Color.white.opacity(0.92)
        default: return .clear
        }
    }

    var shadowDark: Color {
        switch (kind, mode) {
        case (.neumorphism, .dark): return Color(red: 21/255, green: 23/255, blue: 27/255)
        case (.neumorphism, .light): return Color(red: 184/255, green: 188/255, blue: 194/255)
        case (.horrorNeo, .dark): return Color(red: 5/255, green: 0, blue: 0)
        case (.horrorNeo, .light): return Color(red: 191/255, green: 178/255, blue: 164/255)
        case (.vaporwave, .dark): return Color(red: 1/255, green: 205/255, blue: 254/255).opacity(0.50)
        case (.vaporwave, .light): return Color(red: 11/255, green: 110/255, blue: 148/255).opacity(0.34)
        case (.hyperGlass, .dark): return Color.black.opacity(0.30)
        case (.hyperGlass, .light): return Color.black.opacity(0.08)
        default: return Color.black.opacity(isDark ? 0.30 : 0.08)
        }
    }

    var shadowLight: Color {
        switch (kind, mode) {
        case (.neumorphism, .dark): return Color(red: 66/255, green: 73/255, blue: 87/255)
        case (.neumorphism, .light): return Color.white
        case (.horrorNeo, .dark): return Color(red: 58/255, green: 8/255, blue: 8/255)
        case (.horrorNeo, .light): return Color(red: 247/255, green: 242/255, blue: 234/255)
        case (.vaporwave, .dark): return Color(red: 1.0, green: 113/255, blue: 206/255).opacity(0.40)
        case (.vaporwave, .light): return Color(red: 194/255, green: 42/255, blue: 136/255).opacity(0.28)
        default: return Color.white.opacity(isDark ? 0.06 : 0.72)
        }
    }

    var barGradientColors: [Color] {
        switch (kind, mode) {
        case (.vaporwave, _):
            return [
                Color(red: 1, green: 113/255, blue: 206/255),
                Color(red: 185/255, green: 103/255, blue: 1),
                Color(red: 1/255, green: 205/255, blue: 254/255),
            ]
        case (.horrorNeo, .dark):
            return [Color(red: 128/255, green: 0, blue: 0), Color(red: 192/255, green: 57/255, blue: 43/255)]
        case (.horrorNeo, .light):
            return [Color(red: 122/255, green: 12/255, blue: 24/255), Color(red: 163/255, green: 18/255, blue: 32/255)]
        default:
            return [palette.acc1.color, palette.acc2.color]
        }
    }

    var greenDot: Color {
        switch (kind, mode) {
        case (.vaporwave, .dark): return Color(red: 5/255, green: 1.0, blue: 161/255)
        case (.vaporwave, .light): return Color(red: 14/255, green: 159/255, blue: 110/255)
        case (.horrorNeo, .dark): return Color(red: 158/255, green: 59/255, blue: 59/255)
        case (.horrorNeo, .light): return Color(red: 95/255, green: 122/255, blue: 90/255)
        case (.neumorphism, .light): return Color(red: 58/255, green: 167/255, blue: 158/255)
        case (.hyperGlass, .dark): return Color(red: 48/255, green: 209/255, blue: 88/255)
        case (.hyperGlass, .light): return Color(red: 30/255, green: 142/255, blue: 62/255)
        default: return Color(red: 62/255, green: 207/255, blue: 106/255)
        }
    }

    var swatchGradient: LinearGradient {
        switch kind {
        case .aurora:
            return LinearGradient(
                colors: [
                    Color(red: 233/255, green: 216/255, blue: 242/255),
                    Color(red: 247/255, green: 218/255, blue: 225/255),
                    Color(red: 220/255, green: 231/255, blue: 246/255),
                ],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        case .vaporwave:
            return LinearGradient(
                colors: [
                    Color(red: 1, green: 113/255, blue: 206/255),
                    Color(red: 185/255, green: 103/255, blue: 1),
                    Color(red: 1/255, green: 205/255, blue: 254/255),
                ],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        case .neumorphism:
            return LinearGradient(
                colors: [
                    Color(red: 224/255, green: 229/255, blue: 236/255),
                    Color(red: 85/255, green: 70/255, blue: 224/255),
                ],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        case .horrorNeo:
            return LinearGradient(
                colors: [
                    Color(red: 26/255, green: 0, blue: 0),
                    Color(red: 139/255, green: 0, blue: 0),
                    Color(red: 1, green: 80/255, blue: 80/255),
                ],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        case .hyperGlass:
            return LinearGradient(
                colors: [
                    Color(red: 16/255, green: 16/255, blue: 20/255),
                    Color(red: 52/255, green: 54/255, blue: 62/255),
                    Color(red: 180/255, green: 155/255, blue: 255/255),
                    Color(red: 232/255, green: 234/255, blue: 240/255),
                    Color.white,
                ],
                startPoint: .topLeading, endPoint: .bottomTrailing
            )
        }
    }

    var themeDescription: String {
        switch kind {
        case .aurora: return "Luz pastel, cristales esmerilados y acentos lilas."
        case .vaporwave: return "Neón retro, scanlines sobre índigo, glow fantasma y 4 px."
        case .neumorphism: return "Monocromo suave con relieve dual y acento índigo."
        case .horrorNeo: return "Sangre profunda o hueso con relieve gótico y Pirata One."
        case .hyperGlass: return "Cristal acromático continuo con lentes elevadas y refracción."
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

// MARK: - Configurador nativo de NSWindow (transparencia real para HyperGlass)

struct WindowGlassConfigurator: NSViewRepresentable {
    let isHyperGlass: Bool
    let liveDesktop: Bool
    let isDark: Bool
    let appBg: RGB

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async { [weak view] in
            Self.apply(to: view?.window, isHyperGlass: isHyperGlass, liveDesktop: liveDesktop, isDark: isDark, appBg: appBg)
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        DispatchQueue.main.async { [weak nsView] in
            Self.apply(to: nsView?.window, isHyperGlass: isHyperGlass, liveDesktop: liveDesktop, isDark: isDark, appBg: appBg)
        }
    }

    @MainActor
    private static func apply(to window: NSWindow?, isHyperGlass: Bool, liveDesktop: Bool, isDark: Bool, appBg: RGB) {
        guard let window else { return }
        window.titlebarAppearsTransparent = true
        window.appearance = NSAppearance(named: isDark ? .darkAqua : .aqua)
        if isHyperGlass && liveDesktop {
            window.isOpaque = false
            window.backgroundColor = .clear
            window.hasShadow = true
            window.contentView?.wantsLayer = true
            window.contentView?.layer?.backgroundColor = NSColor.clear.cgColor
        } else {
            window.isOpaque = true
            window.backgroundColor = NSColor(srgbRed: appBg.r, green: appBg.g, blue: appBg.b, alpha: 1.0)
        }
    }
}

// MARK: - Fondo maestro de ventana (los 5 temas × claro/oscuro fieles a `themes.css`)

struct SaturnWindowBackground: View {
    let spec: SaturnThemeSpec

    var body: some View {
        ZStack {
            if spec.isHyperGlass {
                hyperGlassBackdrop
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

    private var hyperGlassBackdrop: some View {
        ZStack {
            if spec.hgTuning.liveDesktop {
                HyperGlassLiveBlurView(
                    isDark: spec.isDark,
                    frost: spec.hgTuning.frost,
                    tint: spec.hgTuning.tint
                )
                // Tinte global directo (0 % = totalmente transparente; 100 % = 80 % obsidiana/nieve)
                (spec.isDark
                    ? Color(red: 10/255, green: 10/255, blue: 14/255).opacity(spec.hgTuning.tint * 0.78)
                    : Color(red: 246/255, green: 247/255, blue: 250/255).opacity(spec.hgTuning.tint * 0.80))
            } else {
                // Fondo estático de estudio de `themes.css` (obsidiana #0A0A0C / platino #C8C9CB→#E4E4E6)
                if spec.isDark {
                    Color(red: 10/255, green: 10/255, blue: 12/255)
                } else {
                    LinearGradient(
                        colors: [
                            Color(red: 200/255, green: 201/255, blue: 203/255),
                            Color(red: 228/255, green: 228/255, blue: 230/255),
                            Color(red: 207/255, green: 208/255, blue: 210/255),
                        ],
                        startPoint: .topLeading, endPoint: .bottomTrailing
                    )
                }
            }

            // Ondas de seda monocromas (`themes.css`): escalan claramente con Escarcha
            if spec.hgTuning.frost > 0.04 {
                Canvas { ctx, size in
                    let w = size.width
                    let h = size.height
                    let ribbonOpacity = spec.hgTuning.liveDesktop
                        ? (0.48 * spec.hgTuning.frost)
                        : (0.90 * spec.hgTuning.frost)

                    var path1 = Path()
                    path1.move(to: CGPoint(x: -w * 0.08, y: h * 0.76))
                    path1.addCurve(
                        to: CGPoint(x: w * 0.70, y: h * 0.09),
                        control1: CGPoint(x: w * 0.15, y: h * 0.61),
                        control2: CGPoint(x: w * 0.34, y: h * 0.18)
                    )
                    path1.addCurve(
                        to: CGPoint(x: w * 1.08, y: h * 0.04),
                        control1: CGPoint(x: w * 0.84, y: h * 0.055),
                        control2: CGPoint(x: w * 0.94, y: h * 0.16)
                    )

                    var path2 = Path()
                    path2.move(to: CGPoint(x: w * 0.08, y: h * 1.04))
                    path2.addCurve(
                        to: CGPoint(x: w * 0.80, y: h * 0.68),
                        control1: CGPoint(x: w * 0.30, y: h * 0.84),
                        control2: CGPoint(x: w * 0.59, y: h * 0.94)
                    )
                    path2.addCurve(
                        to: CGPoint(x: w * 1.06, y: h * 0.36),
                        control1: CGPoint(x: w * 0.91, y: h * 0.54),
                        control2: CGPoint(x: w * 0.98, y: h * 0.44)
                    )

                    let gradColors: [Color] = spec.isDark
                        ? [.clear, Color.white.opacity(0.22 * ribbonOpacity), Color.white.opacity(0.38 * ribbonOpacity), Color.white.opacity(0.12 * ribbonOpacity), .clear]
                        : [.clear, Color(white: 0.44).opacity(0.26 * ribbonOpacity), Color.white.opacity(0.90 * ribbonOpacity), Color(white: 0.55).opacity(0.20 * ribbonOpacity), .clear]
                    let shading = GraphicsContext.Shading.linearGradient(
                        Gradient(colors: gradColors),
                        startPoint: CGPoint(x: 0, y: h),
                        endPoint: CGPoint(x: w, y: 0)
                    )
                    ctx.stroke(path1, with: shading, style: StrokeStyle(lineWidth: 92, lineCap: .round))
                    ctx.stroke(path2, with: shading, style: StrokeStyle(lineWidth: 72, lineCap: .round))
                }
                .blur(radius: 18 + spec.hgTuning.frost * 14)
                .allowsHitTesting(false)
            }
        }
    }

    private var auroraMesh: some View {
        ZStack {
            if spec.isDark {
                RadialGradient(colors: [Color(red: 122/255, green: 92/255, blue: 205/255).opacity(0.70), .clear],
                               center: UnitPoint(x: 0.12, y: 0.18), startRadius: 10, endRadius: 560)
                RadialGradient(colors: [Color(red: 198/255, green: 98/255, blue: 146/255).opacity(0.58), .clear],
                               center: UnitPoint(x: 0.88, y: 0.10), startRadius: 10, endRadius: 500)
                RadialGradient(colors: [Color(red: 196/255, green: 136/255, blue: 84/255).opacity(0.46), .clear],
                               center: UnitPoint(x: 0.74, y: 0.90), startRadius: 10, endRadius: 580)
                RadialGradient(colors: [Color(red: 76/255, green: 112/255, blue: 200/255).opacity(0.58), .clear],
                               center: UnitPoint(x: 0.20, y: 0.92), startRadius: 10, endRadius: 500)
                RadialGradient(colors: [Color(red: 122/255, green: 92/255, blue: 205/255).opacity(0.42), .clear],
                               center: UnitPoint(x: 0.48, y: 0.34), startRadius: 10, endRadius: 460)
                RadialGradient(colors: [Color(red: 198/255, green: 98/255, blue: 146/255).opacity(0.32), .clear],
                               center: UnitPoint(x: 0.62, y: 0.78), startRadius: 10, endRadius: 440)
            } else {
                RadialGradient(colors: [Color(red: 233/255, green: 216/255, blue: 242/255).opacity(0.92), .clear],
                               center: UnitPoint(x: 0.12, y: 0.18), startRadius: 10, endRadius: 540)
                RadialGradient(colors: [Color(red: 247/255, green: 218/255, blue: 225/255).opacity(0.88), .clear],
                               center: UnitPoint(x: 0.88, y: 0.10), startRadius: 10, endRadius: 480)
                RadialGradient(colors: [Color(red: 251/255, green: 228/255, blue: 207/255).opacity(0.88), .clear],
                               center: UnitPoint(x: 0.74, y: 0.90), startRadius: 10, endRadius: 560)
                RadialGradient(colors: [Color(red: 220/255, green: 231/255, blue: 246/255).opacity(0.92), .clear],
                               center: UnitPoint(x: 0.20, y: 0.92), startRadius: 10, endRadius: 480)
                RadialGradient(colors: [Color(red: 233/255, green: 216/255, blue: 242/255).opacity(0.75), .clear],
                               center: UnitPoint(x: 0.48, y: 0.34), startRadius: 10, endRadius: 480)
            }
        }
    }

    private var vaporwaveMeshAndGrid: some View {
        ZStack {
            let op: Double = spec.isDark ? 0.32 : 0.20
            RadialGradient(colors: [Color(red: 1, green: 113/255, blue: 206/255).opacity(op), .clear],
                           center: UnitPoint(x: 0.14, y: 0.08), startRadius: 10, endRadius: 580)
            RadialGradient(colors: [Color(red: 1/255, green: 205/255, blue: 254/255).opacity(op * 0.78), .clear],
                           center: UnitPoint(x: 0.86, y: 0.10), startRadius: 10, endRadius: 520)
            RadialGradient(colors: [Color(red: 185/255, green: 103/255, blue: 1).opacity(op), .clear],
                           center: UnitPoint(x: 0.70, y: 0.92), startRadius: 10, endRadius: 580)
            RadialGradient(colors: [Color(red: 5/255, green: 1, blue: 161/255).opacity(0.10), .clear],
                           center: UnitPoint(x: 0.24, y: 0.86), startRadius: 10, endRadius: 460)
            // Scanlines + cuadrícula exactas de `themes.css` (.app::after: 4 px H / 40 px V)
            Canvas { ctx, size in
                let hColor = spec.isDark
                    ? Color(red: 1/255, green: 205/255, blue: 254/255).opacity(0.11)
                    : Color(red: 122/255, green: 63/255, blue: 209/255).opacity(0.065)
                let vColor = spec.isDark
                    ? Color(red: 1, green: 113/255, blue: 206/255).opacity(0.11)
                    : Color(red: 194/255, green: 42/255, blue: 136/255).opacity(0.065)
                var y: CGFloat = 0
                while y < size.height {
                    ctx.fill(Path(CGRect(x: 0, y: y, width: size.width, height: 1)), with: .color(hColor))
                    y += 4
                }
                var x: CGFloat = 0
                while x < size.width {
                    ctx.fill(Path(CGRect(x: x, y: 0, width: 1, height: size.height)), with: .color(vColor))
                    x += 40
                }
            }
            .allowsHitTesting(false)
        }
    }

    private var horrorVignette: some View {
        ZStack {
            if spec.isDark {
                RadialGradient(colors: [Color(red: 51/255, green: 0, blue: 0).opacity(0.42), .clear],
                               center: UnitPoint(x: 0.5, y: 0.28), startRadius: 10, endRadius: 580)
                RadialGradient(colors: [.clear, Color.black.opacity(0.64)],
                               center: .center, startRadius: 220, endRadius: 920)
            } else {
                RadialGradient(colors: [Color(red: 1, green: 252/255, blue: 246/255).opacity(0.55), .clear],
                               center: UnitPoint(x: 0.5, y: 0.28), startRadius: 10, endRadius: 560)
                RadialGradient(colors: [.clear, Color(red: 94/255, green: 74/255, blue: 64/255).opacity(0.30)],
                               center: .center, startRadius: 240, endRadius: 920)
            }
            if let grain = SaturnResources.grainImage {
                Image(nsImage: grain)
                    .resizable(resizingMode: .tile)
                    .opacity(spec.isDark ? 0.07 : 0.05)
                    .blendMode(spec.isDark ? .overlay : .multiply)
                    .allowsHitTesting(false)
            }
        }
    }
}

/// Overlay de refracción óptica perimetral -135° de HyperGlass (`body[data-th=hyperglass] .app::after`).
/// Rango claramente visible al arrastrar el slider «Refracción perimetral» de 0 % a 100 %.
struct HyperGlassPerimeterRefraction: View {
    let spec: SaturnThemeSpec

    var body: some View {
        let op = spec.hgTuning.refract
        if op > 0.01 {
            ZStack {
                // Filo especular óptico (-135° arriba-izquierda → bisel abajo-derecha)
                Rectangle()
                    .strokeBorder(
                        LinearGradient(
                            colors: spec.isDark
                                ? [Color.white.opacity(0.58 * op), Color.white.opacity(0.14 * op), Color.white.opacity(0.32 * op)]
                                : [Color.white.opacity(1.0 * op), Color.black.opacity(0.10 * op), Color.black.opacity(0.22 * op)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        lineWidth: 1.0 + 1.8 * op
                    )
                // Halo interior de refracción en el borde del cristal
                Rectangle()
                    .strokeBorder(
                        LinearGradient(
                            colors: spec.isDark
                                ? [Color.white.opacity(0.24 * op), .clear, Color.white.opacity(0.16 * op)]
                                : [Color.white.opacity(0.65 * op), .clear, Color.white.opacity(0.35 * op)],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        lineWidth: 8 + 14 * op
                    )
                    .blur(radius: 10 + 8 * op)
            }
            .ignoresSafeArea()
            .allowsHitTesting(false)
        }
    }
}

/// Cristal vivo nativo detrás de la ventana para HyperGlass:
/// 4 niveles reales según el slider «Escarcha» para que el cambio sea inmediato y evidente:
///  - 0–4 %: sin blur (`isHidden = true`), cristal 100 % transparente donde se ve nítido detrás.
///  - 5–35 %: `.menu` detrás de ventana con alpha suave (bruma ligera).
///  - 36–70 %: `.popover` detrás de ventana (esmerilado HyperGlass).
///  - 71–100 %: `.hudWindow` + alpha total (acrílico denso).
struct HyperGlassLiveBlurView: NSViewRepresentable {
    let isDark: Bool
    let frost: Double
    let tint: Double

    func makeNSView(context: Context) -> NSVisualEffectView {
        let view = NSVisualEffectView()
        Self.configure(view, isDark: isDark, frost: frost)
        return view
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        Self.configure(nsView, isDark: isDark, frost: frost)
    }

    private static func configure(_ view: NSVisualEffectView, isDark: Bool, frost: Double) {
        view.blendingMode = .behindWindow
        view.state = .active
        let f = max(0.0, min(1.0, frost))
        if f < 0.04 {
            view.isHidden = true
            view.alphaValue = 0.0
        } else {
            view.isHidden = false
            if f <= 0.70 {
                view.material = isDark ? .popover : .underWindowBackground
                view.alphaValue = CGFloat(f * 0.85)
            } else {
                view.material = isDark ? .hudWindow : .sheet
                view.alphaValue = CGFloat(0.60 + ((f - 0.70) / 0.30) * 0.40)
            }
        }
    }
}

// MARK: - Superficie elevada `.glass` y superficie tallada cóncava `.inset` (1:1 con CSS)

struct SaturnPanelSurface: ViewModifier {
    let spec: SaturnThemeSpec
    let radius: CGFloat

    func body(content: Content) -> some View {
        content
            .background {
                let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
                if spec.isNeumorphic {
                    let off: CGFloat = spec.isHorror ? 8 : 7
                    let blur: CGFloat = spec.isHorror ? 16 : 13
                    shape
                        .fill(spec.surfaceFill)
                        .shadow(color: spec.shadowDark, radius: blur, x: off, y: off)
                        .shadow(color: spec.shadowLight, radius: blur, x: -off, y: -off)
                } else if spec.isVaporwave {
                    shape
                        .fill(spec.surfaceFill)
                        .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        .shadow(color: spec.shadowDark, radius: 0, x: 3, y: 3)
                        .shadow(color: spec.shadowLight, radius: 0, x: -3, y: -3)
                } else if spec.isHyperGlass {
                    shape
                        .fill(spec.surfaceFill)
                        .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        .overlay(
                            shape.stroke(
                                LinearGradient(
                                    colors: [spec.insetHighlight, .clear],
                                    startPoint: .top, endPoint: .center
                                ),
                                lineWidth: 1
                            )
                        )
                        .shadow(color: spec.shadowDark, radius: 10, x: 0, y: 2)
                } else {
                    // Aurora `.glass`: blur + filo superior especular + sombra suave
                    shape
                        .fill(spec.surfaceFill)
                        .background(shape.fill(.ultraThinMaterial).opacity(spec.isDark ? 0.45 : 0.65))
                        .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        .overlay(
                            shape.stroke(
                                LinearGradient(
                                    colors: [spec.insetHighlight, .clear],
                                    startPoint: .top, endPoint: .center
                                ),
                                lineWidth: 1
                            )
                        )
                        .shadow(color: spec.shadowDark, radius: 12, x: 0, y: 5)
                }
            }
    }
}

/// Superficie cóncava real tallada hacia adentro (`box-shadow: inset ...`) para
/// Neumorphism y Horror Neo (`.search`, `nav a.on`, `.chip.on`, `.user`, `.bar`).
struct SaturnInsetSurface: View {
    let spec: SaturnThemeSpec
    let radius: CGFloat
    var ringColor: Color? = nil

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        if spec.isNeumorphic {
            let depth: CGFloat = spec.isHorror ? 4.5 : 3.5
            let blur: CGFloat = spec.isHorror ? 7 : 5.5
            ZStack {
                shape
                    .fill(
                        spec.palette.appBg.color
                            .shadow(.inner(color: spec.shadowDark, radius: blur, x: depth, y: depth))
                            .shadow(.inner(color: spec.shadowLight, radius: blur, x: -depth, y: -depth))
                    )
                if let ringColor {
                    shape.strokeBorder(ringColor, lineWidth: 1.5)
                }
            }
        } else {
            shape
                .fill(spec.surfaceSoft)
                .overlay(shape.stroke(ringColor ?? spec.borderColor, lineWidth: ringColor != nil ? 1.5 : 1))
        }
    }
}

/// Lente de cristal claro elevado de HyperGlass (`ApplyLens` en `themes.css`: `--hg-lens-bg`,
/// `--hg-lens-bd`, `--hg-lens-sh`) para elemento activo en sidebar, chips y presets.
struct SaturnHyperGlassLens: View {
    let spec: SaturnThemeSpec
    let radius: CGFloat

    var body: some View {
        let rBoost = 0.55 + spec.hgTuning.refract * 0.65
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        let fillGrad = LinearGradient(
            colors: spec.isDark
                ? [Color.white.opacity(0.18 * rBoost), Color.white.opacity(0.08 * rBoost), Color.white.opacity(0.036)]
                : [Color.white.opacity(0.94), Color.white.opacity(0.76), Color(red: 244/255, green: 245/255, blue: 248/255).opacity(0.70)],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        let bevelGrad = LinearGradient(
            colors: spec.isDark
                ? [Color.white.opacity(min(0.85, 0.42 * rBoost)), Color.white.opacity(0.16 * rBoost), Color.black.opacity(0.42)]
                : [Color.white, Color.white.opacity(0.85), Color.black.opacity(0.14)],
            startPoint: .topLeading,
            endPoint: .bottomTrailing
        )
        shape
            .fill(fillGrad)
            .overlay(shape.strokeBorder(bevelGrad, lineWidth: 1.0 + 0.5 * spec.hgTuning.refract))
            .shadow(
                color: Color.black.opacity(spec.isDark ? 0.36 : 0.13),
                radius: 7, x: 0, y: 2
            )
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
            return [
                Color(red: 1, green: 246/255, blue: 251/255),
                Color(red: 243/255, green: 201/255, blue: 226/255),
                Color(red: 201/255, green: 182/255, blue: 242/255),
                Color(red: 169/255, green: 198/255, blue: 238/255),
            ]
        case (.vaporwave, _):
            return [.white, Color(red: 1, green: 113/255, blue: 206/255), Color(red: 185/255, green: 103/255, blue: 1), Color(red: 1/255, green: 205/255, blue: 254/255)]
        case (.horrorNeo, .dark):
            return [Color(red: 1, green: 138/255, blue: 138/255), Color(red: 1, green: 80/255, blue: 80/255), Color(red: 139/255, green: 0, blue: 0), Color(red: 26/255, green: 0, blue: 0)]
        case (.horrorNeo, .light):
            return [Color(red: 245/255, green: 239/255, blue: 231/255), Color(red: 217/255, green: 167/255, blue: 158/255), Color(red: 163/255, green: 18/255, blue: 32/255), Color(red: 74/255, green: 6/255, blue: 12/255)]
        case (.neumorphism, .dark):
            return [Color(red: 74/255, green: 80/255, blue: 92/255), Color(red: 51/255, green: 56/255, blue: 66/255), Color(red: 34/255, green: 37/255, blue: 43/255)]
        case (.neumorphism, .light):
            return [.white, Color(red: 238/255, green: 240/255, blue: 244/255), Color(red: 198/255, green: 204/255, blue: 214/255)]
        case (.hyperGlass, .dark):
            return [.white, Color(red: 216/255, green: 212/255, blue: 236/255), Color(red: 142/255, green: 131/255, blue: 184/255), Color(red: 38/255, green: 37/255, blue: 48/255)]
        case (.hyperGlass, .light):
            return [.white, Color(red: 228/255, green: 226/255, blue: 236/255), Color(red: 142/255, green: 124/255, blue: 184/255), Color(red: 59/255, green: 54/255, blue: 76/255)]
        }
    }

    private var ringColor: Color {
        switch (spec.kind, spec.mode) {
        case (.vaporwave, _): return Color(red: 1/255, green: 205/255, blue: 254/255).opacity(0.85)
        case (.horrorNeo, .dark): return Color(red: 1, green: 80/255, blue: 80/255).opacity(0.45)
        case (.horrorNeo, .light): return Color(red: 163/255, green: 18/255, blue: 32/255).opacity(0.48)
        case (.neumorphism, _): return spec.palette.acc1.color.opacity(0.48)
        case (.hyperGlass, .dark): return Color.white.opacity(0.55)
        case (.hyperGlass, .light): return Color(red: 110/255, green: 86/255, blue: 184/255).opacity(0.55)
        default: return Color(red: 201/255, green: 182/255, blue: 242/255).opacity(0.85)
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
                .shadow(color: spec.isVaporwave ? spec.palette.acc1.color.opacity(0.65) : Color.black.opacity(0.28), radius: 5)

            Ellipse()
                .stroke(ringColor, lineWidth: 1.5)
                .frame(width: size * 1.58, height: size * 0.42)
                .rotationEffect(.degrees(-18))
        }
        .frame(width: size * 1.58, height: size)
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
                        .foregroundStyle(iconColor)
                }
                Text(spec.isVaporwave ? title.uppercased() : title)
                    .font(spec.bodyFont(size: compact ? 11 : 12, weight: isActive ? .semibold : .medium))
                    .tracking(spec.isVaporwave ? 1.4 : 0)
                    .lineLimit(1)
            }
            .foregroundStyle(foregroundColor)
            .padding(.horizontal, compact ? 10 : 13)
            .padding(.vertical, compact ? 5.5 : 6.5)
            .fixedSize(horizontal: true, vertical: false)
            .background { backgroundShape }
            .contentShape(RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous))
        }
        .buttonStyle(.plain)
    }

    private var foregroundColor: Color {
        if isActive {
            if spec.isHyperGlass {
                return spec.isDark ? .white : Color(red: 17/255, green: 18/255, blue: 22/255)
            }
            if spec.isNeumorphic {
                return spec.palette.acc1.color
            }
            if spec.isVaporwave {
                return spec.isDark ? Color(red: 1, green: 217/255, blue: 242/255) : Color(red: 160/255, green: 37/255, blue: 112/255)
            }
            return spec.palette.accInk.color
        }
        return spec.palette.tx.color
    }

    private var iconColor: Color {
        if isActive && spec.isHyperGlass {
            return spec.palette.acc1.color
        }
        return foregroundColor
    }

    @ViewBuilder
    private var backgroundShape: some View {
        let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
        if isActive {
            if spec.isHyperGlass {
                // Lente clara elevada (`ApplyLens` de `themes.css`)
                SaturnHyperGlassLens(spec: spec, radius: spec.controlRadius)
            } else if spec.isNeumorphic {
                // Cóncavo tallado real con aro sutil en Horror Neo
                SaturnInsetSurface(
                    spec: spec,
                    radius: spec.controlRadius,
                    ringColor: spec.isHorror ? spec.palette.acc1.color.opacity(0.40) : nil
                )
            } else if spec.isVaporwave {
                shape
                    .fill(spec.palette.acc1.color.opacity(spec.isDark ? 0.16 : 0.13))
                    .overlay(shape.stroke(spec.palette.acc1.color, lineWidth: 1))
                    .shadow(color: spec.palette.acc1.color.opacity(spec.isDark ? 0.45 : 0.25), radius: 8)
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
                if spec.isHorror && !spec.isDark {
                    // Botón hueso con degradado 145° y hairline (`themes.css` hneu.light)
                    shape
                        .fill(
                            LinearGradient(
                                colors: [Color(red: 240/255, green: 232/255, blue: 222/255), Color(red: 217/255, green: 207/255, blue: 194/255)],
                                startPoint: .topLeading, endPoint: .bottomTrailing
                            )
                        )
                        .overlay(shape.stroke(Color.white.opacity(0.55), lineWidth: 1))
                        .shadow(color: Color(red: 180/255, green: 167/255, blue: 152/255), radius: 6, x: 4, y: 4)
                        .shadow(color: Color(red: 251/255, green: 247/255, blue: 240/255), radius: 6, x: -4, y: -4)
                } else {
                    shape
                        .fill(spec.surfaceSoft)
                        .shadow(color: spec.shadowDark, radius: 5, x: 3.5, y: 3.5)
                        .shadow(color: spec.shadowLight, radius: 5, x: -3.5, y: -3.5)
                }
            } else if spec.isHyperGlass {
                shape
                    .fill(spec.isDark ? Color.white.opacity(0.07) : Color.white.opacity(0.56))
                    .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                    .overlay(
                        shape.stroke(
                            LinearGradient(
                                colors: [spec.insetHighlight, .clear],
                                startPoint: .top, endPoint: .center
                            ),
                            lineWidth: 1
                        )
                    )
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
                .frame(width: 34, height: 34)
                .background {
                    let shape = RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                    if spec.isHyperGlass {
                        if isActive {
                            SaturnHyperGlassLens(spec: spec, radius: spec.controlRadius)
                        } else {
                            shape
                                .fill(spec.isDark ? Color.white.opacity(0.07) : Color.white.opacity(0.56))
                                .overlay(shape.stroke(spec.borderColor, lineWidth: 1))
                        }
                    } else if spec.isNeumorphic {
                        if isActive {
                            SaturnInsetSurface(spec: spec, radius: spec.controlRadius)
                        } else {
                            shape
                                .fill(spec.surfaceSoft)
                                .shadow(color: spec.shadowDark, radius: 5, x: 3.5, y: 3.5)
                                .shadow(color: spec.shadowLight, radius: 5, x: -3.5, y: -3.5)
                        }
                    } else {
                        shape
                            .fill(isActive ? spec.palette.acc1.color.opacity(0.20) : spec.surfaceSoft)
                            .overlay(shape.stroke(isActive ? spec.palette.acc1.color : spec.borderColor, lineWidth: 1))
                    }
                }
                .contentShape(RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous))
        }
        .buttonStyle(.plain)
        .disabled(!isEnabled)
        .help(help)
    }
}

/// Slider propio tematizado (`.gt-range` de `app.css` y `themes.css`):
/// en HyperGlass usa el pulgar blanco refinado de 14 px con aro `--acc1`.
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
            let thumbSize: CGFloat = spec.isHyperGlass ? 14 : 16
            let usable = max(1, w - thumbSize)
            let xPos = progress * usable

            ZStack(alignment: .leading) {
                Capsule()
                    .fill(spec.palette.mu.color.opacity(0.22))
                    .frame(height: 4)
                Capsule()
                    .fill(
                        LinearGradient(
                            colors: spec.barGradientColors,
                            startPoint: .leading,
                            endPoint: .trailing
                        )
                    )
                    .frame(width: max(4, xPos + thumbSize * 0.5), height: 4)

                if spec.isHyperGlass {
                    Circle()
                        .fill(Color(red: 244/255, green: 242/255, blue: 1))
                        .frame(width: thumbSize, height: thumbSize)
                        .overlay(Circle().stroke(spec.palette.acc1.color, lineWidth: 1.5))
                        .shadow(color: .black.opacity(0.32), radius: 3, y: 1)
                        .offset(x: xPos)
                } else {
                    Circle()
                        .fill(spec.palette.acc1.color)
                        .frame(width: thumbSize, height: thumbSize)
                        .overlay(Circle().stroke(spec.palette.appBg.color.opacity(0.85), lineWidth: 2))
                        .shadow(color: spec.palette.acc1.color.opacity(0.45), radius: 4)
                        .offset(x: xPos)
                }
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

/// Cabecera `.greet` reutilizable en todas las secciones.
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
                            colors: spec.isDark
                                ? [Color(red: 1, green: 113/255, blue: 206/255), Color(red: 185/255, green: 103/255, blue: 1), Color(red: 1/255, green: 205/255, blue: 254/255)]
                                : [Color(red: 194/255, green: 42/255, blue: 136/255), Color(red: 122/255, green: 63/255, blue: 209/255), Color(red: 11/255, green: 110/255, blue: 148/255)],
                            startPoint: .leading, endPoint: .trailing
                        )
                    )
                    .shadow(color: spec.palette.acc1.color.opacity(spec.isDark ? 0.55 : 0.25), radius: 8)
            } else if spec.isHorror {
                Text(title)
                    .font(spec.displayFont(size: 26))
                    .foregroundStyle(spec.palette.tx.color)
                    .shadow(color: spec.isDark ? Color(red: 1, green: 0, blue: 0).opacity(0.45) : spec.palette.acc1.color.opacity(0.18), radius: 10)
            } else {
                Text(title)
                    .font(spec.displayFont(size: 22, weight: .bold))
                    .foregroundStyle(spec.palette.tx.color)
            }
            if let subtitle {
                Text(subtitle)
                    .font(spec.bodyFont(size: 12.5))
                    .foregroundStyle(spec.palette.mu.color)
            }
        }
    }
}

/// Miniatura real asíncrona desde `ThumbnailPipeline` (ImageIO/AVFoundation fuera de `@MainActor`).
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


/// Miniatura remota servida por la sesión confiable del cliente (`loadRemoteImage`).
/// `AsyncImage` usa URLSession.shared y rechaza el certificado autofirmado del servidor LAN: en remoto nunca mostraría las fotos.
struct RemoteCachedImageView: View {
    let url: URL?
    @ObservedObject var store: CatalogStore
    var fallbackSymbol = "photo"
    var iconSize: CGFloat = 26

    @State private var loadedImage: NSImage?

    var body: some View {
        ZStack {
            if let img = loadedImage {
                Image(nsImage: img)
                    .resizable()
                    .aspectRatio(contentMode: .fill)
            } else {
                Image(systemName: fallbackSymbol)
                    .font(.system(size: iconSize, weight: .light))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: url) {
            guard let url else { loadedImage = nil; return }
            loadedImage = await store.loadRemoteImage(from: url)
        }
    }
}
