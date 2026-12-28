import CoreGraphics
import Foundation
import SaturnCore

// Aceptación M3 (§7): «cambio de tamaño y cuadrícula no genera huecos ni saltos bruscos».
// La geometría pura (MasonryPlanner, modos y presets) vive en SaturnCore y se prueba aquí
// sin AppKit. Las fórmulas de los tests se recomputan de forma independiente al planner
// para que una regresión en la fórmula salte, no se arrastre.
enum GalleryGeometryTests {

    // Parámetros fijos compartidos por varias pruebas (mismos números exactos que §7 M3).
    private static let width: CGFloat = 660
    private static let tileWidth: CGFloat = 160
    private static let spacing: CGFloat = 8
    // columnCount(660,160,8) = Int(668/168) = 3; colW = (660-2*8)/3.
    private static var colWidth: CGFloat { max(1, (width - CGFloat(3 - 1) * spacing) / CGFloat(3)) }

    // §7 M3: columnas enteras que caben, con tope defensivo y entradas degeneradas.
    static func testColumnCountFitsAndClamps() throws {
        try XCTAssertEqual(MasonryPlanner.columnCount(width: 1000, tileWidth: 160, spacing: 8), 6)
        try XCTAssertEqual(MasonryPlanner.columnCount(width: 900, tileWidth: 160, spacing: 8), 5)
        // Menos ancho que una celda ⇒ siempre al menos 1 columna.
        try XCTAssertEqual(MasonryPlanner.columnCount(width: 40, tileWidth: 160, spacing: 8), 1)
        // Tope de 64 aunque el ancho permita miles (evita conteos absurdos).
        try XCTAssertEqual(MasonryPlanner.columnCount(width: 100_000, tileWidth: 10, spacing: 0), 64)
        // Entradas degeneradas ⇒ 1.
        try XCTAssertEqual(MasonryPlanner.columnCount(width: 0, tileWidth: 160, spacing: 8), 1)
        try XCTAssertEqual(MasonryPlanner.columnCount(width: 660, tileWidth: -160, spacing: 8), 1)
    }

    // §7 M3 presets XS…XL: anchos objetivo, rótulos y mapping inverso del slider.
    static func testPresetTargetsAndDisplayNames() throws {
        let expected: [(GalleryTilePreset, CGFloat, String)] = [
            (.xs, 96, "XS"), (.s, 128, "S"), (.m, 160, "M"), (.l, 200, "L"), (.xl, 256, "XL"),
        ]
        for (preset, target, label) in expected {
            try XCTAssertEqual(preset.targetWidth, target)
            try XCTAssertEqual(preset.displayName, label)
        }
    }

    static func testNearestPresetMapping() throws {
        // Round-trip: cada preset devuelve su propio ancho.
        for preset in GalleryTilePreset.allCases {
            try XCTAssertEqual(GalleryTilePreset.nearest(to: preset.targetWidth), preset)
        }
        // Ganadores estrictos (sin empates): 150 cae en M, 100 en XS, 280 en XL.
        try XCTAssertEqual(GalleryTilePreset.nearest(to: 150), .m)
        try XCTAssertEqual(GalleryTilePreset.nearest(to: 100), .xs)
        try XCTAssertEqual(GalleryTilePreset.nearest(to: 280), .xl)
    }

    // §7 M3 «cuadrícula no genera huecos»: celdas exactas, fila-por-fila y residuo a la derecha.
    static func testGridPerfectRowsNoInternalGaps() throws {
        let aspects: [CGFloat] = [0.5, 1.0, 1.5, 2.0, 0.8, 1.2, 1.0] // 7 ítems ⇒ 3 filas (cols 3)
        let plan = MasonryPlanner.plan(
            aspects: aspects, width: width, mode: .gridPerfect, tileWidth: tileWidth, spacing: spacing)

        try XCTAssertEqual(plan.columnCount, 3)
        try XCTAssertEqual(plan.frames.count, 7)
        // Celda cuadrada exacta: floor((660 - 2*8)/3) = 214.
        let cell = floor((width - CGFloat(3 - 1) * spacing) / CGFloat(3))
        try XCTAssertEqual(cell, 214)
        for (index, frame) in plan.frames.enumerated() {
            let row = index / 3
            let column = index % 3
            try XCTAssertEqual(frame.width, cell, "ancho ítem \(index)")
            try XCTAssertEqual(frame.height, cell, "alto ítem \(index)")
            // Sin huecos internos: cada celda nace exactamente `spacing` después de la anterior.
            try XCTAssertEqual(
                frame.minX, CGFloat(column) * (cell + spacing), accuracy: 0.001, "x ítem \(index)")
            try XCTAssertEqual(
                frame.minY, CGFloat(row) * (cell + spacing), accuracy: 0.001, "y ítem \(index)")
        }
        // Alto de contenido = filas*celda + huecos entre filas: 3*214 + 2*8 = 658.
        try XCTAssertEqual(plan.contentHeight, 658, accuracy: 0.001)
    }

