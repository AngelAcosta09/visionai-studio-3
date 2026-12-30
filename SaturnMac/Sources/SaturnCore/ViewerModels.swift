import CoreGraphics
import Foundation

// Hito M4 (§7): modelos puros, estado y matemática del visor nativo de fotos/vídeos y
// de la superposición facial (`FaceOverlayState`). Viven en SaturnCore para que
// `SaturnTestRunner` los verifique sin AppKit ni interfaz gráfica.
//
// Reglas vigentes (§5 y §7 M4):
//  - Recuadros faciales SIEMPRE ocultos por defecto (`showFaceBoxes == false`) al abrir
//    cualquier foto o vídeo y al navegar al siguiente/anterior.
//  - Al pulsar un minuto de vídeo o «Marcar rostro», los recuadros se activan de forma
//    temporal y se restauran a ocultos al cerrar o cambiar de archivo.
//  - Contrato de coordenadas faciales 1:1 con §4 `face_links`: JSON "[x1,y1,x2,y2]" en
//    píxeles de imagen/vídeo; `timeMs = -1` para fotos y `>= 0` ms para fotogramas de vídeo.

/// Tipo de medio mostrado en el visor nativo.
public enum ViewerMediaKind: String, Sendable, Hashable, CaseIterable {
    case photo
    case video
}

/// Velocidades soportadas por el reproductor nativo (§7 M4: 0,5×–2×).
public enum ViewerPlaybackRate: Float, Sendable, CaseIterable, Identifiable, Hashable {
    case x0_5 = 0.5
    case x0_75 = 0.75
    case x1_0 = 1.0
    case x1_25 = 1.25
    case x1_5 = 1.5
    case x2_0 = 2.0

    public var id: Float { rawValue }

    public var displayName: String {
        switch self {
        case .x0_5: return "0,5×"
        case .x0_75: return "0,75×"
        case .x1_0: return "1×"
        case .x1_25: return "1,25×"
        case .x1_5: return "1,5×"
        case .x2_0: return "2×"
        }
    }
}

/// Caja facial en coordenadas de píxeles del medio (contrato §4 `face_links`).
public struct ViewerFaceBox: Identifiable, Sendable, Equatable, Hashable {
    public let id: String
    public let x1: Double
    public let y1: Double
    public let x2: Double
    public let y2: Double
    /// `-1` para fotos; `>= 0` milisegundos del fotograma para vídeos (§4 literal).
    public let timeMs: Int
    public var personId: Int?
    public var personName: String?
    /// `'auto' | 'accepted' | 'rejected'` (§4 literal).
    public var state: String
    public let isManual: Bool

    public init(
        id: String,
        x1: Double, y1: Double, x2: Double, y2: Double,
        timeMs: Int = -1,
        personId: Int? = nil,
        personName: String? = nil,
        state: String = "auto",
        isManual: Bool = false
    ) {
        self.id = id
        self.x1 = min(x1, x2)
        self.y1 = min(y1, y2)
        self.x2 = max(x1, x2)
        self.y2 = max(y1, y2)
        self.timeMs = timeMs
        self.personId = personId
        self.personName = personName
        self.state = state
        self.isManual = isManual
    }

    public var pixelRect: CGRect {
        CGRect(x: x1, y: y1, width: max(0, x2 - x1), height: max(0, y2 - y1))
    }

    /// Serialización exacta de la columna `face_links.bbox` (§4): `"[x1,y1,x2,y2]"`.
    public var bboxJSON: String {
        "[\(Int(x1.rounded())),\(Int(y1.rounded())),\(Int(x2.rounded())),\(Int(y2.rounded()))]"
    }

