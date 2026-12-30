import SwiftUI
import Foundation
import SaturnAI
import SaturnCore
import SaturnDesign
import SaturnRemote
import SaturnStorage

// Hito M6 (§7) + Paridad 1:1 Saturn Windows: vista de Duplicados con chips temáticos
// (sin segmented Picker genérico), miniaturas reales vía `AsyncFileThumbnailView` y
// soporte para los 3 alcances oficiales + decisiones `dup_keeps` + papelera reversible.

struct DuplicatesView: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec
    var onOpenFilesInViewer: ([FileRow], Int) -> Void

    private var palette: ThemePalette { spec.palette }

    private enum ScopeKind: String, CaseIterable, Identifiable {
        case entireLibrary = "Biblioteca"
        case withinFolder = "Una carpeta"
        case protectedAgainstRest = "Protegida"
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
        Group {
        if store.isRemoteMode {
            remoteDuplicatesPane
        } else {
        VStack(spacing: 0) {
            controlsBar
            Rectangle().fill(spec.borderColor).frame(height: 1)

            if let report = store.lastDedupReport {
                summaryStrip(report)
                Rectangle().fill(spec.borderColor.opacity(0.65)).frame(height: 1)

                if visibleGroups.isEmpty {
                    VStack(spacing: 10) {
                        Image(systemName: "checkmark.seal")
                            .font(.system(size: 38, weight: .light))
                            .foregroundStyle(palette.acc1.color)
                        Text("Sin duplicados en este filtro")
                            .font(spec.bodyFont(size: 14, weight: .semibold))
                            .foregroundStyle(palette.tx.color)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView {
                        LazyVStack(spacing: 14) {
                            ForEach(visibleGroups) { group in
                                duplicateGroupCard(group)
                            }
                        }
                        .padding(18)
                    }
                }
            } else {
                emptyState
            }
        }
        }
        }
        .onAppear {
            if store.isRemoteMode {
                store.refreshRemoteDuplicates()
            } else if selectedFolderPath.isEmpty, let first = store.linkedFolders.first {
                selectedFolderPath = first.path
            }
        }
    }

    // MARK: - Rama remota (paridad con los duplicados detectados por el servidor Saturn PC)

    private var remoteDuplicatesPane: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 12) {
                SaturnSectionTitle(
                    title: "Duplicados del servidor",
                    subtitle: "Grupos detectados por el PC Saturn (exactos + similares)",
                    spec: spec
                )
                Spacer()
                SaturnChipButton(
                    title: "Actualizar",
                    systemImage: "arrow.clockwise",
                    isActive: false,
                    spec: spec,
                    compact: true
                ) {
                    store.refreshRemoteDuplicates()
                }
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 12)
            Rectangle().fill(spec.borderColor).frame(height: 1)

            if store.remoteDuplicateGroups.isEmpty {
                VStack(spacing: 10) {
                    Image(systemName: "doc.on.doc")
                        .font(.system(size: 38, weight: .light))
                        .foregroundStyle(palette.acc1.color)
                    Text(store.remoteDuplicatesMessage ?? "Aún no se han cargado los duplicados del servidor.")
                        .font(spec.bodyFont(size: 13))
                        .foregroundStyle(palette.mu.color)
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 14) {
                        ForEach(store.remoteDuplicateGroups) { group in
                            remoteDuplicateGroupCard(group)
                        }
                    }
                    .padding(18)
                }
            }
        }
    }

    /// Tarjeta estilo web del PC (`pintaGrupoDup`): badge de tipo + cuadrícula de miniaturas con carpeta y tamaño.
    private func remoteDuplicateGroupCard(_ group: RemoteDuplicateGroup) -> some View {
        let totalBytes = group.members.reduce(0) { $0 + ($1.sizeBytes ?? 0) }
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Label(group.kind == "exacto" ? "Copia exacta" : "Visualmente similar", systemImage: group.kind == "exacto" ? "equal.circle.fill" : "sparkles")
                    .font(spec.bodyFont(size: 12.5, weight: .semibold))
                    .foregroundStyle(group.kind == "exacto" ? palette.acc1.color : palette.acc2.color)
                Text("Grupo \(group.groupNumber)")
                    .font(spec.bodyFont(size: 12.5, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                Text("\(group.members.count) copias")
                    .font(spec.bodyFont(size: 11))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
                Spacer(minLength: 8)
                if totalBytes > 0 {
                    Text(Self.formatearBytes(totalBytes))
                        .font(spec.bodyFont(size: 11))
                        .monospacedDigit()
                        .foregroundStyle(palette.mu.color)
                }
            }
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 148), spacing: 10)], alignment: .leading, spacing: 10) {
                ForEach(group.members) { member in
                    remoteDuplicateMemberTile(member)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .saturnPanel(spec, radius: spec.innerCardRadius)
    }

    private func remoteDuplicateMemberTile(_ member: RemoteDuplicateMember) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            RemoteCachedImageView(url: member.thumbnailURL, store: store, fallbackSymbol: member.isVideo ? "film" : "photo", iconSize: 20)
                .frame(height: 100)
                .clipped()
            HStack(spacing: 5) {
                Text(member.name)
                    .font(spec.bodyFont(size: 11.5, weight: .semibold))
                    .foregroundStyle(palette.tx.color)
                    .lineLimit(1)
                if member.isBest {
                    Label("Conservar", systemImage: "checkmark")
                        .font(spec.bodyFont(size: 9.5, weight: .semibold))
                        .foregroundStyle(palette.accInk.color)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(palette.acc1.color))
                }
            }
            if let carpeta = member.folderPath, !carpeta.isEmpty {
                Text(carpeta)
                    .font(spec.bodyFont(size: 10))
                    .foregroundStyle(palette.mu.color)
                    .lineLimit(1)
                    .truncationMode(.middle)
            } else if let path = member.path, !path.isEmpty {
                Text(path)
                    .font(spec.bodyFont(size: 10))
                    .foregroundStyle(palette.mu.color)
                    .lineLimit(1)
                    .truncationMode(.middle)
            }
            if let bytes = member.sizeBytes, bytes > 0 {
                Text(Self.formatearBytes(bytes))
                    .font(spec.bodyFont(size: 10))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)
            }
        }
    }

    private static func formatearBytes(_ bytes: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file)
    }

    private var controlsBar: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .center, spacing: 12) {
                SaturnSectionTitle(
                    title: "Duplicados",
                    subtitle: "Exactos SHA-256 + similares visuales con Apple Vision",
                    spec: spec
                )
                Spacer()
                SaturnChipButton(
                    title: store.isRunningDedup ? "Analizando…" : "Buscar duplicados",
                    systemImage: "magnifyingglass.circle.fill",
                    isActive: true,
                    spec: spec
                ) {
                    guard !store.isRunningDedup else { return }
                    store.runDuplicateScan(scope: activeScope, includeVisual: includeVisualSimilar)
                }
                .opacity(store.isRunningDedup ? 0.65 : 1)
            }

            HStack(spacing: 8) {
                ForEach(ScopeKind.allCases) { kind in
                    SaturnChipButton(
                        title: kind.rawValue,
                        isActive: scopeKind == kind,
                        spec: spec,
                        compact: true
                    ) {
                        scopeKind = kind
                    }
                }

                if scopeKind != .entireLibrary && !store.linkedFolders.isEmpty {
                    Menu {
                        ForEach(store.linkedFolders) { folder in
                            Button(URL(fileURLWithPath: folder.path).lastPathComponent) {
                                selectedFolderPath = folder.path
                            }
                        }
                    } label: {
                        HStack(spacing: 5) {
                            Image(systemName: "folder")
                                .font(.system(size: 10, weight: .semibold))
                            Text(URL(fileURLWithPath: selectedFolderPath).lastPathComponent)
                                .font(spec.bodyFont(size: 11, weight: .medium))
                                .lineLimit(1)
                            Image(systemName: "chevron.down")
                                .font(.system(size: 9, weight: .semibold))
                        }
                        .foregroundStyle(palette.tx.color)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 5)
                        .background(
                            RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                                .fill(spec.surfaceSoft)
                                .overlay(
                                    RoundedRectangle(cornerRadius: spec.controlRadius, style: .continuous)
                                        .stroke(spec.borderColor, lineWidth: 1)
                                )
                        )
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                }

                Spacer()

                SaturnChipButton(
                    title: "Similares Vision",
                    systemImage: includeVisualSimilar ? "checkmark.circle.fill" : "circle",
                    isActive: includeVisualSimilar,
                    spec: spec,
                    compact: true
                ) {
                    includeVisualSimilar.toggle()
                }
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 14)
    }

    private func summaryStrip(_ report: DedupReport) -> some View {
        HStack(spacing: 8) {
            SaturnChipButton(title: "Todos (\(report.totalGroupCount))", isActive: filterTab == 0, spec: spec, compact: true) {
                filterTab = 0
            }
            SaturnChipButton(title: "Exactos SHA-256 (\(report.exactGroups.count))", isActive: filterTab == 1, spec: spec, compact: true) {
                filterTab = 1
            }
            SaturnChipButton(title: "Similares Vision (\(report.visualGroups.count))", isActive: filterTab == 2, spec: spec, compact: true) {
                filterTab = 2
            }

            Spacer()

            Text("Analizados: \(report.scannedCount) · \(Int(report.elapsedMS.rounded())) ms")
                .font(spec.bodyFont(size: 11))
                .monospacedDigit()
                .foregroundStyle(palette.mu.color)
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 10)
    }

    private func duplicateGroupCard(_ group: DuplicateGroup) -> some View {
        let nonKeepIds = group.files.filter { !group.recommendedKeepIds.contains($0.id) }.map(\.id)

        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label(
                    group.kind == .exactSHA256 ? "Exactos SHA-256" : "Similares Vision (\(group.similarityPercentage) %)",
                    systemImage: group.kind == .exactSHA256 ? "equal.circle.fill" : "sparkles"
                )
                .font(spec.bodyFont(size: 12.5, weight: .semibold))
                .foregroundStyle(palette.acc1.color)

                Text("\(group.files.count) archivos")
                    .font(spec.bodyFont(size: 11))
                    .monospacedDigit()
                    .foregroundStyle(palette.mu.color)

                Spacer()

                if !nonKeepIds.isEmpty {
                    SaturnChipButton(
                        title: "Enviar \(nonKeepIds.count) a papelera",
                        systemImage: "trash",
                        isActive: true,
                        spec: spec,
                        compact: true
                    ) {
                        store.moveToTrash(fileIds: nonKeepIds)
                    }
                }
            }

            ForEach(Array(group.files.enumerated()), id: \.element.id) { idx, file in
                let isKeep = group.recommendedKeepIds.contains(file.id)
                HStack(spacing: 10) {
                    AsyncFileThumbnailView(
                        store: store,
                        path: file.path,
                        fallbackSymbol: file.isVideo == 1 ? "film" : "photo",
                        spec: spec,
                        cornerRadius: min(8, spec.tileRadius)
                    )
                    .frame(width: 44, height: 44)

                    VStack(alignment: .leading, spacing: 2) {
                        HStack(spacing: 6) {
                            Text(URL(fileURLWithPath: file.path).lastPathComponent)
                                .font(spec.bodyFont(size: 12.5, weight: .semibold))
                                .foregroundStyle(palette.tx.color)
                                .lineLimit(1)
                            if isKeep {
                                Label("Conservar", systemImage: "checkmark.shield.fill")
                                    .font(spec.bodyFont(size: 10, weight: .semibold))
                                    .foregroundStyle(palette.accInk.color)
                                    .padding(.horizontal, 7)
                                    .padding(.vertical, 2)
                                    .background(Capsule().fill(palette.acc1.color))
                            }
                        }
                        Text(file.path)
                            .font(spec.bodyFont(size: 10.5))
                            .foregroundStyle(palette.mu.color)
                            .lineLimit(1)
                            .truncationMode(.middle)
                    }
                    Spacer()

                    if !isKeep {
                        SaturnChipButton(title: "Conservar", isActive: false, spec: spec, compact: true) {
                            store.markDuplicateKeep(file)
                        }
                    }

                    SaturnChipButton(title: "Ver", systemImage: "eye", isActive: false, spec: spec, compact: true) {
                        onOpenFilesInViewer(group.files, idx)
                    }
                }
                .padding(.vertical, 3)
            }
        }
        .padding(14)
        .saturnPanel(spec, radius: spec.innerCardRadius)
    }

    private var emptyState: some View {
        VStack(spacing: 12) {
            Image(systemName: "doc.on.doc")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(palette.acc1.color)
            Text("Detección de duplicados en 3 etapas")
                .font(spec.displayFont(size: 18, weight: .semibold))
                .foregroundStyle(palette.tx.color)
            Text("Embudo rápido: tamaño exacto → SHA-256 por streaming (CryptoKit) → similares visuales con Apple Vision en Neural Engine.")
                .font(spec.bodyFont(size: 12.5))
                .foregroundStyle(palette.mu.color)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 440)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(24)
    }
}
