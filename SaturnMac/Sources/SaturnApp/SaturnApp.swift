import Foundation
import SwiftUI
import SaturnCore
import SaturnDesign

// Hito M0 (§7): shell mínimo del ejecutable macOS.
// Sirve para verificar `swift build` y ver en vivo los 5 temas (claro/oscuro),
// el perfil de hardware detectado y los ratios WCAG calculados con los tokens reales.
// El shell completo (sidebar, galería NSCollectionView…) llega en M3; reglas §1 y trampas §8.

@main
struct SaturnMacApp: App {
    var body: some Scene {
        WindowGroup("Saturn") {
            RootView()
        }
        .defaultSize(width: 880, height: 620)
    }
}

private struct RootView: View {
    @State private var kind: ThemeKind = SaturnTheme.defaultSelection.kind
    @State private var mode: AppearanceMode = SaturnTheme.defaultSelection.mode

    private var selection: ThemeSelection { ThemeSelection(kind: kind, mode: mode) }

    var body: some View {
        let palette = selection.palette
        ZStack {
            palette.appBg.color.ignoresSafeArea()

            VStack(alignment: .leading, spacing: 20) {
                header(palette)
                hardwareCard(HardwareProfile.machine, palette)
                themeControls(palette)
                swatchRow(palette)
                contrastSection(palette)
                Spacer(minLength: 0)
            }
            .padding(28)
        }
    }

    // MARK: - Secciones

    private func header(_ p: ThemePalette) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("Saturn para macOS")
                .font(.title2.weight(.semibold))
                .foregroundStyle(p.tx.color)
            Text("Hito M0 · proyecto base, HardwareProfile y sistema de diseño (§7)")
                .font(.callout)
                .foregroundStyle(p.mu.color)
        }
    }

    private func hardwareCard(_ profile: HardwareProfile, _ p: ThemePalette) -> some View {
        HStack(spacing: 14) {
            Image(systemName: "cpu")
                .font(.system(size: 24))
                .foregroundStyle(p.accInk.color)
                .padding(10)
                .background(RoundedRectangle(cornerRadius: 8).fill(p.acc1.color))

            VStack(alignment: .leading, spacing: 3) {
                Text("Perfil \(profile.tier.displayName)")
                    .font(.headline)
                    .foregroundStyle(p.tx.color)
                Text(String(
                    format: "%.0f GB detectados · techo %.1f GiB · %d worker IA + %d miniaturas",
                    Double(profile.detectedRAMBytes) / Double(1 << 30),
                    profile.ramCeilingGiB,
                    profile.aiWorkers,
                    profile.thumbnailWorkers
                ))
                .font(.subheadline)
                .foregroundStyle(p.mu.color)
            }
        }
    }

    private func themeControls(_ p: ThemePalette) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Tema")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(p.tx.color)
            Picker("Tema", selection: $kind) {
                ForEach(ThemeKind.allCases, id: \.self) { theme in
                    Text(theme.displayName).tag(theme)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()

            HStack(spacing: 14) {
                Text("Modo")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(p.tx.color)
                Picker("Modo", selection: $mode) {
                    ForEach(AppearanceMode.allCases, id: \.self) { m in
                        Text(m.displayName).tag(m)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(maxWidth: 240)
            }
        }
    }

    private func swatchRow(_ p: ThemePalette) -> some View {
        HStack(spacing: 12) {
            swatch("appBg", p.appBg, p)
            swatch("tx", p.tx, p)
            swatch("mu", p.mu, p)
            swatch("acc1", p.acc1, p)
            swatch("acc2", p.acc2, p)
            swatch("accInk", p.accInk, p)
        }
    }

    private func swatch(_ name: String, _ color: RGB, _ p: ThemePalette) -> some View {
        VStack(spacing: 5) {
            RoundedRectangle(cornerRadius: 6)
                .fill(color.color)
                .frame(width: 46, height: 58)
                .overlay(
                    RoundedRectangle(cornerRadius: 6)
                        .stroke(p.mu.color.opacity(0.35), lineWidth: 1)
                )
            Text(name)
                .font(.system(size: 10))
                .foregroundStyle(p.mu.color)
        }
    }

    private struct ContrastRow {
        let name: String
        let ratio: Double
    }

    /// Pares obligatorios por la regla AA de §5: texto/muted sobre fondo y
    /// botones primarios (`accInk` sobre `acc1`/`acc2`).
    private func contrastRows(_ p: ThemePalette) -> [ContrastRow] {
        [
            ContrastRow(name: "texto / fondo", ratio: contrastRatio(p.tx, p.appBg)),
            ContrastRow(name: "muted / fondo", ratio: contrastRatio(p.mu, p.appBg)),
            ContrastRow(name: "accInk / acc1", ratio: contrastRatio(p.accInk, p.acc1)),
            ContrastRow(name: "accInk / acc2", ratio: contrastRatio(p.accInk, p.acc2)),
        ]
    }

    private func contrastSection(_ p: ThemePalette) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Contraste WCAG 2.1 (calculado en vivo)")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(p.tx.color)

            ForEach(contrastRows(p), id: \.name) { row in
                HStack(spacing: 8) {
                    Text(row.name)
                        .font(.system(size: 12))
                        .foregroundStyle(p.mu.color)
                        .frame(width: 110, alignment: .leading)
                    Text(String(format: "%.2f:1", row.ratio))
                        .font(.system(size: 12, weight: .medium, design: .monospaced))
                        .foregroundStyle(p.tx.color)
                    if row.ratio >= 4.5 {
                        // Botón-píldora principal de ejemplo: `accInk` sobre `acc1`.
                        Text("AA")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(p.accInk.color)
                            .padding(.horizontal, 7)
                            .padding(.vertical, 2)
                            .background(Capsule().fill(p.acc1.color))
                    } else {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .font(.system(size: 11))
                            .foregroundStyle(p.mu.color)
                    }
                }
            }
        }
    }
}

private extension RGB {
    var color: Color { Color(red: r, green: g, blue: b) }
}