    /// Etiqueta legible para la insignia sobre la caja y la lista del panel lateral.
    public var displayLabel: String {
        if let personName, !personName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return personName
        }
        return isManual ? "Rostro manual" : "Sin asignar"
    }

    /// Marca de tiempo formateada para chips clicables en vídeo (`nil` en fotos).
    public var formattedTimestamp: String? {
        guard timeMs >= 0 else { return nil }
        return ViewerGeometry.formatTime(Double(timeMs) / 1000.0)
    }

    /// Parsea `"[x1,y1,x2,y2]"` (acepta enteros o decimales). Devuelve `nil` si es inválido.
    public static func parseBboxJSON(_ json: String) -> (Double, Double, Double, Double)? {
        guard let data = json.data(using: .utf8),
              let values = try? JSONDecoder().decode([Double].self, from: data),
              values.count == 4,
              values.allSatisfy({ $0.isFinite })
        else { return nil }
        let x1 = min(values[0], values[2])
        let y1 = min(values[1], values[3])
        let x2 = max(values[0], values[2])
        let y2 = max(values[1], values[3])
        guard x2 > x1, y2 > y1 else { return nil }
        return (x1, y1, x2, y2)
    }

    public static func fromCatalog(
        id: String,
        bboxJSON: String,
        timeMs: Int,
        personId: Int?,
        personName: String?,
        state: String
    ) -> ViewerFaceBox? {
        guard let (x1, y1, x2, y2) = parseBboxJSON(bboxJSON) else { return nil }
        return ViewerFaceBox(
            id: id, x1: x1, y1: y1, x2: x2, y2: y2,
            timeMs: timeMs, personId: personId, personName: personName,
            state: state, isManual: false)
    }
}

/// Ítem similar mostrado en el panel lateral del visor (§7 M4).
public struct ViewerSimilarItem: Identifiable, Sendable, Equatable, Hashable {
    public let id: String
    public let title: String
    /// Similitud normalizada en `0...1`.
    public let similarity: Double
    public let aspect: CGFloat
    public let targetIndex: Int?

    public init(id: String, title: String, similarity: Double, aspect: CGFloat = 1, targetIndex: Int? = nil) {
        self.id = id
        self.title = title
        self.similarity = max(0, min(1, similarity))
        self.aspect = aspect
        self.targetIndex = targetIndex
    }

    public var similarityPercentageLabel: String {
        "\(Int((similarity * 100).rounded())) %"
    }
}

/// Modelo completo de un elemento abierto en el visor nativo (§7 M4).
public struct ViewerItemDetail: Identifiable, Sendable, Equatable, Hashable {
    public let id: String
    public let fileId: Int?
    public var title: String
    public var path: String?
    public var url: URL?
    public let kind: ViewerMediaKind
    public var width: Int?
    public var height: Int?
    public var sizeBytes: Int?
    public var durationSeconds: Double?
    public var aspect: CGFloat
    public var favorite: Bool
    public var tematica: String?
    /// B01 · Contenido marcado +18 (el desenfoque de presentación lo decide el ajuste global).
    public var isBlurry18: Bool
    public var faces: [ViewerFaceBox]
    public var similarItems: [ViewerSimilarItem]

    public init(
        id: String,
        fileId: Int? = nil,
        title: String,
        path: String? = nil,
        url: URL? = nil,
        kind: ViewerMediaKind = .photo,
        width: Int? = nil,
        height: Int? = nil,
        sizeBytes: Int? = nil,
        durationSeconds: Double? = nil,
        aspect: CGFloat = 1,
        favorite: Bool = false,
        tematica: String? = nil,
        isBlurry18: Bool = false,
        faces: [ViewerFaceBox] = [],
        similarItems: [ViewerSimilarItem] = []
    ) {
        self.id = id
        self.fileId = fileId
        self.title = title
        self.path = path
        self.url = url
        self.kind = kind
        self.width = width
        self.height = height
        self.sizeBytes = sizeBytes
        self.durationSeconds = durationSeconds
        self.aspect = aspect.isFinite && aspect > 0 ? aspect : 1
        self.favorite = favorite
        self.tematica = tematica
        self.isBlurry18 = isBlurry18
        self.faces = faces
        self.similarItems = similarItems
    }

    /// Tamaño de referencia en píxeles para proyectar cajas faciales (degrada al aspecto
    /// cuando el ítem es sintético o todavía no tiene cabecera cargada).
    public var effectivePixelSize: CGSize {
        if let w = width, let h = height, w > 0, h > 0 {
            return CGSize(width: CGFloat(w), height: CGFloat(h))
        }
        let safeAspect = aspect.isFinite && aspect > 0 ? aspect : 1
        return CGSize(width: 1000, height: max(1, (1000 * safeAspect).rounded()))
    }

