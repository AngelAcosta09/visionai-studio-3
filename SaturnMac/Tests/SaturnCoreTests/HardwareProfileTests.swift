import Foundation
import XCTest
import SaturnCore

// Aceptación M0 (§7): «detección de perfil `lightweight` con 8 GB» y techos de la tabla §2.2.
final class HardwareProfileTests: XCTestCase {

    // §2.2: RAM ≤ 8 GB → Ligero (techo ⌊1,8 GiB⌋ · 1 worker IA + 2 thumbs).
    func testLightweightForUpTo8GB() {
        for ramGB in [4, 7, 8] {
            let profile = HardwareProfile.detect(ramBytes: ramGB * (1 << 30))
            XCTAssertEqual(profile.tier, .lightweight, "RAM \(ramGB) GB")
            XCTAssertEqual(profile.detectedRAMBytes, ramGB * (1 << 30))
            XCTAssertEqual(profile.ramCeilingBytes, HardwareProfile.ceilingLightweightBytes)
            XCTAssertEqual(profile.aiWorkers, 1)
            XCTAssertEqual(profile.thumbnailWorkers, 2)
        }
    }

    // §2.2: 12–16 GB → Equilibrado (techo 3,5 GiB · 2 workers IA + 4 thumbs).
    // El hueco de la tabla (9–11 GB y 17–23 GB) se resuelve como Equilibrado.
    func testBalancedForMiddleRange() {
        for ramGB in [9, 10, 11, 12, 16, 20, 23] {
            let profile = HardwareProfile.detect(ramBytes: ramGB * (1 << 30))
            XCTAssertEqual(profile.tier, .balanced, "RAM \(ramGB) GB")
            XCTAssertEqual(profile.ramCeilingBytes, HardwareProfile.ceilingBalancedBytes)
            XCTAssertEqual(profile.aiWorkers, 2)
            XCTAssertEqual(profile.thumbnailWorkers, 4)
        }
    }

    // §2.2: ≥ 24 GB → Completo (techo 6,0 GiB · 3 workers IA + 6 thumbs).
    func testFullFor24GBAndAbove() {
        for ramGB in [24, 32, 48] {
            let profile = HardwareProfile.detect(ramBytes: ramGB * (1 << 30))
            XCTAssertEqual(profile.tier, .full, "RAM \(ramGB) GB")
            XCTAssertEqual(profile.ramCeilingBytes, HardwareProfile.ceilingFullBytes)
            XCTAssertEqual(profile.aiWorkers, 3)
            XCTAssertEqual(profile.thumbnailWorkers, 6)
        }
    }

    // Techos exactos de la tabla §2.2 en aritmética entera (mismo cálculo que el código).
    func testCeilingsMatchBlueprintTable() {
        XCTAssertEqual(HardwareProfile.ceilingLightweightBytes, (9 * (1 << 30)) / 5)   // ⌊1,8 GiB⌋
        XCTAssertEqual(HardwareProfile.ceilingBalancedBytes, (7 * (1 << 30)) / 2)       // 3,5 GiB
        XCTAssertEqual(HardwareProfile.ceilingFullBytes, 6 * (1 << 30))                 // 6,0 GiB
        XCTAssertEqual(HardwareProfile.remoteHybridCeilingBytes, 350 * (1 << 20))       // ≤ 350 MB (M7)
        // Rango de sanidad: Ligero entre 1,5 y 2 GiB.
        XCTAssertGreaterThan(HardwareProfile.ceilingLightweightBytes, (3 * (1 << 30)) / 2)
        XCTAssertLessThan(HardwareProfile.ceilingLightweightBytes, 2 * (1 << 30))
    }

    func testMachineProfileMatchesPhysicalMemory() {
        let physical = Int(ProcessInfo.processInfo.physicalMemory)
        XCTAssertEqual(HardwareProfile.machine.detectedRAMBytes, physical)
        XCTAssertEqual(
            HardwareProfile.machine.tier,
            HardwareProfile.detect(ramBytes: physical).tier
        )
    }

    // §2.4 regla 5: ritmo de trabajo según estado térmico.
    func testThermalPacingPolicy() {
        XCTAssertEqual(ThermalPacing.pacing(for: .nominal), .normal)
        XCTAssertEqual(ThermalPacing.pacing(for: .fair), .normal)
        XCTAssertEqual(ThermalPacing.pacing(for: .serious), .pauseBetweenImages(milliseconds: 150))
        XCTAssertEqual(ThermalPacing.pacing(for: .critical), .haltQueueAndNotify)
    }

    func testTierDisplayNames() {
        XCTAssertEqual(HardwareTier.lightweight.displayName, "Ligero")
        XCTAssertEqual(HardwareTier.balanced.displayName, "Equilibrado")
        XCTAssertEqual(HardwareTier.full.displayName, "Completo")
    }
}
