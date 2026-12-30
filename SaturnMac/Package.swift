// swift-tools-version: 6.0
import PackageDescription

// Saturn para macOS — paquete SPM unificado (macOS 14+, Swift 6).
// Aceptación: `swift build && swift run SaturnTestRunner` (runner nativo sin XCTest).

let package = Package(
    name: "SaturnMac",
    platforms: [
        .macOS(.v14), // Target mínimo: macOS 14 Sonoma, arm64 (§1)
    ],
    products: [
        .executable(name: "SaturnApp", targets: ["SaturnApp"]),
        // Runner nativo de aceptación (§7) — sustituye a `swift test`.
        .executable(name: "SaturnTestRunner", targets: ["SaturnTestRunner"]),
    ],
    dependencies: [
        // Única dependencia externa permitida (§3): GRDB para SQLite/FTS5.
        .package(url: "https://github.com/groue/GRDB.swift.git", from: "7.12.1"),
    ],
    targets: [
        // Modelos Sendable, enums, HardwareProfile, GallerySourceMode y geometría pura (§3)
        .target(name: "SaturnCore"),
        // 5 Temas (claro/oscuro), tokens WCAG AA (§3)
        .target(name: "SaturnDesign"),
        // Hito M1 (§7): catálogo SQLite compatible 1:1 con Windows (GRDB + DDL §4).
        .target(
            name: "SaturnStorage",
            dependencies: [
                "SaturnCore",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
        // Hito M2 (§7): escáner incremental, bookmarks security-scoped y miniaturas/FSEvents.
        .target(
            name: "SaturnMedia",
            dependencies: [
                "SaturnCore",
                "SaturnStorage",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
        // Cliente HTTP/HTTPS nativo compatible con `saturn_server.py` (LAN / Tailscale).
        .target(
            name: "SaturnRemote",
            dependencies: ["SaturnCore"]
        ),
        // Ejecutable macOS: shell nativo, galería local/remota/combinada y ajustes de servidor.
        .executableTarget(
            name: "SaturnApp",
            dependencies: [
                "SaturnCore",
                "SaturnDesign",
                "SaturnStorage",
                "SaturnMedia",
                "SaturnRemote",
            ]
        ),
        // Aceptación de hitos (§7) SIN XCTest (compatible con CLT sin Xcode).
        // Uso: swift build && swift run SaturnTestRunner [filtro]
        .executableTarget(
            name: "SaturnTestRunner",
            dependencies: [
                "SaturnCore",
                "SaturnDesign",
                "SaturnStorage",
                "SaturnMedia",
                "SaturnRemote",
                .product(name: "GRDB", package: "grdb.swift"),
            ]
        ),
    ]
)
