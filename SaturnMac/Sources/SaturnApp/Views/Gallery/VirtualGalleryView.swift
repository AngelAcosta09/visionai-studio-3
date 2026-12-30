import CoreImage
import AppKit
import SwiftUI

// Hito M3 (§7): galería virtualizada sobre `NSCollectionView` (trampa §8.2 exige
// AppKit aquí; LazyVGrid colapsa con 50.000 ítems). La selección por arrastre
// (rubber band) y Cmd/Shift-clic son NATIVAS de NSCollectionView cuando
// `isSelectable = true` y `allowsMultipleSelection = true`.

/// Ítem ligero que viaja a la galería (§8.5 trampa 5: SQLite/FileManager nunca en
/// `@MainActor`; el catálogo entrega estos structs ya resueltos desde segundo plano).
struct GalleryItem: Identifiable, Sendable, Hashable {
    let id: String
    /// Alto/ancho real del medio; valores <= 0 o infinitos se tratan como cuadrado.
    let aspect: CGFloat
    /// true cuando el elemento es un vídeo (muestra insignia de duración/vídeo en celda).
    let isVideo: Bool
    /// Duración formateada opcional para la insignia de vídeo (p.ej. "0:42").
    let durationLabel: String?
    /// true cuando el elemento está marcado como favorito (muestra insignia corazón).
    let isFavorite: Bool
    /// B01 · true cuando el ítem está marcado +18 y el desenfoque global está activo.
    let isBlurry18: Bool

    init(
        id: String,
        aspect: CGFloat,
        isVideo: Bool = false,
        durationLabel: String? = nil,
        isFavorite: Bool = false,
        isBlurry18: Bool = false
    ) {
        self.id = id
        self.aspect = aspect
        self.isVideo = isVideo
        self.durationLabel = durationLabel
        self.isFavorite = isFavorite
        self.isBlurry18 = isBlurry18
    }
}

/// Puente `@unchecked Sendable` para transportar miniaturas decodificadas fuera del
/// main actor. Seguridad: la imagen se construye completa e inmutable ANTES de cruzar
/// de isolación y viaja con transferencia de propiedad única hacia el ítem que la muestra.
final class ThumbnailBox: @unchecked Sendable {
    let image: NSImage?

    init(image: NSImage?) {
        self.image = image
    }
}

/// Carga asíncrona de miniaturas. El loader debe hacer su trabajo (disco, ImageIO,
/// AVFoundation) en segundo plano y devolver la caja; el coordinador solo la consume
/// en el main actor (§8.5). `nil` ⇒ placeholders neutros.
typealias GalleryThumbnailLoader = @Sendable (GalleryItem) async -> ThumbnailBox?

/// Subclase mínima de `NSCollectionView` para activar el visor (M4) con Return/Espacio
/// sobre la selección actual sin romper el manejo nativo de teclado de AppKit.
final class SaturnCollectionView: NSCollectionView {
    var onActivateSelected: (() -> Void)?

    override func keyDown(with event: NSEvent) {
        // 36 = Return, 76 = Enter numérico, 49 = Espacio
        if event.keyCode == 36 || event.keyCode == 76 || event.keyCode == 49,
           !selectionIndexPaths.isEmpty,
           let onActivateSelected {
            onActivateSelected()
            return
        }
        super.keyDown(with: event)
    }
}

// MARK: - Vista puente SwiftUI ⇄ AppKit

struct VirtualGalleryView: NSViewRepresentable {
    var items: [GalleryItem]
    var mode: GalleryGridMode
    /// Ancho de celda objetivo: lo fijan los presets del SizeControlBar o el slider fino.
    var tileWidth: CGFloat
    var itemSpacing: CGFloat = 10
    /// Radio de esquina y color de selección del tema activo (nunca morado genérico macOS).
    var tileCornerRadius: CGFloat = 12
    var accentColor: NSColor = NSColor(srgbRed: 0.718, green: 0.624, blue: 0.878, alpha: 1.0)
    /// IDs seleccionados; la barra flotante inferior (§7 M3) observa y limpia este estado.
    var selection: Binding<[String]>
    var thumbnailLoader: GalleryThumbnailLoader?
    /// Invocado al hacer doble clic o pulsar Return/Espacio sobre un ítem (abre visor M4).
    var onActivateItem: ((GalleryItem, Int) -> Void)?
    /// Dispara cuando el scroll entra a «una pantalla más» del final del contenido: la
    /// galería remota pide su siguiente página sin botón manual ni huecos visibles.
    var onLoadMoreReached: (() -> Void)?

