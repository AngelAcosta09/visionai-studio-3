import Foundation
import SaturnDesign

// Matemática WCAG 2.1 usada por la regla AA del blueprint §5.
enum ThemeTokensMathTests {

    static func testHexParsing() throws {
        let color = RGB(hex: "#FF8000")
        try XCTAssertEqual(color.r, 1.0, accuracy: 1e-12)
        try XCTAssertEqual(color.g, 128.0 / 255.0, accuracy: 1e-12)
        try XCTAssertEqual(color.b, 0.0, accuracy: 1e-12)
    }

    static func testHexParsingIsCaseAndHashInsensitive() throws {
        try XCTAssertEqual(RGB(hex: "b79fe0"), RGB(hex: "#B79FE0"))
    }

    static func testContrastKnownValues() throws {
        let black = RGB(hex: "#000000")
        let white = RGB(hex: "#FFFFFF")
        try XCTAssertEqual(contrastRatio(black, white), 21.0, accuracy: 0.001)
        try XCTAssertEqual(contrastRatio(white, black), 21.0, accuracy: 0.001) // simétrico
        try XCTAssertEqual(contrastRatio(white, white), 1.0, accuracy: 1e-9)
    }

    static func testLuminanceEndpoints() throws {
        try XCTAssertEqual(relativeLuminance(of: RGB(hex: "#FFFFFF")), 1.0, accuracy: 1e-9)
        try XCTAssertEqual(relativeLuminance(of: RGB(hex: "#000000")), 0.0, accuracy: 1e-9)
    }
}

// Aceptación M0 (§7): «tests verifican contraste WCAG AA ≥ 4,5:1 en los 10 modos».
enum SaturnThemeTests {

    private static let minimumAA = 4.5

    static func testTenUniqueSelections() throws {
        try XCTAssertEqual(SaturnTheme.allSelections.count, 10) // 5 temas × claro/oscuro (§5)
        try XCTAssertEqual(Set(SaturnTheme.allSelections.map(\.id)).count, 10)
    }

    // Regla §5 / DESIGN_SYSTEM.md: AA ≥ 4,5:1 en texto, muted y botones primarios
    // (`accInk` sobre `acc1`/`acc2`) para los 10 modos.
    static func testEveryModeMeetsWCAAOnRequiredPairs() throws {
        for selection in SaturnTheme.allSelections {
            let palette = selection.palette
            let label = selection.id
            try XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.tx, palette.appBg), minimumAA, "tx/appBg \(label)")
            try XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.mu, palette.appBg), minimumAA, "mu/appBg \(label)")
            try XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.accInk, palette.acc1), minimumAA, "accInk/acc1 \(label)")
            try XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.accInk, palette.acc2), minimumAA, "accInk/acc2 \(label)")
        }
    }

    // Spies de la tabla §5: bloquean una transcripción errónea de los hex.
    static func testPaletteSpiesMatchBlueprintTable() throws {
        let auroraDark = SaturnTheme.palette(kind: .aurora, mode: .dark)
        try XCTAssertEqual(auroraDark.appBg, RGB(hex: "#1A1626"))
        try XCTAssertEqual(auroraDark.accInk, RGB(hex: "#171126"))

        let horrorLight = SaturnTheme.palette(kind: .horrorNeo, mode: .light)
        try XCTAssertEqual(horrorLight.tx, RGB(hex: "#2A0E10"))
        try XCTAssertEqual(horrorLight.mu, RGB(hex: "#633C3F"))

        let glassDark = SaturnTheme.palette(kind: .hyperGlass, mode: .dark)
        try XCTAssertEqual(glassDark.accInk, RGB(hex: "#0E0C16"))
    }

    static func testDefaultSelectionIsAuroraDark() throws {
        try XCTAssertEqual(SaturnTheme.defaultSelection.kind, .aurora)
        try XCTAssertEqual(SaturnTheme.defaultSelection.mode, .dark)
    }

    // Hito M8 (§5): temas personalizados `.json` compatibles con `themes_registry.py` + métricas de superficie.
    static func testCustomThemeJSONLoaderAndSurfaceMetrics() throws {
        let json = """
        {
          "id": "oceano",
          "name": "Océano",
          "dark": {
            "app_bg": "#0B1524", "tx": "#EDF4FF", "mu": "#9DB4D4",
            "acc1": "#64B5F6", "acc2": "#42A5F5", "acc_ink": "#071324"
          },
          "light": {
            "appBg": "#F1F6FC", "tx": "#0F1D30", "mu": "#4A5F7A",
            "acc1": "#1565C0", "acc2": "#0D47A1", "accInk": "#FFFFFF"
          }
        }
        """
        let theme = try XCTUnwrap(CustomThemeLoader.parse(data: Data(json.utf8)))
        try XCTAssertEqual(theme.id, "oceano")
        try XCTAssertEqual(theme.name, "Océano")
        try XCTAssertTrue(theme.passesWCAGAA)
        try XCTAssertEqual(ThemeSurfaceMetrics.metrics(for: .vaporwave).tileCornerRadius, 6)
        try XCTAssertEqual(ThemeSurfaceMetrics.metrics(for: .aurora).tileCornerRadius, 12)
        try XCTAssertTrue(ThemeSurfaceMetrics.metrics(for: .hyperGlass).usesGlassBackdrop)
    }
}


extension ThemeTokensMathTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testHexParsing", ThemeTokensMathTests.testHexParsing),
    ("testHexParsingIsCaseAndHashInsensitive", ThemeTokensMathTests.testHexParsingIsCaseAndHashInsensitive),
    ("testContrastKnownValues", ThemeTokensMathTests.testContrastKnownValues),
    ("testLuminanceEndpoints", ThemeTokensMathTests.testLuminanceEndpoints),
        ]
    }
}
extension SaturnThemeTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testTenUniqueSelections", SaturnThemeTests.testTenUniqueSelections),
    ("testEveryModeMeetsWCAAOnRequiredPairs", SaturnThemeTests.testEveryModeMeetsWCAAOnRequiredPairs),
    ("testPaletteSpiesMatchBlueprintTable", SaturnThemeTests.testPaletteSpiesMatchBlueprintTable),
    ("testDefaultSelectionIsAuroraDark", SaturnThemeTests.testDefaultSelectionIsAuroraDark),
    ("testCustomThemeJSONLoaderAndSurfaceMetrics", SaturnThemeTests.testCustomThemeJSONLoaderAndSurfaceMetrics),
        ]
    }
}
