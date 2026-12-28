import AppKit
import AVFoundation
import QuartzCore
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnMedia

// Hito M4 (§3 y §7): reproductor de vídeo nativo sobre `AVPlayer` + `AVPlayerLayer`
// (decodificación hardware VideoToolbox; sin controles pesados de AVKit).
// Incluye barra de transporte tematizada propia (play/pausa, seek suave coalescido,
// saltos ±5 s, velocidad 0,5×–2×, volumen/silencio, pantalla completa) y sincronización
// directa con `FaceOverlayView` (oculto por defecto).

/// Host `NSViewRepresentable` de `AVPlayerLayer` con redimensionado instantáneo sin lag.
struct VideoPlayerLayerHost: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> PlayerLayerNSView {
        let view = PlayerLayerNSView()
        view.playerLayer.player = player
        return view
    }

    func updateNSView(_ nsView: PlayerLayerNSView, context: Context) {
        if nsView.playerLayer.player !== player {
            nsView.playerLayer.player = player
        }
    }

    static func dismantleNSView(_ nsView: PlayerLayerNSView, coordinator: ()) {
        nsView.playerLayer.player = nil
    }
}

final class PlayerLayerNSView: NSView {
    let playerLayer = AVPlayerLayer()

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        wantsLayer = true
        layer?.backgroundColor = NSColor.black.cgColor
        playerLayer.videoGravity = .resizeAspect
        playerLayer.contentsScale = NSScreen.main?.backingScaleFactor ?? 2.0
        layer?.addSublayer(playerLayer)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) no soportado")
    }

    override func layout() {
        super.layout()
        // Desactivar animaciones implícitas de CoreAnimation evita que el vídeo "flote"
        // al redimensionar la ventana o alternar el panel lateral.
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        playerLayer.frame = bounds
        CATransaction.commit()
    }
}

/// Reproductor completo con capa hardware VideoToolbox + superposición facial + barra tematizada.
struct NativeVideoPlayerView: View {
    @ObservedObject var playerCore: VideoPlayerCore
    let item: ViewerItemDetail
    let palette: ThemePalette
    @Binding var faceState: FaceOverlayState
    var onToggleFullscreen: () -> Void
    var onSelectFaceBox: ((ViewerFaceBox) -> Void)?
    var onCreateManualBox: ((Double, Double, Double, Double, Int) -> Void)?

    private var videoPixelSize: CGSize {
        if playerCore.naturalSize.width > 0 && playerCore.naturalSize.height > 0 {
            return playerCore.naturalSize
        }
        return item.effectivePixelSize
    }

    private var currentTimeMs: Int {
        Int((playerCore.currentTimeSeconds * 1000.0).rounded())
    }

    private var scrubBinding: Binding<Double> {
        Binding(
            get: { playerCore.currentTimeSeconds },
            set: { newValue in
                if !playerCore.isScrubbing {
                    playerCore.beginScrubbing()
                }
                playerCore.scrub(to: newValue)
            }
        )
    }

    private var volumeBinding: Binding<Double> {
        Binding(
            get: { playerCore.isMuted ? 0 : Double(playerCore.volume) },
            set: { playerCore.setVolume(Float($0)) }
        )
    }

    var body: some View {
        VStack(spacing: 0) {
            GeometryReader { geo in
                let displayRect = ViewerGeometry.aspectFitRect(
                    contentSize: videoPixelSize, in: geo.size)

                ZStack {
                    Color.black
                    if item.url != nil {
                        VideoPlayerLayerHost(player: playerCore.player)
                            .contentShape(Rectangle())
                            .onTapGesture {
                                if !faceState.isDrawingManualBox {
                                    playerCore.togglePlayPause()
                                }
                            }
                    } else {
                        unavailableVideoPlaceholder
                    }

                    if let error = playerCore.loadError {
                        videoErrorOverlay(error)
                    }

                    FaceOverlayView(
                        faces: item.faces,
                        mediaKind: .video,
                        currentTimeMs: currentTimeMs,
                        imageSize: videoPixelSize,
                        displayRect: displayRect,
                        palette: palette,
                        state: $faceState,
                        onSelectBox: onSelectFaceBox,
                        onCreateManualBox: { x1, y1, x2, y2 in
                            onCreateManualBox?(x1, y1, x2, y2, currentTimeMs)
                        }
                    )
                }
            }

            VideoControlBar(
                playerCore: playerCore,
                palette: palette,
                scrubBinding: scrubBinding,
                volumeBinding: volumeBinding,
                onToggleFullscreen: onToggleFullscreen
            )
        }
    }

