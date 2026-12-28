# SaturnMac — Saturn para macOS (Swift nativo)

Porteo de Saturn (gestor local de fotos/vídeos, hoy `visionai_v3` en Python/SQLite) a
macOS 14+ nativo para **MacBook Air M1 8 GB**, según la guía maestra:
[`docs/SATURN_MACOS_SWIFT_BLUEPRINT.md`](../docs/SATURN_MACOS_SWIFT_BLUEPRINT.md).

**Estado:** **M0–M8 completados y verificados en MacBook Air M1 8 GB** (28-dic-2026): `swift build` y
`swift build -c release` limpios (0 errores, 0 warnings), **79/79 tests** del runner nativo en verde y
empaquetado reproducible `dist/Saturn.app` + `dist/Saturn-macOS-arm64.dmg`.

## Requisitos (en el MacBook Air)
- macOS 14 Sonoma o posterior, Apple Silicon (arm64).
- Toolchain Swift 6 — basta el Command Line Tools (**no hace falta Xcode**, ni para compilar
  ni para los tests). Solo frameworks del sistema; **única dependencia externa:
  GRDB.swift 7** (§3), que se descarga la primera vez que compilas (red una sola vez).

## Compilar y probar (aceptación de cada hito, §1)
```bash
cd SaturnMac
swift build          # debe compilar sin errores
swift run SaturnTestRunner   # suite completa (runner nativo; el CLT no trae XCTest)
swift run            # ejecuta la app (ventana demo del Hito M0)
```

## Estructura y desviación respecto a §3
El blueprint describe un workspace Xcode con `Packages/SaturnKit` local. Aquí el
Hito M0 usa **un único paquete SPM** en la raíz para que la aceptación sea `swift build` +
`swift run SaturnTestRunner` desde una sola carpeta. Los módulos respetan los nombres de §3:

| Módulo | Contenido (hitos) |
|---|---|
| `SaturnCore` | Modelos Sendable, `HardwareProfile`, Settings (M0+) |
| `SaturnDesign` | 5 temas claro/oscuro, tokens WCAG AA (§5; M0) |
| `SaturnStorage` | `CatalogDB` GRDB + DDL §4 exacto + FTS5 + deshacer (M1) |
| `SaturnMedia` | Escáner, FSEvents, caché de miniaturas ImageIO (M2) |
| `SaturnAI` / `SaturnRemote` | Coordinador CoreML/Vision (M6), cliente LAN/Tailscale a la RTX 5070 Ti (M7) |
| `SaturnApp` | Ejecutable macOS: shell, galería NSCollectionView (M3+), visor/vídeo (M4)… |

El `.xcodeproj`/workspace se genera en M8 (empaquetado `.app`/`.dmg`). Los tests viven en
`Sources/SaturnTestRunner/`: suites por módulo (HardwareProfile, ThemeContrast, CRUD/queries/
rendimiento y relaciones/deshacer de SaturnStorage) con un TestKit propio — el CLT del Mac no
incluye XCTest ni el módulo Testing (decisión aprobada el 28-dic-2026).

