import AVFoundation
import CoreGraphics
import Foundation
import ImageIO
import SaturnCore

// Hito M4 (§3 y §7): núcleo de reproducción de vídeo (`VideoPlayerCore`) sobre
// `AVPlayer` + VideoToolbox y predecodificador acotado de fotos vecinas (`PhotoPredecoder`).
//
// Reglas vigentes (§2.2, §7 M4, §8):
//  - Arranque instantáneo en disco local (`automaticallyWaitsToMinimizeStalling = false`).
//  - Seek coalescido ("chase-seek"): arrastrar la barra de tiempo rápidamente nunca apila
//    seeks solapados ni produce pantallas negras ni pausas involuntarias.
//  - Al cerrar o cambiar de archivo se libera el `AVPlayerItem` y los observadores para no
//    retener buffers de VideoToolbox en M1 8 GB.
//  - `PhotoPredecoder` decodifica siempre dentro de `autoreleasepool` (§8.1) y acotado a
//    resolución de pantalla (`maxPixelSize <= 2560`, §8.7), con caché LRU de máximo 5 fotos.

// MARK: - Predecodificador de fotos vecinas (← / →)

/// Actor de precarga de fotos a resolución de visor con caché LRU estrictamente acotada.
public actor PhotoPredecoder {
    /// Tope de lado largo al decodificar para el visor: nítido en Retina sin inflar 48 MP en RAM.
    public let maxPixelSize: Int
    /// Número máximo de fotos retenidas en memoria (actual ± 2).
    public let maxCachedEntries: Int

    private var cache: [URL: CGImage] = [:]
    private var lruOrder: [URL] = []
    private var inFlightTasks: [URL: Task<CGImage?, Never>] = [:]

    public init(maxPixelSize: Int = 2560, maxCachedEntries: Int = 5) {
        self.maxPixelSize = max(512, maxPixelSize)
        self.maxCachedEntries = max(1, maxCachedEntries)
    }

    /// Devuelve la imagen decodificada desde caché o la decodifica en segundo plano.
    public func image(for url: URL) async -> CGImage? {
        let key = url.standardizedFileURL
        if let hit = cache[key] {
            touchLRU(key)
            return hit
        }
        if let existingTask = inFlightTasks[key] {
            return await existingTask.value
        }

        let maxPx = self.maxPixelSize
        let task = Task.detached(priority: .userInitiated) { () -> CGImage? in
            Self.decodeBoundedImage(at: key, maxPixelSize: maxPx)
        }
        inFlightTasks[key] = task
        let decoded = await task.value
        inFlightTasks.removeValue(forKey: key)

        if let decoded, !Task.isCancelled {
            store(decoded, for: key)
        }
        return decoded
    }

    /// Precarga los vecinos (anterior/siguiente) cancelando tareas obsoletas fuera de la ventana.
    public func prefetch(urls: [URL]) {
        let wanted = Set(urls.map { $0.standardizedFileURL })
        for (url, task) in inFlightTasks where !wanted.contains(url) {
            task.cancel()
            inFlightTasks.removeValue(forKey: url)
        }
        for rawURL in urls {
            let key = rawURL.standardizedFileURL
            if cache[key] != nil || inFlightTasks[key] != nil { continue }
            let maxPx = self.maxPixelSize
            let task = Task.detached(priority: .utility) { () -> CGImage? in
                guard !Task.isCancelled else { return nil }
                return Self.decodeBoundedImage(at: key, maxPixelSize: maxPx)
            }
            inFlightTasks[key] = task
            Task { [weak self] in
                let result = await task.value
                await self?.finishPrefetch(key: key, image: result)
            }
        }
    }

    /// Libera toda la caché (p.ej. al cerrar el visor o ante presión de memoria).
    public func evictAll() {
        for task in inFlightTasks.values { task.cancel() }
        inFlightTasks.removeAll()
        cache.removeAll()
        lruOrder.removeAll()
    }

    public func cachedCount() -> Int {
        cache.count
    }

    // MARK: Internos

    private func finishPrefetch(key: URL, image: CGImage?) {
        inFlightTasks.removeValue(forKey: key)
        if let image {
            store(image, for: key)
        }
    }

    private func store(_ image: CGImage, for key: URL) {
        cache[key] = image
        touchLRU(key)
        while lruOrder.count > maxCachedEntries {
            let evicted = lruOrder.removeFirst()
            cache.removeValue(forKey: evicted)
        }
    }

    private func touchLRU(_ key: URL) {
        if let idx = lruOrder.firstIndex(of: key) {
            lruOrder.remove(at: idx)
        }
        lruOrder.append(key)
    }

    /// Decodificación acotada con ImageIO dentro de `autoreleasepool` (§8.1 + §8.7).
    private static func decodeBoundedImage(at url: URL, maxPixelSize: Int) -> CGImage? {
        autoreleasepool { () -> CGImage? in
            guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceShouldCacheImmediately: true,
                kCGImageSourceThumbnailMaxPixelSize: maxPixelSize,
            ]
            return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary)
        }
    }
}