    public var formattedResolution: String? {
        guard let w = width, let h = height, w > 0, h > 0 else { return nil }
        return "\(w) × \(h) px"
    }

    public var formattedSize: String? {
        guard let sizeBytes, sizeBytes >= 0 else { return nil }
        let kib = 1024.0
        let mib = kib * 1024.0
        let gib = mib * 1024.0
        let bytes = Double(sizeBytes)
        if bytes >= gib { return String(format: "%.2f GB", bytes / gib) }
        if bytes >= mib { return String(format: "%.1f MB", bytes / mib) }
        if bytes >= kib { return String(format: "%.0f KB", bytes / kib) }
        return "\(sizeBytes) B"
    }

    public var formattedDuration: String? {
        guard let durationSeconds, durationSeconds.isFinite, durationSeconds >= 0 else { return nil }
        return ViewerGeometry.formatTime(durationSeconds)
    }
}

// MARK: - Geometría del visor y proyección de coordenadas faciales

public enum ViewerGeometry {
    /// Rectángulo centrado que ajusta `contentSize` dentro de `containerSize` preservando proporción.
    public static func aspectFitRect(contentSize: CGSize, in containerSize: CGSize) -> CGRect {
        guard contentSize.width > 0, contentSize.height > 0,
              containerSize.width > 0, containerSize.height > 0
        else { return .zero }
        let scale = min(containerSize.width / contentSize.width, containerSize.height / contentSize.height)
        let fittedW = contentSize.width * scale
        let fittedH = contentSize.height * scale
        let originX = (containerSize.width - fittedW) * 0.5
        let originY = (containerSize.height - fittedH) * 0.5
        return CGRect(x: originX, y: originY, width: fittedW, height: fittedH)
    }

    /// Convierte una caja en píxeles de la imagen/vídeo a coordenadas de vista dentro de `displayRect`.
    public static func pixelRectToViewRect(
        _ pixelRect: CGRect,
        imageSize: CGSize,
        displayRect: CGRect
    ) -> CGRect {
        guard imageSize.width > 0, imageSize.height > 0,
              displayRect.width > 0, displayRect.height > 0
        else { return .zero }
        let sx = displayRect.width / imageSize.width
        let sy = displayRect.height / imageSize.height
        return CGRect(
            x: displayRect.minX + pixelRect.minX * sx,
            y: displayRect.minY + pixelRect.minY * sy,
            width: pixelRect.width * sx,
            height: pixelRect.height * sy)
    }

    /// Convierte una selección arrastrada en vista a coordenadas de píxeles `[x1, y1, x2, y2]`
    /// recortadas al interior de la imagen. Devuelve `nil` si la caja queda degenerada (< `minPixelSize`).
    public static func viewRectToPixelBox(
        _ viewRect: CGRect,
        imageSize: CGSize,
        displayRect: CGRect,
        minPixelSize: Double = 8
    ) -> (Double, Double, Double, Double)? {
        guard imageSize.width > 0, imageSize.height > 0,
              displayRect.width > 0, displayRect.height > 0
        else { return nil }
        let normalized = viewRect.standardized
        let clamped = normalized.intersection(displayRect)
        guard !clamped.isNull, !clamped.isEmpty else { return nil }

        let sx = Double(imageSize.width / displayRect.width)
        let sy = Double(imageSize.height / displayRect.height)
        let x1 = max(0, min(Double(imageSize.width), Double(clamped.minX - displayRect.minX) * sx))
        let y1 = max(0, min(Double(imageSize.height), Double(clamped.minY - displayRect.minY) * sy))
        let x2 = max(0, min(Double(imageSize.width), Double(clamped.maxX - displayRect.minX) * sx))
        let y2 = max(0, min(Double(imageSize.height), Double(clamped.maxY - displayRect.minY) * sy))

        guard (x2 - x1) >= minPixelSize, (y2 - y1) >= minPixelSize else { return nil }
        return (x1, y1, x2, y2)
    }

