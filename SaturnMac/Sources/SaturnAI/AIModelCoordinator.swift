import CoreML
import Foundation
import SaturnCore

// Hito M6 (§2.4 y §7): coordinador único de modelos CoreML + presión de memoria + ritmo térmico.
//
// Reglas obligatorias del contrato §2.4:
//  1. Solo UN modelo pesado CoreML cargado en memoria a la vez (libera el anterior antes de cargar).
//  2. En perfil Ligero (M1 8 GB): `MLModelConfiguration().computeUnits = .cpuAndNeuralEngine`
//     para no competir con Metal de la UI a 60/120 FPS (trampa §8.3).
//  3. Temporizador de descarga automática tras 20 s de inactividad.
//  4. Suscripción a `DispatchSource.makeMemoryPressureSource(eventMask: [.warning, .critical])`
//     que descarga inmediatamente modelos y avisa a los observadores (caché de miniaturas, etc.).
//  5. Control térmico cada lote de 16 imágenes vía `ThermalPacing.pacing(for:)`.

public actor AIModelCoordinator {
    public enum LoadedModel: String, Equatable, Sendable {
        case none
        case mobileFaceNet
        case mobileCLIP
        case realESRGAN
    }

    public enum ThermalBatchDecision: Equatable, Sendable {
        case proceed
        case paused(milliseconds: Int)
        /// Estado `.critical`: detener cola y mostrar aviso discreto «Enfriando Mac…» (§2.4).
        case haltForCooling(notice: String)
    }

    public let profile: HardwareProfile
    public let idleUnloadSeconds: TimeInterval

    private var currentKind: LoadedModel = .none
    private var currentModel: MLModel?
    private var idleTask: Task<Void, Never>?
    private var memoryPressureSource: DispatchSourceMemoryPressure?
    private var pressureCallbacks: [UUID: @Sendable () -> Void] = [:]
    private var unloadCount = 0

    /// Directorio por defecto donde el usuario coloca los `.mlmodelc` ligeros (§9).
    public nonisolated static var defaultModelsDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSHomeDirectory())
                .appendingPathComponent("Library/Application Support", isDirectory: true)
        return base.appendingPathComponent("Saturn/models", isDirectory: true)
    }

    public init(profile: HardwareProfile = .machine, idleUnloadSeconds: TimeInterval = 20) {
        self.profile = profile
        self.idleUnloadSeconds = max(1, idleUnloadSeconds)
    }

    /// Arranca el monitor de presión de memoria del sistema (§2.4 regla 4). Idempotente.
    public func startMemoryPressureMonitor() {
        guard memoryPressureSource == nil else { return }
        let source = DispatchSource.makeMemoryPressureSource(
            eventMask: [.warning, .critical],
            queue: DispatchQueue.global(qos: .utility))
        source.setEventHandler { [weak self] in
            Task { await self?.handleMemoryPressureEvent() }
        }
        source.resume()
        memoryPressureSource = source
    }

    public func stopMemoryPressureMonitor() {
        memoryPressureSource?.cancel()
        memoryPressureSource = nil
    }

    /// Registra un callback ligero (p.ej. vaciar `PhotoPredecoder` o caché RAM) para presión de memoria.
    @discardableResult
    public func registerMemoryPressureCallback(_ callback: @escaping @Sendable () -> Void) -> UUID {
        let id = UUID()
        pressureCallbacks[id] = callback
        return id
    }

    public func unregisterMemoryPressureCallback(_ id: UUID) {
        pressureCallbacks.removeValue(forKey: id)
    }

    /// Política de unidades de cómputo según perfil (§2.4 regla 2 y trampa §8.3).
    public nonisolated static func preferredComputeUnits(for profile: HardwareProfile) -> MLComputeUnits {
        profile.tier == .lightweight ? .cpuAndNeuralEngine : .all
    }

    public func loadedModelKind() -> LoadedModel {
        currentKind
    }

    public func totalUnloads() -> Int {
        unloadCount
    }

    /// Carga un modelo CoreML compilado (`.mlmodelc`), descargando SIEMPRE el anterior primero (§2.4).
    /// Si el archivo no existe en disco, devuelve `nil` sin lanzar para permitir degradación limpia a Vision.
    public func acquireModel(kind: LoadedModel, compiledURL: URL) throws -> MLModel? {
        guard kind != .none else {
            unloadCurrentModel()
            return nil
        }
        if currentKind == kind, let existing = currentModel {
            scheduleIdleUnload()
            return existing
        }

        // Regla 1 (§2.4): liberar SIEMPRE el modelo anterior antes de instanciar otro.
        unloadCurrentModel()

        guard FileManager.default.fileExists(atPath: compiledURL.path) else {
            return nil
        }

        let config = MLModelConfiguration()
        config.computeUnits = Self.preferredComputeUnits(for: profile)
        let loaded = try MLModel(contentsOf: compiledURL, configuration: config)
        currentModel = loaded
        currentKind = kind
        scheduleIdleUnload()
        return loaded
    }

    /// Variante `Sendable` para preparar el slot del modelo desde fuera del actor sin exponer `MLModel`.
    @discardableResult
    public func prepareModel(kind: LoadedModel, compiledURL: URL) throws -> Bool {
        return try acquireModel(kind: kind, compiledURL: compiledURL) != nil
    }

    /// Marca uso lógico de un slot (útil para tests y coordinación exclusiva sin `.mlmodelc` en disco).
    public func activateLogicalSlot(_ kind: LoadedModel) {
        if currentKind != .none && currentKind != kind {
            unloadCurrentModel()
        }
        currentKind = kind
        if kind != .none {
            scheduleIdleUnload()
        }
    }

    /// Libera inmediatamente cualquier modelo CoreML cargado (§2.4).
    public func unloadCurrentModel() {
        idleTask?.cancel()
        idleTask = nil
        if currentKind != .none || currentModel != nil {
            unloadCount += 1
        }
        currentModel = nil
        currentKind = .none
    }

    /// Invocado automáticamente por `DispatchSourceMemoryPressure` (y expuesto para tests).
    public func handleMemoryPressureEvent() {
        unloadCurrentModel()
        let callbacks = Array(pressureCallbacks.values)
        for cb in callbacks {
            cb()
        }
    }

    /// Regla 5 (§2.4): evalúa `ProcessInfo.thermalState` cada lote de 16 imágenes y aplica pausa/detención.
    public func checkThermalPacing(
        processedCount: Int,
        thermalState: ProcessInfo.ThermalState = ProcessInfo.processInfo.thermalState
    ) async -> ThermalBatchDecision {
        // Comprobación inmediata en estado crítico; en el resto cada bloque de 16 imágenes.
        if thermalState != .critical && processedCount > 0 && processedCount % 16 != 0 {
            return .proceed
        }
        switch ThermalPacing.pacing(for: thermalState) {
        case .normal:
            return .proceed
        case .pauseBetweenImages(let ms):
            try? await Task.sleep(nanoseconds: UInt64(ms) * 1_000_000)
            return .paused(milliseconds: ms)
        case .haltQueueAndNotify:
            unloadCurrentModel()
            return .haltForCooling(notice: "Enfriando Mac…")
        }
    }

    // MARK: Temporizador de inactividad (20 s, §2.4 regla 3)

    private func scheduleIdleUnload() {
        idleTask?.cancel()
        let delayNS = UInt64(idleUnloadSeconds * 1_000_000_000)
        idleTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: delayNS)
            guard !Task.isCancelled else { return }
            await self?.unloadCurrentModel()
        }
    }
}