    // La cuadrícula 1:1 ignora el aspect (celdas uniformes) y degrada con entradas raras.
    static func testGridPerfectIgnoresAspectsAndEmpties() throws {
        let base = MasonryPlanner.plan(
            aspects: [1.0], width: 330, mode: .gridPerfect, tileWidth: tileWidth, spacing: spacing)
        let other = MasonryPlanner.plan(
            aspects: [2.7], width: 330, mode: .gridPerfect, tileWidth: tileWidth, spacing: spacing)
        try XCTAssertEqual(base.frames, other.frames, "aspect no debe afectar gridPerfect")

        // Vacío ⇒ plan vacío conservando el conteo de columnas.
        let empty = MasonryPlanner.plan(
            aspects: [], width: 330, mode: .gridPerfect, tileWidth: tileWidth, spacing: spacing)
        try XCTAssertTrue(empty.frames.isEmpty)
        try XCTAssertEqual(empty.contentHeight, 0)
        try XCTAssertEqual(empty.columnCount, 2)

        // Ancho degenerado (≤ 1) ⇒ sin frames.
        let narrow = MasonryPlanner.plan(
            aspects: [1.0], width: 1, mode: .gridPerfect, tileWidth: tileWidth, spacing: spacing)
        try XCTAssertTrue(narrow.frames.isEmpty)
        try XCTAssertEqual(narrow.columnCount, 1)
    }

    // §7 M3 masonry: voraz por columna más baja (empates a la izquierda), aspect real y hueco fijo.
    static func testMasonryGreedyPlacement() throws {
        let plan = MasonryPlanner.plan(
            aspects: [1, 2, 0.5], width: width, mode: .masonry, tileWidth: tileWidth, spacing: spacing)

        try XCTAssertEqual(plan.columnCount, 3)
        try XCTAssertEqual(plan.frames.count, 3)
        let step = colWidth + spacing
        // Todos en la fila base (columnas empatadas ⇒ cada ítem take su columna), anchos idénticos.
        for frame in plan.frames {
            try XCTAssertEqual(frame.width, colWidth, accuracy: 0.01)
            try XCTAssertEqual(frame.minY, 0, accuracy: 0.001)
        }
        // Alturas = colWidth * aspect (todos por encima del suelo de 24 pt).
        let heights: [CGFloat] = [colWidth * 1, colWidth * 2, colWidth * 0.5]
        for (index, expectedHeight) in heights.enumerated() {
            try XCTAssertEqual(plan.frames[index].height, max(24, expectedHeight), accuracy: 0.01)
        }
        // X progresivo con el hueco exacto entre columnas.
        for index in 0..<3 {
            try XCTAssertEqual(plan.frames[index].minX, CGFloat(index) * step, accuracy: 0.01)
        }
        // Alto de contenido = columna más alta (la del aspect 2) menos el hueco final.
        try XCTAssertEqual(plan.contentHeight, colWidth * 2, accuracy: 0.01)
    }

