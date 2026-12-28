import CoreGraphics
import Foundation

// Hito M3 (§7): geometría PURA de la galería virtualizada (modos, presets y empaquetado).
// Vive en SaturnCore —no en el ejecutable— para que SaturnTestRunner pueda probarla sin
// AppKit: los targets ejecutables no se pueden importar desde otras unidades. §7 M3 sigue
// listando `SaturnApp/Views/Gallery/MasonryLayout.swift`, que conserva el puente NSCollectionView;
// este fichero es su núcleo de matemáticas deterministas (soporta los 50.000 ítems del gate de
// FPS sin tocar capa de UI, trampa §8.2).

/// Modo de disposición exigido por §7 M3.
public enum GalleryGridMode: String, Sendable, CaseIterable, Hashable {
    /// Proporción real (Masonry): cada celda conserva el aspect ratio del archivo.
    case masonry
    /// Cuadrícula perfecta 1:1: celdas cuadradas uniformes, sin huecos.
    case gridPerfect

    public var displayName: String {
        self == .masonry ? "Proporción real" : "Cuadrícula 1:1"
    }
}

/// Presets compactos XS…XL de la barra de tamaño (§7 M3). `targetWidth` es el
/// ancho de celda en puntos que aplica al slider al elegir un preset.
public enum GalleryTilePreset: String, CaseIterable, Sendable, Hashable, Identifiable {
    case xs, s, m, l, xl

    public var id: String { rawValue }
    public var displayName: String { rawValue.uppercased() }

    public var targetWidth: CGFloat {
        switch self {
        case .xs: return 96
        case .s: return 128
        case .m: return 160
        case .l: return 200
        case .xl: return 256
        }
    }

    /// Preset más cercano a un ancho continuo (bind del segmented control).
    public static func nearest(to width: CGFloat) -> GalleryTilePreset {
        allCases.min { lhs, rhs in
            abs(lhs.targetWidth - width) < abs(rhs.targetWidth - width)
        } ?? .m
    }
}

/// Resultado de planificar una pasada completa del layout.
public struct MasonryPlan: Sendable, Equatable {
    /// Frames en orden de índice (la galería M3 usa una única sección, la 0).
    public let frames: [CGRect]
    public let contentHeight: CGFloat
    public let columnCount: Int

    public init(frames: [CGRect], contentHeight: CGFloat, columnCount: Int) {
        self.frames = frames
        self.contentHeight = contentHeight
        self.columnCount = columnCount
    }
}

/// Núcleo puro del empaquetado (sin AppKit): determinista y fácil de razonar.
public enum MasonryPlanner {
    /// Columnas enteras que caben en `width` con celdas de `tileWidth` y hueco `spacing`.
    public static func columnCount(width: CGFloat, tileWidth: CGFloat, spacing: CGFloat) -> Int {
        guard width > 0, tileWidth > 0 else { return 1 }
        let fit = Int((width + spacing) / (tileWidth + spacing))
        // Tope defensivo: evita conteos absurdos si el ancho llega degenerado.
        return max(1, min(fit, 64))
    }

    /// Planifica `aspects.count` ítems (alto/ancho de cada medio) en el ancho dado.
    public static func plan(
        aspects: [CGFloat], width: CGFloat, mode: GalleryGridMode, tileWidth: CGFloat, spacing: CGFloat
    ) -> MasonryPlan {
        let cols = columnCount(width: width, tileWidth: tileWidth, spacing: spacing)
        guard !aspects.isEmpty, width > 1 else {
            return MasonryPlan(frames: [], contentHeight: 0, columnCount: cols)
        }

        switch mode {
        case .gridPerfect:
            // Celda cuadrada exacta; el residuo del ancho queda a la derecha (sin huecos internos).
            let cell = max(1, floor((width - CGFloat(cols - 1) * spacing) / CGFloat(cols)))
            var frames: [CGRect] = []
            frames.reserveCapacity(aspects.count)
            for index in aspects.indices {
                let row = index / cols
                let column = index % cols
                frames.append(CGRect(
                    x: CGFloat(column) * (cell + spacing),
                    y: CGFloat(row) * (cell + spacing),
                    width: cell, height: cell))
            }
            let rows = Int(ceil(Double(aspects.count) / Double(cols)))
            let height = CGFloat(rows) * cell + CGFloat(rows - 1) * spacing
            return MasonryPlan(frames: frames, contentHeight: max(0, height), columnCount: cols)

        case .masonry:
            // Empaquetado voraz por columna más baja; cada frame respeta el aspect real.
            let colWidth = max(1, (width - CGFloat(cols - 1) * spacing) / CGFloat(cols))
            var heights = [CGFloat](repeating: 0, count: cols)
            var frames: [CGRect] = []
            frames.reserveCapacity(aspects.count)
            for aspect in aspects {
                // Aspect inválido (0/negativo/infinito) cae a cuadrado; el tope 4 evita
                // panorámicos extremos que romperían el empaquetado por columnas.
                let safeAspect = aspect.isFinite && aspect > 0 ? min(aspect, 4) : 1
                let itemHeight = max(24, colWidth * safeAspect)
                // Columna más baja con tolerancia de 0,5 pt; el empate se resuelve hacia la
                // izquierda para que el layout sea estable entre pasadas idénticas.
                var target = 0
                for column in 1..<cols where heights[column] < heights[target] - 0.5 {
                    target = column
                }
                frames.append(CGRect(
                    x: CGFloat(target) * (colWidth + spacing),
                    y: heights[target],
                    width: colWidth, height: itemHeight))
                heights[target] += itemHeight + spacing
            }
            let contentHeight = heights.max().map { max(0, $0 - spacing) } ?? 0
            return MasonryPlan(frames: frames, contentHeight: contentHeight, columnCount: cols)
        }
    }
}
