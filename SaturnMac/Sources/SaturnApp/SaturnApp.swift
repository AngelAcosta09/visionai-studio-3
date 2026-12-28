import SwiftUI

// Hito M3 (§7): punto de entrada del ejecutable macOS — hospeda el Shell nativo (sidebar con
// las 9 secciones, barra superior y galería virtualizada NSCollectionView). La demo M0 cumplió
// su función: los controles de apariencia/tema viven ahora en el selector de la barra superior,
// y las tarjetas de hardware/WCAG volverán cuando llegue su panel. Reglas §1 y trampas §8.

@main
struct SaturnMacApp: App {
    var body: some Scene {
        WindowGroup("Saturn") {
            SaturnShell()
        }
        .defaultSize(width: 1280, height: 820)
    }
}
