import AppKit
import CoreGraphics
import SwiftUI
import UniformTypeIdentifiers
import SaturnAI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Hito M7 (§7): vista «Mejorar IA» con comparativa interactiva Antes/Después por deslizador,
// perfil Rápido Metal (< 100 ms), perfil IA Ligero por tiles 256×256 px (solape 16 px) y
// delegación al Servidor Remoto RTX 5070 Ti para SeedVR2.

struct EnhanceView: View {
    @ObservedObject var store: CatalogStore
    let palette: ThemePalette

    @State private var sourceURL: URL?
    @State private var sourceFileId: Int?
    @State private var originalImage: NSImage?
    @State private var enhancedImage: NSImage?
    @State private var lastResult: EnhanceResult?

    @State private var profile: EnhanceProfile = .fastMetal
    @State private var scaleFactor: Double = 2.0
    @State private var sharpness: Double = 0.45
    @State private var denoise: Double = 0.15
    @State private var clarity: Double = 0.55
    @State private var splitPosition: CGFloat = 0.5
    @State private var isProcessing = false
    @State private var statusText: String?

    private let hardware = HardwareProfile.machine

    var body: some View {
        VStack(spacing: 0) {
            topControlsBar
            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            HStack(spacing: 0) {
                comparisonCanvas
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                Rectangle().fill(palette.mu.color.opacity(0.25)).frame(width: 1)
                inspectorPane
                    .frame(width: 290)
            }
        }
    }

    // MARK: - Barra superior

