import AppKit
import SwiftUI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Hito M5 (§7): vista de Personas con índice virtualizado, detalle interno, renombrado
// reversible (`Cmd+Z`), fusión con buscador, selección de portada, acciones «No pertenece» /
// «No es persona» y filtro «Solo estas personas…».

struct PeopleView: View {
    @ObservedObject var store: CatalogStore
    let palette: ThemePalette
    var onOpenFilesInViewer: ([FileRow], Int) -> Void

    @State private var searchQuery = ""
    @State private var selectedPerson: PersonSummaryRow?
    @State private var personFaces: [PersonFaceEntry] = []

    // Modo filtro «Solo estas personas…» (§7 M5)
    @State private var isOnlyFilterMode = false
    @State private var onlyFilterPersonIds = Set<Int>()
    @State private var onlyFilterResults: [FileRow]?

    // Diálogos internos
    @State private var isCreatingPerson = false
    @State private var newPersonName = ""
    @State private var renameDraft = ""
    @State private var isRenamingSelected = false
    @State private var isMergeSheetPresented = false
    @State private var mergeSearchQuery = ""

    private var filteredPersons: [PersonSummaryRow] {
        let q = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return store.persons }
        return store.persons.filter { $0.displayName.localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        VStack(spacing: 0) {
            if let results = onlyFilterResults {
                onlyThesePersonsResultsView(results)
            } else if let person = selectedPerson {
                personDetailView(person)
            } else {
                peopleIndexView
            }
        }
        .sheet(isPresented: $isCreatingPerson) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Nueva persona").font(.headline)
                TextField("Nombre", text: $newPersonName)
                    .textFieldStyle(.roundedBorder)
                HStack {
                    Spacer()
                    Button("Cancelar") { newPersonName = ""; isCreatingPerson = false }
                    Button("Crear") {
                        store.createPerson(name: newPersonName)
                        newPersonName = ""
                        isCreatingPerson = false
                    }
                    .disabled(newPersonName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .keyboardShortcut(.defaultAction)
                }
            }
            .padding(18)
            .frame(width: 320)
        }
        .sheet(isPresented: $isMergeSheetPresented) {
            mergePersonSheet
        }
        .onChange(of: store.persons) { _, updated in
            if let current = selectedPerson {
                if let refreshed = updated.first(where: { $0.id == current.id }) {
                    selectedPerson = refreshed
                    reloadPersonFaces(personId: refreshed.id)
                } else {
                    selectedPerson = nil
                    personFaces = []
                }
            }
        }
    }

    // MARK: - Índice virtualizado de personas

    private var peopleIndexView: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Label("Personas", systemImage: "person.2")
                    .font(.title3.weight(.semibold))
                    .foregroundStyle(palette.tx.color)
                Text("\(store.persons.count)")
                    .font(.caption.weight(.semibold))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(Capsule().fill(palette.mu.color.opacity(0.16)))

                Spacer()

                HStack(spacing: 6) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 11))
                        .foregroundStyle(palette.mu.color)
                    TextField("Filtrar personas", text: $searchQuery)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12))
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(Capsule().fill(palette.mu.color.opacity(0.14)))
                .frame(width: 200)

                Button(action: {
                    isOnlyFilterMode.toggle()
                    if !isOnlyFilterMode { onlyFilterPersonIds.removeAll() }
                }) {
                    Label("Solo estas personas…", systemImage: "person.2.crop.square.stack")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(isOnlyFilterMode ? palette.accInk.color : palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(
                            Capsule().fill(isOnlyFilterMode ? palette.acc2.color : palette.mu.color.opacity(0.16))
                        )
                }
                .buttonStyle(.plain)

                Button(action: { isCreatingPerson = true }) {
                    Label("Nueva persona", systemImage: "person.badge.plus")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.acc1.color))
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)

            if isOnlyFilterMode {
                HStack(spacing: 10) {
                    Image(systemName: "line.3.horizontal.decrease.circle")
                        .foregroundStyle(palette.acc1.color)
                    Text("Selecciona una o varias personas para ver solo fotos donde aparezcan exclusivamente ellas (\(onlyFilterPersonIds.count) seleccionadas).")
                        .font(.caption)
                        .foregroundStyle(palette.tx.color)
                    Spacer()
                    Button("Aplicar filtro") {
                        applyOnlyThesePersonsFilter()
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.accInk.color)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 4)
                    .background(Capsule().fill(palette.acc1.color))
                    .disabled(onlyFilterPersonIds.isEmpty)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
                .background(palette.acc1.color.opacity(0.12))
            }

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if filteredPersons.isEmpty {
                VStack(spacing: 12) {
                    Image(systemName: "person.2")
                        .font(.system(size: 40, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text(store.persons.isEmpty ? "Sin personas registradas" : "Sin coincidencias")
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(palette.tx.color)
                    Text("Las personas detectadas en M6 o creadas manualmente aparecerán aquí con su índice virtualizado.")
                        .font(.callout)
                        .foregroundStyle(palette.mu.color)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 400)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .padding(24)
            } else {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 156, maximum: 196), spacing: 14)], spacing: 14) {
                        ForEach(filteredPersons) { person in
                            personCard(person)
                        }
                    }
                    .padding(16)
                }
            }
        }
    }

    private func personCard(_ person: PersonSummaryRow) -> some View {
        let picked = onlyFilterPersonIds.contains(person.id)
        return VStack(spacing: 8) {
            ZStack(alignment: .topTrailing) {
                Circle()
                    .fill(palette.mu.color.opacity(0.18))
                    .frame(width: 92, height: 92)
                    .overlay {
                        Image(systemName: "person.fill")
                            .font(.system(size: 36, weight: .light))
                            .foregroundStyle(palette.acc1.color)
                    }
                    .overlay {
                        if picked {
                            Circle().stroke(palette.acc1.color, lineWidth: 3)
                        }
                    }
                if isOnlyFilterMode {
                    Image(systemName: picked ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(picked ? palette.acc1.color : palette.mu.color)
                }
            }

            Text(person.displayName)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(palette.tx.color)
                .lineLimit(1)

            Text("\(person.acceptedFaceCount) rostros")
                .font(.system(size: 11))
                .monospacedDigit()
                .foregroundStyle(palette.mu.color)
        }
        .padding(12)
        .frame(maxWidth: .infinity)
        .background(
            RoundedRectangle(cornerRadius: 12)
                .fill(picked ? palette.acc1.color.opacity(0.14) : palette.mu.color.opacity(0.08))
                .overlay(
                    RoundedRectangle(cornerRadius: 12)
                        .stroke(picked ? palette.acc1.color : palette.mu.color.opacity(0.2), lineWidth: 1)
                )
        )
        .contentShape(Rectangle())
        .onTapGesture {
            if isOnlyFilterMode {
                if picked { onlyFilterPersonIds.remove(person.id) } else { onlyFilterPersonIds.insert(person.id) }
            } else {
                openPerson(person)
            }
        }
    }

    // MARK: - Detalle interno de persona (§7 M5)

    private func personDetailView(_ person: PersonSummaryRow) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Button(action: {
                    selectedPerson = nil
                    personFaces = []
                    isRenamingSelected = false
                }) {
                    Label("Personas", systemImage: "chevron.left")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                }
                .buttonStyle(.plain)

                if isRenamingSelected {
                    TextField("Nombre de persona", text: $renameDraft)
                        .textFieldStyle(.roundedBorder)
                        .frame(width: 220)
                        .onSubmit { commitPersonRename(person) }
                    Button("Guardar") { commitPersonRename(person) }
                        .buttonStyle(.plain)
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.acc1.color))
                    Button("Cancelar") { isRenamingSelected = false }
                        .buttonStyle(.plain)
                        .font(.system(size: 12))
                        .foregroundStyle(palette.mu.color)
                } else {
                    Text(person.displayName)
                        .font(.headline)
                        .foregroundStyle(palette.tx.color)
                    Button(action: {
                        renameDraft = person.name ?? ""
                        isRenamingSelected = true
                    }) {
                        Image(systemName: "pencil")
                            .font(.system(size: 12))
                            .foregroundStyle(palette.mu.color)
                    }
                    .buttonStyle(.plain)
                    .help("Renombrar persona")
                }

                Text("\(personFaces.count) apariciones")
                    .font(.caption)
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)

                Spacer()

                Button(action: {
                    mergeSearchQuery = ""
                    isMergeSheetPresented = true
                }) {
                    Label("Fusionar…", systemImage: "arrow.triangle.merge")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                }
                .buttonStyle(.plain)
                .disabled(store.persons.count < 2)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if personFaces.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "face.smiling")
                        .font(.system(size: 36, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text("Sin rostros asignados")
                        .font(.headline)
                        .foregroundStyle(palette.tx.color)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 220, maximum: 280), spacing: 12)], spacing: 12) {
                        ForEach(Array(personFaces.enumerated()), id: \.element.id) { idx, entry in
                            personFaceCard(entry: entry, index: idx, person: person)
                        }
                    }
                    .padding(16)
                }
            }
        }
    }

    private func personFaceCard(entry: PersonFaceEntry, index: Int, person: PersonSummaryRow) -> some View {
        let filename = URL(fileURLWithPath: entry.file.path).lastPathComponent
        let isCover = person.coverFileId == entry.file.id

        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Image(systemName: entry.file.isVideo == 1 ? "film" : "photo")
                    .foregroundStyle(palette.acc1.color)
                Text(filename)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                    .lineLimit(1)
                Spacer()
                if isCover {
                    Text("Portada")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(palette.acc1.color))
                }
            }

            HStack(spacing: 6) {
                Button("Portada") {
                    store.setPersonCover(personId: person.id, fileId: entry.file.id, bboxJSON: entry.faceLink.bbox)
                }
                .buttonStyle(.plain)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(Capsule().fill(palette.mu.color.opacity(0.18)))

                Button("No pertenece") {
                    store.unassignFaceLink(id: entry.faceLink.id)
                    reloadPersonFaces(personId: person.id)
                }
                .buttonStyle(.plain)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(Capsule().fill(palette.mu.color.opacity(0.18)))

                Button("No es persona") {
                    store.rejectFaceLink(id: entry.faceLink.id)
                    reloadPersonFaces(personId: person.id)
                }
                .buttonStyle(.plain)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(palette.tx.color)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(Capsule().fill(palette.mu.color.opacity(0.18)))
            }
        }
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(palette.mu.color.opacity(0.09))
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(palette.mu.color.opacity(0.2), lineWidth: 1))
        )
        .contentShape(Rectangle())
        .onTapGesture(count: 2) {
            onOpenFilesInViewer(personFaces.map(\.file), index)
        }
    }

    // MARK: - Vista de resultados «Solo estas personas…»

    private func onlyThesePersonsResultsView(_ files: [FileRow]) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Button(action: {
                    onlyFilterResults = nil
                    isOnlyFilterMode = false
                    onlyFilterPersonIds.removeAll()
                }) {
                    Label("Volver a Personas", systemImage: "chevron.left")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                }
                .buttonStyle(.plain)

                Text("Solo estas personas (\(files.count) coincidencias)")
                    .font(.headline)
                    .foregroundStyle(palette.tx.color)
                Spacer()
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)

            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if files.isEmpty {
                Text("No hay fotos donde aparezcan únicamente las personas seleccionadas.")
                    .font(.callout)
                    .foregroundStyle(palette.mu.color)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                List(Array(files.enumerated()), id: \.element.id) { idx, file in
                    HStack {
                        Image(systemName: file.isVideo == 1 ? "film" : "photo")
                            .foregroundStyle(palette.acc1.color)
                        Text(URL(fileURLWithPath: file.path).lastPathComponent)
                            .foregroundStyle(palette.tx.color)
                        Spacer()
                        Button("Abrir visor") {
                            onOpenFilesInViewer(files, idx)
                        }
                        .buttonStyle(.plain)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(palette.acc1.color)
                    }
                }
                .scrollContentBackground(.hidden)
            }
        }
    }

    // MARK: - Sheet de fusión con buscador (§7 M5)

    private var mergePersonSheet: some View {
        let source = selectedPerson
        let targets = store.persons.filter { candidate in
            guard candidate.id != source?.id else { return false }
            let q = mergeSearchQuery.trimmingCharacters(in: .whitespacesAndNewlines)
            return q.isEmpty || candidate.displayName.localizedCaseInsensitiveContains(q)
        }

        return VStack(alignment: .leading, spacing: 12) {
            Text("Fusionar «\(source?.displayName ?? "")» en…")
                .font(.headline)
            TextField("Buscar persona destino", text: $mergeSearchQuery)
                .textFieldStyle(.roundedBorder)

            List(targets) { target in
                HStack {
                    Image(systemName: "person.fill")
                    Text(target.displayName)
                    Spacer()
                    Text("\(target.acceptedFaceCount) rostros")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Button("Fusionar aquí") {
                        if let src = source {
                            store.mergePerson(sourceId: src.id, into: target.id)
                            selectedPerson = target
                            reloadPersonFaces(personId: target.id)
                        }
                        isMergeSheetPresented = false
                    }
                }
            }

            HStack {
                Spacer()
                Button("Cerrar") { isMergeSheetPresented = false }
            }
        }
        .padding(16)
        .frame(width: 440, height: 380)
    }

    // MARK: - Helpers

    private func openPerson(_ person: PersonSummaryRow) {
        selectedPerson = person
        isRenamingSelected = false
        reloadPersonFaces(personId: person.id)
    }

    private func commitPersonRename(_ person: PersonSummaryRow) {
        store.renamePerson(id: person.id, to: renameDraft)
        selectedPerson?.name = renameDraft
        isRenamingSelected = false
    }

    private func reloadPersonFaces(personId: Int) {
        Task {
            personFaces = await store.fetchPersonFaces(personId: personId)
        }
    }

    private func applyOnlyThesePersonsFilter() {
        let ids = Array(onlyFilterPersonIds)
        Task {
            onlyFilterResults = await store.fetchFilesOnlyPersons(personIds: ids)
        }
    }
}
