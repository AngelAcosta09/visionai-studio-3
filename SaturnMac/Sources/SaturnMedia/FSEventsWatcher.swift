import Foundation
import CoreServices   // FSEventStream* (§7 M2: «vigilar cambios en disco con FSEvents», sin polling)

// Hito M2 (§7): vigilancia de carpetas vinculadas con FSEvents NATIVO.
//
// Sin polling (§7 M2 literal y trampa recurrente en LLMs): no hay Timer ni comparación
// periódica de directorios — el daemon de FSEvents entrega los cambios push-style.
//
// Coalescing (evitar tormenta de eventos al importar 10k fotos):
//   - `latency`: FSEvents ya agrupa eventos dentro de esta ventana.
//   - Ventana interna `coalesceWindow`: los paths se acumulan en un Set y se entregan
//     JUNTOS tras `coalesceWindow` segundos de inactividad (DispatchWorkItem resettable).
//
// Threading: TODO el estado mutable vive en la serial queue del watcher (callback y flush
// corren ahí) — sin locks. El handler se invoca en esa cola de fondo; la UI debe saltar a
// su propio contexto (trampa §8.5: nunca tocar main desde aquí).

/// Cambio reportado por FSEvents para UNA ruta.
public struct FSEventChange: Sendable, Equatable {
    public enum Kind: Sendable {
        case created
        case removed
        case renamed
        case modified
        /// Bandera desconocida o mezcla (p.ej. ItemIsDir sin flags de cambio concreto).
        case other
    }

    public let path: String
    public let kind: Kind
    public let isDirectory: Bool

    public init(path: String, kind: Kind, isDirectory: Bool) {
        self.path = path; self.kind = kind; self.isDirectory = isDirectory
    }
}

/// Watcher de FSEvents sobre un conjunto de raíces (normalmente las carpetas vinculadas).
///
/// Uso típico (desde contexto en segundo plano, §8.5):
/// ```swift
/// let watcher = try FSEventsWatcher(paths: linkedFolderURLs) { changes in
///     // background queue: disparar re-escaneo incremental de MediaScanner
/// }
/// try watcher.start()
/// ```
public final class FSEventsWatcher: @unchecked Sendable {
    /// Recibe los cambios coalescidos. Se invoca en la serial queue del watcher (nunca en main).
    public typealias ChangeHandler = @Sendable ([FSEventChange]) -> Void

    /// Latencia de FSEvents (segundos): ventana con la que el sistema agrupa ráfagas.
    public static let defaultLatency: CFTimeInterval = 0.25
    /// Ventana interna de coalescing: tras este silencio se entrega el lote acumulado.
    public static let defaultCoalesceWindow: TimeInterval = 0.75

    private let box: WatcherBox

    public var pathsBeingWatched: [String] { box.paths }

    /// - Parameters:
    ///   - paths: raíces a vigilar (se estandarizan; duplicados colapsados).
    ///   - latency / coalesceWindow: ver constantes por defecto.
    ///   - handler: recibe lotes coalescidos en la queue de fondo.
    public init(
        paths: [URL],
        latency: CFTimeInterval = FSEventsWatcher.defaultLatency,
        coalesceWindow: TimeInterval = FSEventsWatcher.defaultCoalesceWindow,
        handler: @escaping ChangeHandler
    ) {
        let normalized: [String] = Array(Set(paths.map { $0.standardizedFileURL.path })).sorted()
        box = WatcherBox(paths: normalized, latency: latency, coalesceWindow: coalesceWindow, handler: handler)
    }

    deinit {
        box.stop()
    }

    /// Crea el stream de forma síncrona dentro del watcher; lanza si las raíces son inservibles.
    /// Idempotente: llamar dos veces no duplica la observación.
    public func start() throws {
        try box.start()
    }

    /// Para el stream de forma segura (puede llamarse desde cualquier hilo; se serializa).
    public func stop() {
        box.stop()
    }
}

public enum FSEventsWatcherError: Error, CustomStringConvertible {
    case emptyPaths
    case streamCreationFailed

