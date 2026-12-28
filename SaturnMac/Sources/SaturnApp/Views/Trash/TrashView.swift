import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Hito M5 (§7): Papelera interna reversible (30 días), restauración individual o masiva
// y vaciado definitivo con confirmación explícita y opción separada de borrado en disco.

struct TrashView: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec

    private var palette: ThemePalette { spec.palette }

    @State private var selectedIds = Set<Int>()
    @State private var isConfirmEmptySheet = false
    @State private var alsoDeleteFromDisk = false

    var body: some View {
        VStack(spacing: 0) {
            headerBar
            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if store.trashedFiles.isEmpty {
                emptyTrashPlaceholder
            } else {
                ScrollView {
                    LazyVStack(spacing: 6) {
                        ForEach(store.trashedFiles) { file in
                            trashRow(file)
                        }
                    }
                    .padding(14)
                }
            }
        }
        .sheet(isPresented: $isConfirmEmptySheet) {
            confirmEmptyTrashSheet
        }
    }

    private var headerBar: some View {
        HStack(spacing: 10) {
            SaturnSectionTitle(
                title: "Papelera",
                subtitle: "\(store.trashedFiles.count) elemento(s) recuperables durante 30 días",
                spec: spec
            )

            Spacer()

            if !selectedIds.isEmpty {
                SaturnChipButton(title: "Restaurar (\(selectedIds.count))", systemImage: "arrow.uturn.backward", isActive: true, spec: spec, compact: true) {
                    store.restoreFromTrash(fileIds: Array(selectedIds))
                    selectedIds.removeAll()
                }
            }

            if !store.trashedFiles.isEmpty {
                SaturnChipButton(title: "Restaurar todo", isActive: false, spec: spec, compact: true) {
                    store.restoreFromTrash(fileIds: store.trashedFiles.map(\.id))
                    selectedIds.removeAll()
                }

                SaturnChipButton(title: "Vaciar papelera…", systemImage: "trash.slash", isActive: true, spec: spec, compact: true) {
                    alsoDeleteFromDisk = false
                    isConfirmEmptySheet = true
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private func trashRow(_ file: FileRow) -> some View {
        let isPicked = selectedIds.contains(file.id)
        let url = URL(fileURLWithPath: file.path)

        return HStack(spacing: 10) {
            Image(systemName: isPicked ? "checkmark.circle.fill" : "circle")
                .foregroundStyle(isPicked ? palette.acc1.color : palette.mu.color)
            AsyncFileThumbnailView(
                store: store,
                path: file.path,
                fallbackSymbol: file.isVideo == 1 ? "film" : "photo",
                spec: spec,
                cornerRadius: 6
            )
            .frame(width: 42, height: 42)
            VStack(alignment: .leading, spacing: 2) {
                Text(url.lastPathComponent)
                    .font(spec.bodyFont(size: 12, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                    .lineLimit(1)
                Text(file.path)
                    .font(spec.bodyFont(size: 10))
                    .foregroundStyle(palette.mu.color)
                    .lineLimit(1)
            }
            Spacer()
            SaturnChipButton(title: "Restaurar", isActive: false, spec: spec, compact: true) {
                store.restoreFromTrash(fileIds: [file.id])
                selectedIds.remove(file.id)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .saturnPanel(spec, radius: spec.innerCardRadius)
        .contentShape(Rectangle())
        .onTapGesture {
            if isPicked { selectedIds.remove(file.id) } else { selectedIds.insert(file.id) }
        }
    }

    private var emptyTrashPlaceholder: some View {
        VStack(spacing: 12) {
            Image(systemName: "trash")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text("La papelera está vacía")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)
            Text("Los elementos enviados a la papelera se conservan de forma reversible hasta que decidas restaurarlos o vaciarlos.")
                .font(.callout)
                .foregroundStyle(palette.mu.color)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 400)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
    }

    private var confirmEmptyTrashSheet: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .font(.system(size: 22))
                    .foregroundStyle(palette.acc2.color)
                Text("¿Vaciar la papelera definitivamente?")
                    .font(.headline)
            }

            Text("Se eliminarán \(store.trashedFiles.count) registro(s) del catálogo de forma irreversible.")
                .font(.callout)
                .foregroundStyle(.secondary)

            Toggle("Eliminar también los archivos originales del disco", isOn: $alsoDeleteFromDisk)
                .font(.callout)

            HStack {
                Spacer()
                Button("Cancelar") { isConfirmEmptySheet = false }
                Button("Vaciar definitivamente", role: .destructive) {
                    store.emptyTrashPermanently(deleteDiskFiles: alsoDeleteFromDisk)
                    selectedIds.removeAll()
                    isConfirmEmptySheet = false
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 420)
    }
}