    func makeCoordinator() -> Coordinator {
        Coordinator(view: self)
    }

    func makeNSView(context: Context) -> NSScrollView {
        let collectionView = SaturnCollectionView()
        collectionView.isSelectable = true
        collectionView.allowsMultipleSelection = true
        collectionView.allowsEmptySelection = true
        // Fondo transparente: el tema (incluido HyperGlass con NSVisualEffectView)
        // pinta detrás desde el Shell.
        collectionView.backgroundColors = [.clear]
        collectionView.onActivateSelected = { [weak coordinator = context.coordinator] in
            coordinator?.activateFirstSelected()
        }

        // CRÍTICO en AppKit: asignar `collectionViewLayout` ANTES de `register(_:forItemWithIdentifier:)`.
        // `_NSCollectionViewCore` nace al fijar el layout; registrar antes descarta el identificador
        // y crashea en el primer `makeItem(withIdentifier:for:)`.
        context.coordinator.attach(collectionView: collectionView)
        collectionView.dataSource = context.coordinator
        collectionView.delegate = context.coordinator

        let scrollView = NSScrollView()
        collectionView.autoresizingMask = [.width]
        scrollView.documentView = collectionView
        scrollView.hasVerticalScroller = true
        scrollView.autohidesScrollers = true
        scrollView.scrollerStyle = .overlay
        scrollView.drawsBackground = false
        scrollView.automaticallyAdjustsContentInsets = false
        scrollView.contentInsets = NSEdgeInsets(top: 2, left: 0, bottom: 12, right: 0)
        scrollView.contentView.postsFrameChangedNotifications = true
        context.coordinator.observeViewportResize(of: scrollView.contentView)
        // Scroll infinito: el clip view avisa de cada desplazamiento (y el contenido de
        // cada crecimiento de página) para pedir la siguiente antes de ver el final vacío.
        collectionView.postsBoundsChangedNotifications = true
        scrollView.contentView.postsBoundsChangedNotifications = true
        context.coordinator.observeScrollProgress(of: scrollView, clipView: scrollView.contentView)
        return scrollView
    }

    func updateNSView(_ scrollView: NSScrollView, context: Context) {
        guard let collectionView = scrollView.documentView as? NSCollectionView else { return }
        context.coordinator.update(view: self, collectionView: collectionView)
    }

    static func dismantleNSView(_ nsView: NSScrollView, coordinator: Coordinator) {
        coordinator.stopObservingViewportResize()
        coordinator.stopObservingScrollProgress()
    }

    // MARK: Coordinator

    @MainActor
    final class Coordinator: NSObject, NSCollectionViewDataSource, NSCollectionViewDelegate {
        private var view: VirtualGalleryView
        private weak var collectionView: NSCollectionView?
        private var masonryLayout: SaturnMasonryLayout?

        private var lastDataSignature: DataSignature?
        private var lastLayoutSignature: LayoutParamsSignature?
        private var isSyncingSelection = false
        private var lastViewportWidth: CGFloat = 0
        private var resizeObserver: NSObjectProtocol?

        init(view: VirtualGalleryView) {
            self.view = view
        }

        func observeViewportResize(of clipView: NSClipView) {
            stopObservingViewportResize()
            resizeObserver = NotificationCenter.default.addObserver(
                forName: NSView.frameDidChangeNotification,
                object: clipView,
                queue: .main
            ) { [weak self, weak clipView] _ in
                MainActor.assumeIsolated {
                    guard let self, let clipView else { return }
                    let w = clipView.bounds.width
                    guard w > 1, abs(w - self.lastViewportWidth) > 0.5 else { return }
                    self.lastViewportWidth = w
                    self.masonryLayout?.invalidateLayout()
                }
            }
        }