    private var unavailableVideoPlaceholder: some View {
        VStack(spacing: 10) {
            Image(systemName: "film")
                .font(.system(size: 42, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text("Vídeo de demostración sin archivo en disco")
                .font(.callout.weight(.medium))
                .foregroundStyle(palette.tx.color)
            Text("Abre un archivo real (Cmd+O) para reproducirlo con VideoToolbox.")
                .font(.caption)
                .foregroundStyle(palette.mu.color)
        }
        .padding(24)
    }

    private func videoErrorOverlay(_ message: String) -> some View {
        VStack(spacing: 8) {
            Image(systemName: "exclamationmark.triangle")
                .font(.system(size: 28))
                .foregroundStyle(palette.acc1.color)
            Text(message)
                .font(.callout)
                .foregroundStyle(palette.tx.color)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 420)
        }
        .padding(18)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(palette.appBg.color.opacity(0.92))
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(palette.mu.color.opacity(0.3), lineWidth: 1))
        )
    }
}

/// Barra de transporte tematizada propia (sin `AVKit`, contraste WCAG AA, cero emojis).
struct VideoControlBar: View {
    @ObservedObject var playerCore: VideoPlayerCore
    let palette: ThemePalette
    let scrubBinding: Binding<Double>
    let volumeBinding: Binding<Double>
    let onToggleFullscreen: () -> Void

    private var sliderUpperBound: Double {
        max(0.1, playerCore.durationSeconds)
    }

    var body: some View {
        VStack(spacing: 6) {
            HStack(spacing: 10) {
                Text(ViewerGeometry.formatTime(playerCore.currentTimeSeconds))
                    .font(.system(size: 11, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(palette.tx.color)
                    .frame(minWidth: 42, alignment: .trailing)

                Slider(
                    value: scrubBinding,
                    in: 0...sliderUpperBound,
                    onEditingChanged: { editing in
                        if editing {
                            playerCore.beginScrubbing()
                        } else {
                            playerCore.endScrubbing()
                        }
                    }
                )
                .tint(palette.acc1.color)
                .disabled(playerCore.durationSeconds <= 0)

                Text(ViewerGeometry.formatTime(playerCore.durationSeconds))
                    .font(.system(size: 11, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
                    .frame(minWidth: 42, alignment: .leading)
            }

            HStack(spacing: 14) {
                Button(action: { playerCore.step(by: -5) }) {
                    Image(systemName: "gobackward.5")
                        .font(.system(size: 14, weight: .medium))
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.tx.color)
                .help("Retroceder 5 s")

                Button(action: { playerCore.togglePlayPause() }) {
                    Image(systemName: playerCore.isPlaying ? "pause.fill" : "play.fill")
                        .font(.system(size: 14, weight: .semibold))
                        .frame(width: 28, height: 28)
                        .background(Circle().fill(palette.acc1.color))
                        .foregroundStyle(palette.accInk.color)
                }
                .buttonStyle(.plain)
                .help(playerCore.isPlaying ? "Pausar (Espacio)" : "Reproducir (Espacio)")

                Button(action: { playerCore.step(by: 5) }) {
                    Image(systemName: "goforward.5")
                        .font(.system(size: 14, weight: .medium))
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.tx.color)
                .help("Avanzar 5 s")

                Spacer(minLength: 12)

                // Velocidad 0,5×–2× (§7 M4)
                Menu {
                    ForEach(ViewerPlaybackRate.allCases) { option in
                        Button {
                            playerCore.setRate(option)
                        } label: {
                            if option == playerCore.rate {
                                Label(option.displayName, systemImage: "checkmark")
                            } else {
                                Text(option.displayName)
                            }
                        }
                    }
                } label: {
                    Text(playerCore.rate.displayName)
                        .font(.system(size: 11, weight: .semibold))
                        .monospacedDigit()
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(
                            Capsule().fill(palette.mu.color.opacity(0.18))
                        )
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("Velocidad de reproducción")

                // Volumen + silencio
                HStack(spacing: 6) {
                    Button(action: { playerCore.toggleMute() }) {
                        Image(systemName: volumeIcon)
                            .font(.system(size: 13, weight: .medium))
                            .frame(width: 18)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.tx.color)
                    .help(playerCore.isMuted ? "Activar sonido" : "Silenciar")

                    Slider(value: volumeBinding, in: 0...1)
                        .frame(width: 84)
                        .tint(palette.acc1.color)
                }

                Button(action: onToggleFullscreen) {
                    Image(systemName: "arrow.up.left.and.arrow.down.right")
                        .font(.system(size: 13, weight: .medium))
                }
                .buttonStyle(.plain)
                .foregroundStyle(palette.tx.color)
                .help("Alternar pantalla completa")
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(palette.appBg.color.opacity(0.95))
        .overlay(alignment: .top) {
            Rectangle()
                .fill(palette.mu.color.opacity(0.25))
                .frame(height: 1)
        }
    }

    private var volumeIcon: String {
        if playerCore.isMuted || playerCore.volume <= 0.001 {
            return "speaker.slash.fill"
        }
        if playerCore.volume < 0.5 {
            return "speaker.wave.1.fill"
        }
        return "speaker.wave.2.fill"
    }
}
