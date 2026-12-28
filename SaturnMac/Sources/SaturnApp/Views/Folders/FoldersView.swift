import AppKit
import SwiftUI
import UniformTypeIdentifiers
import SaturnCore
import SaturnDesign
import SaturnMedia
import SaturnStorage

// Hito M5 (§7): gestión de Carpetas vinculadas con operaciones REALES en disco + SQLite:
// vincular carpeta (Security-Scoped Bookmark + FSEvents), crear, renombrar, agrupar,
// mover con `Cmd+arrastre`, sacar a padre, enviar a papelera y mostrar en Finder.

struct FoldersView: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec
    var onOpenFilesInViewer: ([FileRow], Int) -> Void

    private var palette: ThemePalette { spec.palette }

    @State private var activeRootPath: String?
    @State private var currentFolderURL: URL?
    @State private var subfolders: [DiskFolderEntry] = []
    @State private var folderFiles: [FileRow] = []
    @State private var selectedFilePaths = Set<String>()
    @State private var dropTargetFolderPath: String?

    // Diálogos
    @State private var isCreatingFolder = false
    @State private var newFolderName = ""
    @State private var renamingFolder: DiskFolderEntry?
    @State private var renameFolderDraft = ""
    @State private var isGroupingSheet = false
    @State private var groupFolderName = ""

    private var canNavigateUp: Bool {
        guard let current = currentFolderURL?.standardizedFileURL,
              let rootPath = activeRootPath
        else { return false }
        return current.path != rootPath && current.path.hasPrefix(rootPath + "/")
    }

    var body: some View {
        HStack(spacing: 0) {
            linkedRootsPane
                .frame(width: 240)
            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(width: 1)
            folderContentPane
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .onAppear {
            if currentFolderURL == nil, let first = store.linkedFolders.first {
                selectRoot(first.path)
            }
        }
        .onChange(of: store.linkedFolders) { _, updated in
            if currentFolderURL == nil, let first = updated.first {
                selectRoot(first.path)
            }
        }
        .onChange(of: store.galleryFiles.count) { _, _ in
            reloadCurrentFolder()
        }
        .sheet(isPresented: $isCreatingFolder) {
            folderNameSheet(
                title: "Nueva carpeta en disco",
                placeholder: "Nombre de la carpeta",
                text: $newFolderName,
                confirm: "Crear"
            ) {
                if let parent = currentFolderURL {
                    store.createSubfolder(named: newFolderName, inside: parent) {
                        reloadCurrentFolder()
                    }
                }
                newFolderName = ""
                isCreatingFolder = false
            } onCancel: {
                newFolderName = ""
                isCreatingFolder = false
            }
        }
        .sheet(item: $renamingFolder) { folder in
            folderNameSheet(
                title: "Renombrar carpeta en disco",
                placeholder: "Nuevo nombre",
                text: $renameFolderDraft,
                confirm: "Renombrar"
            ) {
                store.renameFolder(at: folder.url, to: renameFolderDraft) { _ in
                    reloadCurrentFolder()
                }
                renamingFolder = nil
            } onCancel: {
                renamingFolder = nil
            }
        }
        .sheet(isPresented: $isGroupingSheet) {
            folderNameSheet(
                title: "Agrupar \(selectedFilePaths.count) elemento(s) en carpeta",
                placeholder: "Nombre de la nueva carpeta",
                text: $groupFolderName,
                confirm: "Agrupar"
            ) {
                if let parent = currentFolderURL {
                    let urls = selectedFilePaths.map { URL(fileURLWithPath: $0) }
                    store.groupItems(urls, intoNewFolderNamed: groupFolderName, inside: parent) {
                        selectedFilePaths.removeAll()
                        reloadCurrentFolder()
                    }
                }
                groupFolderName = ""
                isGroupingSheet = false
            } onCancel: {
                groupFolderName = ""
                isGroupingSheet = false
            }
        }
    }

    // MARK: - Panel izquierdo: carpetas vinculadas

    private var linkedRootsPane: some View {
        VStack(spacing: 0) {
            HStack {
                Label("Vinculadas", systemImage: "folder.badge.gearshape")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                Spacer()
                Button(action: pickAndLinkFolder) {
                    Image(systemName: "plus")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .frame(width: 24, height: 24)
                        .background(Circle().fill(palette.acc1.color))
                }
                .buttonStyle(.plain)
                .help("Vincular carpeta del Mac")
            }
            .padding(12)

            if store.fsEventsActive || store.isScanning {
                HStack(spacing: 6) {
                    Image(systemName: store.isScanning ? "arrow.triangle.2.circlepath" : "bolt.horizontal.circle.fill")
                        .font(.system(size: 11))
                        .foregroundStyle(palette.acc1.color)
                    Text(store.isScanning ? "Escaneando cambios…" : "FSEvents activo")
                        .font(.system(size: 11))
                        .foregroundStyle(palette.mu.color)
                    Spacer()
                }
                .padding(.horizontal, 12)
                .padding(.bottom, 8)
            }

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if store.linkedFolders.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "folder.badge.plus")
                        .font(.system(size: 28, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text("Sin carpetas vinculadas")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.tx.color)
                    Button("Vincular carpeta…") { pickAndLinkFolder() }
                        .buttonStyle(.plain)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.acc1.color))
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .padding(12)
            } else {
                ScrollView {
                    VStack(spacing: 4) {
                        ForEach(store.linkedFolders) { linked in
                            let isActive = activeRootPath == linked.path
                            HStack(spacing: 8) {
                                Image(systemName: "folder.fill")
                                    .foregroundStyle(isActive ? palette.acc1.color : palette.mu.color)
                                Text(URL(fileURLWithPath: linked.path).lastPathComponent)
                                    .font(.system(size: 12, weight: isActive ? .semibold : .regular))
                                    .foregroundStyle(palette.tx.color)
                                    .lineLimit(1)
                                Spacer()
                                Menu {
                                    Button("Re-escanear ahora") {
                                        store.scanFolderInBackground(path: linked.path)
                                    }
                                    Button("Mostrar en Finder") {
                                        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: linked.path)])
                                    }
                                    Divider()
                                    Button("Desvincular", role: .destructive) {
                                        store.unlinkFolder(path: linked.path)
                                        if activeRootPath == linked.path {
                                            activeRootPath = nil
                                            currentFolderURL = nil
                                            subfolders = []
                                            folderFiles = []
                                        }
                                    }
                                } label: {
                                    Image(systemName: "ellipsis")
                                        .font(.system(size: 11))
                                        .foregroundStyle(palette.mu.color)
                                }
                                .menuStyle(.borderlessButton)
                                .fixedSize()
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 7)
                            .background(
                                RoundedRectangle(cornerRadius: 8)
                                    .fill(isActive ? palette.acc1.color.opacity(0.18) : Color.clear)
                            )
                            .contentShape(Rectangle())
                            .onTapGesture {
                                selectRoot(linked.path)
                            }
                        }
                    }
                    .padding(8)
                }
            }
        }
    }

    // MARK: - Panel derecho: explorador real en disco + SQLite

    private var folderContentPane: some View {
        VStack(spacing: 0) {
            if let current = currentFolderURL {
                HStack(spacing: 8) {
                    if canNavigateUp {
                        Button(action: navigateUp) {
                            Image(systemName: "chevron.left")
                                .font(.system(size: 12, weight: .semibold))
                                .foregroundStyle(palette.tx.color)
                                .padding(6)
                                .background(Circle().fill(palette.mu.color.opacity(0.16)))
                        }
                        .buttonStyle(.plain)
                        .help("Subir a carpeta padre")
                    }

                    VStack(alignment: .leading, spacing: 1) {
                        Text(current.lastPathComponent)
                            .font(.headline)
                            .foregroundStyle(palette.tx.color)
                        Text(current.path)
                            .font(.system(size: 10))
                            .foregroundStyle(palette.mu.color)
                            .lineLimit(1)
                    }

                    Spacer()

                    Button(action: { isCreatingFolder = true }) {
                        Label("Nueva carpeta", systemImage: "folder.badge.plus")
                            .font(.system(size: 12, weight: .medium))
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.tx.color)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 5)
                    .background(Capsule().fill(palette.mu.color.opacity(0.16)))

                    Button(action: {
                        groupFolderName = ""
                        isGroupingSheet = true
                    }) {
                        Label("Agrupar", systemImage: "rectangle.stack.badge.plus")
                            .font(.system(size: 12, weight: .medium))
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(palette.tx.color)
                    .padding(.horizontal, 9)
                    .padding(.vertical, 5)
                    .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                    .disabled(selectedFilePaths.isEmpty)

                    if canNavigateUp, !selectedFilePaths.isEmpty {
                        Button(action: liftSelectedToParent) {
                            Label("Sacar a padre", systemImage: "arrow.up.to.line")
                                .font(.system(size: 12, weight: .medium))
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 9)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                    }

                    Button(action: {
                        NSWorkspace.shared.activateFileViewerSelecting([current])
                    }) {
                        Image(systemName: "arrow.up.right.square")
                            .font(.system(size: 13))
                            .foregroundStyle(palette.tx.color)
                    }
                    .buttonStyle(.plain)
                    .help("Mostrar carpeta en Finder")
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)

                HStack(spacing: 6) {
                    Image(systemName: "command")
                        .font(.system(size: 10))
                        .foregroundStyle(palette.acc1.color)
                    Text("Mantén Cmd al arrastrar un archivo sobre una subcarpeta para moverlo en disco y catálogo.")
                        .font(.system(size: 11))
                        .foregroundStyle(palette.mu.color)
                    Spacer()
                }
                .padding(.horizontal, 14)
                .padding(.bottom, 6)

                Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        if !subfolders.isEmpty {
                            Text("Subcarpetas (\(subfolders.count))")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(palette.mu.color)
                            LazyVGrid(columns: [GridItem(.adaptive(minimum: 180, maximum: 240), spacing: 10)], spacing: 10) {
                                ForEach(subfolders) { sub in
                                    subfolderCard(sub)
                                }
                            }
                        }

                        Text("Archivos (\(folderFiles.count))")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(palette.mu.color)

                        if folderFiles.isEmpty {
                            Text("Sin archivos indexados directamente en esta carpeta.")
                                .font(.callout)
                                .foregroundStyle(palette.mu.color)
                        } else {
                            LazyVStack(spacing: 6) {
                                ForEach(Array(folderFiles.enumerated()), id: \.element.id) { idx, file in
                                    folderFileRow(file: file, index: idx)
                                }
                            }
                        }
                    }
                    .padding(14)
                }
            } else {
                VStack(spacing: 12) {
                    Image(systemName: "folder")
                        .font(.system(size: 40, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text("Vincula una carpeta para gestionar tus archivos en disco")
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(palette.tx.color)
                    Text("Crear, renombrar, agrupar, mover con Cmd+arrastre y sacar a padre se reflejan inmediatamente en Finder y catalog.db.")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 420)
                    Button("Vincular carpeta…") { pickAndLinkFolder() }
                        .buttonStyle(.plain)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 8)
                        .background(Capsule().fill(palette.acc1.color))
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .padding(24)
            }
        }
    }

    private func subfolderCard(_ sub: DiskFolderEntry) -> some View {
        let isDropTarget = dropTargetFolderPath == sub.path
        return HStack(spacing: 8) {
            Image(systemName: "folder.fill")
                .font(.system(size: 18))
                .foregroundStyle(palette.acc1.color)
            Text(sub.name)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(palette.tx.color)
                .lineLimit(1)
            Spacer()
            Menu {
                Button("Renombrar…") {
                    renameFolderDraft = sub.name
                    renamingFolder = sub
                }
                if canNavigateUp {
                    Button("Sacar a padre") {
                        let rootURL = activeRootPath.map { URL(fileURLWithPath: $0) }
                        store.liftToParent(itemURL: sub.url, stopAtRoot: rootURL) {
                            reloadCurrentFolder()
                        }
                    }
                }
                Button("Mostrar en Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([sub.url])
                }
            } label: {
                Image(systemName: "ellipsis.circle")
                    .font(.system(size: 14))
                    .foregroundStyle(palette.mu.color)
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
        }
        .padding(10)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(isDropTarget ? palette.acc1.color.opacity(0.24) : palette.mu.color.opacity(0.1))
                .overlay(
                    RoundedRectangle(cornerRadius: 10)
                        .stroke(isDropTarget ? palette.acc1.color : palette.mu.color.opacity(0.22), lineWidth: isDropTarget ? 2 : 1)
                )
        )
        .contentShape(Rectangle())
        .onTapGesture {
            currentFolderURL = sub.url
            selectedFilePaths.removeAll()
            reloadCurrentFolder()
        }
        // Drag & Drop con `Cmd+arrastre` (§7 M5): mueve el archivo/carpeta en disco + catalog.db.
        .onDrop(of: [UTType.plainText], isTargeted: Binding(
            get: { dropTargetFolderPath == sub.path },
            set: { targeted in dropTargetFolderPath = targeted ? sub.path : nil }
        )) { providers in
            handleDrop(providers: providers, into: sub.url)
        }
    }

    private func folderFileRow(file: FileRow, index: Int) -> some View {
        let isSelected = selectedFilePaths.contains(file.path)
        let url = URL(fileURLWithPath: file.path)

        return HStack(spacing: 10) {
            Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                .font(.system(size: 13))
                .foregroundStyle(isSelected ? palette.acc1.color : palette.mu.color)
            AsyncFileThumbnailView(
                store: store,
                path: file.path,
                fallbackSymbol: file.isVideo == 1 ? "film" : "photo",
                spec: spec,
                cornerRadius: 6
            )
            .frame(width: 40, height: 40)
            Text(url.lastPathComponent)
                .font(spec.bodyFont(size: 12, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .lineLimit(1)
            Spacer()
            if canNavigateUp {
                Button("Sacar a padre") {
                    let rootURL = activeRootPath.map { URL(fileURLWithPath: $0) }
                    store.liftToParent(itemURL: url, stopAtRoot: rootURL) {
                        reloadCurrentFolder()
                    }
                }
                .buttonStyle(.plain)
                .font(.system(size: 11))
                .foregroundStyle(palette.mu.color)
            }
            Button(action: { store.moveToTrash(fileIds: [file.id]) }) {
                Image(systemName: "trash")
                    .font(.system(size: 12))
                    .foregroundStyle(palette.mu.color)
            }
            .buttonStyle(.plain)
            .help("Mover a papelera (Cmd+Z)")
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .background(
            RoundedRectangle(cornerRadius: 8)
                .fill(isSelected ? palette.acc1.color.opacity(0.16) : palette.mu.color.opacity(0.06))
        )
        .contentShape(Rectangle())
        .onTapGesture {
            if isSelected { selectedFilePaths.remove(file.path) } else { selectedFilePaths.insert(file.path) }
        }
        .onTapGesture(count: 2) {
            onOpenFilesInViewer(folderFiles, index)
        }
        .onDrag {
            NSItemProvider(object: file.path as NSString)
        }
    }

    private func folderNameSheet(
        title: String,
        placeholder: String,
        text: Binding<String>,
        confirm: String,
        onConfirm: @escaping () -> Void,
        onCancel: @escaping () -> Void
    ) -> some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(title).font(.headline)
            TextField(placeholder, text: text)
                .textFieldStyle(.roundedBorder)
                .onSubmit {
                    if !text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        onConfirm()
                    }
                }
            HStack {
                Spacer()
                Button("Cancelar", action: onCancel)
                Button(confirm, action: onConfirm)
                    .disabled(text.wrappedValue.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .keyboardShortcut(.defaultAction)
            }
        }
        .padding(18)
        .frame(width: 360)
    }

    // MARK: - Acciones

    private func pickAndLinkFolder() {
        let panel = NSOpenPanel()
        panel.title = "Vincular carpeta de fotos/vídeos"
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        store.linkFolder(url: url)
        selectRoot(url.standardizedFileURL.path)
    }

    private func selectRoot(_ path: String) {
        activeRootPath = path
        currentFolderURL = URL(fileURLWithPath: path)
        selectedFilePaths.removeAll()
        reloadCurrentFolder()
    }

    private func navigateUp() {
        guard canNavigateUp, let current = currentFolderURL else { return }
        currentFolderURL = current.deletingLastPathComponent()
        selectedFilePaths.removeAll()
        reloadCurrentFolder()
    }

    private func liftSelectedToParent() {
        let rootURL = activeRootPath.map { URL(fileURLWithPath: $0) }
        for path in selectedFilePaths {
            store.liftToParent(itemURL: URL(fileURLWithPath: path), stopAtRoot: rootURL) {
                reloadCurrentFolder()
            }
        }
        selectedFilePaths.removeAll()
    }

    private func handleDrop(providers: [NSItemProvider], into targetFolder: URL) -> Bool {
        // §7 M5: mover exige `Cmd+arrastre` para evitar movimientos accidentales en disco.
        guard NSEvent.modifierFlags.contains(.command) else {
            store.showToast("Mantén pulsada la tecla Cmd mientras arrastras para mover en disco")
            return false
        }
        var accepted = false
        for provider in providers {
            if provider.canLoadObject(ofClass: NSString.self) {
                accepted = true
                _ = provider.loadObject(ofClass: NSString.self) { object, _ in
                    guard let path = object as? String else { return }
                    let srcURL = URL(fileURLWithPath: path)
                    Task { @MainActor in
                        store.moveItems([srcURL], into: targetFolder) {
                            selectedFilePaths.remove(path)
                            reloadCurrentFolder()
                        }
                    }
                }
            }
        }
        return accepted
    }

    private func reloadCurrentFolder() {
        guard let url = currentFolderURL else { return }
        Task {
            let result = await store.fetchFolderContents(folderURL: url)
            subfolders = result.subfolders
            folderFiles = result.files
        }
    }
}
