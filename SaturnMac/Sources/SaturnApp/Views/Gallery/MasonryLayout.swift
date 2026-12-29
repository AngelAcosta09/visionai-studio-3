import AppKit
import CoreGraphics
import SaturnCore

// Hito M3 (§7): geometría de la galería virtualizada. `NSCollectionView` es obligatorio aquí
// (trampa §8.2: LazyVGrid colapsa con 50.000 ítems). El modelo PURO (modos, presets,
// empaquetado e índice espacial por franjas Y) vive en SaturnCore/GalleryGeometry.swift para
// probarlo sin AppKit; este fichero conserva el puente NSCollectionViewLayout.

typealias GalleryGridMode = SaturnCore.GalleryGridMode
typealias GalleryTilePreset = SaturnCore.GalleryTilePreset
typealias MasonryPlan = SaturnCore.MasonryPlan
typealias MasonryPlanner = SaturnCore.MasonryPlanner

/// Layout personalizado de la galería (§7 M3): masonry o cuadrícula 1:1 sin huecos,
/// con índice espacial por franjas verticales (O(visibles) por frame en 50.000+ ítems).
final class SaturnMasonryLayout: NSCollectionViewLayout {
    var mode: GalleryGridMode = .masonry
    /// Ancho de celda objetivo en puntos (preset del slider o valor fino).
    var tileWidth: CGFloat = 160
    /// Hueco entre celdas/columnas en puntos.
    var itemSpacing: CGFloat = 8
    /// Número de ítems de la sección 0; el coordinador lo actualiza antes de recargar.
    var itemCount: Int = 0
    /// Aspect (alto/ancho) por índice; nil o fuera de rango ⇒ cuadrado (1.0).
    var aspectProvider: ((Int) -> CGFloat)?

    private var attributes: [NSCollectionViewLayoutAttributes] = []
    private var spatialIndex = MasonrySpatialIndex(frames: [])
    private var cachedContentSize: NSSize = .zero

    override func prepare() {
        super.prepare()
        guard let collectionView else { return }
        let viewportWidth = collectionView.enclosingScrollView?.contentView.bounds.width ?? 0
        let width = viewportWidth > 1 ? viewportWidth : collectionView.bounds.width
        guard itemCount > 0, width > 1 else {
            attributes.removeAll(keepingCapacity: true)
            spatialIndex = MasonrySpatialIndex(frames: [])
            cachedContentSize = .zero
            return
        }

        var aspects = [CGFloat]()
        aspects.reserveCapacity(itemCount)
        for index in 0..<itemCount {
            aspects.append(aspectProvider?(index) ?? 1)
        }
        let plan = MasonryPlanner.plan(
            aspects: aspects, width: width, mode: mode, tileWidth: tileWidth, spacing: itemSpacing)

        attributes = plan.frames.enumerated().map { offset, frame in
            let attrs = NSCollectionViewLayoutAttributes(forItemWith: IndexPath(item: offset, section: 0))
            attrs.frame = frame
            return attrs
        }
        spatialIndex = MasonrySpatialIndex(frames: plan.frames)
        cachedContentSize = NSSize(width: width, height: plan.contentHeight)
    }

    override var collectionViewContentSize: NSSize { cachedContentSize }

    override func layoutAttributesForElements(in rect: NSRect) -> [NSCollectionViewLayoutAttributes] {
        spatialIndex.indices(intersecting: rect).map { attributes[$0] }
    }

    override func layoutAttributesForItem(at indexPath: IndexPath) -> NSCollectionViewLayoutAttributes? {
        guard indexPath.section == 0, attributes.indices.contains(indexPath.item) else { return nil }
        return attributes[indexPath.item]
    }

    override func shouldInvalidateLayout(forBoundsChange newBounds: NSRect) -> Bool {
        guard let collectionView else { return false }
        // Solo el cambio de ANCHO re-planifica (reflujo de columnas, §7 M3 exige
        // que redimensionar no genere huecos); el scroll vertical reutiliza la caché.
        return abs(newBounds.width - collectionView.bounds.width) > 0.5
    }
}