    private var topControlsBar: some View {
        HStack(spacing: 10) {
            Label("Mejorar IA", systemImage: "sparkles")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)

            Button(action: pickImageFromDisk) {
                Label("Elegir foto…", systemImage: "photo.badge.plus")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(palette.tx.color)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(Capsule().fill(palette.mu.color.opacity(0.16)))
            }
            .buttonStyle(.plain)

            if let url = sourceURL {
                Text(url.lastPathComponent)
                    .font(.system(size: 12))
                    .foregroundStyle(palette.mu.color)
                    .lineLimit(1)
            }

            Spacer()

            if let res = lastResult {
                Text("\(res.image.width)×\(res.image.height) · \(res.tilesProcessed) tile(s) · \(Int(res.elapsedMS.rounded())) ms")
                    .font(.system(size: 11, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
            }

            Button(action: runEnhancement) {
                Label(isProcessing ? "Procesando…" : "Aplicar mejora", systemImage: "wand.and.stars")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.accInk.color)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(Capsule().fill(palette.acc1.color))
            }
            .buttonStyle(.plain)
            .disabled(sourceURL == nil || isProcessing)

            if lastResult != nil {
                Button(action: saveEnhancedCopy) {
                    Label("Guardar copia", systemImage: "square.and.arrow.down")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(Capsule().fill(palette.acc2.color))
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
    }

    // MARK: - Comparativa Antes / Después con deslizador

    private var comparisonCanvas: some View {
        ZStack {
            Color.black.opacity(0.88)

            if let before = originalImage {
                GeometryReader { geo in
                    let fit = ViewerGeometry.aspectFitRect(contentSize: before.size, in: geo.size)
                    let splitX = fit.minX + fit.width * splitPosition

                    ZStack(alignment: .topLeading) {
                        // Capa Antes
                        Image(nsImage: before)
                            .resizable()
                            .interpolation(.high)
                            .frame(width: fit.width, height: fit.height)
                            .offset(x: fit.minX, y: fit.minY)

                        // Capa Después recortada a la derecha del deslizador
                        if let after = enhancedImage {
                            Image(nsImage: after)
                                .resizable()
                                .interpolation(.high)
                                .frame(width: fit.width, height: fit.height)
                                .offset(x: fit.minX, y: fit.minY)
                                .mask(alignment: .topLeading) {
                                    Rectangle()
                                        .frame(width: max(0, fit.maxX - splitX), height: fit.height)
                                        .offset(x: splitX, y: fit.minY)
                                }

                            // Línea y tirador interactivo Antes / Después
                            Rectangle()
                                .fill(palette.acc1.color)
                                .frame(width: 2, height: fit.height)
                                .offset(x: splitX - 1, y: fit.minY)

                            Circle()
                                .fill(palette.acc1.color)
                                .frame(width: 28, height: 28)
                                .overlay {
                                    Image(systemName: "arrow.left.and.right")
                                        .font(.system(size: 11, weight: .bold))
                                        .foregroundStyle(palette.accInk.color)
                                }
                                .shadow(color: .black.opacity(0.4), radius: 6)
                                .offset(x: splitX - 14, y: fit.midY - 14)

                            // Etiquetas Antes / Después
                            comparisonPill("Antes")
                                .offset(x: fit.minX + 12, y: fit.minY + 12)
                            comparisonPill("Después")
                                .offset(x: max(fit.minX + 80, fit.maxX - 78), y: fit.minY + 12)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                    .contentShape(Rectangle())
                    .gesture(
                        DragGesture(minimumDistance: 0)
                            .onChanged { value in
                                guard fit.width > 1 else { return }
                                let rel = (value.location.x - fit.minX) / fit.width
                                splitPosition = max(0.02, min(0.98, rel))
                            }
                    )
                }
            } else {
                VStack(spacing: 12) {
                    Image(systemName: "sparkles.rectangle.stack")
                        .font(.system(size: 42, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text("Comparativa Antes / Después")
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(palette.tx.color)
                    Text("Elige una foto de tu disco o catálogo para probar la mejora Rápida Metal o IA Ligero por tiles 256×256 px en tu M1 8 GB.")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 420)
                }
                .padding(24)
            }
        }
    }

    private func comparisonPill(_ label: String) -> some View {
        Text(label)
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(palette.accInk.color)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(Capsule().fill(palette.acc1.color.opacity(0.92)))
    }

    // MARK: - Panel derecho de parámetros

    private var inspectorPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Label("Motor de mejora", systemImage: "cpu")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.tx.color)

                VStack(spacing: 6) {
                    ForEach(EnhanceProfile.allCases) { option in
                        let localOK = option.isSupportedLocally(for: hardware)
                        Button(action: { profile = option }) {
                            HStack {
                                Image(systemName: profile == option ? "largecircle.fill.circle" : "circle")
                                    .foregroundStyle(profile == option ? palette.acc1.color : palette.mu.color)
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(option.displayName)
                                        .font(.system(size: 12, weight: .semibold))
                                        .foregroundStyle(palette.tx.color)
                                    if !localOK {
                                        Text("Solo vía Servidor Remoto RTX 5070 Ti")
                                            .font(.system(size: 10))
                                            .foregroundStyle(palette.mu.color)
                                    }
                                }
                                Spacer()
                            }
                            .padding(8)
                            .background(
                                RoundedRectangle(cornerRadius: 8)
                                    .fill(profile == option ? palette.acc1.color.opacity(0.16) : palette.mu.color.opacity(0.08))
                            )
                        }
                        .buttonStyle(.plain)
                    }
                }

                Divider().overlay(palette.mu.color.opacity(0.25))

                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Text("Escala")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(palette.tx.color)
                        Spacer()
                        Picker("Escala", selection: $scaleFactor) {
                            Text("1×").tag(1.0)
                            Text("2×").tag(2.0)
                            Text("4×").tag(4.0)
                        }
                        .pickerStyle(.segmented)
                        .labelsHidden()
                        .frame(width: 120)
                    }

                    paramSlider("Nitidez", value: $sharpness)
                    paramSlider("Reducción de ruido", value: $denoise)
                    paramSlider("Claridad / Contraste", value: $clarity)
                }

                if let statusText {
                    Text(statusText)
                        .font(.caption)
                        .foregroundStyle(palette.mu.color)
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 8).fill(palette.mu.color.opacity(0.1)))
                }

