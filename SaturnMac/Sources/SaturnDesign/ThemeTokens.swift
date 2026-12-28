import Foundation

// Tokens del sistema de diseño (blueprint §5 + `docs/DESIGN_SYSTEM.md`) y la
// matemática WCAG 2.1 que usan los tests AA (`SaturnDesignTests`).
// Módulo puro (solo Foundation): sin SwiftUI/AppKit, para que los tests corran
// rápido y el color llegue a la UI en M3+ vía modificadores.

/// Color sRGB con componentes gamma-encoded en 0...1 (la escala de hex CSS y WCAG).
public struct RGB: Sendable, Equatable {
    public let r: Double // 0...1
    public let g: Double
    public let b: Double

    public init(r: Double, g: Double, b: Double) {
        self.r = r
        self.g = g
        self.b = b
    }

    /// Crea un color desde `"#RRGGBB"` (la `#` es opcional; dígitos en ambos casos).
    /// Fatal si el formato es inválido: los tokens del blueprint deben ser exactos.
    public init(hex: String) {
        let body: Substring = hex.hasPrefix("#") ? hex.dropFirst() : Substring(hex)
        precondition(body.count == 6, "RGB(hex:) requiere formato #RRGGBB; recibido «\(hex)»")

        func channel(at offset: Int) -> Double {
            let start = body.index(body.startIndex, offsetBy: offset)
            let pair = String(body[start..<body.index(start, offsetBy: 2)])
            guard let value = Int(pair, radix: 16) else {
                fatalError("RGB(hex:) contiene dígitos no hexadecimales en «\(hex)»")
            }
            return Double(value) / 255.0
        }

        self.init(r: channel(at: 0), g: channel(at: 2), b: channel(at: 4))
    }
}

/// Conversión de canal sRGB a luminancia lineal (WCAG 2.1).
private func linearize(_ component: Double) -> Double {
    component <= 0.04045 ? component / 12.92 : pow((component + 0.055) / 1.055, 2.4)
}

/// Luminancia relativa WCAG 2.1 (0...1).
public func relativeLuminance(of color: RGB) -> Double {
    0.2126 * linearize(color.r) + 0.7152 * linearize(color.g) + 0.0722 * linearize(color.b)
}

/// Ratio de contraste WCAG 2.1 entre dos colores (1...21).
public func contrastRatio(_ first: RGB, _ second: RGB) -> Double {
    let l1 = relativeLuminance(of: first)
    let l2 = relativeLuminance(of: second)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)
}

/// Paleta completa de un tema en un modo, con los tokens exactos de §5.
public struct ThemePalette: Sendable, Equatable {
    public let appBg: RGB   // Fondo de la ventana/app
    public let tx: RGB      // Texto principal (cuerpo)
    public let mu: RGB      // Texto secundario (muted)
    public let acc1: RGB    // Acento primario (botones principales)
    public let acc2: RGB    // Acento secundario
    public let accInk: RGB  // Tinta sobre acentos: botones primarios `accInk`/`acc1`, `accInk`/`acc2` (§5)

    public init(appBg: RGB, tx: RGB, mu: RGB, acc1: RGB, acc2: RGB, accInk: RGB) {
        self.appBg = appBg
        self.tx = tx
        self.mu = mu
        self.acc1 = acc1
        self.acc2 = acc2
        self.accInk = accInk
    }
}