// MARK: - Núcleo de reproducción de vídeo (AVPlayer + VideoToolbox)

/// Controlador de vídeo `@MainActor` que alimenta a `AVPlayerLayer` sin controles pesados de AVKit.
///
/// Implementa el patrón oficial de coalescing ("chase-seek") para que el arrastre rápido de la
/// barra de tiempo sea fluido con VideoToolbox sin pantallas negras ni pausas involuntarias.
@MainActor
public final class VideoPlayerCore: ObservableObject {
    public let player: AVPlayer

    @Published public private(set) var currentURL: URL?
    @Published public private(set) var isPlaying: Bool = false
    @Published public private(set) var currentTimeSeconds: Double = 0
    @Published public private(set) var durationSeconds: Double = 0
    @Published public private(set) var rate: ViewerPlaybackRate = .x1_0
    @Published public private(set) var volume: Float = 1.0
    @Published public private(set) var isMuted: Bool = false
    @Published public private(set) var isScrubbing: Bool = false
    @Published public private(set) var isReady: Bool = false
    @Published public private(set) var naturalSize: CGSize = .zero
    @Published public private(set) var loadError: String?

    /// Contador diagnóstico de seeks emitidos vs coalescidos (verificable en tests M4).
    public private(set) var completedSeekCount: Int = 0

    private var timeObserverToken: Any?
    private var endObserverToken: NSObjectProtocol?
    private var loadTask: Task<Void, Never>?

    // Estado del chase-seek coalescido: garantiza máximo un seek en vuelo a la vez.
    private var isSeekInFlight = false
    private var pendingSeekTarget: Double?
    private var pendingSeekExact = false
    private var wasPlayingBeforeScrub = false

    public init() {
        let avPlayer = AVPlayer()
        avPlayer.actionAtItemEnd = .pause
        avPlayer.volume = 1.0
        self.player = avPlayer
        installTimeObserver()
    }

    // MARK: Carga y ciclo de vida

