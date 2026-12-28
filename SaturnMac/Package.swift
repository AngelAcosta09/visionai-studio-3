// swift-tools-version: 6.0
import PackageDescription

// Saturn para macOS — paquete base del Hito M0 (blueprint §7).
//
// Nota de estructura (§3): el blueprint describe un workspace Xcode con
// `Packages/SaturnKit` + target ejecutable. Aquí todo vive en UN único paquete SPM
// para que la aceptación de cada hito sea un solo comando (`swift build && swift test`).
// Los nombres de módulos son idénticos a §3 (SaturnCore, SaturnDesign, SaturnStorage, …);
// el proyecto Xcode se genera/adjunta en M8 (empaquetado). Motivo documentado en README.md.

let package = Package(
    name: "SaturnMac",
    platforms: [
        .macOS(.v14), // Target mínimo: macOS 14 Sonoma, arm64 (§1)
    ],
    products: [
        .executable(name: "SaturnApp", targets: ["SaturnApp"]),
    ],
    dependencies: [
        // Única dependencia externa permitida (§3): GRDB para SQLite/FTS5.
        // Se declara desde M0 pero se enlaza a partir de M1 (SaturnStorage).
        .package(url: "https://github.com/groue/GRDB.swift.git", from: "7.12.1"),
    ],
    targets: [
        // Modelos Sendable, enums, HardwareProfile, Settings (§3)
        .target(name: "SaturnCore"),
        // 5 Temas (claro/oscuro), tokens WCAG AA, modificadores SwiftUI/AppKit (§3)
        .target(name: "SaturnDesign"),
        // Ejecutable macOS: @main App + menú nativo (§3, SaturnApp/)
        .executableTarget(
            name: "SaturnApp",
            dependencies: ["SaturnCore", "SaturnDesign"]
        ),
        .testTarget(name: "SaturnCoreTests", dependencies: ["SaturnCore"]),
        .testTarget(name: "SaturnDesignTests", dependencies: ["SaturnDesign"]),
    ]
)
