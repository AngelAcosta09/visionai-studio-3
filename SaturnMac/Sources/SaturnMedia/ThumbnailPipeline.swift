import Foundation
import ImageIO
import AVFoundation   // AVAssetImageGenerator para miniaturas de vídeo (§7 M2)
import SaturnCore     // HardwareProfile: thumbnailWorkers + ramCeilingBytes (techo adaptativo)

// Hito M2 (§7): caché de miniaturas instantáneas.
//
// Aceptación literal del blueprint: «ThumbnailPipeline usa `autoreleasepool`,
// CGImageSourceCreateThumbnailAtIndex y NSCache(totalCostLimit: 180 MB); al generar 500
// miniaturas la RAM no sube de +120 MB y no hay fugas». El prompt M2 añade: caché disco
// JPEG en ~/Library/Caches/Saturn/thumbs/ y `totalCostLimit` ADAPTATIVO.
//
// Resolución de los dos mandatos (nominal 180 MB vs adaptativo + gate +120 MB):
//   - Techo NOMINAL: 180 MiB (§7 M2 aceptance) para tiers con RAM holgada.
//   - En equipos ≤8 GB el límite se adapta a una fracción del techo §2.2
//     (`ramCeilingBytes / 20` ≈ 96,6 MB en Ligero) para que el peor caso residente de la
//     caché se mantenga POR DEBAJ del gate de +120 MB del M2 en el M1 8 GB objetivo.
//   - El disco es la fuente de verdad: lo que NSCache evicta sobrevive en thumbs/*.jpg,
//     así adaptar el límite nunca pierde trabajo, solo acota RAM.
//
// Economía §8.7: TODA generación pasa por CGImageSourceCreateThumbnailAtIndex con
// maxPixelSize ≤ 512 (nunca se decodifica el RAW de 48 MP completo) y cada archivo se
// procesa dentro de `autoreleasepool` (§8.1).

/// Conteos de un lote de calentamiento de miniaturas (observable desde tests y UI).
public struct ThumbnailWarmSummary: Sendable, Equatable {
    public var requested: Int = 0
    /// Generadas desde cero (decode + JPEG a disco).
    public var generated: Int = 0
    /// Servidas desde la caché en memoria (NSCache).
    public var fromMemory: Int = 0
    /// Leídas del caché en disco (JPEG ya existente).
    public var fromDisk: Int = 0
    public var failed: Int = 0
    /// Motivos con tope de 20 entradas ("ruta: razón").
    public var failures: [String] = []
    public var cancelled: Bool = false
    public var elapsedMS: Double = 0

    public init() {}
}

public enum ThumbnailPipelineError: Error, CustomStringConvertible {
    case decodeFailed(URL, String)
    case videoGenerationFailed(URL, String)

    public var description: String {
        switch self {
        case .decodeFailed(let url, let why): return "Miniatura ilegible \(url.lastPathComponent): \(why)"
        case .videoGenerationFailed(let url, let why): return "Miniatura de vídeo fallida \(url.lastPathComponent): \(why)"
        }
    }
}

public struct ThumbnailPipeline: @unchecked Sendable {
    // NSCache es thread-safe por contrato de Foundation (documentado por Apple); el resto
    // de miembros son inmutables/Sendable ⇒ el struct completo puede cruzar dominios.
    // Valor encofrado en una clase: NSCache exige AnyObject como Value y CGImage puede
    // importarse como struct; el box compiles en ambas realidades (Swift 6 + @unchecked).
    private let cache = NSCache<NSString, CachedThumbnail>()
    public let profile: HardwareProfile
    /// Directorio del caché disco: ~/Library/Caches/Saturn/thumbs/ (§7 M2 literal).
    public let thumbsDirURL: URL

    /// Lado de generación acotado por perfil (Ligero=2, Equilibrado=4, Completo=6; §2.2/§2.4).
    public var workerCount: Int { profile.thumbnailWorkers }

    /// Techo NOMINAL del blueprint para `NSCache.totalCostLimit` (§7 M2): 180 MiB.
    public static let nominalCostLimitBytes = 180 * 1024 * 1024

    /// Coste máximo en memoria adaptado al perfil: mínimo entre el nominal (180 MiB) y
    /// `ramCeilingBytes / 20` (§2.2). En Ligero (M1 8 GB) ⇒ ≈96,6 MB < gate +120 MB del M2.
    public static func adaptiveCostLimit(for profile: HardwareProfile) -> Int {
        min(nominalCostLimitBytes, max(32 * 1024 * 1024, profile.ramCeilingBytes / 20))
    }

    /// Tamaño máximo de lado del output (§8.7: pasar CGImage acotada ~512 px).
    public static let thumbnailMaxPixelSize = 512