    // Aspectos degenerados: 0/negativo/infinito caen a cuadrado y los panorámicos se topan en 4.
    static func testMasonryAspectFloorAndSanitization() throws {
        let plan = MasonryPlanner.plan(
            aspects: [0, -3, .infinity, 50], width: width, mode: .masonry,
            tileWidth: tileWidth, spacing: spacing)

        try XCTAssertEqual(plan.frames.count, 4)
        // Ítems 0–2 (sanitizados a aspect 1): alturas colWidth, en columnas 0, 1 y 2.
        for index in 0..<3 {
            try XCTAssertEqual(plan.frames[index].height, colWidth, accuracy: 0.01)
            try XCTAssertEqual(
                plan.frames[index].minX, CGFloat(index) * (colWidth + spacing), accuracy: 0.01)
            try XCTAssertEqual(plan.frames[index].minY, 0, accuracy: 0.001)
        }
        // Ítem 3 (panorámico 50 ⇒ topa en 4): apilado bajo la columna 0 con alto 4*colWidth.
        try XCTAssertEqual(plan.frames[3].height, colWidth * 4, accuracy: 0.01)
        try XCTAssertEqual(plan.frames[3].minX, 0, accuracy: 0.01)
        try XCTAssertEqual(plan.frames[3].minY, colWidth + spacing, accuracy: 0.01)
    }

    // Determinismo del planificador: dos pasadas idénticas producen planes iguales (sin saltos).
    static func testPlanDeterministic() throws {
        let aspects: [CGFloat] = [1, 1.8, 0.7, 2.4, 0.9]
        for mode in [GalleryGridMode.masonry, .gridPerfect] {
            let a = MasonryPlanner.plan(
                aspects: aspects, width: 900, mode: mode, tileWidth: tileWidth, spacing: spacing)
            let b = MasonryPlanner.plan(
                aspects: aspects, width: 900, mode: mode, tileWidth: tileWidth, spacing: spacing)
            try XCTAssertEqual(a, b, "modo \(mode.rawValue)")
        }
    }

    // Índice espacial por franjas Y: resultados idénticos al barrido lineal incluso con ítems altos
    // que cruzan varias bandas, sobre un plano realista de 50.000 ítems (§7 M3 gate 60 FPS).
    static func testSpatialIndexMatchesLinearScanAtScale() throws {
        var aspects: [CGFloat] = []
        aspects.reserveCapacity(50_000)
        for i in 0..<50_000 {
            aspects.append(i % 23 == 0 ? 3.5 : (0.6 + CGFloat(i % 7) * 0.2))
        }
        let plan = MasonryPlanner.plan(
            aspects: aspects, width: 1200, mode: .masonry, tileWidth: 160, spacing: 8)
        let index = MasonrySpatialIndex(frames: plan.frames, bandHeight: 1024)

        let probeRects: [CGRect] = [
            CGRect(x: 0, y: 0, width: 1200, height: 900),
            CGRect(x: 0, y: plan.contentHeight * 0.5, width: 1200, height: 900),
            CGRect(x: 0, y: max(0, plan.contentHeight - 1200), width: 1200, height: 1200),
            CGRect(x: 0, y: 1000, width: 1200, height: 1200), // cruza frontera de banda 1024
        ]
        for rect in probeRects {
            let expected = plan.frames.enumerated().compactMap { $0.element.intersects(rect) ? $0.offset : nil }
            let actual = index.indices(intersecting: rect)
            try XCTAssertEqual(actual, expected, "consulta espacial difiere del barrido lineal en \(rect)")
        }
    }
}

extension GalleryGeometryTests {
    // Registro explícito para SaturnTestRunner (mismo patrón que las suites M0–M2).
    static var cases: [(String, () throws -> Void)] {
        [
            ("testColumnCountFitsAndClamps", GalleryGeometryTests.testColumnCountFitsAndClamps),
            ("testPresetTargetsAndDisplayNames", GalleryGeometryTests.testPresetTargetsAndDisplayNames),
            ("testNearestPresetMapping", GalleryGeometryTests.testNearestPresetMapping),
            ("testGridPerfectRowsNoInternalGaps", GalleryGeometryTests.testGridPerfectRowsNoInternalGaps),
            ("testGridPerfectIgnoresAspectsAndEmpties", GalleryGeometryTests.testGridPerfectIgnoresAspectsAndEmpties),
            ("testMasonryGreedyPlacement", GalleryGeometryTests.testMasonryGreedyPlacement),
            ("testMasonryAspectFloorAndSanitization", GalleryGeometryTests.testMasonryAspectFloorAndSanitization),
            ("testPlanDeterministic", GalleryGeometryTests.testPlanDeterministic),
            ("testSpatialIndexMatchesLinearScanAtScale", GalleryGeometryTests.testSpatialIndexMatchesLinearScanAtScale),
        ]
    }
}