                if !store.galleryFiles.isEmpty {
                    Divider().overlay(palette.mu.color.opacity(0.25))
                    Text("Recientes del catálogo")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(palette.mu.color)
                    ForEach(store.galleryFiles.filter { $0.isVideo == 0 }.prefix(8)) { file in
                        Button(action: {
                            loadSource(url: URL(fileURLWithPath: file.path), fileId: file.id)
                        }) {
                            HStack(spacing: 6) {
                                Image(systemName: "photo")
                                    .foregroundStyle(palette.acc1.color)
                                Text(URL(fileURLWithPath: file.path).lastPathComponent)
                                    .font(.system(size: 11))
                                    .foregroundStyle(palette.tx.color)
                                    .lineLimit(1)
                                Spacer()
                            }
                            .padding(.vertical, 4)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .padding(14)
        }
        .background(palette.appBg.color)
    }

    private func paramSlider(_ label: String, value: Binding<Double>) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(label)
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(palette.tx.color)
                Spacer()
                Text("\(Int((value.wrappedValue * 100).rounded())) %")
                    .font(.system(size: 11))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
            }
            Slider(value: value, in: 0...1)
                .tint(palette.acc1.color)
        }
    }

    // MARK: - Acciones

    private func pickImageFromDisk() {
        let panel = NSOpenPanel()
        panel.title = "Elegir fotografía para mejorar"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowedContentTypes = [.image]
        guard panel.runModal() == .OK, let url = panel.url else { return }
        loadSource(url: url, fileId: nil)
    }

    private func loadSource(url: URL, fileId: Int?) {
        sourceURL = url
        sourceFileId = fileId
        enhancedImage = nil
        lastResult = nil
        statusText = nil
        originalImage = NSImage(contentsOf: url)
    }

    private func runEnhancement() {
        guard let url = sourceURL else { return }
        if profile == .remoteSeedVR2 && !profile.isSupportedLocally(for: hardware) {
            statusText = "SeedVR2 está deshabilitado en local en M1 8 GB (§2.3). Conecta tu PC RTX 5070 Ti en Ajustes → Cliente Remoto."
            store.showToast("Conecta el Servidor Remoto RTX 5070 Ti en Ajustes para SeedVR2")
            return
        }

        let params = EnhanceParameters(
            profile: profile, scaleFactor: scaleFactor,
            sharpness: sharpness, denoise: denoise, clarity: clarity)
        let coord = store.aiCoordinator
        isProcessing = true
        statusText = "Ejecutando \(profile.displayName)…"

        Task.detached(priority: .userInitiated) {
            let engine = EnhanceEngine(hardwareProfile: .machine, coordinator: coord)
            do {
                let res = try await engine.enhance(url: url, params: params)
                let nsImg = NSImage(
                    cgImage: res.image,
                    size: NSSize(width: res.image.width, height: res.image.height))
                await MainActor.run {
                    self.lastResult = res
                    self.enhancedImage = nsImg
                    self.isProcessing = false
                    self.statusText = "Completado en \(Int(res.elapsedMS.rounded())) ms (\(res.tilesProcessed) tile(s))."
                }
            } catch {
                await MainActor.run {
                    self.isProcessing = false
                    self.statusText = error.localizedDescription
                }
            }
        }
    }

    private func saveEnhancedCopy() {
        guard let res = lastResult, let origURL = sourceURL else { return }
        let baseName = origURL.deletingPathExtension().lastPathComponent
        let dest = origURL.deletingLastPathComponent()
            .appendingPathComponent("\(baseName)_saturn_\(res.profile.rawValue).jpg")
        let catalog = store.catalogDBHandle
        let parentId = sourceFileId
        Task.detached(priority: .userInitiated) {
            let engine = EnhanceEngine(hardwareProfile: .machine)
            do {
                _ = try engine.saveEnhancedCopy(res, parentFileId: parentId, destinationURL: dest, catalog: catalog)
                await MainActor.run {
                    store.showToast("Copia mejorada guardada: \(dest.lastPathComponent)")
                    store.refreshAll()
                }
            } catch {
                await MainActor.run {
                    store.showToast("Error guardando copia: \(error.localizedDescription)")
                }
            }
        }
    }
}