    /// Formatea segundos como `m:ss` o `h:mm:ss` (tabular; tolerante a NaN/negativos).
    public static func formatTime(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds > 0 else { return "0:00" }
        let total = Int(seconds.rounded(.down))
        let hours = total / 3600
        let minutes = (total % 3600) / 60
        let secs = total % 60
        if hours > 0 {
            return String(format: "%d:%02d:%02d", hours, minutes, secs)
        }
        return String(format: "%d:%02d", minutes, secs)
    }
}

// MARK: - Estado de zoom y pan de fotos

/// Control de zoom y desplazamiento suave acotado a los bordes de la foto ampliada.
public struct ViewerZoomState: Sendable, Equatable {
    public static let minScale: CGFloat = 1.0
    public static let maxScale: CGFloat = 8.0
    public static let doubleClickScale: CGFloat = 2.5

    public var scale: CGFloat
    public var offset: CGSize

    public init(scale: CGFloat = 1.0, offset: CGSize = .zero) {
        self.scale = max(Self.minScale, min(Self.maxScale, scale))
        self.offset = self.scale <= Self.minScale + 0.001 ? .zero : offset
    }

    public var isZoomed: Bool { scale > Self.minScale + 0.01 }

    public var percentageLabel: String {
        "\(Int((scale * 100).rounded())) %"
    }

    public mutating func setScale(_ newScale: CGFloat, viewport: CGSize, contentRect: CGRect) {
        let clamped = max(Self.minScale, min(Self.maxScale, newScale.isFinite ? newScale : Self.minScale))
        scale = clamped
        offset = Self.clampOffset(offset, scale: clamped, viewport: viewport, contentRect: contentRect)
    }

    public mutating func zoomBy(factor: CGFloat, viewport: CGSize, contentRect: CGRect) {
        guard factor.isFinite, factor > 0 else { return }
        setScale(scale * factor, viewport: viewport, contentRect: contentRect)
    }

    public mutating func panBy(delta: CGSize, viewport: CGSize, contentRect: CGRect) {
        let proposed = CGSize(width: offset.width + delta.width, height: offset.height + delta.height)
        offset = Self.clampOffset(proposed, scale: scale, viewport: viewport, contentRect: contentRect)
    }

    public mutating func toggleDoubleClickZoom(viewport: CGSize, contentRect: CGRect) {
        if isZoomed {
            reset()
        } else {
            setScale(Self.doubleClickScale, viewport: viewport, contentRect: contentRect)
        }
    }

    public mutating func reset() {
        scale = Self.minScale
        offset = .zero
    }

    /// Acota el desplazamiento al desbordamiento real de la imagen escalada sobre el viewport.
    public static func clampOffset(
        _ proposed: CGSize,
        scale: CGFloat,
        viewport: CGSize,
        contentRect: CGRect
    ) -> CGSize {
        guard scale > Self.minScale + 0.001 else { return .zero }
        let scaledW = contentRect.width * scale
        let scaledH = contentRect.height * scale
        let maxX = max(0, (scaledW - viewport.width) * 0.5)
        let maxY = max(0, (scaledH - viewport.height) * 0.5)
        return CGSize(
            width: max(-maxX, min(maxX, proposed.width)),
            height: max(-maxY, min(maxY, proposed.height)))
    }
}

// MARK: - Estado de superposición facial (§5 y §7 M4)

/// Máquina de estados de `FaceOverlayView`.
///
/// Invariante de diseño (§5 / §7 M4): los recuadros faciales arrancan SIEMPRE ocultos
/// (`showFaceBoxes == false`). Pulsar un minuto del vídeo o activar «Marcar rostro» muestra
/// los recuadros de forma temporal sin mutar el toggle persistente, y al cambiar de archivo
/// o cerrar el visor se restaura el estado oculto por defecto.
public struct FaceOverlayState: Sendable, Equatable {
    public var showFaceBoxes: Bool = false
    public var temporaryFocusBoxID: String? = nil
    public var isDrawingManualBox: Bool = false
    public var selectedBoxID: String? = nil

    public init() {}

    /// Visibilidad efectiva en el lienzo.
    public var effectiveShowBoxes: Bool {
        showFaceBoxes || temporaryFocusBoxID != nil || isDrawingManualBox
    }