        func stopObservingViewportResize() {
            if let obs = resizeObserver {
                NotificationCenter.default.removeObserver(obs)
                resizeObserver = nil
            }
        }

        struct DataSignature: Equatable {
            var count: Int
            var firstID: String?
            var lastID: String?
        }

        struct LayoutParamsSignature: Equatable {
            var mode: GalleryGridMode
            var tileWidth: CGFloat
            var spacing: CGFloat
        }

        func attach(collectionView: NSCollectionView) {
            self.collectionView = collectionView
            let layout = makeConfiguredLayout()
            self.masonryLayout = layout
            collectionView.collectionViewLayout = layout
            collectionView.register(
                GalleryItemView.self, forItemWithIdentifier: GalleryItemView.reuseIdentifier)
            applyUpdates(collectionView: collectionView, forceReload: true)
        }

        func update(view: VirtualGalleryView, collectionView: NSCollectionView) {
            self.view = view
            self.collectionView = collectionView
            applyUpdates(collectionView: collectionView, forceReload: false)
            syncSelectionFromBinding(collectionView: collectionView)
            // Propaga radio y color de acento del tema activo a las celdas ya visibles.
            for visible in collectionView.visibleItems() {
                if let cell = visible as? GalleryItemView {
                    cell.applyThemeStyle(cornerRadius: view.tileCornerRadius, accentColor: view.accentColor)
                }
            }
        }

        func activateFirstSelected() {
            guard let collectionView,
                  let first = collectionView.selectionIndexPaths.sorted().first,
                  view.items.indices.contains(first.item)
            else { return }
            view.onActivateItem?(view.items[first.item], first.item)
        }

        // MARK: Recarga diferenciada (datos vs parámetros de layout)

        private func makeConfiguredLayout() -> SaturnMasonryLayout {
            let layout = SaturnMasonryLayout()
            layout.mode = view.mode
            layout.tileWidth = max(24, view.tileWidth)
            layout.itemSpacing = view.itemSpacing
            layout.itemCount = view.items.count
            layout.aspectProvider = { [weak self] index in
                guard let self else { return 1 }
                let items = self.view.items
                guard items.indices.contains(index) else { return 1 }
                return items[index].aspect
            }
            return layout
        }

        private func applyUpdates(collectionView: NSCollectionView, forceReload: Bool) {
            let dataSig = DataSignature(
                count: view.items.count,
                firstID: view.items.first?.id,
                lastID: view.items.last?.id)
            let layoutSig = LayoutParamsSignature(
                mode: view.mode,
                tileWidth: view.tileWidth,
                spacing: view.itemSpacing)

            let dataChanged = forceReload || dataSig != lastDataSignature
            let layoutChanged = forceReload || layoutSig != lastLayoutSignature

            guard dataChanged || layoutChanged else { return }
            lastDataSignature = dataSig
            lastLayoutSignature = layoutSig

            let layout = masonryLayout ?? makeConfiguredLayout()
            self.masonryLayout = layout
            layout.mode = view.mode
            layout.tileWidth = max(24, view.tileWidth)
            layout.itemSpacing = view.itemSpacing
            layout.itemCount = view.items.count
            if collectionView.collectionViewLayout !== layout {
                collectionView.collectionViewLayout = layout
                collectionView.register(
                    GalleryItemView.self, forItemWithIdentifier: GalleryItemView.reuseIdentifier)
            }

            if dataChanged {
                collectionView.reloadData()
                syncSelectionFromBinding(collectionView: collectionView)
            } else {
                // Solo cambió modo/tamaño/espaciado (p.ej. arrastre del slider): invalidar el
                // layout existente evita reconstruir ni recargar todas las celdas en cada tick.
                layout.invalidateLayout()
            }
        }

        // MARK: Scroll infinito (páginas remotas incrementales)

        private var boundsObserver: NSObjectProtocol?
        private var contentGrowthObserver: NSObjectProtocol?
        private var lastLoadMoreTick = Date.distantPast

