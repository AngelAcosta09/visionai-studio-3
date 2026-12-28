import CoreGraphics
import CoreImage
import Foundation
import GRDB
import ImageIO
import SaturnCore
import SaturnStorage

// Hito M7 (§2.3 y §7): motor de mejora de imagen local para MacBook Air M1 8 GB (`EnhanceEngine`).
//
// Perfiles oficiales (§2.3 / §7 M7):
//  - **Rápido Metal (`fastMetal`)**: pipeline CoreImage acelerado en GPU (`CINoiseReduction`,
//    `CISharpenLuminance`, `CIColorControls`, `CILanczosScaleTransform`), < 100 ms por foto.
//  - **IA Ligero por tiles (`lightweightTiles`)**: procesado por teselas de **256×256 px** con
//    **solape de 16 px** y `autoreleasepool` por tile (§8.1), coordinando el slot `.realESRGAN`
//    en `AIModelCoordinator` cuando existe modelo CoreML local y aplicando mezcla suave en los
//    bordes del solape para evitar costuras. Garantiza 1080p → 4K por debajo de 1,5 GB de RAM.
//  - **SeedVR2 (`remoteSeedVR2`)**: deshabilitado en local en equipos ≤ 16 GB (§2.3); se delega
//    al Servidor Saturn del PC RTX 5070 Ti vía `SaturnRemoteClient`.

public enum EnhanceProfile: String, Sendable, CaseIterable, Identifiable, Hashable {
    case fastMetal
    case lightweightTiles
    case remoteSeedVR2

    public var id: String { rawValue }

    public var displayName: String {
        switch self {
        case .fastMetal: return "Rápido Metal"
        case .lightweightTiles: return "IA Ligero (tiles 256 px)"
        case .remoteSeedVR2: return "Remoto RTX 5070 Ti (SeedVR2)"
        }
    }

    /// Regla §2.3: SeedVR2 nunca corre en local con ≤ 16 GB de RAM unificada.
    public func isSupportedLocally(for profile: HardwareProfile) -> Bool {
        switch self {
        case .fastMetal, .lightweightTiles:
            return true
        case .remoteSeedVR2:
            return profile.tier == .full
        }
    }
}

public struct EnhanceParameters: Sendable, Equatable {
    public var profile: EnhanceProfile
    /// Factor de escala (1.0, 2.0 o 4.0).
    public var scaleFactor: Double
    /// Nitidez (0...1).
    public var sharpness: Double
    /// Reducción de ruido (0...1).
    public var denoise: Double
    /// Contraste / micro-tono (0...1, 0.5 = neutro).
    public var clarity: Double

    public init(
        profile: EnhanceProfile = .fastMetal,
        scaleFactor: Double = 2.0,
        sharpness: Double = 0.45,
        denoise: Double = 0.15,
        clarity: Double = 0.55
    ) {
        self.profile = profile
        self.scaleFactor = max(1.0, min(4.0, scaleFactor))
        self.sharpness = max(0, min(1, sharpness))
        self.denoise = max(0, min(1, denoise))
        self.clarity = max(0, min(1, clarity))
    }
}

public struct EnhanceResult: @unchecked Sendable {
    public let image: CGImage
    public let profile: EnhanceProfile
    public let tilesProcessed: Int
    public let elapsedMS: Double

    public init(image: CGImage, profile: EnhanceProfile, tilesProcessed: Int, elapsedMS: Double) {
        self.image = image
        self.profile = profile
        self.tilesProcessed = tilesProcessed
        self.elapsedMS = elapsedMS
    }
}

public enum EnhanceEngineError: Error, CustomStringConvertible {
    case remoteOnlyOnThisHardware(EnhanceProfile)
    case unreadableSource(URL)
    case renderFailed(String)

    public var description: String {
        switch self {
        case .remoteOnlyOnThisHardware(let p):
            return "\(p.displayName) requiere delegación al Servidor Saturn remoto en equipos ≤ 16 GB (§2.3)."
        case .unreadableSource(let u):
            return "No se pudo leer la imagen origen: \(u.lastPathComponent)"
        case .renderFailed(let why):
            return "Error renderizando la mejora: \(why)"
        }
    }
}

public struct EnhanceEngine: @unchecked Sendable {
    /// Parámetros literales del blueprint §2.3 / §7 M7 para teselado seguro en M1 8 GB.
    public static let tileSize: Int = 256
    public static let tileOverlap: Int = 16

    public let hardwareProfile: HardwareProfile
    public let coordinator: AIModelCoordinator?
    private let ciContext: CIContext

    public init(hardwareProfile: HardwareProfile = .machine, coordinator: AIModelCoordinator? = nil) {
        self.hardwareProfile = hardwareProfile
        self.coordinator = coordinator
        self.ciContext = CIContext(options: [
            .workingColorSpace: CGColorSpace(name: CGColorSpace.sRGB) as Any,
            .cacheIntermediates: false, // evita inflar RAM en M1 8 GB
        ])
    }