    public init(profile: HardwareProfile = .machine, thumbsDirURL: URL? = nil) {
        self.profile = profile
        if let thumbsDirURL {
            self.thumbsDirURL = thumbsDirURL
        } else {
            let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
                ?? URL(fileURLWithPath: NSHomeDirectory())
                    .appendingPathComponent("Library/Caches", isDirectory: true)
            self.thumbsDirURL = caches.appendingPathComponent("Saturn/thumbs", isDirectory: true)
        }
        cache.totalCostLimit = Self.adaptiveCostLimit(for: profile)
        // Coste por objeto en BYTES decodificados (w×h×4 RGBA): el límite se interpretará
        // directamente como presupuesto de memoria, no como "píxeles".
    }

    /// Límite de coste efectivamente configurado (verificación directa del gate §7 M2).
    public var currentCostLimit: Int { cache.totalCostLimit }  // NSCache.totalCostLimit es no-opcional; el `??` anterior era código muerto (warning build 17).

    // MARK: API pública

    /// Miniatura para UN archivo: memoria → disco → generación. Lanza únicamente cuando las
    /// tres vías fallan; los lotes usan `warm(urls:)`, que registra fallos y continúa.
    public func thumbnail(for url: URL) async throws -> CGImage {
        let standardized = url.standardizedFileURL
        let key = Self.cacheKey(for: standardized)

        if let cached = cache.object(forKey: key as NSString) {
            return cached.image
        }
        if let diskData = try? loadFromDisk(key: key),
           let image = decodeJPEG(diskData) {
            storeInMemory(image, key: key)
            return image
        }

        let image = try generate(standardized)   // §8.1/§8.7 dentro
        storeOnDiskAndMemory(image, key: key)
        return image
    }

    /// Lote acotado concurrentemente (workers según tier). Nunca lanza por archivo individual:
    /// los fallos se acumulan en `summary.failures` (tope 20) y el lote continúa.
    public func warm(urls: [URL]) async -> ThumbnailWarmSummary {
        let startMS = Date().timeIntervalSince1970 * 1000
        var summary = ThumbnailWarmSummary()
        summary.requested = urls.count

        guard !urls.isEmpty else { return summary }

        // Particionado determinista en `workerCount` bloques contiguos (mismo patrón que MediaScanner).
        let workers = max(1, workerCount)
        var chunks: [[URL]] = []
        let perChunk = Int((Double(urls.count) / Double(workers)).rounded(.up))
        var idx = 0
        while idx < urls.count {
            chunks.append(Array(urls[idx..<min(idx + perChunk, urls.count)]))
            idx += perChunk
        }

        await withTaskGroup(of: PartialWarmResult.self) { group in
            for chunk in chunks {
                group.addTask { [self] in
                    var partial = PartialWarmResult()
                    for url in chunk {
                        if Task.isCancelled { break }   // hereda cancelación del padre
                        let standardized = url.standardizedFileURL
                        let key = Self.cacheKey(for: standardized)
                        do {
                            if cache.object(forKey: key as NSString) != nil {
                                partial.fromMemory += 1
                                continue
                            }
                            if let diskData = try? loadFromDisk(key: key),
                               let diskImage = decodeJPEG(diskData) {
                                storeInMemory(diskImage, key: key)   // rehidratar memoria desde disco
                                partial.fromDisk += 1
                                continue
                            }
                            _ = try generateAndStore(standardized, key: key)
                            partial.generated += 1
                        } catch {
                            partial.failed += 1
                            if partial.failures.count < 20 {
                                partial.failures.append("\(standardized.path): \(error.localizedDescription)")
                            }
                        }
                    }
                    return partial
                }
            }
            for await partial in group {
                summary.fromMemory += partial.fromMemory
                summary.fromDisk += partial.fromDisk
                summary.generated += partial.generated
                summary.failed += partial.failed
                for f in partial.failures where summary.failures.count < 20 {
                    summary.failures.append(f)
                }
            }
        }

        summary.elapsedMS = Date().timeIntervalSince1970 * 1000 - startMS
        if Task.isCancelled { summary.cancelled = true }
        return summary
    }

    // MARK: Generación (fotos ImageIO + vídeos AVFoundation)

    /// Genera la miniatura de UN archivo ya acotada (§8.7) y la persiste en disco+memoria.
    private func generateAndStore(_ url: URL, key: String) throws -> CGImage {
        let image = try generate(url)
        storeOnDiskAndMemory(image, key: key)
        return image
    }

    private func generate(_ url: URL) throws -> CGImage {
        // §8.7 decide la ruta por extensión; ambos caminos caben en autoreleasepool (§8.1).
        if MediaExtensions.isVideo(ext: "." + url.pathExtension) == 1 {
            return try generateVideoThumbnail(url)
        }
        return try generatePhotoThumbnail(url)
    }