        /// Observa el clip view (scroll) y el contenido (crecimiento de página): cuando el
        /// usuario entra a «una pantalla más» del final, avisa a la vista para que pida la
        /// siguiente página remota antes de que se vea huecos o el final vacío.
        func observeScrollProgress(of scrollView: NSScrollView, clipView: NSClipView) {
            guard boundsObserver == nil else { return }
            let handler: (Notification) -> Void = { [weak self, weak scrollView] _ in
                guard let self, let scrollView else { return }
                MainActor.assumeIsolated {
                    self.evaluateLoadMore(in: scrollView)
                }
            }
            boundsObserver = NotificationCenter.default.addObserver(
                forName: NSView.boundsDidChangeNotification, object: clipView, queue: .main, using: handler)
            contentGrowthObserver = NotificationCenter.default.addObserver(
                forName: NSView.boundsDidChangeNotification, object: scrollView.documentView, queue: .main, using: handler)
        }

        func stopObservingScrollProgress() {
            if let o = boundsObserver { NotificationCenter.default.removeObserver(o); boundsObserver = nil }
            if let o = contentGrowthObserver { NotificationCenter.default.removeObserver(o); contentGrowthObserver = nil }
        }

        private func evaluateLoadMore(in scrollView: NSScrollView) {
            guard view.onLoadMoreReached != nil else { return }
            guard let doc = scrollView.documentView, doc.bounds.height > 0 else { return }
            let visible = scrollView.contentView.documentVisibleRect
            // Margen de una pantalla extra (mínimo 420 pt): el final nunca se ve vacío.
            let threshold = max(visible.height * 1.2, 420)
            guard doc.bounds.maxY - visible.maxY <= threshold else { return }
            // Anti-ráfaga: como máximo un disparo cada medio segundo mientras hay scroll.
            let now = Date()
            guard now.timeIntervalSince(lastLoadMoreTick) > 0.5 else { return }
            lastLoadMoreTick = now
            view.onLoadMoreReached?()
        }

        /// Sincroniza la selección desde SwiftUI → AppKit (p.ej. al pulsar «Limpiar» en la
        /// barra flotante). Evita trabajo O(n) cuando los IDs ya coinciden.
        private func syncSelectionFromBinding(collectionView: NSCollectionView) {
            let wanted = view.selection.wrappedValue
            let currentIDs = selectedIDs(in: collectionView)
            guard currentIDs != wanted else { return }

            isSyncingSelection = true
            defer { isSyncingSelection = false }

            if wanted.isEmpty {
                collectionView.deselectAll(nil)
                return
            }

            let wantedSet = Set(wanted)
            var paths = Set<IndexPath>()
            for (offset, item) in view.items.enumerated() where wantedSet.contains(item.id) {
                paths.insert(IndexPath(item: offset, section: 0))
            }
            collectionView.deselectAll(nil)
            if !paths.isEmpty {
                collectionView.selectItems(at: paths, scrollPosition: [])
            }
        }

        private func selectedIDs(in collectionView: NSCollectionView) -> [String] {
            let items = view.items
            return collectionView.selectionIndexPaths
                .sorted()
                .compactMap { path -> String? in
                    guard items.indices.contains(path.item) else { return nil }
                    return items[path.item].id
                }
        }

        // MARK: NSCollectionViewDataSource

        func collectionView(_ collectionView: NSCollectionView, numberOfItemsInSection section: Int) -> Int {
            section == 0 ? view.items.count : 0
        }

        func collectionView(
            _ collectionView: NSCollectionView, itemForRepresentedObjectAt indexPath: IndexPath
        ) -> NSCollectionViewItem {
            let item = collectionView.makeItem(
                withIdentifier: GalleryItemView.reuseIdentifier, for: indexPath) as! GalleryItemView
            let model = view.items.indices.contains(indexPath.item) ? view.items[indexPath.item] : nil
            item.onDoubleClick = { [weak self] in
                guard let self, let model else { return }
                let idx = self.view.items.indices.contains(indexPath.item) && self.view.items[indexPath.item].id == model.id
                    ? indexPath.item
                    : (self.view.items.firstIndex(where: { $0.id == model.id }) ?? indexPath.item)
                self.view.onActivateItem?(model, idx)
            }
            item.applyThemeStyle(cornerRadius: view.tileCornerRadius, accentColor: view.accentColor)
            item.configure(with: model, loader: view.thumbnailLoader)
            return item
        }

