// swift-tools-version: 6.0
import PackageDescription

// Saturn para macOS — paquete base del Hito M0 (blueprint §7).
//
// Nota de estructura (§3): el blueprint describe un workspace Xcode con
// `Packages/SaturnKit` + target ejecutable. Aquí todo vive en UN único paquete SPM
// para que la aceptación de cada hito sea un solo comando.
// Aceptación: `swift build && swift run SaturnTestRunner` (sin XCTest; ver SaturnTestRunner abajo).
// Los nombres de módulos son idénticos a §3 (SaturnCore, SaturnDesign, SaturnStorage, …);
// el proyecto Xcode se genera/adjunta en M8 (empaquetado). Motivo documentado en README.md.

let package = Package(
    name: "SaturnMac",
    platforms: [
        .macOS(.v14), // Target mínimo: macOS 14 Sonoma, arm64 (§1)
    ],
    products: [
        .executable(name: "SaturnApp", targets: ["SaturnApp"]),
        // Runner nativo de aceptación (§7) — sustituye a `swift test` (ver nota en targets).
        .executable(name: "SaturnTestRunner", targets: ["SaturnTestRunner"]),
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
        // Ejecutable macOS: @main App + menú nativo + M3–M8 (§3, SaturnApp/)
        .executableTarget(
            name: "SaturnApp",
            dependencies: [
                "SaturnCore", "SaturnDesign", "SaturnStorage", "SaturnMedia", "SaturnAI", "SaturnRemote",
                .product(name: "GRDB", package: "grdb.swift"),
            ],
            resources: [
                .copy("Resources"),
            ]
        ),
        // Hito M1 (§7): catálogo SQLite compatible 1:1 con Windows (GRDB + DDL §4).
        // La dependencia de GRDB usa `.product(name:package:)` explícita: el SPM del
        // CLT (Swift 6.3.2) no resuelve dependencias por string entre paquetes
        // ("GRDB" → error 'product not found'), bug reproducido con paquete mínimo.
        .target(
            name: "SaturnStorage",
            dependencies: [
                "SaturnCore",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
        // Hito M2/M4/M5 (§7): escáner incremental, bookmarks, miniaturas, vídeo y operaciones de carpetas.
        .target(
            name: "SaturnMedia",
            dependencies: [
                "SaturnCore",
                "SaturnStorage",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
        // Hito M6 (§7): motores IA perfil Ligero M1 8 GB (Vision + CoreML + Accelerate + CryptoKit).
        .target(
            name: "SaturnAI",
            dependencies: [
                "SaturnCore",
                "SaturnStorage",
                "SaturnMedia",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
        // Hito M7 (§6/§7): cliente HTTP nativo compatible con `saturn_server.py` (LAN/Tailscale RTX 5070 Ti).
        .target(
            name: "SaturnRemote",
            dependencies: ["SaturnCore"]
        ),
        // Aceptación de hitos (§7) SIN XCTest: las CLT del Mac (sin Xcode) no
        // incluyen XCTest ni Swift Testing ('no such module', verificado 28-dic-2026).
        // Mismas suites y mismos gates; descubrimiento explícito en Sources/SaturnTestRunner.
        // Uso: swift build && swift run SaturnTestRunner [filtro]
        .executableTarget(
            name: "SaturnTestRunner",
            dependencies: [
                "SaturnCore",
                "SaturnDesign",
                "SaturnStorage",
                "SaturnMedia",
                "SaturnAI",
                "SaturnRemote",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
    ]
)