    public var description: String {
        switch self {
        case .emptyPaths: return "FSEventsWatcher: no hay rutas que vigilar."
        case .streamCreationFailed: return "FSEventStreamCreate devolvió nil (raíces inservibles)."
        }
    }
}

// MARK: - Núcleo (toda la mutabilidad vive aquí, confinada a `queue`)

private final class WatcherBox {
    let paths: [String]
    private let latency: CFTimeInterval
    private let coalesceWindow: TimeInterval
    private let handler: FSEventsWatcher.ChangeHandler

    /// Serial queue: callbacks de FSEvents y flushes corren aquí ⇒ estado sin locks.
    private let queue = DispatchQueue(label: "com.saturn.media.fsevents", qos: .utility)

    /// Marca nuestra propia queue: permite reentrar SIN deadlock si el handler (que corre EN
    /// esta queue) suelta la última referencia al watcher y dispara deinit → stop().
    private let queueKey = DispatchSpecificKey<Bool>()

    /// Ejecuta `body` en la serial queue; si ya estamos dentro, en línea (anti-deadlock).
    private func onQueue<T>(_ body: () -> T) -> T {
        if DispatchQueue.getSpecific(key: queueKey) == true { return body() }
        return queue.sync(execute: body)
    }

    // Estado mutable — solo tocado dentro de `queue`:
    private var streamRef: FSEventStreamRef?
    private var pendingChanges: [String: PendingChange] = [:]
    private var flushWork: DispatchWorkItem?

    init(paths: [String], latency: CFTimeInterval, coalesceWindow: TimeInterval,
         handler: @escaping FSEventsWatcher.ChangeHandler) {
        self.paths = paths
        self.latency = latency
        self.coalesceWindow = coalesceWindow
        self.handler = handler
        queue.setSpecific(key: queueKey, value: true)
    }

    func start() throws {
        guard !paths.isEmpty else { throw FSEventsWatcherError.emptyPaths }
        // La creación ocurre DENTRO de la queue serial y de forma síncrona: el stream nace
        // antes de que start() regrese (throws honesto) y sin ventana de carrera con stop().
        // GCD no tiene `sync` que propague throws ⇒ el error se captura en un out-param.
        var failure: Error?
        onQueue {
            guard streamRef == nil, failure == nil else { return }   // idempotente
            // El contexto C apunta a esta box; su vida la garantiza el watcher (deinit → stop,
            // que drena la queue: ningún callback verá un puntero colgante).
            var context = FSEventStreamContext(
                version: 0,
                info: Unmanaged.passUnretained(self).toOpaque(),
                retain: nil, release: nil, copyDescription: nil)
            guard let stream = FSEventStreamCreate(
                kCFAllocatorDefault,
                Self.makeCallback(),
                &context,
                paths as CFArray,
                // Build 16 (Swift 6.3, SDK macOS 28): estas constantes se importan como enteros
                // desnudos, no como sus tipos FSEvents — conversión explícita al tipo del parámetro.
                FSEventStreamEventId(kFSEventStreamEventIdSinceNow),
                latency,
                // UseCFTypes: paths entran como CFArray de NSString. FileEvents: reporta cada
                // archivo y no solo cambios a nivel de directorio — sin él el watcher nunca ve
                // los archivos (síntoma del test FSEvents, build 19). La sonda /tmp/probe_flags.swift
                // confirmó que `|` entre constantes compila (ambos son UInt32 desnudos).
                FSEventStreamCreateFlags(kFSEventStreamCreateFlagUseCFTypes | kFSEventStreamCreateFlagFileEvents)
            ) else {
                failure = FSEventsWatcherError.streamCreationFailed
                return
            }
            FSEventStreamSetDispatchQueue(stream, queue)
            FSEventStreamStart(stream)
            streamRef = stream
        }
        if let failure { throw failure }
    }

