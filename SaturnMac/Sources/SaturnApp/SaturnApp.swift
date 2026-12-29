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

@main
struct SaturnMacApp: App {
    @NSApplicationDelegateAdaptor(SaturnAppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup("Saturn") {
            SaturnShell()
                .modifier(ClearWindowContainerBackground())
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1320, height: 840)
    }
}