    public mutating func toggleUserBoxes() {
        showFaceBoxes.toggle()
        if !showFaceBoxes {
            temporaryFocusBoxID = nil
        }
    }

    /// Enfoque temporal (p.ej. clic en un minuto del vídeo): muestra las cajas sin dejar
    /// el interruptor general activado permanentemente.
    public mutating func focusTemporarily(boxID: String) {
        temporaryFocusBoxID = boxID
        selectedBoxID = boxID
    }

    public mutating func clearTemporaryFocus() {
        temporaryFocusBoxID = nil
    }

    public mutating func setDrawingManualBox(_ active: Bool) {
        isDrawingManualBox = active
        if active {
            temporaryFocusBoxID = nil
        }
    }

    /// Restaura el contrato oculto-por-defecto al abrir otro archivo o cerrar el visor.
    public mutating func resetForMediaChange() {
        showFaceBoxes = false
        temporaryFocusBoxID = nil
        isDrawingManualBox = false
        selectedBoxID = nil
    }

    /// Filtra las cajas activas para el medio y el instante actual (`currentTimeMs` en vídeo).
    public func visibleFaces(
        from allFaces: [ViewerFaceBox],
        kind: ViewerMediaKind,
        currentTimeMs: Int,
        toleranceMs: Int = 1500
    ) -> [ViewerFaceBox] {
        guard effectiveShowBoxes else { return [] }
        let active = allFaces.filter { $0.state != "rejected" }
        switch kind {
        case .photo:
            return active.filter { $0.timeMs < 0 }
        case .video:
            let window = max(0, toleranceMs)
            return active.filter { box in
                if box.id == temporaryFocusBoxID { return true }
                guard box.timeMs >= 0 else { return true }
                return abs(box.timeMs - currentTimeMs) <= window
            }
        }
    }

    /// Apariciones en vídeo ordenadas cronológicamente para chips clicables del panel lateral.
    public static func videoTimestamps(from faces: [ViewerFaceBox]) -> [ViewerFaceBox] {
        faces
            .filter { $0.state != "rejected" && $0.timeMs >= 0 }
            .sorted { lhs, rhs in
                if lhs.timeMs != rhs.timeMs { return lhs.timeMs < rhs.timeMs }
                return lhs.id < rhs.id
            }
    }
}

// MARK: - Navegación y ventana de precarga (← / →)

public struct ViewerNavigationState: Sendable, Equatable {
    public private(set) var currentIndex: Int
    public let totalCount: Int

    public init(currentIndex: Int, totalCount: Int) {
        let safeTotal = max(0, totalCount)
        self.totalCount = safeTotal
        if safeTotal == 0 {
            self.currentIndex = 0
        } else {
            self.currentIndex = max(0, min(safeTotal - 1, currentIndex))
        }
    }

    public var canGoPrevious: Bool { totalCount > 0 && currentIndex > 0 }
    public var canGoNext: Bool { totalCount > 0 && currentIndex < totalCount - 1 }

    @discardableResult
    public mutating func goPrevious() -> Bool {
        guard canGoPrevious else { return false }
        currentIndex -= 1
        return true
    }

    @discardableResult
    public mutating func goNext() -> Bool {
        guard canGoNext else { return false }
        currentIndex += 1
        return true
    }

    @discardableResult
    public mutating func goTo(_ index: Int) -> Bool {
        guard index >= 0, index < totalCount, index != currentIndex else { return false }
        currentIndex = index
        return true
    }

    /// Índices vecinos para predecodificación asíncrona (prioriza siguiente, luego anterior).
    public func neighborIndices(radius: Int = 1) -> [Int] {
        guard totalCount > 1, radius >= 1 else { return [] }
        var result: [Int] = []
        for step in 1...radius {
            let next = currentIndex + step
            if next < totalCount { result.append(next) }
            let prev = currentIndex - step
            if prev >= 0 { result.append(prev) }
        }
        return result
    }

    public var positionLabel: String {
        guard totalCount > 0 else { return "0 / 0" }
        return "\(currentIndex + 1) / \(totalCount)"
    }
}