        // MARK: NSCollectionViewDelegate

        func collectionViewSelectionDidChange(_ notification: Notification) {
            guard !isSyncingSelection, let collectionView else { return }
            let ids = selectedIDs(in: collectionView)
            if view.selection.wrappedValue != ids {
                view.selection.wrappedValue = ids
            }
        }
    }
}

// MARK: - Celda

/// Celda de la galería: miniatura con recorte aspect-fill (`resizeAspectFill`),
/// esquinas redondeadas, insignia de vídeo y anillo de selección.
final class GalleryItemView: NSCollectionViewItem {
    static let reuseIdentifier = NSUserInterfaceItemIdentifier("SaturnGalleryItem")

    private let imageHostView = AspectFillImageView()
    private let videoBadge = NSTextField(labelWithString: "")
    private let favBadge = NSImageView()
    private let checkBadge = NSImageView()
    private var currentItemID: String?
    private var loadTask: Task<Void, Never>?
    private var themeAccentColor: NSColor = NSColor(srgbRed: 0.718, green: 0.624, blue: 0.878, alpha: 1.0)
    var onDoubleClick: (() -> Void)?

    func applyThemeStyle(cornerRadius: CGFloat, accentColor: NSColor) {
        themeAccentColor = accentColor
        view.layer?.cornerRadius = cornerRadius
        updateSelectionRing()
    }

    override func loadView() {
        // Celda programática sin NIB: evitar `super.loadView()` ahorra la búsqueda de nib por celda.
        let container = DoubleClickItemContainerView()
        container.onDoubleClick = { [weak self] in self?.onDoubleClick?() }
        container.wantsLayer = true
        container.layer?.cornerRadius = 6
        container.layer?.masksToBounds = true
        container.layer?.backgroundColor = NSColor.gray.withAlphaComponent(0.14).cgColor
        self.view = container

        imageHostView.frame = container.bounds
        imageHostView.autoresizingMask = [.width, .height]
        container.addSubview(imageHostView)

        videoBadge.isHidden = true
        videoBadge.font = NSFont.monospacedDigitSystemFont(ofSize: 10, weight: .semibold)
        videoBadge.textColor = .white
        videoBadge.wantsLayer = true
        videoBadge.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.68).cgColor
        videoBadge.layer?.cornerRadius = 4
        videoBadge.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(videoBadge)

