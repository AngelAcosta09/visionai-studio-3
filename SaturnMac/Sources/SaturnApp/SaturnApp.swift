import AppKit
import SwiftUI

// Hito M3/M4 (§7): punto de entrada del ejecutable macOS — hospeda el Shell nativo (sidebar con
// las 9 secciones, barra superior, galería virtualizada NSCollectionView y visor nativo M4).
// Como ejecutable SPM sin bundle `.app` (hasta M8), el delegado fija política `.regular` y
// activa la ventana al arrancar para recibir barra de menús y foco de teclado.

@MainActor
final class SaturnAppDelegate: NSObject, NSApplicationDelegate {
    func applicationWillFinishLaunching(_ notification: Notification) {
        SaturnResources.registerBundledAssets()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        SaturnResources.registerBundledAssets()
        NSApp.setActivationPolicy(.regular)
        NSApp.activate()
    }
}

private struct ClearWindowContainerBackground: ViewModifier {
    func body(content: Content) -> some View {
        if #available(macOS 15.0, *) {
            content.containerBackground(.clear, for: .window)
        } else {
            content
        }
    }
}

/// En macOS 26 con `.hiddenTitleBar` la ventana SwiftUI puede quedar sin
/// `.fullScreenPrimary`: ⌃⌘F y el elemento de menú de pantalla completa dejan de
/// existir y la app solo ofrece mosaico (que deja estados colgados). Este enabler
/// AppKit asegura el comportamiento real en cuanto la vista entra en la ventana.
private struct FullScreenEnabler: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        DispatchQueue.main.async { Self.configure(view.window) }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        DispatchQueue.main.async { Self.configure(nsView.window) }
    }

    private static func configure(_ window: NSWindow?) {
        guard let window else { return }
        window.collectionBehavior.insert(.fullScreenPrimary)
    }
}

@main
struct SaturnMacApp: App {
    @NSApplicationDelegateAdaptor(SaturnAppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup("Saturn") {
            SaturnShell()
                .modifier(ClearWindowContainerBackground())
                .background(FullScreenEnabler())
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1320, height: 840)
        .commands {
            // «Abrir archivo en visor» (⌘O): el botón de la barra se quitó a petición del usuario;
            // la acción vive en el menú y SaturnShell la recibe por notificación.
            CommandGroup(replacing: .newItem) {
                Button("Abrir archivo en visor…") {
                    NotificationCenter.default.post(name: .saturnAbrirArchivoVisor, object: nil)
                }
                .keyboardShortcut("o", modifiers: .command)
            }
            // Respaldo explícito del atajo: si AppKit no reincorpora su elemento
            // estándar de pantalla completa, la ventana conserva una entrada propia.
            CommandGroup(after: .windowArrangement) {
                Button("Entrar en pantalla completa") {
                    NSApp.keyWindow?.toggleFullScreen(nil)
                }
                .keyboardShortcut("f", modifiers: [.control, .command])
            }
        }
    }
}
