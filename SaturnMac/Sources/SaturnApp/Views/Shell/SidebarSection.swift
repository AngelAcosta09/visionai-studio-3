import SwiftUI

// Hito M3 (§7): las 9 secciones de la sidebar nativa en su orden oficial (§2). Dato puro,
// sin AppKit: el orden y los rótulos forman parte de la aceptación del hito.

enum SidebarSection: String, CaseIterable, Identifiable, Hashable {
    case gallery
    case albums
    case people
    case duplicates
    case folders
    case enhanceAI
    case trash
    case report
    case settings

    var id: String { rawValue }

    /// Rótulo oficial de la sección (§2, orden de sidebar).
    var title: String {
        switch self {
        case .gallery: return "Galería"
        case .albums: return "Álbumes"
        case .people: return "Personas"
        case .duplicates: return "Duplicados"
        case .folders: return "Carpetas"
        case .enhanceAI: return "Mejorar IA"
        case .trash: return "Papelera"
        case .report: return "Informe"
        case .settings: return "Ajustes"
        }
    }

    /// SF Symbol de la fila (disponibles en macOS 13/14).
    var systemImage: String {
        switch self {
        case .gallery: return "photo.stack"
        case .albums: return "square.grid.2x2"
        case .people: return "person.2"
        case .duplicates: return "doc.on.doc"
        case .folders: return "folder"
        case .enhanceAI: return "sparkles"
        case .trash: return "trash"
        case .report: return "chart.bar"
        case .settings: return "gearshape"
        }
    }

    /// Pista para secciones que aún no tienen vista propia (§7 las asigna a hitos
    /// posteriores). Galería es la única sección activa en M3.
    var placeholderHint: String? {
        switch self {
        case .gallery: return nil
        case .settings:
            return "Los controles de apariencia ya viven en la barra superior; este panel llega con su hito."
        default:
            return "Esta sección llega en un hito posterior (§7)."
        }
    }
}