    /// Carga un vídeo (local o remoto HTTP/HLS) configurando decodificación hardware VideoToolbox.
    public func load(url: URL, autoPlay: Bool = true) {
        let standardized = url.isFileURL ? url.standardizedFileURL : url
        cancelPendingLoadAndObservers()

        currentURL = standardized
        isReady = false
        loadError = nil
        currentTimeSeconds = 0
        durationSeconds = 0
        naturalSize = .zero
        isScrubbing = false
        isSeekInFlight = false
        pendingSeekTarget = nil
        wasPlayingBeforeScrub = false

        // En archivos locales desactivar el buffering preventivo evita pausas involuntarias
        // y arranca el primer fotograma al instante en SSD Apple Silicon (§7 M4).
        player.automaticallyWaitsToMinimizeStalling = !standardized.isFileURL

        let asset = AVURLAsset(url: standardized)
        let item = AVPlayerItem(asset: asset)
        item.preferredForwardBufferDuration = standardized.isFileURL ? 1.0 : 5.0
        player.replaceCurrentItem(with: item)
        installEndObserver(for: item)

        loadTask = Task { [weak self] in
            do {
                let rawDuration = try await asset.load(.duration)
                let tracks = try await asset.loadTracks(withMediaType: .video)
                var resolvedSize: CGSize = .zero
                if let firstTrack = tracks.first {
                    let size = try await firstTrack.load(.naturalSize)
                    let transform = try await firstTrack.load(.preferredTransform)
                    let transformed = size.applying(transform)
                    resolvedSize = CGSize(width: abs(transformed.width), height: abs(transformed.height))
                }
                guard !Task.isCancelled, let self, self.currentURL == standardized else { return }

                if rawDuration.isValid && !rawDuration.isIndefinite && rawDuration.timescale > 0 {
                    self.durationSeconds = max(0, Double(rawDuration.value) / Double(rawDuration.timescale))
                }
                self.naturalSize = resolvedSize
                self.isReady = true
                if autoPlay {
                    self.play()
                }
            } catch {
                guard !Task.isCancelled, let self, self.currentURL == standardized else { return }
                self.loadError = "No se pudo preparar el vídeo: \(error.localizedDescription)"
                self.isPlaying = false
            }
        }
    }

    /// Detiene la reproducción, retira observadores y libera los buffers de VideoToolbox.
    public func cleanup() {
        cancelPendingLoadAndObservers()
        if let token = timeObserverToken {
            player.removeTimeObserver(token)
            timeObserverToken = nil
        }
        player.pause()
        player.replaceCurrentItem(with: nil)
        currentURL = nil
        isPlaying = false
        isScrubbing = false
        isReady = false
        isSeekInFlight = false
        pendingSeekTarget = nil
    }

    // MARK: Transporte

    public func play() {
        guard player.currentItem != nil else { return }
        if durationSeconds > 0, currentTimeSeconds >= max(0, durationSeconds - 0.05) {
            seek(toSeconds: 0, exact: true)
        }
        player.playImmediately(atRate: rate.rawValue)
        isPlaying = true
    }

    public func pause() {
        player.pause()
        isPlaying = false
    }

    public func togglePlayPause() {
        if isPlaying {
            pause()
        } else {
            play()
        }
    }

    public func setRate(_ newRate: ViewerPlaybackRate) {
        rate = newRate
        if isPlaying && !isScrubbing {
            player.rate = newRate.rawValue
        }
    }

    public func setVolume(_ newVolume: Float) {
        let clamped = max(0, min(1, newVolume))
        volume = clamped
        player.volume = clamped
        if clamped > 0 && isMuted {
            isMuted = false
            player.isMuted = false
        }
    }

    public func toggleMute() {
        isMuted.toggle()
        player.isMuted = isMuted
    }

    /// Salto relativo (p.ej. −5 s / +5 s) manteniendo el estado de reproducción sin pausas involuntarias.
    public func step(by deltaSeconds: Double) {
        let target = clampSeconds(currentTimeSeconds + deltaSeconds)
        seek(toSeconds: target, exact: true)
    }

    // MARK: Scrubbing coalescido ("chase-seek" §7 M4)

    public func beginScrubbing() {
        guard !isScrubbing else { return }
        wasPlayingBeforeScrub = isPlaying
        isScrubbing = true
        if isPlaying {
            player.pause()
        }
    }

    /// Llamado continuamente mientras se arrastra el deslizador: coalescing evita pantallas negras.
    public func scrub(to seconds: Double) {
        let target = clampSeconds(seconds)
        currentTimeSeconds = target
        enqueueSeek(to: target, exact: false)
    }

