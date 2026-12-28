import Foundation
import SaturnCore

// Aceptación M0 (§7): «detección de perfil `lightweight` con 8 GB» y techos de la tabla §2.2.
enum HardwareProfileTests {

    // §2.2: RAM ≤ 8 GB → Ligero (techo ⌊1,8 GiB⌋ · 1 worker IA + 2 thumbs).
    static func testLightweightForUpTo8GB() throws {
        for ramGB in [4, 7, 8] {
            let profile = HardwareProfile.detect(ramBytes: ramGB * (1 << 30))
            try XCTAssertEqual(profile.tier, .lightweight, "RAM \(ramGB) GB")
            try XCTAssertEqual(profile.detectedRAMBytes, ramGB * (1 << 30))
            try XCTAssertEqual(profile.ramCeilingBytes, HardwareProfile.ceilingLightweightBytes)
            try XCTAssertEqual(profile.aiWorkers, 1)
            try XCTAssertEqual(profile.thumbnailWorkers, 2)
        }
    }

    // §2.2: 12–16 GB → Equilibrado (techo 3,5 GiB · 2 workers IA + 4 thumbs).
    // El hueco de la tabla (9–11 GB y 17–23 GB) se resuelve como Equilibrado.
    static func testBalancedForMiddleRange() throws {
        for ramGB in [9, 10, 11, 12, 16, 20, 23] {
            let profile = HardwareProfile.detect(ramBytes: ramGB * (1 << 30))
            try XCTAssertEqual(profile.tier, .balanced, "RAM \(ramGB) GB")
            try XCTAssertEqual(profile.ramCeilingBytes, HardwareProfile.ceilingBalancedBytes)
            try XCTAssertEqual(profile.aiWorkers, 2)
            try XCTAssertEqual(profile.thumbnailWorkers, 4)
        }
    }

    // §2.2: ≥ 24 GB → Completo (techo 6,0 GiB · 3 workers IA + 6 thumbs).
    static func testFullFor24GBAndAbove() throws {
        for ramGB in [24, 32, 48] {
            let profile = HardwareProfile.detect(ramBytes: ramGB * (1 << 30))
            try XCTAssertEqual(profile.tier, .full, "RAM \(ramGB) GB")
            try XCTAssertEqual(profile.ramCeilingBytes, HardwareProfile.ceilingFullBytes)
            try XCTAssertEqual(profile.aiWorkers, 3)
            try XCTAssertEqual(profile.thumbnailWorkers, 6)
        }
    }

    // Techos exactos de la tabla §2.2 en aritmética entera (mismo cálculo que el código).
    static func testCeilingsMatchBlueprintTable() throws {
        try XCTAssertEqual(HardwareProfile.ceilingLightweightBytes, (9 * (1 << 30)) / 5)   // ⌊1,8 GiB⌋
        try XCTAssertEqual(HardwareProfile.ceilingBalancedBytes, (7 * (1 << 30)) / 2)       // 3,5 GiB
        try XCTAssertEqual(HardwareProfile.ceilingFullBytes, 6 * (1 << 30))                 // 6,0 GiB
        try XCTAssertEqual(HardwareProfile.remoteHybridCeilingBytes, 350 * (1 << 20))       // ≤ 350 MB (M7)
        // Rango de sanidad: Ligero entre 1,5 y 2 GiB.
        try XCTAssertGreaterThan(HardwareProfile.ceilingLightweightBytes, (3 * (1 << 30)) / 2)
        try XCTAssertLessThan(HardwareProfile.ceilingLightweightBytes, 2 * (1 << 30))
    }

    static func testMachineProfileMatchesPhysicalMemory() throws {
        let physical = Int(ProcessInfo.processInfo.physicalMemory)
        try XCTAssertEqual(HardwareProfile.machine.detectedRAMBytes, physical)
        try XCTAssertEqual(
            HardwareProfile.machine.tier,
            HardwareProfile.detect(ramBytes: physical).tier
        )
    }

    // §2.4 regla 5: ritmo de trabajo según estado térmico.
    static func testThermalPacingPolicy() throws {
        try XCTAssertEqual(ThermalPacing.pacing(for: .nominal), .normal)
        try XCTAssertEqual(ThermalPacing.pacing(for: .fair), .normal)
        try XCTAssertEqual(ThermalPacing.pacing(for: .serious), .pauseBetweenImages(milliseconds: 150))
        try XCTAssertEqual(ThermalPacing.pacing(for: .critical), .haltQueueAndNotify)
    }

    static func testTierDisplayNames() throws {
        try XCTAssertEqual(HardwareTier.lightweight.displayName, "Ligero")
        try XCTAssertEqual(HardwareTier.balanced.displayName, "Equilibrado")
        try XCTAssertEqual(HardwareTier.full.displayName, "Completo")
    }
}


extension HardwareProfileTests {
    // Registro explícito para SaturnTestRunner: XCTest descubría los tests por
    // reflexión; el runner nativo los lista a mano. Propiedad computada (sin
    // almacenamiento global) => evita #MutableGlobalVariable bajo Swift 6.
    static var cases: [(String, () throws -> Void)] {
        [
    ("testLightweightForUpTo8GB", HardwareProfileTests.testLightweightForUpTo8GB),
    ("testBalancedForMiddleRange", HardwareProfileTests.testBalancedForMiddleRange),
    ("testFullFor24GBAndAbove", HardwareProfileTests.testFullFor24GBAndAbove),
    ("testCeilingsMatchBlueprintTable", HardwareProfileTests.testCeilingsMatchBlueprintTable),
    ("testMachineProfileMatchesPhysicalMemory", HardwareProfileTests.testMachineProfileMatchesPhysicalMemory),
    ("testThermalPacingPolicy", HardwareProfileTests.testThermalPacingPolicy),
    ("testTierDisplayNames", HardwareProfileTests.testTierDisplayNames),
        ]
    }
}
