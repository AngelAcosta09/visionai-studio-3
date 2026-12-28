import Foundation

/// Los 5 temas oficiales de Saturn (§5), equivalentes a `themes_registry.py` en Windows.
public enum ThemeKind: String, Sendable, CaseIterable, Hashable {
    case aurora
    case vaporwave
    case neumorphism
    case horrorNeo
    case hyperGlass

    public var displayName: String {
        switch self {
        case .aurora: return "Aurora"
        case .vaporwave: return "Vaporwave"
        case .neumorphism: return "Neumorphism"
        case .horrorNeo: return "Horror Neo"
        case .hyperGlass: return "HyperGlass"
        }
    }
}

public enum AppearanceMode: String, Sendable, CaseIterable, Hashable {
    case dark
    case light

    public var displayName: String { self == .dark ? "Oscuro" : "Claro" }
}

/// Selección tema+modo con identidad estable (UI, UserDefaults y tests).
public struct ThemeSelection: Sendable, Equatable, Hashable, Identifiable {
    public let kind: ThemeKind
    public let mode: AppearanceMode

    public init(kind: ThemeKind, mode: AppearanceMode) {
        self.kind = kind
        self.mode = mode
    }

    public var id: String { "\(kind.rawValue)-\(mode.rawValue)" }
    public var displayName: String { "\(kind.displayName) · \(mode.displayName)" }
    public var palette: ThemePalette { SaturnTheme.palette(kind: kind, mode: mode) }
}

public enum SaturnTheme {
    /// Selección por defecto (arranque y ajustes): Aurora oscuro.
    public static let defaultSelection = ThemeSelection(kind: .aurora, mode: .dark)

    // Las 10 paletas exactas de la tabla §5 (todas verificadas ≥ 4,5:1 en los pares AA).

    public static let auroraDark = ThemePalette(
        appBg: RGB(hex: "#1A1626"), tx: RGB(hex: "#ECEAF6"), mu: RGB(hex: "#ADA8C4"),
        acc1: RGB(hex: "#B79FE0"), acc2: RGB(hex: "#9F86D6"), accInk: RGB(hex: "#171126"))
    public static let auroraLight = ThemePalette(
        appBg: RGB(hex: "#F4F0E7"), tx: RGB(hex: "#1C1C1E"), mu: RGB(hex: "#62656C"),
        acc1: RGB(hex: "#CBB6EA"), acc2: RGB(hex: "#B79FE0"), accInk: RGB(hex: "#171126"))
    public static let vaporwaveDark = ThemePalette(
        appBg: RGB(hex: "#0D0221"), tx: RGB(hex: "#F8F0FF"), mu: RGB(hex: "#C7B6E6"),
        acc1: RGB(hex: "#FF71CE"), acc2: RGB(hex: "#B967FF"), accInk: RGB(hex: "#160530"))
    public static let vaporwaveLight = ThemePalette(
        appBg: RGB(hex: "#F7F2FB"), tx: RGB(hex: "#241038"), mu: RGB(hex: "#5E4A78"),
        acc1: RGB(hex: "#C22A88"), acc2: RGB(hex: "#7A3FD1"), accInk: RGB(hex: "#FFFFFF"))
    public static let neumorphismDark = ThemePalette(
        appBg: RGB(hex: "#26292F"), tx: RGB(hex: "#E6EAF2"), mu: RGB(hex: "#A4ACB9"),
        acc1: RGB(hex: "#9D8CFF"), acc2: RGB(hex: "#B3A1FF"), accInk: RGB(hex: "#171A1F"))
    public static let neumorphismLight = ThemePalette(
        appBg: RGB(hex: "#E0E5EC"), tx: RGB(hex: "#222733"), mu: RGB(hex: "#586174"),
        acc1: RGB(hex: "#5546E0"), acc2: RGB(hex: "#4436C8"), accInk: RGB(hex: "#FFFFFF"))
    public static let horrorNeoDark = ThemePalette(
        appBg: RGB(hex: "#1A0000"), tx: RGB(hex: "#F5E6E6"), mu: RGB(hex: "#C29B9B"),
        acc1: RGB(hex: "#FF5050"), acc2: RGB(hex: "#E04840"), accInk: RGB(hex: "#1A0000"))
    public static let horrorNeoLight = ThemePalette(
        appBg: RGB(hex: "#E4DCD2"), tx: RGB(hex: "#2A0E10"), mu: RGB(hex: "#633C3F"),
        acc1: RGB(hex: "#A31220"), acc2: RGB(hex: "#7A0C18"), accInk: RGB(hex: "#F7F1E8"))
    public static let hyperGlassDark = ThemePalette(
        appBg: RGB(hex: "#16161A"), tx: RGB(hex: "#F2F3F7"), mu: RGB(hex: "#A5A8B4"),
        acc1: RGB(hex: "#C9BCFF"), acc2: RGB(hex: "#9D8CFF"), accInk: RGB(hex: "#0E0C16"))
    public static let hyperGlassLight = ThemePalette(
        appBg: RGB(hex: "#F0F0F3"), tx: RGB(hex: "#111216"), mu: RGB(hex: "#585C68"),
        acc1: RGB(hex: "#5F45CC"), acc2: RGB(hex: "#4B2E9E"), accInk: RGB(hex: "#FFFFFF"))

    /// Las 10 selecciones (tema × modo) en el orden de la tabla §5: Oscuro primero.
    public static let allSelections: [ThemeSelection] = ThemeKind.allCases.flatMap { kind in
        AppearanceMode.allCases.map { mode in ThemeSelection(kind: kind, mode: mode) }
    }

    public static func palette(kind: ThemeKind, mode: AppearanceMode) -> ThemePalette {
        switch (kind, mode) {
        case (.aurora, .dark): return auroraDark
        case (.aurora, .light): return auroraLight
        case (.vaporwave, .dark): return vaporwaveDark
        case (.vaporwave, .light): return vaporwaveLight
        case (.neumorphism, .dark): return neumorphismDark
        case (.neumorphism, .light): return neumorphismLight
        case (.horrorNeo, .dark): return horrorNeoDark
        case (.horrorNeo, .light): return horrorNeoLight
        case (.hyperGlass, .dark): return hyperGlassDark
        case (.hyperGlass, .light): return hyperGlassLight
        }
    }
}