    func stop() {
        onQueue {
            guard let stream = streamRef else { return }
            FSEventStreamStop(stream)
            FSEventStreamInvalidate(stream)   // garantiza: ningún callback después de este punto
            FSEventStreamRelease(stream)
            streamRef = nil
            flushWork?.cancel()
            flushWork = nil
            pendingChanges.removeAll()
        }
    }

    /// true si el stream está vivo (lo consulta la UI tras `start()` para diagnosticar).
    var isRunning: Bool {
        onQueue { streamRef != nil }
    }

    // MARK: Callback C → acumulación coalescida

    /// Fábrica del callback C: closure SIN capturas ⇒ convertible a @convention(c). Se invoca
    /// como valor local en `start()` para no dejar un static con tipo no-Sendable (Swift 6).
    private static func makeCallback() -> FSEventStreamCallback {
        { _, info, numEvents, eventPaths, eventFlags, _ in
            guard let info else { return }
            let box = Unmanaged<WatcherBox>.fromOpaque(info).takeUnretainedValue()
            box.accept(numEvents: numEvents, eventPaths: eventPaths, eventFlags: eventFlags)
        }
    }

    /// Se invoca en la queue serial (FSEventStreamSetDispatchQueue): sin locks.
    private func accept(numEvents: Int, eventPaths: UnsafeMutableRawPointer?,
                        eventFlags: UnsafePointer<FSEventStreamEventFlags>?) {
        guard let eventPaths else { return }
        // Con kFSEventStreamCreateFlagUseCFTypes, `eventPaths` es un CFArray de NSString.
        let cfPaths = unsafeBitCast(eventPaths, to: CFArray.self)
        guard let stringPaths = cfPaths as? [String] else { return }

        for (index, path) in stringPaths.enumerated() {
            var kind = FSEventChange.Kind.other
            var isDir = false
            if let flagsPtr = eventFlags, index < numEvents {
                let raw = flagsPtr[index]
                // Banderas de ítem (FSEvents.h): por ruta se conserva la más informativa.
                // Build 16: se importan como `Int`; raw es FSEventStreamEventFlags(UInt32) — convertir.
                if raw & FSEventStreamEventFlags(kFSEventStreamEventFlagItemCreated) != 0 { kind = .created }
                else if raw & FSEventStreamEventFlags(kFSEventStreamEventFlagItemRemoved) != 0 { kind = .removed }
                else if raw & FSEventStreamEventFlags(kFSEventStreamEventFlagItemRenamed) != 0 { kind = .renamed }
                else if raw & FSEventStreamEventFlags(kFSEventStreamEventFlagItemModified) != 0 { kind = .modified }
                isDir = (raw & FSEventStreamEventFlags(kFSEventStreamEventFlagItemIsDir)) != 0
            }
            var entry = pendingChanges[path] ?? PendingChange()
            if Self.rank(of: kind) > Self.rank(of: entry.kind) { entry.kind = kind }
            entry.isDirectory = entry.isDirectory || isDir
            pendingChanges[path] = entry
        }

        // Reset de la ventana: se entrega el lote completo tras `coalesceWindow` de silencio.
        flushWork?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.flush() }
        flushWork = work
        queue.asyncAfter(deadline: .now() + coalesceWindow, execute: work)
    }

    /// Prioridad de bandera para fusionar eventos repetidos de la misma ruta.
    private static func rank(of kind: FSEventChange.Kind) -> Int {
        switch kind {
        case .created: return 3
        case .removed: return 2
        case .renamed: return 1
        case .modified: return 0
        case .other: return -1
        }
    }

    private func flush() {
        guard !pendingChanges.isEmpty else { return }
        let changes = pendingChanges.map { path, entry in
            FSEventChange(path: path, kind: entry.kind, isDirectory: entry.isDirectory)
        }.sorted { $0.path < $1.path }
        pendingChanges.removeAll()
        flushWork = nil
        handler(changes)
    }
}

/// Estado de coalescing por ruta (tipo interno; no forma API pública).
private struct PendingChange {
    var kind: FSEventChange.Kind = .other
    var isDirectory: Bool = false
}
