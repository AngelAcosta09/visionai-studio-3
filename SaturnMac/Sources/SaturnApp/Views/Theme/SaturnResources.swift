import AppKit
import CoreText
import Foundation

// Fase 1 paridad 1:1: registro nativo de las fuentes reales de Saturn Windows
// (`Pirata One`, `Space Grotesk`, `JetBrains Mono`) y textura `grain.jpg` empaquetadas
// en `Sources/SaturnApp/Resources/` (funciona tanto con `swift run` como en `Saturn.app`).

@MainActor
enum SaturnResources {
    private static var fontsRegistered = false
    private(set) static var grainImage: NSImage?
    private(set) static var pirataFontName: String?
    private(set) static var spaceGroteskFontName: String?
    private(set) static var jetBrainsMonoFontName: String?

    static var pirataFontAvailable: Bool { pirataFontName != nil }
    static var spaceGroteskAvailable: Bool { spaceGroteskFontName != nil }
    static var jetBrainsMonoAvailable: Bool { jetBrainsMonoFontName != nil }

    private static let fontFilenames = [
        "pirata-one-400.woff2",
        "space-grotesk-700.woff2",
        "space-grotesk-500.woff2",
        "jetbrains-mono-400.woff2",
        "jetbrains-mono-500.woff2",
    ]

    /// Localiza la carpeta `Resources` tanto en ejecución SPM (`Bundle.module`) como en `Saturn.app`.
    private static func resourcesDirectory() -> URL? {
        if let url = Bundle.module.url(forResource: "Resources", withExtension: nil) {
            return url
        }
        if let resURL = Bundle.main.resourceURL?.appendingPathComponent("Resources", isDirectory: true),
           FileManager.default.fileExists(atPath: resURL.path) {
            return resURL
        }
        return Bundle.module.resourceURL
    }

    static func registerBundledAssets() {
        guard !fontsRegistered else { return }
        fontsRegistered = true

        guard let dir = resourcesDirectory() else { return }
        for file in fontFilenames {
            let url = dir.appendingPathComponent(file)
            guard FileManager.default.fileExists(atPath: url.path) else { continue }
            var err: Unmanaged<CFError>?
            let ok = CTFontManagerRegisterFontsForURL(url as CFURL, .process, &err)
            if ok || err == nil {
                let psName = registeredPostScriptName(for: url)
                if file.hasPrefix("pirata-one"), pirataFontName == nil {
                    pirataFontName = psName ?? "Pirata One"
                } else if file.hasPrefix("space-grotesk"), spaceGroteskFontName == nil {
                    spaceGroteskFontName = psName ?? "Space Grotesk"
                } else if file.hasPrefix("jetbrains-mono"), jetBrainsMonoFontName == nil {
                    jetBrainsMonoFontName = psName ?? "JetBrains Mono"
                }
            }
        }

        let grainURL = dir.appendingPathComponent("grain.jpg")
        if FileManager.default.fileExists(atPath: grainURL.path) {
            grainImage = NSImage(contentsOf: grainURL)
        }
    }

    private static func registeredPostScriptName(for url: URL) -> String? {
        guard let descs = CTFontManagerCreateFontDescriptorsFromURL(url as CFURL) as? [CTFontDescriptor],
              let first = descs.first else { return nil }
        if let ps = CTFontDescriptorCopyAttribute(first, kCTFontNameAttribute) as? String, !ps.isEmpty {
            return ps
        }
        if let family = CTFontDescriptorCopyAttribute(first, kCTFontFamilyNameAttribute) as? String, !family.isEmpty {
            return family
        }
        return nil
    }
}
