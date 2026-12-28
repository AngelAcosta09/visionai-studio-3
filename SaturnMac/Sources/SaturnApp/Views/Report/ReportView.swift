import Foundation
import SwiftUI
import SaturnCore
import SaturnDesign

// Hito M6 (§7): vista Informe — estadísticas rápidas del catálogo, desglose de temáticas
// detectadas por Apple Vision, estado de hardware/térmico M1 y lanzador de análisis IA.

struct ReportView: View {
    @ObservedObject var store: CatalogStore
    let palette: ThemePalette

    private let hardware = HardwareProfile.machine

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack(spacing: 12) {
                    Label("Informe de biblioteca", systemImage: "chart.bar")
                        .font(.title3.weight(.semibold))
                        .foregroundStyle(palette.tx.color)
                    Spacer()

                    Button(action: { store.refreshReportSnapshot() }) {
                        Label("Actualizar", systemImage: "arrow.clockwise")
                            .font(.system(size: 12, weight: .medium))
                            .foregroundStyle(palette.tx.color)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(Capsule().fill(palette.mu.color.opacity(0.16)))
                    }
                    .buttonStyle(.plain)

                    Button(action: { store.runLibraryAIAnalysis() }) {
                        Label("Analizar biblioteca (Vision + Calidad)", systemImage: "sparkles")
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundStyle(palette.accInk.color)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(Capsule().fill(palette.acc1.color))
                    }
                    .buttonStyle(.plain)
                    .disabled(store.activeJobProgress != nil)
                }

                // Tarjetas de métricas principales (§3 DESIGN_SYSTEM.md: --fs-2xl tabular)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 170, maximum: 230), spacing: 12)], spacing: 12) {
                    metricCard("Elementos activos", "\(store.reportSnapshot.activeCount)", icon: "photo.stack")
                    metricCard("Fotografías", "\(store.reportSnapshot.photoCount)", icon: "photo")
                    metricCard("Vídeos", "\(store.reportSnapshot.videoCount)", icon: "film")
                    metricCard("Favoritos", "\(store.reportSnapshot.favoriteCount)", icon: "heart.fill")
                    metricCard("Analizados IA", "\(store.reportSnapshot.analyzedCount)", icon: "cpu")
                    metricCard("Volumen total", formatBytes(store.reportSnapshot.totalBytes), icon: "internaldrive")
                    metricCard("Álbumes / Personas", "\(store.reportSnapshot.albumCount) / \(store.reportSnapshot.personCount)", icon: "person.2")
                    metricCard("Papelera", "\(store.reportSnapshot.trashedCount)", icon: "trash")
                }

                // Desglose por temática (Apple Vision)
                VStack(alignment: .leading, spacing: 10) {
                    Label("Temáticas detectadas (Apple Vision ANE)", systemImage: "tag")
                        .font(.headline)
                        .foregroundStyle(palette.tx.color)

                    if store.reportSnapshot.categoryBreakdown.isEmpty {
                        Text("Sin análisis registrados todavía. Pulsa «Analizar biblioteca» para clasificar tus fotos con Vision y calcular nitidez/exposición con Accelerate.")
                            .font(.callout)
                            .foregroundStyle(palette.mu.color)
                    } else {
                        let maxCount = max(1, store.reportSnapshot.categoryBreakdown.map(\.count).max() ?? 1)
                        VStack(spacing: 8) {
                            ForEach(store.reportSnapshot.categoryBreakdown, id: \.category) { entry in
                                HStack(spacing: 10) {
                                    Text(entry.category)
                                        .font(.system(size: 12, weight: .medium))
                                        .foregroundStyle(palette.tx.color)
                                        .frame(width: 165, alignment: .leading)
                                    GeometryReader { geo in
                                        let ratio = CGFloat(entry.count) / CGFloat(maxCount)
                                        ZStack(alignment: .leading) {
                                            Capsule().fill(palette.mu.color.opacity(0.16))
                                            Capsule()
                                                .fill(palette.acc1.color)
                                                .frame(width: max(6, geo.size.width * ratio))
                                        }
                                    }
                                    .frame(height: 8)
                                    Text("\(entry.count)")
                                        .font(.system(size: 12, weight: .semibold))
                                        .monospacedDigit()
                                        .foregroundStyle(palette.mu.color)
                                        .frame(width: 44, alignment: .trailing)
                                }
                            }
                        }
                    }
                }
                .padding(14)
                .background(
                    RoundedRectangle(cornerRadius: 14)
                        .fill(palette.mu.color.opacity(0.08))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(palette.mu.color.opacity(0.2), lineWidth: 1))
                )

                // Perfil de hardware y presupuesto térmico M1 (§2.2 / §2.4)
                VStack(alignment: .leading, spacing: 8) {
                    Label("Perfil de hardware activo", systemImage: "desktopcomputer")
                        .font(.headline)
                        .foregroundStyle(palette.tx.color)
                    HStack(spacing: 18) {
                        hwPill("Perfil", hardware.tier.displayName)
                        hwPill("RAM física", String(format: "%.0f GB", Double(hardware.detectedRAMBytes) / Double(1 << 30)))
                        hwPill("Techo IA", String(format: "%.1f GiB", hardware.ramCeilingGiB))
                        hwPill("Workers IA / Thumbs", "\(hardware.aiWorkers) / \(hardware.thumbnailWorkers)")
                        hwPill("Térmica", thermalLabel(ProcessInfo.processInfo.thermalState))
                    }
                }
                .padding(14)
                .background(
                    RoundedRectangle(cornerRadius: 14)
                        .fill(palette.mu.color.opacity(0.08))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(palette.mu.color.opacity(0.2), lineWidth: 1))
                )
            }
            .padding(18)
        }
        .onAppear {
            store.refreshReportSnapshot()
        }
    }

    private func metricCard(_ title: String, _ value: String, icon: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Image(systemName: icon)
                    .font(.system(size: 13))
                    .foregroundStyle(palette.acc1.color)
                Text(title)
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(palette.mu.color)
                Spacer()
            }
            Text(value)
                .font(.system(size: 24, weight: .bold))
                .monospacedDigit()
                .foregroundStyle(palette.tx.color)
        }
        .padding(14)
        .background(
            RoundedRectangle(cornerRadius: 14)
                .fill(palette.mu.color.opacity(0.09))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(palette.mu.color.opacity(0.2), lineWidth: 1))
        )
    }

    private func hwPill(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(palette.mu.color)
            Text(value)
                .font(.system(size: 12, weight: .semibold))
                .monospacedDigit()
                .foregroundStyle(palette.tx.color)
        }
    }

    private func thermalLabel(_ state: ProcessInfo.ThermalState) -> String {
        switch state {
        case .nominal: return "Normal"
        case .fair: return "Templado"
        case .serious: return "Alto (pausa 150 ms)"
        case .critical: return "Crítico (pausa cola)"
        @unknown default: return "Conservador"
        }
    }

    private func formatBytes(_ bytes: Int64) -> String {
        let b = Double(max(0, bytes))
        let gib = Double(1 << 30)
        let mib = Double(1 << 20)
        if b >= gib { return String(format: "%.2f GB", b / gib) }
        if b >= mib { return String(format: "%.1f MB", b / mib) }
        return "\(bytes) B"
    }
}
