import SwiftUI
import SaturnAI
import SaturnCore
import SaturnDesign
import SaturnStorage

// Hito M6 (§7): vista de Duplicados — Exactos SHA-256 (CryptoKit) + Similares visuales (Vision),
// soportando los 3 alcances oficiales: biblioteca completa, dentro de una carpeta y carpeta
// protegida contra el resto, con decisiones `dup_keeps` y envío reversible a Papelera (`Cmd+Z`).

struct DuplicatesView: View {
    @ObservedObject var store: CatalogStore
    let palette: ThemePalette
    var onOpenFilesInViewer: ([FileRow], Int) -> Void

    private enum ScopeKind: String, CaseIterable, Identifiable {
        case entireLibrary = "Biblioteca completa"
        case withinFolder = "Dentro de una carpeta"
        case protectedAgainstRest = "Carpeta protegida"
        var id: String { rawValue }
    }

    @State private var scopeKind: ScopeKind = .entireLibrary
    @State private var selectedFolderPath: String = ""
    @State private var includeVisualSimilar = true
    @State private var filterTab: Int = 0 // 0 = todos, 1 = exactos, 2 = similares

    private var activeScope: DedupScope {
        switch scopeKind {
        case .entireLibrary:
            return .entireLibrary
        case .withinFolder:
            return selectedFolderPath.isEmpty ? .entireLibrary : .withinFolder(selectedFolderPath)
        case .protectedAgainstRest:
            return selectedFolderPath.isEmpty ? .entireLibrary : .protectedFolderAgainstRest(selectedFolderPath)
        }
    }

    private var visibleGroups: [DuplicateGroup] {
        guard let report = store.lastDedupReport else { return [] }
        switch filterTab {
        case 1: return report.exactGroups
        case 2: return report.visualGroups
        default: return report.exactGroups + report.visualGroups
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            controlsBar
            Rectangle().fill(palette.mu.color.opacity(0.25)).frame(height: 1)

            if let report = store.lastDedupReport {
                summaryStrip(report)
                Rectangle().fill(palette.mu.color.opacity(0.2)).frame(height: 1)

                if visibleGroups.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: "checkmark.seal")
                            .font(.system(size: 38, weight: .light))
                            .foregroundStyle(palette.acc1.color)
                        Text("Sin duplicados en este filtro")
                            .font(.headline)
                            .foregroundStyle(palette.tx.color)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView {
                        LazyVStack(spacing: 12) {
                            ForEach(visibleGroups) { group in
                                duplicateGroupCard(group)
                            }
                        }
                        .padding(16)
                    }
                }
            } else {
                emptyState
            }
        }
        .onAppear {
            if selectedFolderPath.isEmpty, let first = store.linkedFolders.first {
                selectedFolderPath = first.path
            }
        }
    }

    private var controlsBar: some View {
        HStack(spacing: 10) {
            Label("Duplicados", systemImage: "doc.on.doc")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)

            Picker("Alcance", selection: $scopeKind) {
                ForEach(ScopeKind.allCases) { kind in
                    Text(kind.rawValue).tag(kind)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()

            if scopeKind != .entireLibrary && !store.linkedFolders.isEmpty {
                Picker("Carpeta", selection: $selectedFolderPath) {
                    ForEach(store.linkedFolders) { folder in
                        Text(URL(fileURLWithPath: folder.path).lastPathComponent).tag(folder.path)
                    }
                }
                .labelsHidden()
                .frame(maxWidth: 180)
            }

            Toggle("Similares Vision", isOn: $includeVisualSimilar)
                .toggleStyle(.checkbox)
                .font(.system(size: 12))
                .foregroundStyle(palette.tx.color)

            Spacer()

            Button(action: {
                store.runDuplicateScan(scope: activeScope, includeVisual: includeVisualSimilar)
            }) {
                Label(
                    store.isRunningDedup ? "Analizando…" : "Buscar duplicados",
                    systemImage: "magnifyingglass.circle.fill"
                )
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(palette.accInk.color)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(Capsule().fill(palette.acc1.color))
            }
            .buttonStyle(.plain)
            .disabled(store.isRunningDedup)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
    }

    private func summaryStrip(_ report: DedupReport) -> some View {
        HStack(spacing: 12) {
            Picker("Tipo", selection: $filterTab) {
                Text("Todos (\(report.totalGroupCount))").tag(0)
                Text("Exactos SHA-256 (\(report.exactGroups.count))").tag(1)
                Text("Similares Vision (\(report.visualGroups.count))").tag(2)
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .fixedSize()

            Spacer()

            Text("Analizados: \(report.scannedCount) · \(Int(report.elapsedMS.rounded())) ms")
                .font(.caption)
                .monospacedDigit()
                .foregroundStyle(palette.mu.color)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
    }

    private func duplicateGroupCard(_ group: DuplicateGroup) -> some View {
        let nonKeepIds = group.files.filter { !group.recommendedKeepIds.contains($0.id) }.map(\.id)

        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label(
                    group.kind == .exactSHA256 ? "Exactos SHA-256" : "Similares Vision (\(group.similarityPercentage) %)",
                    systemImage: group.kind == .exactSHA256 ? "equal.circle.fill" : "sparkles"
                )
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(palette.acc1.color)

                Text("\(group.files.count) archivos")
                    .font(.caption)
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)

                Spacer()

                if !nonKeepIds.isEmpty {
                    Button(action: {
                        store.moveToTrash(fileIds: nonKeepIds)
                    }) {
                        Label("Enviar \(nonKeepIds.count) duplicado(s) a papelera", systemImage: "trash")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundStyle(palette.accInk.color)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 4)
                            .background(Capsule().fill(palette.acc2.color))
                    }
                    .buttonStyle(.plain)
                }
            }

            ForEach(Array(group.files.enumerated()), id: \.element.id) { idx, file in
                let isKeep = group.recommendedKeepIds.contains(file.id)
                HStack(spacing: 10) {
                    Image(systemName: isKeep ? "checkmark.shield.fill" : "doc.on.doc")
                        .foregroundStyle(isKeep ? palette.acc1.color : palette.mu.color)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(URL(fileURLWithPath: file.path).lastPathComponent)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(palette.tx.color)
                        Text(file.path)
                            .font(.system(size: 10))
                            .foregroundStyle(palette.mu.color)
                            .lineLimit(1)
                    }
                    Spacer()
                    if isKeep {
                        Text("Conservar")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(palette.accInk.color)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(Capsule().fill(palette.acc1.color))
                    } else {
                        Button("Conservar") {
                            store.markDuplicateKeep(file)
                        }
                        .buttonStyle(.plain)
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 3)
                        .background(Capsule().fill(palette.mu.color.opacity(0.18)))
                    }
                    Button("Ver") {
                        onOpenFilesInViewer(group.files, idx)
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(palette.acc1.color)
                }
                .padding(.vertical, 4)
            }
        }
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: 12)
                .fill(palette.mu.color.opacity(0.08))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(palette.mu.color.opacity(0.2), lineWidth: 1))
        )
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Image(systemName: "doc.on.doc")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text("Detección de duplicados en 3 etapas")
                .font(.title3.weight(.semibold))
                .foregroundStyle(palette.tx.color)
            Text("Embudo rápido: tamaño exacto → SHA-256 por streaming (CryptoKit) → similares visuales con Apple Vision en Neural Engine.")
                .font(.callout)
                .foregroundStyle(palette.mu.color)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 440)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
    }
}
