import AppKit
import CoreGraphics
import SwiftUI
import UniformTypeIdentifiers
import SaturnAI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Hito M7 (§7) + Paridad 1:1 Saturn Windows: vista «Mejorar IA» con comparativa
// interactiva Antes/Después, sliders tematizados `SaturnThemedSlider`, chips de escala
// propios y miniaturas reales de los archivos recientes del catálogo.

struct EnhanceView: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec
    var initialURL: URL? = nil
    var initialFileId: Int? = nil

    private var palette: ThemePalette { spec.palette }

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
            Rectangle().fill(spec.borderColor).frame(height: 1)

            HStack(spacing: 0) {
                comparisonCanvas
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                Rectangle().fill(spec.borderColor).frame(width: 1)
                inspectorPane
                    .frame(width: 300)
            }
        }
        .onAppear {
            if let initialURL, sourceURL != initialURL {
                loadSource(url: initialURL, fileId: initialFileId)
            }
        }
        .onChange(of: initialURL) { _, newURL in
            if let newURL {
                loadSource(url: newURL, fileId: initialFileId)
            }
        }
    }

    // MARK: - Barra superior

    private var topControlsBar: some View {
        HStack(spacing: 10) {
            SaturnSectionTitle(title: "Mejorar IA", spec: spec)

            SaturnChipButton(
                title: "Elegir foto…",
                systemImage: "photo.badge.plus",
                isActive: false,
                spec: spec,
                compact: true,
                action: pickImageFromDisk
            )

            if let url = sourceURL {
                Text(url.lastPathComponent)
                    .font(spec.bodyFont(size: 12))
                    .foregroundStyle(palette.mu.color)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }

            Spacer()

            if let res = lastResult {
                Text("\(res.image.width)×\(res.image.height) · \(res.tilesProcessed) tile(s) · \(Int(res.elapsedMS.rounded())) ms")
                    .font(spec.bodyFont(size: 11, weight: .medium))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
            }

            SaturnChipButton(
                title: isProcessing ? "Procesando…" : "Aplicar mejora",
                systemImage: "wand.and.stars",
                isActive: true,
                spec: spec
            ) {
                guard sourceURL != nil, !isProcessing else { return }
                runEnhancement()
            }
            .opacity((sourceURL == nil || isProcessing) ? 0.5 : 1)

            if lastResult != nil {
                SaturnChipButton(
                    title: "Guardar copia",
                    systemImage: "square.and.arrow.down",
                    isActive: false,
                    spec: spec,
                    action: saveEnhancedCopy
                )
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 12)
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
                        Image(nsImage: before)
                            .resizable()
                            .interpolation(.high)
                            .frame(width: fit.width, height: fit.height)
                            .offset(x: fit.minX, y: fit.minY)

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
                                .shadow(color: .black.opacity(0.45), radius: 6)
                                .offset(x: splitX - 14, y: fit.midY - 14)

                            comparisonPill("Antes")
                                .offset(x: fit.minX + 12, y: fit.minY + 12)
                            comparisonPill("Después")
                                .offset(x: max(fit.minX + 80, fit.maxX - 82), y: fit.minY + 12)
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
                        .font(spec.displayFont(size: 18, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                    Text("Elige una foto de tu disco o catálogo para probar la mejora Rápida Metal o IA Ligero por tiles 256×256 px en tu M1 8 GB.")
                        .font(spec.bodyFont(size: 12.5))
                        .foregroundStyle(palette.mu.color)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 420)
                }
                .padding(24)
            }
        }
    }

    private func comparisonPill(_ label: String) -> some View {
        Text(spec.isVaporwave ? label.uppercased() : label)
            .font(spec.bodyFont(size: 11, weight: .semibold))
            .foregroundStyle(palette.accInk.color)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous).fill(palette.acc1.color.opacity(0.94)))
    }

    // MARK: - Panel derecho de parámetros

    private var inspectorPane: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Label("Motor de mejora", systemImage: "cpu")
                    .font(spec.bodyFont(size: 12, weight: .semibold))
                    .foregroundStyle(palette.tx.color)

                VStack(spacing: 6) {
                    ForEach(EnhanceProfile.allCases) { option in
                        let localOK = option.isSupportedLocally(for: hardware)
                        let isSelected = profile == option
                        Button(action: { profile = option }) {
                            HStack(spacing: 8) {
                                Image(systemName: isSelected ? "largecircle.fill.circle" : "circle")
                                    .foregroundStyle(isSelected ? palette.acc1.color : palette.mu.color)
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(option.displayName)
                                        .font(spec.bodyFont(size: 12, weight: .semibold))
                                        .foregroundStyle(palette.tx.color)
                                    if !localOK {
                                        Text("Solo vía Servidor Remoto RTX 5070 Ti")
                                            .font(spec.bodyFont(size: 10))
                                            .foregroundStyle(palette.mu.color)
                                    }
                                }
                                Spacer()
                            }
                            .padding(9)
                            .background {
                                let shape = RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                shape
                                    .fill(isSelected ? palette.acc1.color.opacity(0.16) : spec.surfaceSoft)
                                    .overlay(shape.stroke(isSelected ? palette.acc1.color.opacity(0.5) : spec.borderColor, lineWidth: 1))
                            }
                        }
                        .buttonStyle(.plain)
                    }
                }

                Divider().overlay(spec.borderColor)

                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Text("Escala")
                            .font(spec.bodyFont(size: 12, weight: .medium))
                            .foregroundStyle(palette.tx.color)
                        Spacer()
                        HStack(spacing: 5) {
                            ForEach([1.0, 2.0, 4.0], id: \.self) { factor in
                                SaturnChipButton(
                                    title: "\(Int(factor))×",
                                    isActive: scaleFactor == factor,
                                    spec: spec,
                                    compact: true
                                ) {
                                    scaleFactor = factor
                                }
                            }
                        }
                    }

                    paramSlider("Nitidez", value: $sharpness)
                    paramSlider("Reducción de ruido", value: $denoise)
                    paramSlider("Claridad / Contraste", value: $clarity)
                }

                if let statusText {
                    Text(statusText)
                        .font(spec.bodyFont(size: 11))
                        .foregroundStyle(palette.mu.color)
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                .fill(spec.surfaceSoft)
                                .overlay(
                                    RoundedRectangle(cornerRadius: min(10, spec.innerCardRadius), style: .continuous)
                                        .stroke(spec.borderColor, lineWidth: 1)
                                )
                        )
                }

                let recentPhotos = store.galleryFiles.filter { $0.isVideo == 0 }.prefix(8)
                if !recentPhotos.isEmpty {
                    Divider().overlay(spec.borderColor)
                    Text("Recientes del catálogo")
                        .font(spec.bodyFont(size: 11, weight: .semibold))
                        .foregroundStyle(palette.mu.color)
                    VStack(spacing: 6) {
                        ForEach(Array(recentPhotos)) { file in
                            Button(action: {
                                loadSource(url: URL(fileURLWithPath: file.path), fileId: file.id)
                            }) {
                                HStack(spacing: 8) {
                                    AsyncFileThumbnailView(
                                        store: store,
                                        path: file.path,
                                        fallbackSymbol: "photo",
                                        spec: spec,
                                        cornerRadius: 6
                                    )
                                    .frame(width: 34, height: 34)
                                    Text(URL(fileURLWithPath: file.path).lastPathComponent)
                                        .font(spec.bodyFont(size: 11.5))
                                        .foregroundStyle(palette.tx.color)
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                    Spacer()
                                }
                                .padding(5)
                                .background(
                                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .fill(sourceFileId == file.id ? palette.acc1.color.opacity(0.16) : spec.surfaceSoft)
                                )
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
            }
            .padding(14)
        }
        .background(spec.surfaceSoft.opacity(0.5))
    }

    private func paramSlider(_ label: String, value: Binding<Double>) -> some View {
        let cgBinding = Binding<CGFloat>(
            get: { CGFloat(value.wrappedValue) },
            set: { value.wrappedValue = Double($0) }
        )
        return VStack(alignment: .leading, spacing: 3) {
            HStack {
                Text(label)
                    .font(spec.bodyFont(size: 11.5, weight: .medium))
                    .foregroundStyle(palette.tx.color)
                Spacer()
                Text("\(Int((value.wrappedValue * 100).rounded())) %")
                    .font(spec.bodyFont(size: 11))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
            }
            SaturnThemedSlider(value: cgBinding, range: 0...1, spec: spec)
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
        if url.isFileURL {
            originalImage = NSImage(contentsOf: url)
        } else {
            // Fuente remota (biblioteca del servidor): la imagen llega por HTTP y se
            // muestra en cuanto descarga; el trabajo SeedVR2 solo necesita el fileId.
            originalImage = nil
            Task { [store] in
                let img = await store.loadRemoteImage(from: url)
                await MainActor.run {
                    if self.sourceURL == url { self.originalImage = img }
                }
            }
        }
    }

    private func runEnhancement() {
        guard let url = sourceURL else { return }
        if profile == .remoteSeedVR2 && !profile.isSupportedLocally(for: hardware) {
            if store.isRemoteMode, let fid = sourceFileId {
                store.triggerRemoteEnhance(fileId: fid, profile: "seedvr2")
                statusText = "Trabajo SeedVR2 enviado al servidor remoto."
                return
            }
            statusText = "SeedVR2 solo existe en el servidor remoto (§2.3). Conéctalo en Ajustes → Biblioteca remota."
            store.showToast("Conecta tu servidor remoto en Ajustes para usar SeedVR2")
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
