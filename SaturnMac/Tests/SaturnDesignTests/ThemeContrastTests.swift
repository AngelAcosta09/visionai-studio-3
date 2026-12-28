import XCTest
import SaturnDesign

// Matemática WCAG 2.1 usada por la regla AA del blueprint §5.
final class ThemeTokensMathTests: XCTestCase {

    func testHexParsing() {
        let color = RGB(hex: "#FF8000")
        XCTAssertEqual(color.r, 1.0, accuracy: 1e-12)
        XCTAssertEqual(color.g, 128.0 / 255.0, accuracy: 1e-12)
        XCTAssertEqual(color.b, 0.0, accuracy: 1e-12)
    }

    func testHexParsingIsCaseAndHashInsensitive() {
        XCTAssertEqual(RGB(hex: "b79fe0"), RGB(hex: "#B79FE0"))
    }

    func testContrastKnownValues() {
        let black = RGB(hex: "#000000")
        let white = RGB(hex: "#FFFFFF")
        XCTAssertEqual(contrastRatio(black, white), 21.0, accuracy: 0.001)
        XCTAssertEqual(contrastRatio(white, black), 21.0, accuracy: 0.001) // simétrico
        XCTAssertEqual(contrastRatio(white, white), 1.0, accuracy: 1e-9)
    }

    func testLuminanceEndpoints() {
        XCTAssertEqual(relativeLuminance(of: RGB(hex: "#FFFFFF")), 1.0, accuracy: 1e-9)
        XCTAssertEqual(relativeLuminance(of: RGB(hex: "#000000")), 0.0, accuracy: 1e-9)
    }
}

// Aceptación M0 (§7): «tests verifican contraste WCAG AA ≥ 4,5:1 en los 10 modos».
final class SaturnThemeTests: XCTestCase {

    private let minimumAA = 4.5

    func testTenUniqueSelections() {
        XCTAssertEqual(SaturnTheme.allSelections.count, 10) // 5 temas × claro/oscuro (§5)
        XCTAssertEqual(Set(SaturnTheme.allSelections.map(\.id)).count, 10)
    }

    // Regla §5 / DESIGN_SYSTEM.md: AA ≥ 4,5:1 en texto, muted y botones primarios
    // (`accInk` sobre `acc1`/`acc2`) para los 10 modos.
    func testEveryModeMeetsWCAAOnRequiredPairs() {
        for selection in SaturnTheme.allSelections {
            let palette = selection.palette
            let label = selection.id
            XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.tx, palette.appBg), minimumAA, "tx/appBg \(label)")
            XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.mu, palette.appBg), minimumAA, "mu/appBg \(label)")
            XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.accInk, palette.acc1), minimumAA, "accInk/acc1 \(label)")
            XCTAssertGreaterThanOrEqual(
                contrastRatio(palette.accInk, palette.acc2), minimumAA, "accInk/acc2 \(label)")
        }
    }

    // Spies de la tabla §5: bloquean una transcripción errónea de los hex.
    func testPaletteSpiesMatchBlueprintTable() {
        let auroraDark = SaturnTheme.palette(kind: .aurora, mode: .dark)
        XCTAssertEqual(auroraDark.appBg, RGB(hex: "#1A1626"))
        XCTAssertEqual(auroraDark.accInk, RGB(hex: "#171126"))

        let horrorLight = SaturnTheme.palette(kind: .horrorNeo, mode: .light)
        XCTAssertEqual(horrorLight.tx, RGB(hex: "#2A0E10"))
        XCTAssertEqual(horrorLight.mu, RGB(hex: "#633C3F"))

        let glassDark = SaturnTheme.palette(kind: .hyperGlass, mode: .dark)
        XCTAssertEqual(glassDark.accInk, RGB(hex: "#0E0C16"))
    }

    func testDefaultSelectionIsAuroraDark() {
        XCTAssertEqual(SaturnTheme.defaultSelection.kind, .aurora)
        XCTAssertEqual(SaturnTheme.defaultSelection.mode, .dark)
    }
}
