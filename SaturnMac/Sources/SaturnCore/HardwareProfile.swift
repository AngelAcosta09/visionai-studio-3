import Foundation

// MARK: - Perfiles automáticos de ejecución (blueprint §2.2)
//
// Detección determinista y testeable: `detect(ramBytes:)` recibe la RAM inyectada,
// así los tests no dependen de la máquina real. El arranque usa `machine`,
// que envuelve `ProcessInfo.processInfo.physicalMemory`.

/// Nivel de ejecución según memoria unificada (tabla §2.2).
public enum HardwareTier: String, Sendable, CaseIterable, Hashable {
    /// M1 8 GB: techo ⌊1,8 GiB⌋ · 1 worker IA + 2 thumbs · Vision/CoreML por ANE.
    case lightweight
    /// 12–16 GB: techo 3,5 GiB · 2 workers IA + 4 thumbs.
    case balanced
    /// ≥ 24 GB (Pro/Max): techo 6,0 GiB · 3 workers IA + 6 thumbs.
    case full

    public var displayName: String {
        switch self {
        case .lightweight: return "Ligero"
        case .balanced: return "Equilibrado"
        case .full: return "Completo"
        }
    }
}

public struct HardwareProfile: Sendable, Equatable {
    public let tier: HardwareTier
    /// RAM unificada detectada al arrancar (bytes).
    public let detectedRAMBytes: Int
    /// Techo de RAM para tareas IA/pesadas (bytes), según tabla §2.2.
    public let ramCeilingBytes: Int
    /// Workers de IA concurrentes (0 = perfil Híbrido Remoto, se usará en M7).
    public let aiWorkers: Int
    /// Workers concurrentes de miniaturas (§2.4).
    public let thumbnailWorkers: Int

    public init(
        tier: HardwareTier,
        detectedRAMBytes: Int,
        ramCeilingBytes: Int,
        aiWorkers: Int,
        thumbnailWorkers: Int
    ) {
        self.tier = tier
        self.detectedRAMBytes = detectedRAMBytes
        self.ramCeilingBytes = ramCeilingBytes
        self.aiWorkers = aiWorkers
        self.thumbnailWorkers = thumbnailWorkers
    }

    // Techos exactos de la tabla §2.2, en aritmética entera (sin conversión flotante):
    public static let ceilingLightweightBytes = (9 * (1 << 30)) / 5   // ⌊1,8 GiB⌋ = 1_932_735_283
    public static let ceilingBalancedBytes = (7 * (1 << 30)) / 2      // 3,5 GiB  = 3_758_096_384
    public static let ceilingFullBytes = 6 * (1 << 30)                // 6,0 GiB  = 6_442_450_944

    /// Perfil Híbrido Remoto (§2.2): ≤ 350 MB locales y 0 workers de IA en el Mac;
    /// indexado, rostros y Mejora IA se delegan al Servidor Saturn del PC (M7).
    public static let remoteHybridCeilingBytes = 350 * (1 << 20)      // 350 MiB = 367_001_600

    /// Clasifica por RAM unificada. Tabla §2.2: ≤ 8 GB → Ligero; ≥ 24 GB → Completo.
    /// El hueco de la tabla (9–11 GB y 17–23 GB) se resuelve como Equilibrado,
    /// el perfil intermedio conservador.
    public static func detect(ramBytes: Int) -> HardwareProfile {
        let gib = Double(ramBytes) / Double(1 << 30)
        if gib <= 8.0 {
            return HardwareProfile(
                tier: .lightweight, detectedRAMBytes: ramBytes,
                ramCeilingBytes: ceilingLightweightBytes, aiWorkers: 1, thumbnailWorkers: 2)
        } else if gib < 24.0 {
            return HardwareProfile(
                tier: .balanced, detectedRAMBytes: ramBytes,
                ramCeilingBytes: ceilingBalancedBytes, aiWorkers: 2, thumbnailWorkers: 4)
        } else {
            return HardwareProfile(
                tier: .full, detectedRAMBytes: ramBytes,
                ramCeilingBytes: ceilingFullBytes, aiWorkers: 3, thumbnailWorkers: 6)
        }
    }

    /// Perfil de la máquina real (arranque). Los tests usan `detect(ramBytes:)`.
    public static var machine: HardwareProfile {
        detect(ramBytes: Int(ProcessInfo.processInfo.physicalMemory))
    }

    /// Techo de RAM expresado en GiB, para UI y ajustes.
    public var ramCeilingGiB: Double { Double(ramCeilingBytes) / Double(1 << 30) }
}

// MARK: - Ritmo térmico (blueprint §2.4, regla 5)

/// Política de trabajo según `ProcessInfo.processInfo.thermalState`.
public enum ThermalPacing: Sendable, Equatable {
    case normal
    /// Pausa entre imágenes cuando el Mac está `.serious` (150 ms por §2.4).
    case pauseBetweenImages(milliseconds: Int)
    /// Detener la cola y mostrar aviso discreto «Enfriando Mac…» (`.critical`).
    case haltQueueAndNotify

    public static func pacing(for thermalState: ProcessInfo.ThermalState) -> ThermalPacing {
        switch thermalState {
        case .nominal, .fair:
            return .normal
        case .serious:
            return .pauseBetweenImages(milliseconds: 150)
        case .critical:
            return .haltQueueAndNotify
        @unknown default:
            // ThermalState es un enum no congelado de Foundation: un estado futuro
            // desconocido se trata con la pausa conservadora, nunca como «normal».
            return .pauseBetweenImages(milliseconds: 150)
        }
    }
}