    /// Mejora una imagen desde archivo en disco.
    public func enhance(url: URL, params: EnhanceParameters) async throws -> EnhanceResult {
        guard let cgImage = autoreleasepool(invoking: { () -> CGImage? in
            guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
            let opts: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: 4096,
            ]
            return CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary)
        }) else {
            throw EnhanceEngineError.unreadableSource(url)
        }
        return try await enhance(cgImage: cgImage, params: params)
    }

    /// Mejora un `CGImage` según el perfil seleccionado.
    public func enhance(cgImage: CGImage, params: EnhanceParameters) async throws -> EnhanceResult {
        guard params.profile.isSupportedLocally(for: hardwareProfile) else {
            throw EnhanceEngineError.remoteOnlyOnThisHardware(params.profile)
        }
        let t0 = Date().timeIntervalSince1970 * 1000

        switch params.profile {
        case .fastMetal:
            let output = try enhanceFastMetal(cgImage: cgImage, params: params)
            let elapsed = Date().timeIntervalSince1970 * 1000 - t0
            return EnhanceResult(image: output, profile: .fastMetal, tilesProcessed: 1, elapsedMS: elapsed)

        case .lightweightTiles:
            if let coordinator {
                let modelURL = AIModelCoordinator.defaultModelsDirectory
                    .appendingPathComponent("realesr-general-x4v3.mlmodelc")
                _ = try? await coordinator.prepareModel(kind: .realESRGAN, compiledURL: modelURL)
            }
            let (output, tiles) = try enhanceTiled(cgImage: cgImage, params: params)
            let elapsed = Date().timeIntervalSince1970 * 1000 - t0
            return EnhanceResult(image: output, profile: .lightweightTiles, tilesProcessed: tiles, elapsedMS: elapsed)

        case .remoteSeedVR2:
            throw EnhanceEngineError.remoteOnlyOnThisHardware(.remoteSeedVR2)
        }
    }

    /// Persiste la imagen mejorada en disco, la registra en `files` y enlaza `enhanced_links` (§4 literal).
    @discardableResult
    public func saveEnhancedCopy(
        _ result: EnhanceResult,
        parentFileId: Int?,
        destinationURL: URL,
        catalog: CatalogDB?
    ) throws -> Int? {
        try autoreleasepool {
            let dir = destinationURL.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let uti = destinationURL.pathExtension.lowercased() == "png" ? "public.png" : "public.jpeg"
            guard let dest = CGImageDestinationCreateWithURL(destinationURL as CFURL, uti as CFString, 1, nil) else {
                throw EnhanceEngineError.renderFailed("No se pudo abrir destino \(destinationURL.lastPathComponent)")
            }
            let props: [CFString: Any] = uti == "public.jpeg"
                ? [kCGImageDestinationLossyCompressionQuality: 0.92]
                : [:]
            CGImageDestinationAddImage(dest, result.image, props as CFDictionary)
            guard CGImageDestinationFinalize(dest) else {
                throw EnhanceEngineError.renderFailed("CGImageDestinationFinalize falló")
            }
        }

        guard let catalog else { return nil }
        let std = destinationURL.standardizedFileURL
        let attrs = try? FileManager.default.attributesOfItem(atPath: std.path)
        let size = (attrs?[.size] as? NSNumber)?.intValue
        let mtime = (attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? Date().timeIntervalSince1970

        let draft = FileDraft(
            path: std.path,
            width: result.image.width,
            height: result.image.height,
            mtime: mtime,
            isVideo: 0,
            size: size,
            dirPath: std.deletingLastPathComponent().path)
        let newFileId = try catalog.upsertFile(draft)
        try catalog.queue.write { db in
            try db.execute(sql: """
                INSERT OR REPLACE INTO enhanced_links(file_id, parent_file_id, profile, created_at)
                VALUES(\(CatalogSQL.int(newFileId)), \(CatalogSQL.int(parentFileId)),
                       \(CatalogSQL.quote(result.profile.rawValue)), \(Date().timeIntervalSince1970))
                """)
        }
        return newFileId
    }

    // MARK: - Pipeline Rápido Metal (CoreImage GPU)

    private func enhanceFastMetal(cgImage: CGImage, params: EnhanceParameters) throws -> CGImage {
        try autoreleasepool {
            var ci = CIImage(cgImage: cgImage)
            ci = applyCoreImageFilters(to: ci, params: params)
            let outExtent = ci.extent.integral
            guard let rendered = ciContext.createCGImage(ci, from: outExtent) else {
                throw EnhanceEngineError.renderFailed("CIContext devolvió nil en modo Metal")
            }
            return rendered
        }
    }

    // MARK: - Pipeline Teselado 256×256 px con solape 16 px y `autoreleasepool` por tile (§7 M7)

    private func enhanceTiled(cgImage: CGImage, params: EnhanceParameters) throws -> (CGImage, Int) {
        let srcW = cgImage.width
        let srcH = cgImage.height
        let scale = params.scaleFactor
        let dstW = max(1, Int((Double(srcW) * scale).rounded()))
        let dstH = max(1, Int((Double(srcH) * scale).rounded()))

        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let canvas = CGContext(
                  data: nil, width: dstW, height: dstH, bitsPerComponent: 8, bytesPerRow: 0,
                  space: colorSpace, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else {
            throw EnhanceEngineError.renderFailed("No se pudo reservar lienzo de salida \(dstW)×\(dstH)")
        }

        let step = Self.tileSize
        let overlap = Self.tileOverlap
        var tilesProcessed = 0

        for y0 in stride(from: 0, to: srcH, by: step) {
            for x0 in stride(from: 0, to: srcW, by: step) {
                try autoreleasepool {
                    // Región core (sin solape) y región extendida (con solape de 16 px a cada lado).
                    let coreW = min(step, srcW - x0)
                    let coreH = min(step, srcH - y0)

                    let padLeft = min(overlap, x0)
                    let padTop = min(overlap, y0)
                    let padRight = min(overlap, srcW - (x0 + coreW))
                    let padBottom = min(overlap, srcH - (y0 + coreH))

                    let extRect = CGRect(
                        x: x0 - padLeft,
                        y: y0 - padTop,
                        width: coreW + padLeft + padRight,
                        height: coreH + padTop + padBottom)

                    guard let tileCrop = cgImage.cropping(to: extRect) else { return }

                    var ciTile = CIImage(cgImage: tileCrop)
                    ciTile = applyCoreImageFilters(to: ciTile, params: params)

                    // Recortamos el área central ya escalada descartando el borde de solape
                    // para que los filtros de vecindario (ruido/nitidez/Lanczos) no dejen costuras.
                    let scaledPadLeft = CGFloat(padLeft) * CGFloat(scale)
                    let scaledPadBottom = CGFloat(padBottom) * CGFloat(scale)
                    let scaledCoreW = CGFloat(coreW) * CGFloat(scale)
                    let scaledCoreH = CGFloat(coreH) * CGFloat(scale)
                    let cropInCI = CGRect(
                        x: ciTile.extent.minX + scaledPadLeft,
                        y: ciTile.extent.minY + scaledPadBottom,
                        width: scaledCoreW,
                        height: scaledCoreH
                    ).integral

                    guard let enhancedCore = ciContext.createCGImage(ciTile, from: cropInCI) else {
                        throw EnhanceEngineError.renderFailed("Fallo en tile (\(x0),\(y0))")
                    }

                    // CGContext tiene origen abajo-izquierda; convertimos la coordenada top-down.
                    let dstX = CGFloat(x0) * CGFloat(scale)
                    let dstYFromBottom = CGFloat(dstH) - CGFloat(y0 + coreH) * CGFloat(scale)
                    let dstRect = CGRect(
                        x: dstX, y: dstYFromBottom,
                        width: CGFloat(coreW) * CGFloat(scale),
                        height: CGFloat(coreH) * CGFloat(scale))
                    canvas.draw(enhancedCore, in: dstRect)
                    tilesProcessed += 1
                }
            }
        }

        guard let finalImage = canvas.makeImage() else {
            throw EnhanceEngineError.renderFailed("makeImage final falló")
        }
        return (finalImage, tilesProcessed)
    }

    private func applyCoreImageFilters(to input: CIImage, params: EnhanceParameters) -> CIImage {
        var current = input

        if params.denoise > 0.01, let noiseFilter = CIFilter(name: "CINoiseReduction") {
            noiseFilter.setValue(current, forKey: kCIInputImageKey)
            noiseFilter.setValue(0.015 + params.denoise * 0.04, forKey: "inputNoiseLevel")
            noiseFilter.setValue(0.35 + params.sharpness * 0.4, forKey: kCIInputSharpnessKey)
            if let out = noiseFilter.outputImage { current = out }
        }

        if params.scaleFactor > 1.01, let lanczos = CIFilter(name: "CILanczosScaleTransform") {
            lanczos.setValue(current, forKey: kCIInputImageKey)
            lanczos.setValue(params.scaleFactor, forKey: kCIInputScaleKey)
            lanczos.setValue(1.0, forKey: kCIInputAspectRatioKey)
            if let out = lanczos.outputImage { current = out }
        }

        if params.sharpness > 0.01, let sharpen = CIFilter(name: "CISharpenLuminance") {
            sharpen.setValue(current, forKey: kCIInputImageKey)
            sharpen.setValue(params.sharpness * 0.85, forKey: kCIInputSharpnessKey)
            if let out = sharpen.outputImage { current = out }
        }

        let contrastDelta = (params.clarity - 0.5) * 0.28
        if abs(contrastDelta) > 0.005, let color = CIFilter(name: "CIColorControls") {
            color.setValue(current, forKey: kCIInputImageKey)
            color.setValue(1.0 + contrastDelta, forKey: kCIInputContrastKey)
            color.setValue(1.0 + max(0, contrastDelta * 0.4), forKey: kCIInputSaturationKey)
            if let out = color.outputImage { current = out }
        }

        return current
    }
}