    /// Finaliza el arrastre con un seek exacto al fotograma y restaura reproducción si estaba activa.
    public func endScrubbing(at seconds: Double? = nil) {
        let target = clampSeconds(seconds ?? currentTimeSeconds)
        currentTimeSeconds = target
        let shouldResume = wasPlayingBeforeScrub
        isScrubbing = false
        wasPlayingBeforeScrub = false

        enqueueSeek(to: target, exact: true) { [weak self] in
            guard let self else { return }
            if shouldResume && !self.isScrubbing {
                self.player.playImmediately(atRate: self.rate.rawValue)
                self.isPlaying = true
            }
        }
    }

    /// Seek directo (p.ej. clic en un chip de minuto facial): exacto y conserva reproducción si estaba activa.
    public func seek(toSeconds seconds: Double, exact: Bool = true) {
        let target = clampSeconds(seconds)
        currentTimeSeconds = target
        let resume = isPlaying && !isScrubbing
        enqueueSeek(to: target, exact: exact) { [weak self] in
            guard let self else { return }
            if resume && !self.isScrubbing && self.isPlaying {
                self.player.playImmediately(atRate: self.rate.rawValue)
            }
        }
    }

    // MARK: Internos

    private func clampSeconds(_ seconds: Double) -> Double {
        guard seconds.isFinite else { return 0 }
        if durationSeconds > 0 {
            return max(0, min(durationSeconds, seconds))
        }
        return max(0, seconds)
    }

    private func enqueueSeek(
        to targetSeconds: Double,
        exact: Bool,
        onSettled: (@MainActor () -> Void)? = nil
    ) {
        guard player.currentItem != nil else {
            onSettled?()
            return
        }
        if isSeekInFlight {
            pendingSeekTarget = targetSeconds
            pendingSeekExact = exact || pendingSeekExact
            return
        }
        performSeek(to: targetSeconds, exact: exact, onSettled: onSettled)
    }

    private func performSeek(
        to targetSeconds: Double,
        exact: Bool,
        onSettled: (@MainActor () -> Void)?
    ) {
        isSeekInFlight = true
        let cmTime = CMTime(seconds: targetSeconds, preferredTimescale: 600)
        // Durante arrastre rápido toleramos ±50 ms para que VideoToolbox entregue fotogramas
        // de inmediato sin flashes negros; al soltar o saltar a un minuto se exige precisión .zero.
        let tolerance: CMTime = exact ? .zero : CMTime(seconds: 0.05, preferredTimescale: 600)

        player.seek(to: cmTime, toleranceBefore: tolerance, toleranceAfter: tolerance) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.completedSeekCount += 1
                self.isSeekInFlight = false
                if let nextTarget = self.pendingSeekTarget {
                    let nextExact = self.pendingSeekExact
                    self.pendingSeekTarget = nil
                    self.pendingSeekExact = false
                    self.performSeek(to: nextTarget, exact: nextExact, onSettled: onSettled)
                } else {
                    onSettled?()
                }
            }
        }
    }

    private func installTimeObserver() {
        let interval = CMTime(seconds: 1.0 / 30.0, preferredTimescale: 600)
        timeObserverToken = player.addPeriodicTimeObserver(forInterval: interval, queue: .main) { [weak self] time in
            Task { @MainActor [weak self] in
                guard let self, !self.isScrubbing, !self.isSeekInFlight else { return }
                if time.isValid && !time.isIndefinite && time.timescale > 0 {
                    let secs = Double(time.value) / Double(time.timescale)
                    if secs.isFinite && secs >= 0 {
                        self.currentTimeSeconds = secs
                    }
                }
            }
        }
    }

    private func installEndObserver(for item: AVPlayerItem) {
        endObserverToken = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime,
            object: item,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.isPlaying = false
                if self.durationSeconds > 0 {
                    self.currentTimeSeconds = self.durationSeconds
                }
            }
        }
    }

    private func cancelPendingLoadAndObservers() {
        loadTask?.cancel()
        loadTask = nil
        if let token = endObserverToken {
            NotificationCenter.default.removeObserver(token)
            endObserverToken = nil
        }
    }
}