## Hitos (§7)
- [x] **M0** — Paquete base, `HardwareProfile`, 10 paletas §5 y tests WCAG AA. ✓ Verde en el Mac (28-dic-2026).
- [x] **M1** — SaturnStorage escrito (27-dic-2026): DDL §4 literal sobre GRDB, CRUD/filtros/paginación, papelera reversible, pila de deshacer (`corrections`), FTS5 trigram con fallback LIKE y tests (incl. rendimiento con 20.000 filas). ✓ Verde en el Mac (28-dic-2026): 37/37 tests.
- [x] **M2** — SaturnMedia: escáner incremental, bookmarks security-scoped, FSEvents nativo y caché de miniaturas ImageIO/AVFoundation con gate de RAM (+17,8 MB en 500 miniaturas < +120 MB). ✓ Verde en el Mac (28-dic-2026).
- [x] **M3** — Shell nativo (9 secciones, Cmd+K/Cmd+Z, botones laterales ratón) + Galería `NSCollectionView` virtualizada (Masonry + Cuadrícula 1:1, índice espacial por bandas Y para 50.000 ítems, selección múltiple/rubber-band y barra flotante). ✓ Compila limpio y 56/56 tests en verde.
- [x] **M4** — Visor nativo de fotos (zoom/pan acotado, predecodificación de vecinos ←/→) + reproductor `AVPlayer`/`AVPlayerLayer` VideoToolbox con seek coalescido y barra tematizada + `FaceOverlayView` oculto por defecto con enfoque temporal de minutos y dibujo manual. ✓ Compila limpio y 64/64 tests en verde.
- [x] **M5** — Álbumes (contenedor interno + selección múltiple), Personas (índice, detalle, renombrar, fusionar con buscador, portada, «No pertenece» / «No es persona» y «Solo estas personas…»), Carpetas reales en disco + SQLite (`FolderOperations`, crear/renombrar/agrupar/`Cmd+arrastre`/sacar a padre + `FSEvents`) y Papelera reversible + vaciado confirmado + `Cmd+Z` real. ✓ Compila limpio y 70/70 tests en verde.
- [x] **M6** — `SaturnAI` perfil Ligero: `AIModelCoordinator` (1 modelo a la vez, `.cpuAndNeuralEngine`, presión de memoria, control térmico), `VisionClassifier`, `FaceEngine` (Vision + `vDSP`), `DedupEngine` (3 etapas SHA-256 + Vision + 3 alcances), `QualityEngine` (`Accelerate/vImage`) y vistas Duplicados + Informe. ✓ 75/75 tests en verde.
- [x] **M7** — `EnhanceEngine` (Metal rápido + teselado 256×256 px con solape 16 px y `autoreleasepool` por tile, 1080p→4K en 92 MB RAM), `SaturnRemoteClient` (§6 compatible con `saturn_server.py` RTX 5070 Ti) y vistas Mejorar IA (Antes/Después) + Ajustes. ✓ 78/78 tests en verde.
- [x] **M8** — Pulido visual §5 (fondos distintivos por tema, temas custom `.json`, tira de progreso colapsable), empaquetado `scripts/package_saturn_mac.sh` (`Saturn.app` con `.icns` + `Saturn-macOS-arm64.dmg`), build Release arm64 y perfilado final en M1 8 GB. ✓ 79/79 tests en verde.

## Verificación previa hecha desde Windows (27-dic-2026)
- Los 4 pares de contraste obligatorios de §5 (`tx/appBg`, `mu/appBg`, `accInk/acc1`,
  `accInk/acc2`) se calcularon para las 10 paletas con la misma fórmula WCAG que usa el
  código: **todas ≥ 4,5:1** (mínimo global 4,91 en Neumorphism claro `mu/appBg`).
- Constantes de RAM de §2.2 verificadas en aritmética entera exacta:
  ⌊1,8 GiB⌋ = 1 932 735 283 · 3,5 GiB = 3 758 096 384 · 6,0 GiB = 6 442 450 944 ·
  350 MiB = 367 001 600.

## Verificación previa hecha desde Windows (Hito M1, 27-dic-2026)
- Sondas `PRAGMA data_version` (×8): no refleja escrituras del propio proceso ni en WAL ni con
  rollback journal → la caché de facetas usa doble clave: data_version (escritores externos) +
  contador local por instancia (`FacetBox`, patrón `_gen_cat` de Windows). Peor caso de carrera:
  un recálculo extra, jamás datos rancios.
- DDL §4 coteado contra `src/visionai/core/catalog.py`: 17/17 índices y los 3 triggers FTS5
  coinciden literalmente (tabla `corrections` incluida para el deshacer Cmd+Z).
- La búsqueda cae a LIKE con `%`/`_` escapados (`CatalogSQL.likeContains`) cuando el término útil
  mide < 3 caracteres (el índice trigram no puede resolverlos).
- Tests de SaturnStorage: CRUD, filtros/paginación, papelera reversible, upsert que NO pisa flags
  de usuario, deshacer con peek no destructivo y filtro por kind, invalidación de la caché de
  facetas y rendimiento medido con 20.000 filas (listar limit 120 < 10 ms; FTS5 < 15 ms).

## Verificación en el MacBook Air M1 (28-dic-2026)
- Swift 6.3.2 (CLT, sin Xcode): `swift build` exit 0; GRDB.swift 7.12.1 resuelto desde `.build/checkouts`.
- Runner nativo `SaturnTestRunner`: **37/37 en verde** y cobertura comprobada — todos los
  `static func test*` declarados se ejecutan (contador declarado == contador del runner).
- Presupuesto §7/M1 medido en hardware real: 20.000 filas, `listar(limit: 120)` < 10 ms y
  FTS5 < 15 ms (`testListarAndFtsUnderBlueprintBudgets`).
