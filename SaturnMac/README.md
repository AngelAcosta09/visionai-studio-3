# SaturnMac — Saturn para macOS (Swift nativo)

Porteo de Saturn (gestor local de fotos/vídeos, hoy `visionai_v3` en Python/SQLite) a
macOS 14+ nativo para **MacBook Air M1 8 GB**, según la guía maestra:
[`docs/SATURN_MACOS_SWIFT_BLUEPRINT.md`](../docs/SATURN_MACOS_SWIFT_BLUEPRINT.md).

**Estado:** Hito M0 escrito (27-dic-2026) — pendiente de compilar/probar en el Mac.

## Requisitos (en el MacBook Air)
- macOS 14 Sonoma o posterior, Apple Silicon (arm64).
- Xcode 16+ (toolchain Swift 6). Solo frameworks del sistema; **única dependencia
  externa: GRDB.swift 7** (§3), que se descarga la primera vez que compilas (red una sola vez).

## Compilar y probar (aceptación de cada hito, §1)
```bash
cd SaturnMac
swift build          # debe compilar sin errores
swift test           # suite completa (M0: HardwareProfile + contraste WCAG AA)
swift run            # ejecuta la app (ventana demo del Hito M0)
```

## Estructura y desviación respecto a §3
El blueprint describe un workspace Xcode con `Packages/SaturnKit` local. Aquí el
Hito M0 usa **un único paquete SPM** en la raíz para que la aceptación sea exactamente
`swift build && swift test` desde una sola carpeta. Los módulos respetan los nombres de §3:

| Módulo | Contenido (hitos) |
|---|---|
| `SaturnCore` | Modelos Sendable, `HardwareProfile`, Settings (M0+) |
| `SaturnDesign` | 5 temas claro/oscuro, tokens WCAG AA (§5; M0) |
| `SaturnStorage` | `CatalogDB` GRDB + DDL §4 exacto + FTS5 + deshacer (M1) |
| `SaturnMedia` | Escáner, FSEvents, caché de miniaturas ImageIO (M2) |
| `SaturnAI` / `SaturnRemote` | Coordinador CoreML/Vision (M6), cliente LAN/Tailscale a la RTX 5070 Ti (M7) |
| `SaturnApp` | Ejecutable macOS: shell, galería NSCollectionView (M3+), visor/vídeo (M4)… |

El `.xcodeproj`/workspace se genera en M8 (empaquetado `.app`/`.dmg`). Los tests de Core
viven en `Tests/SaturnCoreTests` (la lista de tests de §3 no los incluye; extensión natural).

## Hitos (§7)
- [x] **M0** — Código escrito: paquete base, `HardwareProfile`, 10 paletas §5 y tests WCAG AA. *Pendiente: compilar en el Mac.*
- [ ] M1 — SaturnStorage: SQLite compatible 1:1 con Windows + FTS5 + deshacer
- [ ] M2 — SaturnMedia: escáner, FSEvents, miniaturas
- [ ] M3 — Galería NSCollectionView a 60/120 FPS + shell
- [ ] M4 — Visor nativo + vídeo AVFoundation/VideoToolbox
- [ ] M5 — Álbumes, Personas, Carpetas en disco y Papelera
- [ ] M6 — SaturnAI perfil Ligero (Vision + CoreML + Accelerate)
- [ ] M7 — Mejora IA ligera + cliente remoto RTX 5070 Ti
- [ ] M8 — Empaquetado `.app`/`.dmg`, rendimiento y perfilado final en M1 8 GB

## Verificación previa hecha desde Windows (27-dic-2026)
- Los 4 pares de contraste obligatorios de §5 (`tx/appBg`, `mu/appBg`, `accInk/acc1`,
  `accInk/acc2`) se calcularon para las 10 paletas con la misma fórmula WCAG que usa el
  código: **todas ≥ 4,5:1** (mínimo global 4,91 en Neumorphism claro `mu/appBg`).
- Constantes de RAM de §2.2 verificadas en aritmética entera exacta:
  ⌊1,8 GiB⌋ = 1 932 735 283 · 3,5 GiB = 3 758 096 384 · 6,0 GiB = 6 442 450 944 ·
  350 MiB = 367 001 600.