    /// Fotos: CGImageSourceCreateThumbnailAtIndex con maxPixelSize 512 (NUNCA decodifica el
    /// RAW completo — economía §8.7). Transformación EXIF aplicada para orientar la miniatura.
    private func generatePhotoThumbnail(_ url: URL) throws -> CGImage {
        try autoreleasepool { () throws -> CGImage in
            guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else {
                throw ThumbnailPipelineError.decodeFailed(url, "CGImageSourceCreateWithURL devolvió nil")
            }
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,   // respeta orientación EXIF
                kCGImageSourceShouldCacheImmediately: false,        // no ensuciar cachés intermedias
                kCGImageSourceThumbnailMaxPixelSize: Self.thumbnailMaxPixelSize,
            ]
            guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
                throw ThumbnailPipelineError.decodeFailed(url, "sin miniatura decodable (formato dañado?)")
            }
            return image
        }
    }

    /// Vídeos: AVAssetImageGenerator con maximumSize acotado (§8.7) y transform preferido.
    /// copyCGImage es síncrono pero acotado (un fotograma ≤512 px); corre en workers de fondo.
    private func generateVideoThumbnail(_ url: URL) throws -> CGImage {
        try autoreleasepool { () throws -> CGImage in
            let asset = AVURLAsset(url: url)
            let generator = AVAssetImageGenerator(asset: asset)
            generator.appliesPreferredTrackTransform = true
            generator.maximumSize = CGSize(
                width: CGFloat(Self.thumbnailMaxPixelSize),
                height: CGFloat(Self.thumbnailMaxPixelSize))
            do {
                return try generator.copyCGImage(at: CMTime.zero, actualTime: nil)
            } catch {
                throw ThumbnailPipelineError.videoGenerationFailed(url, error.localizedDescription)
            }
        }
    }

    // MARK: Caché en memoria / disco

    private func storeInMemory(_ image: CGImage, key: String) {
        // Coste = bytes RGBA decodificados; NSCache evicta por presión sobre totalCostLimit.
        let cost = image.width * image.height * 4
        cache.setObject(CachedThumbnail(image), forKey: key as NSString, cost: cost)
    }

    private func storeOnDiskAndMemory(_ image: CGImage, key: String) {
        storeInMemory(image, key: key)
        // JPEGQuality 0.8: equilibrio tamaño/archivo para miniaturas ≤512 px (§7 M2 caché disco).
        guard let jpeg = encodeJPEG(image, quality: 0.8) else { return }
        try? FileManager.default.createDirectory(
            at: thumbsDirURL, withIntermediateDirectories: true)
        let fileURL = thumbsDirURL.appendingPathComponent(key + ".jpg")
        try? jpeg.write(to: fileURL, options: [.atomic])
    }

    private func loadFromDisk(key: String) throws -> Data {
        let fileURL = thumbsDirURL.appendingPathComponent(key + ".jpg")
        return try Data(contentsOf: fileURL)
    }

    private func decodeJPEG(_ data: Data) -> CGImage? {
        autoreleasepool { () -> CGImage? in
            guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
            return CGImageSourceCreateImageAtIndex(source, 0, nil)
        }
    }

    private func encodeJPEG(_ image: CGImage, quality: Double) -> Data? {
        autoreleasepool { () -> Data? in
            // Build 16: CFDataCreateMutable devuelve opcional — desenrollar antes de pasarlo
            // al destino de imagen (CGImageDestinationCreateWithData lo espera no-opcional).
            guard let cfData = CFDataCreateMutable(kCFAllocatorDefault, 0),
                  let destination = CGImageDestinationCreateWithData(
                      cfData, "public.jpeg" as CFString, 1, nil) else { return nil }
            CGImageDestinationAddImage(destination, image, [
                kCGImageDestinationLossyCompressionQuality: quality,
            ] as CFDictionary)
            guard CGImageDestinationFinalize(destination) else { return nil }
            return cfData as Data
        }
    }

    // MARK: Claves estables

    /// Clave de caché determinista entre ejecuciones. OJO: NO se usa `hashValue` de String
    /// (aleatorizado por proceso en Swift) — FNV-1a 64 bits sobre los bytes UTF-8 de la ruta
    /// estandarizada, en hexadecimal. Colisiones a 2^64: despreciables para este uso.
    public static func cacheKey(for url: URL) -> String {
        let path = url.standardizedFileURL.path
        var hash: UInt64 = 0xcbf29ce484222325
        for byte in path.utf8 {
            hash ^= UInt64(byte)
            hash = hash &* 0x100000001b3
        }
        return String(hash, radix: 16)
    }
}

// MARK: - Tipos internos del lote

struct PartialWarmResult: Sendable {
    var fromMemory: Int = 0
    var fromDisk: Int = 0
    var generated: Int = 0
    var failed: Int = 0
    var failures: [String] = []
}

/// Encofrado de referencia para NSCache (cuyo Value debe ser AnyObject): un CGImage es
/// inmutable una vez creado, por eso el box puede marcarse @unchecked Sendable sin riesgo
/// de data race (NSCache además serializa su acceso interno).
private final class CachedThumbnail: @unchecked Sendable {
    let image: CGImage
    init(_ image: CGImage) { self.image = image }
}
