import Foundation

// Hito M8 (§5 y DESIGN_SYSTEM.md): métricas de superficie/radio por tema y cargador de
// temas personalizados `.json` desde `~/Library/Application Support/Saturn/themes/custom/`
// con la misma estructura que `themes_registry.py` en Saturn Windows.

/// Métricas visuales oficiales de `DESIGN_SYSTEM.md` adaptadas a cada uno de los 5 temas.
public struct ThemeSurfaceMetrics: Sendable, Equatable {
    public let tileCornerRadius: Double
    public let cardCornerRadius: Double
    public let controlCornerRadius: Double
    public let hasAmbientMesh: Bool
    public let usesGlassBackdrop: Bool
    public let usesSoftNeumorphicShadow: Bool

    public static func metrics(for kind: ThemeKind) -> ThemeSurfaceMetrics {
        switch kind {
        case .aurora:
            return ThemeSurfaceMetrics(
                tileCornerRadius: 12, cardCornerRadius: 16, controlCornerRadius: 10,
                hasAmbientMesh: true, usesGlassBackdrop: false, usesSoftNeumorphicShadow: false)
        case .vaporwave:
            // §5: esquinas 6 px, neón rosa/cian.
            return ThemeSurfaceMetrics(
                tileCornerRadius: 6, cardCornerRadius: 6, controlCornerRadius: 6,
                hasAmbientMesh: true, usesGlassBackdrop: false, usesSoftNeumorphicShadow: false)
        case .neumorphism:
            return ThemeSurfaceMetrics(
                tileCornerRadius: 12, cardCornerRadius: 16, controlCornerRadius: 10,
                hasAmbientMesh: false, usesGlassBackdrop: false, usesSoftNeumorphicShadow: true)
        case .horrorNeo:
            return ThemeSurfaceMetrics(
                tileCornerRadius: 10, cardCornerRadius: 14, controlCornerRadius: 8,
                hasAmbientMesh: true, usesGlassBackdrop: false, usesSoftNeumorphicShadow: false)
        case .hyperGlass:
            return ThemeSurfaceMetrics(
                tileCornerRadius: 12, cardCornerRadius: 16, controlCornerRadius: 10,
                hasAmbientMesh: false, usesGlassBackdrop: true, usesSoftNeumorphicShadow: false)
        }
    }
}

/// Tema personalizado cargado desde disco (`themes/custom/*.json`).
public struct CustomThemeDefinition: Identifiable, Sendable, Equatable {
    public let id: String
    public let name: String
    public let dark: ThemePalette
    public let light: ThemePalette

    public init(id: String, name: String, dark: ThemePalette, light: ThemePalette) {
        self.id = id
        self.name = name
        self.dark = dark
        self.light = light
    }

    public func palette(for mode: AppearanceMode) -> ThemePalette {
        mode == .dark ? dark : light
    }

    /// Comprueba los 4 pares WCAG 2.1 AA obligatorios (§5) en ambos modos.
    public var passesWCAGAA: Bool {
        Self.palettePassesAA(dark) && Self.palettePassesAA(light)
    }

    public static func palettePassesAA(_ p: ThemePalette) -> Bool {
        contrastRatio(p.tx, p.appBg) >= 4.5
            && contrastRatio(p.mu, p.appBg) >= 4.5
            && contrastRatio(p.accInk, p.acc1) >= 4.5
            && contrastRatio(p.accInk, p.acc2) >= 4.5
    }
}

/// Cargador de temas `.json` compatibles con `themes_registry.py` (§5).
public enum CustomThemeLoader {
    public static var defaultDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("Saturn/themes/custom", isDirectory: true)
    }

    private struct RawPaletteDTO: Decodable {
        let appBg: String?
        let app_bg: String?
        let tx: String?
        let mu: String?
        let acc1: String?
        let acc2: String?
        let accInk: String?
        let acc_ink: String?

        func toPalette() -> ThemePalette? {
            guard let bg = parseHex(appBg ?? app_bg),
                  let t = parseHex(tx),
                  let m = parseHex(mu),
                  let a1 = parseHex(acc1),
                  let a2 = parseHex(acc2),
                  let ink = parseHex(accInk ?? acc_ink)
            else { return nil }
            return ThemePalette(appBg: bg, tx: t, mu: m, acc1: a1, acc2: a2, accInk: ink)
        }

        private func parseHex(_ raw: String?) -> RGB? {
            guard let raw else { return nil }
            let body = raw.hasPrefix("#") ? String(raw.dropFirst()) : raw
            guard body.count == 6, Int(body, radix: 16) != nil else { return nil }
            return RGB(hex: body)
        }
    }

    private struct RawThemeDTO: Decodable {
        let id: String?
        let name: String
        let dark: RawPaletteDTO?
        let light: RawPaletteDTO?
    }

    /// Parsea un archivo JSON de tema personalizado (tolera claves camelCase o snake_case de Windows).
    public static func parse(data: Data, fallbackID: String = "custom") -> CustomThemeDefinition? {
        guard let dto = try? JSONDecoder().decode(RawThemeDTO.self, from: data) else { return nil }
        let darkPal = dto.dark?.toPalette() ?? dto.light?.toPalette()
        let lightPal = dto.light?.toPalette() ?? dto.dark?.toPalette()
        guard let darkPal, let lightPal else { return nil }
        return CustomThemeDefinition(
            id: dto.id ?? fallbackID,
            name: dto.name,
            dark: darkPal,
            light: lightPal)
    }

    /// Carga todos los `.json` válidos de `directory` (silencioso si la carpeta aún no existe).
    public static func loadAll(from directory: URL = defaultDirectory) -> [CustomThemeDefinition] {
        guard let files = try? FileManager.default.contentsOfDirectory(
            at: directory, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles]
        ) else { return [] }
        return files
            .filter { $0.pathExtension.lowercased() == "json" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
            .compactMap { url in
                guard let data = try? Data(contentsOf: url) else { return nil }
                return parse(data: data, fallbackID: url.deletingPathExtension().lastPathComponent)
            }
    }
}
