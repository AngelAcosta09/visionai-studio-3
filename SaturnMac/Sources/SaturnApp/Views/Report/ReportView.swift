import Foundation
import SwiftUI
import SaturnCore
import SaturnDesign

// Hito M6 (§7) + Paridad 1:1 Saturn Windows: vista Informe con tarjetas `.saturnPanel`,
// tipografía display por tema, barras de temática en gradiente `acc1 → acc2` y estado M1.

struct ReportView: View {
    @ObservedObject var store: CatalogStore
    let spec: SaturnThemeSpec

    private var palette: ThemePalette { spec.palette }
    private let hardware = HardwareProfile.machine

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack(alignment: .center, spacing: 12) {
                    SaturnSectionTitle(
                        title: "Informe",
                        subtitle: "Estadísticas rápidas del catálogo, temáticas Vision y perfil M1",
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
                        store.refreshReportSnapshot()
                    }

                    SaturnChipButton(
                        title: "Analizar biblioteca",
                        systemImage: "sparkles",
                        isActive: true,
                        spec: spec
                    ) {
                        guard store.activeJobProgress == nil else { return }
                        store.runLibraryAIAnalysis()
                    }
                    .opacity(store.activeJobProgress != nil ? 0.55 : 1)
                }

                // Tarjetas de métricas principales (§3 DESIGN_SYSTEM.md: --fs-2xl tabular)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 175, maximum: 235), spacing: 14)], spacing: 14) {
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
                VStack(alignment: .leading, spacing: 12) {
                    Label("Temáticas detectadas (Apple Vision ANE)", systemImage: "tag")
                        .font(spec.bodyFont(size: 14, weight: .semibold))
                        .foregroundStyle(palette.tx.color)

                    if store.reportSnapshot.categoryBreakdown.isEmpty {
                        Text("Sin análisis registrados todavía. Pulsa «Analizar biblioteca» para clasificar tus fotos con Vision y calcular nitidez/exposición con Accelerate.")
                            .font(spec.bodyFont(size: 12.5))
                            .foregroundStyle(palette.mu.color)
                    } else {
                        let maxCount = max(1, store.reportSnapshot.categoryBreakdown.map(\.count).max() ?? 1)
                        VStack(spacing: 9) {
                            ForEach(store.reportSnapshot.categoryBreakdown, id: \.category) { entry in
                                HStack(spacing: 10) {
                                    Text(entry.category)
                                        .font(spec.bodyFont(size: 12, weight: .medium))
                                        .foregroundStyle(palette.tx.color)
                                        .frame(width: 165, alignment: .leading)
                                    GeometryReader { geo in
                                        let ratio = CGFloat(entry.count) / CGFloat(maxCount)
                                        ZStack(alignment: .leading) {
                                            Capsule().fill(palette.mu.color.opacity(0.16))
                                            Capsule()
                                                .fill(
                                                    LinearGradient(
                                                        colors: [palette.acc1.color, palette.acc2.color],
                                                        startPoint: .leading,
                                                        endPoint: .trailing
                                                    )
                                                )
                                                .frame(width: max(8, geo.size.width * ratio))
                                        }
                                    }
                                    .frame(height: 8)
                                    Text("\(entry.count)")
                                        .font(spec.bodyFont(size: 12, weight: .semibold))
                                        .monospacedDigit()
                                        .foregroundStyle(palette.mu.color)
                                        .frame(width: 44, alignment: .trailing)
                                }
                            }
                        }
                    }
                }
                .padding(16)
                .saturnPanel(spec, radius: spec.innerCardRadius)

                // Perfil de hardware y presupuesto térmico M1 (§2.2 / §2.4)
                VStack(alignment: .leading, spacing: 10) {
                    Label("Perfil de hardware activo", systemImage: "desktopcomputer")
                        .font(spec.bodyFont(size: 14, weight: .semibold))
                        .foregroundStyle(palette.tx.color)
                    HStack(spacing: 20) {
                        hwPill("Perfil", hardware.tier.displayName)
                        hwPill("RAM física", String(format: "%.0f GB", Double(hardware.detectedRAMBytes) / Double(1 << 30)))
                        hwPill("Techo IA", String(format: "%.1f GiB", hardware.ramCeilingGiB))
                        hwPill("Workers IA / Thumbs", "\(hardware.aiWorkers) / \(hardware.thumbnailWorkers)")
                        hwPill("Térmica", thermalLabel(ProcessInfo.processInfo.thermalState))
                    }
                }
                .padding(16)
                .saturnPanel(spec, radius: spec.innerCardRadius)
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
                Text(spec.isVaporwave ? title.uppercased() : title)
                    .font(spec.bodyFont(size: 11, weight: .medium))
                    .foregroundStyle(palette.mu.color)
                Spacer()
            }
            Text(value)
                .font(spec.displayFont(size: 24, weight: .bold))
                .monospacedDigit()
                .foregroundStyle(palette.tx.color)
        }
        .padding(14)
        .saturnPanel(spec, radius: spec.innerCardRadius)
    }

    private func hwPill(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .font(spec.bodyFont(size: 10, weight: .medium))
                .foregroundStyle(palette.mu.color)
            Text(value)
                .font(spec.bodyFont(size: 12, weight: .semibold))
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