        favBadge.isHidden = true
        favBadge.image = NSImage(systemSymbolName: "heart.fill", accessibilityDescription: "Favorito")
        favBadge.contentTintColor = .white
        favBadge.wantsLayer = true
        favBadge.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.60).cgColor
        favBadge.layer?.cornerRadius = 10
        favBadge.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(favBadge)

        checkBadge.isHidden = true
        checkBadge.image = NSImage(systemSymbolName: "checkmark.circle.fill", accessibilityDescription: "Seleccionado")
        checkBadge.contentTintColor = themeAccentColor
        checkBadge.wantsLayer = true
        checkBadge.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.70).cgColor
        checkBadge.layer?.cornerRadius = 11
        checkBadge.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(checkBadge)

        NSLayoutConstraint.activate([
            videoBadge.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -6),
            videoBadge.bottomAnchor.constraint(equalTo: container.bottomAnchor, constant: -6),
            favBadge.leadingAnchor.constraint(equalTo: container.leadingAnchor, constant: 6),
            favBadge.topAnchor.constraint(equalTo: container.topAnchor, constant: 6),
            favBadge.widthAnchor.constraint(equalToConstant: 20),
            favBadge.heightAnchor.constraint(equalToConstant: 20),
            checkBadge.trailingAnchor.constraint(equalTo: container.trailingAnchor, constant: -6),
            checkBadge.topAnchor.constraint(equalTo: container.topAnchor, constant: 6),
            checkBadge.widthAnchor.constraint(equalToConstant: 22),
            checkBadge.heightAnchor.constraint(equalToConstant: 22),
        ])
    }

    override func prepareForReuse() {
        super.prepareForReuse()
        loadTask?.cancel()
        loadTask = nil
        currentItemID = nil
        imageHostView.image = nil
    }

    func configure(with model: GalleryItem?, loader: GalleryThumbnailLoader?) {
        loadTask?.cancel()
        currentItemID = model?.id
        imageHostView.image = nil
        if let model, model.isVideo {
            videoBadge.stringValue = " \(model.durationLabel ?? "VÍDEO") "
            videoBadge.isHidden = false
        } else {
            videoBadge.isHidden = true
        }
        favBadge.isHidden = !(model?.isFavorite ?? false)
        updateSelectionRing()

        guard let model, let loader else { return }
        loadTask = Task {
            let box = await loader(model)
            guard !Task.isCancelled, currentItemID == model.id else { return }
            if model.isBlurry18, let src = box?.image {
                imageHostView.image = Self.bakedBlur18Thumbnail(src)
            } else {
                imageHostView.image = box?.image
            }
        }
    }

    override var isSelected: Bool {
        didSet { updateSelectionRing() }
    }

    private func updateSelectionRing() {
        view.layer?.borderWidth = isSelected ? 2.5 : 0
        view.layer?.borderColor = themeAccentColor.cgColor
        checkBadge.contentTintColor = themeAccentColor
        checkBadge.isHidden = !isSelected
    }

    /// B01 · Copia desenfoqueada de la miniatura con insignia «18+» (solo presentación; el original nunca se toca).
    static func bakedBlur18Thumbnail(_ image: NSImage) -> NSImage {
        guard let tiff = image.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff),
              let cg = rep.cgImage else { return image }
        let size = NSSize(width: cg.width, height: cg.height)
        var output = cg
        if let filter = CIFilter(name: "CIGaussianBlur") {
            filter.setValue(CIImage(cgImage: cg), forKey: kCIInputImageKey)
            filter.setValue(Float(max(8, size.width * 0.045)), forKey: kCIInputRadiusKey)
            if let out = filter.outputImage {
               let ctx = CIContext()
               if let blurred = ctx.createCGImage(out, from: out.extent) { output = blurred }
            }
        }
        let result = NSImage(size: size)
        result.lockFocus()
        NSImage(cgImage: output, size: size).draw(in: NSRect(origin: .zero, size: size))
        let text = "18+" as NSString
        let fontSize = max(9, size.width * 0.10)
        let attrs: [NSAttributedString.Key: Any] = [.font: NSFont.boldSystemFont(ofSize: fontSize), .foregroundColor: NSColor.white]
        let ts = text.size(withAttributes: attrs)
        let pad = max(3, size.width * 0.03)
        let chipRect = NSRect(x: pad, y: pad, width: ts.width + pad * 1.6, height: ts.height + pad * 1.1)
        NSColor.black.withAlphaComponent(0.72).setFill()
        NSBezierPath(roundedRect: chipRect, xRadius: 4, yRadius: 4).fill()
        text.draw(at: NSPoint(x: chipRect.minX + pad * 0.8, y: chipRect.midY - ts.height / 2), withAttributes: attrs)
        result.unlockFocus()
        return result
    }
}

/// Vista de miniatura respaldada por `CALayer` con `contentsGravity = .resizeAspectFill`:
/// llena al 100 % tanto celdas Masonry como Cuadrícula 1:1 sin bandas ni huecos internos.
private final class AspectFillImageView: NSView {
    var image: NSImage? {
        didSet {
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            layer?.contents = image
            CATransaction.commit()
        }
    }

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        wantsLayer = true
        layer?.contentsGravity = .resizeAspectFill
        layer?.masksToBounds = true
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) no soportado")
    }
}

/// Contenedor ligero que detecta doble clic sin interferir con la selección/arrastre de `NSCollectionView`.
private final class DoubleClickItemContainerView: NSView {
    var onDoubleClick: (() -> Void)?

    override func mouseDown(with event: NSEvent) {
        super.mouseDown(with: event)
        if event.clickCount == 2 {
            onDoubleClick?()
        }
    }
}
