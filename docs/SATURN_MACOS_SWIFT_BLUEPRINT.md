# Saturn para macOS (Swift Nativo) — Guía Maestra de Porteo y Perfil Ligero (MacBook Air M1 8 GB)

> **Propósito de este documento:** servir como **especificación única de verdad y manual de ejecución paso a paso** para portear Saturn a **macOS nativo en Swift 6** utilizando un **modelo de IA local** (Qwen 2.5 Coder / Qwen 3 Coder / Inkling / similares), garantizando máximo rendimiento en Apple Silicon y un consumo de memoria seguro en equipos modestos como un **MacBook Air M1 con 8 GB de RAM unificada** (sin ventilador).

---

## 1. Estrategia para tener éxito con un modelo de IA local (Qwen / Inkling)

Los modelos locales son excelentes escribiendo Swift cuando reciben **contratos exactos y tareas pequeñas**, y fallan cuando se les pide «portea toda la app». Sigue estas 5 reglas de oro durante todo el proceso:

1. **Un hito a la vez (M0 → M8):** nunca pidas más de 2–4 archivos por turno. Cada hito debe compilar (`swift build`) y pasar tests (`swift test`) antes de abrir el siguiente.
2. **Contexto limpio por hito:** abre un chat nuevo al pasar de hito y pega únicamente:
   - El **Prompt Maestro de Sistema** (Sección 1.1).
   - La sección exacta del hito actual y los contratos de tipos/tablas que necesita.
3. **Nunca dejes que el LLM invente el esquema SQL ni los endpoints:** usa literalmente el DDL de la Sección 4 y el protocolo remoto de la Sección 6.
4. **Cero dependencias pesadas de Python/Electron/WebView:** en macOS todo se apoya en frameworks del sistema (`AppKit`, `SwiftUI`, `Vision`, `CoreML`, `Accelerate`, `AVFoundation`, `VideoToolbox`, `ImageIO`, `CryptoKit`, `Metal`) más una sola dependencia SPM principal: **GRDB.swift** para SQLite/FTS5.
5. **Validación real en M1 8 GB desde el Hito M3:** mide memoria con *Activity Monitor / Instruments (Allocations)* en cada hito. Si supera el presupuesto, corrige antes de continuar.

### 1.1 Prompt Maestro de Sistema (copiar y pegar en Qwen / Inkling)

```text
Eres un ingeniero senior de macOS (Swift 6, SwiftUI, AppKit, CoreML, Vision, Metal, GRDB/SQLite).
Estamos construyendo Saturn para macOS: un gestor local de fotos y vídeos de alto rendimiento
para bibliotecas de 100.000+ archivos, optimizado para MacBook Air M1 de 8 GB de RAM unificada.

REGLAS INQUEBRANTABLES:
1. Target mínimo: macOS 14.0 (Sonoma), arquitectura arm64 (Apple Silicon), Swift 6 con concurrencia estricta (actors, Sendable).
2. Cero llamadas de red externas (100% offline/local salvo cuando el usuario conecta explícitamente a su propio servidor Saturn en LAN/Tailscale).
3. Cero emojis en la interfaz; usa únicamente SF Symbols.
4. Presupuesto de RAM en M1 8 GB: <= 450 MB en reposo, <= 1.8 GB pico durante tareas de IA.
   - Usa `autoreleasepool { ... }` en TODOS los bucles que procesen imágenes, miniaturas, CGImage o CVPixelBuffer.
   - Solo puede haber UN modelo pesado de CoreML cargado en memoria a la vez (a través de `AIModelCoordinator`).
   - Respeta `ProcessInfo.processInfo.thermalState` y presión de memoria (`DispatchSource.makeMemoryPressureSource`).
5. Para cuadrículas de 10.000+ fotos/vídeos usa `NSCollectionView` envuelto en `NSViewRepresentable` (NUNCA `LazyVGrid` de SwiftUI puro para la galería principal).
6. Respeta exactamente el esquema SQLite de Saturn (`catalog.db`) y las reglas visuales (recuadros faciales ocultos por defecto, contraste WCAG AA >= 4.5:1, 5 temas en claro y oscuro).
7. Entrega siempre código completo, compilable y sin `// TODO: implementar`. Al final de cada hito incluye pruebas unitarias XCTest/Swift Testing y el comando exacto para verificar.
```

---

## 2. Perfil de Hardware Adaptativo: MacBook Air M1 (8 GB) vs PC RTX 5070 Ti

### 2.1 Realidad de la memoria en M1 8 GB
En un MacBook Air M1 con 8 GB de memoria unificada:
- macOS + WindowServer + apps base consumen ~3,0–3,8 GB.
- Quedan **~3,5–4,0 GB reales** antes de que el SSD empiece a hacer swap agresivo (que congela la UI y desgasta el SSD).
- Además, el M1 Air **no tiene ventilador**: tras ~2–4 minutos de GPU/CPU al 100 %, entra en throttling térmico.
- **Ventaja secreta de Apple Silicon:** el **Apple Neural Engine (ANE)** de 16 núcleos corre modelos de Vision/CoreML consumiendo **< 4 W**, casi sin calentar el equipo y usando una fracción de la RAM de PyTorch/CUDA.

### 2.2 Perfiles automáticos de ejecución (`HardwareProfile`)

Al arrancar, Saturn detecta `ProcessInfo.processInfo.physicalMemory` y selecciona perfil automáticamente (ajustable por el usuario):

| Perfil | Condición | Techo RAM | Concurrencia IA | Motores activos |
|---|---|---:|---:|---|
| **Ligero (M1 8 GB)** | RAM ≤ 8 GB | **1,8 GB** | 1 worker IA + 2 thumbs | Apple Vision (ANE) + MobileFaceNet CoreML + CoreImage Metal + ESRGAN Compact por tiles |
| **Equilibrado** | 12–16 GB RAM | **3,5 GB** | 2 workers IA + 4 thumbs | Vision + MobileCLIP-S0 CoreML + MobileFaceNet + ESRGAN x2/x4 tiles |
| **Completo** | ≥ 24 GB RAM (Pro/Max) | **6,0 GB** | 3 workers IA + 6 thumbs | SigLIP 2 CoreML/MLX + InsightFace/ArcFace + ESRGAN x4 |
| **Híbrido Remoto** | Conectado a tu PC RTX 5070 Ti | **≤ 350 MB** | 0 local (100 % PC) | Delega indexado, rostros, SigLIP 2 y SeedVR2 al Servidor Saturn del PC por LAN/Tailscale |

### 2.3 Equivalencia exacta de motores IA (PC RTX 5070 Ti → MacBook Air M1 8 GB)

| Capacidad de Saturn | PC Windows (RTX 5070 Ti) | MacBook Air M1 8 GB (Perfil Ligero) | RAM pico | Tiempo aprox. | Ventaja clave en Mac |
|---|---|---|---:|---:|---|
| **Clasificación / Temáticas** | SigLIP 2 (`google/siglip2`) en PyTorch CUDA | **Apple Vision `VNClassifyImageRequest`** (taxonomía mapeada a temáticas de Saturn) + etiquetas personalizadas opcionales con **MobileCLIP-S0 CoreML INT8** | **~45 MB** (Vision) / **~190 MB** (MobileCLIP) | 8–15 ms/img | Vision viene preinstalado en macOS (0 MB descarga) y corre en el ANE |
| **Búsqueda Semántica** | SigLIP 2 embeddings 768-d | **MobileCLIP-S0 (CoreML FP16/INT8)** 512-d (cargado bajo demanda; se descarga tras 20 s sin uso) + **SQLite FTS5** instantáneo | **~180 MB** | ~12 ms/img, < 5 ms consulta | 10× más ligero que SigLIP 2, precisión excelente para fotos cotidianas |
| **Detección de Rostros** | InsightFace RetinaFace (`buffalo_l`) | **Apple Vision `VNDetectFaceRectanglesRequest`** (fotos + keyframes de vídeo cada 2 s) | **~35 MB** | 5–10 ms/img | Nativo ANE, soporta rotación EXIF y fotogramas de vídeo con mínimo calor |
| **Reconocimiento / Clustering Facial** | InsightFace ArcFace `w600k_r50` | **MobileFaceNet / EdgeFace-S (CoreML FP16)** (112×112 alineado con `VNDetectFaceLandmarksRequest`, embedding 512-d L2 + similitud coseno `vDSP`) | **~75 MB** (~18 MB en disco) | 4 ms/rostro | Compatible conceptualmente con `persons` y `face_links` de Saturn |
| **Duplicados Exactos** | SHA-256 (Rust) | **CryptoKit `SHA256`** por streaming en bloques de 1 MiB (solo tras agrupar por `size` + hash parcial de primeros/últimos 64 KiB) | **< 20 MB** | ~2 GB/s en SSD M1 | Hardware SHA-256 en instrucciones ARMv8 Crypto |
| **Duplicados Visuales** | pHash + DINOv2-small (350 MB) | **Apple Vision `VNGenerateImageFeaturePrintRequest`** + `computeDistance(_:to:)` (o coseno en `vDSP`) | **~60 MB** | 10–14 ms/img | Reemplaza por completo a DINOv2 sin descargar modelos y corre en ANE |
| **Calidad (borrosidad / luz)** | OpenCV Laplaciano | **Accelerate `vImage`** (convolución Laplaciana + histograma luminancia) | **< 15 MB** | < 2 ms/img | 0 dependencias, acelerado por AMX |
| **Mejorar IA (Fotos / Vídeos)** | Real-ESRGAN / 4x-UltraSharp / SeedVR2 | **Modo Rápido:** CoreImage Metal (`CISharpenLuminance`, `CINoiseReduction`, `CIToneCurve`, `CILanczosScaleTransform`). **Modo IA Ligero:** `realesr-general-x4v3` / `RealESRGAN_x2plus` en **CoreML FP16 por tiles de 256×256 px** con solape de 16 px. **SeedVR2:** deshabilitado en local en ≤ 16 GB, **disponible vía Cliente Remoto apuntando a tu RTX 5070 Ti** | **~80 MB** (Metal) / **~350 MB** (ESRGAN tiles) | ~0,1 s (Metal) / ~1,5 s foto (CoreML) | Nunca se queda sin RAM; para vídeos pesados 4K/SeedVR2 delega al PC |

### 2.4 Reglas obligatorias de gestión de memoria y temperatura (`AIModelCoordinator`)

```swift
// Contrato que Qwen/Inkling debe respetar en SaturnAI/AIModelCoordinator.swift
public actor AIModelCoordinator {
    public enum LoadedModel: Equatable {
        case none, mobileFaceNet, mobileCLIP, realESRGAN
    }
    // 1. Antes de cargar un MLModel nuevo, liberar el anterior (model = nil).
    // 2. Configurar MLModelConfiguration().computeUnits = .cpuAndNeuralEngine en perfil Ligero
    //    para no saturar la GPU que renderiza la UI a 60/120 FPS.
    // 3. Temporizador de descarga tras 20 s de inactividad.
    // 4. Suscribirse a DispatchSource.makeMemoryPressureSource(eventMask: [.warning, .critical]):
    //    descargar inmediatamente modelos + vaciar caché RAM de miniaturas.
    // 5. Antes de cada lote de 16 imágenes comprobar ProcessInfo.processInfo.thermalState:
    //    - .nominal / .fair -> velocidad normal
    //    - .serious -> pausa 150 ms entre imágenes
    //    - .critical -> pausar cola y mostrar aviso discreto «Enfriando Mac…»
}
```

---

## 3. Arquitectura Nativa en Swift (Estructura de Proyecto)

Organiza el proyecto como un workspace Xcode con un **Swift Package local modular** (`Packages/SaturnKit`) más el target ejecutable macOS (`SaturnApp`). Esta separación obliga al modelo local a trabajar en módulos pequeños y testeables con `swift test`:

```text
SaturnMac/
├── SaturnMac.xcodeproj
├── Packages/SaturnKit/
│   ├── Package.swift                 # Única dependencia externa: GRDB.swift (v7+)
│   ├── Sources/
│   │   ├── SaturnCore/               # Modelos Sendable, enums, HardwareProfile, Settings
│   │   ├── SaturnStorage/            # CatalogDB (GRDB + DDL exacto + FTS5 + Undo/Corrections)
│   │   ├── SaturnMedia/              # FileScanner, FSEventsWatcher, ThumbCache (ImageIO), VideoPlayerCore
│   │   ├── SaturnAI/                 # AIModelCoordinator, VisionClassifier, FaceEngine, DedupEngine, QualityEngine, EnhanceEngine
│   │   ├── SaturnRemote/             # SaturnRemoteClient (conexión LAN/Tailscale a PC RTX 5070 Ti)
│   │   └── SaturnDesign/             # 5 Temas (claro/oscuro), tokens WCAG AA, modificadores SwiftUI/AppKit
│   └── Tests/
│       ├── SaturnStorageTests/
│       ├── SaturnMediaTests/
│       ├── SaturnAITests/
│       └── SaturnDesignTests/
└── SaturnApp/
    ├── App/                          # SaturnApp.swift, AppState, menú nativo macOS, atajos Cmd+K/Cmd+Z
    ├── Views/
    │   ├── Shell/                    # Sidebar colapsable, Topbar, Panel derecho contextual, Progreso colapsable
    │   ├── Gallery/                  # NSCollectionView virtualizada (Masonry + Cuadrícula), Barra tamaño compacta
    │   ├── Viewer/                   # Visor fotos (zoom/pan) + AVFoundation VideoToolbox + recuadros faciales (ocultos por defecto)
    │   ├── Albums/                   # Contenedor interno de álbumes + selección múltiple
    │   ├── People/                   # Índice virtualizado de personas + detalle interno + fusión/renombrado/portada
    │   ├── Folders/                  # Carpetas vinculadas con operaciones reales en disco + Drag&Drop con Cmd + Papelera
    │   ├── Duplicates/               # Exactos SHA-256 + Similares Vision + dentro de carpeta / contra biblioteca
    │   ├── Enhance/                  # Comparativa Antes/Después (Metal rápido + CoreML tiles + remoto RTX 5070 Ti)
    │   ├── Trash/                    # Papelera interna reversible 30 días + vaciado definitivo
    │   ├── Report/                   # Estadísticas rápidas del catálogo
    │   └── Settings/                 # Temas, perfil de hardware M1, carpetas vinculadas, conexión Servidor Remoto
    └── Resources/
        ├── Models/                   # Modelos CoreML ligeros (.mlmodelc descargables bajo demanda)
        └── Assets.xcassets           # Icono Saturn (.icns) y fuentes empaquetadas (Space Grotesk, JetBrains Mono, Pirata One)
```

### Decisiones técnicas críticas en macOS (evitan cuellos de botella)

| Área | Implementación obligatoria | Por qué (evita errores típicos de LLMs) |
|---|---|---|
| **Galería de 100k+ fotos** | `NSCollectionView` + `NSCollectionViewLayout` personalizado (Masonry y Cuadrícula 1:1) dentro de `NSViewRepresentable` | `LazyVGrid` de SwiftUI se traba y dispara RAM > 3 GB al hacer scroll rápido por 50k–100k ítems. `NSCollectionView` recicla vistas en O(1) con ~150 MB RAM. |
| **Miniaturas instantáneas** | `CGImageSourceCreateThumbnailAtIndex` (`kCGImageSourceCreateThumbnailFromImageAlways: true`, `kCGImageSourceCreateThumbnailWithTransform: true`, max 360 px) + caché en disco `~/Library/Caches/Saturn/thumbs/` + `NSCache` con `totalCostLimit = 180 * 1024 * 1024` | Respeta orientación EXIF automáticamente, decodifica 10× más rápido que `NSImage(contentsOf:)` y nunca carga una foto de 48 MP entera en RAM solo para una miniatura. |
| **Reproductor de vídeo** | `AVPlayer` + `AVPlayerLayer` (sin `AVKit` controls pesados, barra tematizada propia) + decodificación hardware **VideoToolbox** | En M1, H.264, HEVC 10-bit (`.MOV` de iPhone) y ProRes se reproducen y hacen seek sin sacudidas a 60 FPS con < 8 % CPU. Para codecs exóticos (MKV/VP9/AV1) opcionalmente `ffmpeg` embebido como respaldo. |
| **HyperGlass nativo** | `NSVisualEffectView` (`.hudWindow` / `.sidebar` / `.behindWindow`) en macOS 14–15, y `NSGlassEffectView` condicional (`#available(macOS 26, *)`) | Cristal real GPU de macOS (0 % CPU extra, sin hacks Win32 ni `rf-glass`). |
| **Permisos de carpetas** | **Security-Scoped Bookmarks** (`URL.bookmarkData(options: .withSecurityScope)`) guardados en `UserDefaults` / SQLite | Si la app usa App Sandbox (o en macOS Sequoia permisos TCC), sin bookmarks las carpetas vinculadas pierden acceso al reiniciar. |
| **Navegación ratón/trackpad** | `NSEvent.addLocalMonitorForEvents(matching: .otherMouseDown)` (botones laterales 3 y 4) + gesto swipe horizontal de 2 dedos | Replica la navegación Atrás/Adelante de Saturn Windows de forma nativa en macOS. |

---

## 4. Contrato Exacto de Base de Datos (`catalog.db`)

Saturn macOS debe usar el **mismo esquema SQLite** que Saturn Windows. El esquema vive repartido en varios módulos que comparten la misma conexión de `catalog.db`: `src/visionai/core/catalog.py` (tablas base, migraciones e índices), `src/visionai/core/duplicates.py` (`duplicate_fingerprints`), `src/visionai/core/library_analysis.py` (`library_analysis_state`) y `src/visionai/gui_web/api_gestor.py` (`trashed_folders`, `user_folders`). PRAGMAs de conexión: `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, `PRAGMA foreign_keys = ON`, `PRAGMA temp_store = MEMORY`, `PRAGMA busy_timeout = 15000`, `PRAGMA mmap_size = 134217728` (128 MB; reducible en el perfil Ligero) y `PRAGMA cache_size = -16000` (16 MB en M1 8 GB; el Windows usa -32000).

```sql
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    hash TEXT,
    width INTEGER,
    height INTEGER,
    mtime REAL,
    added_at REAL,
    is_video INTEGER NOT NULL DEFAULT 0,
    in_trash INTEGER NOT NULL DEFAULT 0,
    trash_at REAL,
    favorite INTEGER NOT NULL DEFAULT 0,
    size INTEGER,
    duration REAL,
    trash_mtime_ns INTEGER,
    trash_size INTEGER,
    trash_hash TEXT,
    dir_path TEXT
);

CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY,
    name TEXT,
    created_at REAL,
    cover_file_id INTEGER,
    cover_bbox TEXT
);

CREATE TABLE IF NOT EXISTS face_links (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id),
    bbox TEXT NOT NULL,                  -- JSON "[x1,y1,x2,y2]" en píxeles de imagen/vídeo
    time_ms INTEGER NOT NULL DEFAULT -1, -- -1 para fotos; >= 0 ms para fotogramas de vídeo
    person_id INTEGER REFERENCES persons(id),
    state TEXT NOT NULL DEFAULT 'auto',  -- 'auto' | 'accepted' | 'rejected'
    created_at REAL,
    UNIQUE(file_id, bbox, time_ms)
);

CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    file_id INTEGER,
    person_id INTEGER,
    payload TEXT,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS file_tags (
    file_id INTEGER NOT NULL REFERENCES files(id),
    tag_id INTEGER NOT NULL REFERENCES tags(id),
    PRIMARY KEY (file_id, tag_id)
);

CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    cover_file_id INTEGER,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS album_files (
    album_id INTEGER NOT NULL REFERENCES albums(id),
    file_id INTEGER NOT NULL REFERENCES files(id),
    PRIMARY KEY (album_id, file_id)
);

CREATE TABLE IF NOT EXISTS embeddings (
    file_id INTEGER NOT NULL REFERENCES files(id),
    kind TEXT NOT NULL,                  -- Windows guarda: 'dino' | 'clip' | 'phash' | 'face:<link_id>'; el porteo Mac puede añadir sus propios kinds (ej. 'mobileclip')
    blob BLOB,                           -- Float32 little-endian L2-normalizado (o archivo VNFeaturePrint)
    PRIMARY KEY (file_id, kind)
);

CREATE TABLE IF NOT EXISTS analyses (
    file_id INTEGER PRIMARY KEY REFERENCES files(id),
    hash TEXT,
    category TEXT,
    top3 TEXT,
    auto_tags TEXT,
    decision TEXT,
    reasons TEXT,
    quality TEXT,
    n_faces INTEGER,
    face_labels TEXT,
    analyzed_at REAL
);

CREATE TABLE IF NOT EXISTS library_analysis_suggestions (
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    score REAL NOT NULL,
    rank INTEGER NOT NULL,
    PRIMARY KEY (file_id, label)
);

-- Estado incremental del análisis de biblioteca (lo crea `core/library_analysis.py`)
CREATE TABLE IF NOT EXISTS library_analysis_state (
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    signature TEXT NOT NULL,
    mtime_ns INTEGER NOT NULL,
    size INTEGER NOT NULL,
    PRIMARY KEY (file_id, kind)
);

CREATE TABLE IF NOT EXISTS dup_keeps (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    hash TEXT,
    decided_at REAL NOT NULL
);

-- Huellas de duplicados (las crea `core/duplicates.py` sobre la misma conexión)
CREATE TABLE IF NOT EXISTS duplicate_fingerprints (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    signature TEXT NOT NULL,
    partial TEXT,
    full TEXT,
    visual BLOB,
    path TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS custom_tematicas (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS file_tematica_override (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    tematica TEXT,
    updated_at REAL
);

CREATE TABLE IF NOT EXISTS linked_folders (
    path TEXT PRIMARY KEY,
    added_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS excluded_folders (
    path TEXT PRIMARY KEY,
    excluded_at REAL NOT NULL
);

-- Carpetas en papelera y creadas por el usuario (las crea `gui_web/api_gestor.py`)
CREATE TABLE IF NOT EXISTS trashed_folders (
    path TEXT PRIMARY KEY,
    trashed_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS user_folders (
    path TEXT PRIMARY KEY,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS enhanced_links (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    parent_file_id INTEGER REFERENCES files(id) ON DELETE SET NULL,
    profile TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS file_revisado (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    reviewed_at REAL NOT NULL
);

-- Búsqueda instantánea por ruta/nombre (FTS5 trigram). En Windows se crea BAJO DEMANDA
-- (`Catalog.ensure_fts()`) y se sincroniza con estos 3 triggers; el tokenizado es
-- `trigram` (coincide con Windows), NO `unicode61`.
CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
    path,
    tokenize='trigram'
);

CREATE TRIGGER IF NOT EXISTS files_fts_ai AFTER INSERT ON files BEGIN
    INSERT INTO files_fts(rowid, path) VALUES (new.id, COALESCE(new.path, ''));
END;
CREATE TRIGGER IF NOT EXISTS files_fts_ad AFTER DELETE ON files BEGIN
    DELETE FROM files_fts WHERE rowid = old.id;
END;
CREATE TRIGGER IF NOT EXISTS files_fts_au AFTER UPDATE OF path ON files BEGIN
    DELETE FROM files_fts WHERE rowid = old.id;
    INSERT INTO files_fts(rowid, path) VALUES (new.id, COALESCE(new.path, ''));
END;

-- Índices obligatorios (garantizan < 10 ms en 100.000+ filas)
CREATE INDEX IF NOT EXISTS idx_files_trash_mtime_id ON files(in_trash, mtime, id);
CREATE INDEX IF NOT EXISTS idx_files_trash_added ON files(in_trash, added_at);
CREATE INDEX IF NOT EXISTS idx_files_trash_size_id ON files(in_trash, size, id);
CREATE INDEX IF NOT EXISTS idx_files_trash_video_mtime ON files(in_trash, is_video, mtime);
CREATE INDEX IF NOT EXISTS idx_files_trash_fav_mtime ON files(in_trash, favorite, mtime);
CREATE INDEX IF NOT EXISTS idx_files_trash_at ON files(in_trash, trash_at);
CREATE INDEX IF NOT EXISTS idx_files_trash_dir_mtime ON files(in_trash, dir_path, mtime);
CREATE INDEX IF NOT EXISTS idx_files_hash ON files(hash);
CREATE INDEX IF NOT EXISTS idx_face_links_person_state ON face_links(person_id, state, id);
CREATE INDEX IF NOT EXISTS idx_face_links_person_file ON face_links(person_id, state, file_id);
CREATE INDEX IF NOT EXISTS idx_face_links_state_file ON face_links(state, file_id);
CREATE INDEX IF NOT EXISTS idx_file_tags_tag ON file_tags(tag_id);
CREATE INDEX IF NOT EXISTS idx_album_files_file ON album_files(file_id);
CREATE INDEX IF NOT EXISTS idx_corrections_kind_file ON corrections(kind, file_id);
CREATE INDEX IF NOT EXISTS idx_analyses_category ON analyses(category);
CREATE INDEX IF NOT EXISTS idx_override_tematica ON file_tematica_override(tematica);
CREATE INDEX IF NOT EXISTS idx_embeddings_kind_file ON embeddings(kind, file_id);
```

---

## 5. Sistema Visual y los 5 Temas Oficiales en Swift

Respeta todas las reglas de `docs/DESIGN_SYSTEM.md`:
- **Contraste WCAG 2.1 AA (≥ 4,5:1)** en todos los temas (claro y oscuro), incluyendo botones primarios (`accInk` sobre `acc1`/`acc2`).
- **Recuadros faciales ocultos por defecto** en fotos y vídeos (con botón «Mostrar recuadros» en el panel del visor; activación temporal al pulsar un minuto o «Marcar rostro», restaurando al cerrar).
- **Barra de tamaño compacta** por vista independiente: toggle `Cuadrícula` (icono + texto), divisor, presets segmentados uniformes `XS / S / M / L / XL`, slider fino y etiqueta tabular (`162 px`).
- **Tira de progreso colapsable** hacia el borde derecho y **acciones ligeras concurrentes** (etiquetar, favoritos, mover a papelera o renombrar personas nunca se bloquean mientras corre un escaneo o detección facial en segundo plano).

### Paleta base de los 5 temas (tokens de `SaturnDesign`)

| Tema | Modo | `appBg` | `tx` | `mu` | `acc1` | `acc2` | `accInk` | Estética macOS |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **Aurora** | Oscuro | `#1A1626` | `#ECEAF6` | `#ADA8C4` | `#B79FE0` | `#9F86D6` | `#171126` | Mesh lavanda suave + cristal translúcido |
| **Aurora** | Claro | `#F4F0E7` | `#1C1C1E` | `#62656C` | `#CBB6EA` | `#B79FE0` | `#171126` | Crema cálido + pastel lavanda |
| **Vaporwave** | Oscuro | `#0D0221` | `#F8F0FF` | `#C7B6E6` | `#FF71CE` | `#B967FF` | `#160530` | Esquinas `6 px`, neón rosa/cian, Space Grotesk |
| **Vaporwave** | Claro | `#F7F2FB` | `#241038` | `#5E4A78` | `#C22A88` | `#7A3FD1` | `#FFFFFF` | Pastel synthwave legible |
| **Neumorphism** | Oscuro | `#26292F` | `#E6EAF2` | `#A4ACB9` | `#9D8CFF` | `#B3A1FF` | `#171A1F` | Monocromo sin bordes duros, doble sombra suave |
| **Neumorphism** | Claro | `#E0E5EC` | `#222733` | `#586174` | `#5546E0` | `#4436C8` | `#FFFFFF` | Relieve táctil gris perla |
| **Horror Neo** | Oscuro | `#1A0000` | `#F5E6E6` | `#C29B9B` | `#FF5050` | `#E04840` | `#1A0000` | Obsidiana + carmesí, títulos Pirata One |
| **Horror Neo** | Claro | `#E4DCD2` | `#2A0E10` | `#633C3F` | `#A31220` | `#7A0C18` | `#F7F1E8` | Pergamino antiguo + sangre seca |
| **HyperGlass** | Oscuro | `#16161A` | `#F2F3F7` | `#A5A8B4` | `#C9BCFF` | `#9D8CFF` | `#0E0C16` | `NSVisualEffectView` / `NSGlassEffectView` acromático + lentes elevadas |
| **HyperGlass** | Claro | `#F0F0F3` | `#111216` | `#585C68` | `#5F45CC` | `#4B2E9E` | `#FFFFFF` | Cristal platino escarchado |

*También soportar carga de temas personalizados `.json` desde `~/Library/Application Support/Saturn/themes/custom/` con la misma estructura que `themes_registry.py`.*

---

## 6. Modo Cliente Remoto (MacBook Air M1 → PC RTX 5070 Ti)

Para tareas pesadas (SeedVR2, 4x-UltraSharp 4K, indexado de 100k fotos con SigLIP 2 o InsightFace completo), la app Swift incluye un cliente HTTP nativo compatible con `saturn_server.py` (el servidor que ya tienes en Windows):

| Endpoint del servidor Saturn | Método | Uso desde `SaturnRemoteClient` |
|---|---|---|
| `/_auth/status` | `GET` | Comprobar conexión y sesión activa (`Authorization: Bearer <token>`) |
| `/_auth/login` | `POST` | Enviar `{"clave": "<PIN>"}` → recibir token + nombre + permisos (`solo_lectura`, `permite_borrar_disco`) |
| `/_auth/logout` | `POST` | Cerrar sesión remota |
| `/_api/<metodo>` | `POST` | Invocar cualquier método JSON de `Api` (`estado`, `listar`, `detalle`, `personas_lista`, `duplicados`, `mejora_lanzar`, etc.) con `{"args": [...]}` |
| `/_upload` | `POST` | Subir fotos/vídeos desde el Mac al PC con cabeceras `X-Saturn-Filename` y `X-Saturn-Folder` |
| URLs devueltas en `thumbs_base` / `video_src` | `GET` | Cargar miniaturas en `URLCache` y reproducir vídeo directo con `AVPlayer(url:)` (soporta HTTP Range + HLS) |

---

## 7. Hoja de Ruta Atómica en 9 Hitos (M0 → M8) para Qwen / Inkling

> **Cómo usar esta hoja de ruta:** completa un hito a la vez. No avances al siguiente hasta que el **Criterio de Aceptación** esté 100 % en verde.
>
> **Estado (28-dic-2026):** Hitos M0 y M1 **verdes en el MacBook Air M1** (Swift 6.3.2 CLT): `swift build` limpio y 37/37 tests del runner nativo `SaturnTestRunner`, que sustituye a `swift test` porque el CLT no incluye XCTest (desviación aprobada). Siguiente: M2.

### Hito M0 — Proyecto Base, `HardwareProfile` y Sistema de Diseño
- **Objetivo:** crear el proyecto Swift Package + app macOS ejecutable con los 5 temas (claro/oscuro) y detección de hardware (M1 8 GB → perfil Ligero automático).
- **Archivos:** `Package.swift`, `SaturnCore/HardwareProfile.swift`, `SaturnDesign/ThemeTokens.swift`, `SaturnDesign/SaturnTheme.swift`, `SaturnApp/SaturnApp.swift`.
- **Aceptación:** `swift build && swift test`; tests verifican contraste WCAG AA ≥ 4,5:1 en los 10 modos y detección de perfil `lightweight` con 8 GB.
- **Prompt para Qwen/Inkling:**
  > «Ejecuta el Hito M0 de `SATURN_MACOS_SWIFT_BLUEPRINT.md`. Crea `Package.swift` (macOS 14+, Swift 6, dependencia GRDB 7), `SaturnCore/HardwareProfile.swift` (detecta RAM unificada, estado térmico y elige `.lightweight` para <= 8 GB), y `SaturnDesign/ThemeTokens.swift` con los 5 temas × claro/oscuro de la Sección 5. Incluye tests en `SaturnDesignTests` que calculen contraste WCAG AA (>= 4.5:1) para todos los temas. Ejecuta `swift test`.»

### Hito M1 — `SaturnStorage`: Catálogo SQLite Compatible + FTS5 + Deshacer
- **Objetivo:** implementar `CatalogDB` sobre GRDB.swift con el DDL exacto de la Sección 4, consultas paginadas ultrarrápidas, búsqueda FTS5, facetas cacheadas por `PRAGMA data_version` y pila de `corrections` (`Cmd+Z`).
- **Archivos:** `SaturnStorage/CatalogDB.swift`, `SaturnStorage/CatalogModels.swift`, `SaturnStorage/CatalogQueries.swift`, `SaturnStorage/UndoManagerStore.swift`.
- **Aceptación:** `swift test` pasa CRUD de archivos, álbumes, personas, temáticas, papelera reversible y `Cmd+Z`; test de rendimiento con 20.000 filas sintéticas: `listar(limit: 120)` < 10 ms y FTS5 < 15 ms.
- **Prompt para Qwen/Inkling:**
  > «Ejecuta el Hito M1. Implementa `SaturnStorage` usando GRDB.swift con el DDL exacto de la Sección 4 (`files`, `persons`, `face_links`, `albums`, `album_files`, `analyses`, `embeddings`, `custom_tematicas`, `file_tematica_override`, `linked_folders`, `excluded_folders`, `dup_keeps`, `corrections`, `duplicate_fingerprints`, `library_analysis_state`, `trashed_folders`, `user_folders`, `files_fts` con sus 3 triggers y todos sus índices). Implementa caché rápida por `PRAGMA data_version`, paginación con filtros (favorito, vídeo, imagen, categoría, álbum, persona, orden reciente/antigua/nombre/peso/temática) y deshacer. Escribe tests completos en `SaturnStorageTests`.»

### Hito M2 — `SaturnMedia`: Escáner Rápido, `FSEvents` y Caché de Miniaturas
- **Objetivo:** vincular carpetas con Security-Scoped Bookmarks, escanear fotos/vídeos de forma incremental, vigilar cambios en disco con `FSEvents` y generar miniaturas instantáneas con `ImageIO` + `AVAssetImageGenerator` respetando un techo estricto de RAM.
- **Archivos:** `SaturnMedia/BookmarkStore.swift`, `SaturnMedia/MediaScanner.swift`, `SaturnMedia/FSEventsWatcher.swift`, `SaturnMedia/ThumbnailPipeline.swift`.
- **Aceptación:** `ThumbnailPipeline` usa `autoreleasepool`, `CGImageSourceCreateThumbnailAtIndex` y `NSCache(totalCostLimit: 180 MB)`; al generar 500 miniaturas la RAM no sube de +120 MB y no hay fugas.
- **Prompt para Qwen/Inkling:**
  > «Ejecuta el Hito M2. Implementa `SaturnMedia`: `BookmarkStore` (Security-Scoped Bookmarks macOS), `MediaScanner` (escaneo concurrente acotado a 2–4 tareas según `HardwareProfile`, detectando fotos/vídeos y guardando `width`, `height`, `size`, `mtime`, `duration`, `dir_path`), `FSEventsWatcher` (sin polling) y `ThumbnailPipeline` usando `CGImageSourceCreateThumbnailAtIndex` para fotos y `AVAssetImageGenerator` para vídeos, caché disco JPEG en `~/Library/Caches/Saturn/thumbs/` y `NSCache` con `totalCostLimit` adaptativo. Usa `autoreleasepool` en todo procesamiento de imágenes.»

### Hito M3 — Galería Virtualizada a 60/120 FPS (`NSCollectionView`) + Shell
- **Objetivo:** ventana nativa macOS con sidebar colapsable (9 secciones en el orden oficial: Galería, Álbumes, Personas, Duplicados, Carpetas, Mejorar IA, Papelera, Informe, Ajustes), barra superior con búsqueda (`Cmd+K`), selector de apariencia, botón deshacer (`Cmd+Z`) y galería virtualizada `NSCollectionView` en modo **Proporción real (Masonry)** y **Cuadrícula perfecta (1:1)** con barra de tamaño compacta independiente por vista.
- **Archivos:** `SaturnApp/Views/Shell/*`, `SaturnApp/Views/Gallery/VirtualGalleryView.swift`, `SaturnApp/Views/Gallery/MasonryLayout.swift`, `SaturnApp/Views/Gallery/SizeControlBar.swift`.
- **Aceptación:** hacer scroll rápido por 50.000 ítems mantiene 60 FPS y **< 450 MB de RAM** en M1 8 GB; cambio de tamaño y cuadrícula no genera huecos ni saltos bruscos; botones laterales del ratón navegan Atrás/Adelante.
- **Prompt para Qwen/Inkling:**
  > «Ejecuta el Hito M3. Crea el Shell nativo macOS (con soporte `NSVisualEffectView` para HyperGlass y los 5 temas) y la Galería usando `NSCollectionView` + `NSViewRepresentable` con un `NSCollectionViewLayout` personalizado que soporte modo Masonry (proporción real) y Cuadrícula 1:1 sin huecos. Añade la barra de tamaño compacta (toggle Cuadrícula, presets segmentados XS/S/M/L/XL, slider fino, lectura tabular), selección múltiple (arrastre + Shift/Cmd + barra flotante inferior) y botones Atrás/Adelante del ratón.»

### Hito M4 — Visor Nativo + Reproductor `AVFoundation` / VideoToolbox
- **Objetivo:** visor a pantalla completa de fotos (zoom con trackpad/rueda, pan suave, predecodificación de vecinos ←/→) y reproductor de vídeo nativo con `AVPlayerLayer` + VideoToolbox (arranque instantáneo, seek sin sacudidas, velocidad 0,5×–2×, volumen, pantalla completa), panel lateral de detalles y **recuadros faciales ocultos por defecto** con botón «Mostrar recuadros», clic en minutos de vídeo y trazado manual de rostro.
- **Archivos:** `SaturnApp/Views/Viewer/MediaViewerSheet.swift`, `SaturnApp/Views/Viewer/NativeVideoPlayerView.swift`, `SaturnApp/Views/Viewer/FaceOverlayView.swift`.
- **Aceptación:** reproducir un `.MOV` HEVC de iPhone y arrastrar la barra de tiempo rápidamente no produce pantalla negra ni pausas involuntarias; los recuadros faciales están ocultos al abrir cualquier foto o vídeo.
- **Prompt para Qwen/Inkling:**
  > «Ejecuta el Hito M4. Implementa el visor de fotos y vídeos con `AVPlayer` + `AVPlayerLayer` (VideoToolbox hardware), barra de controles tematizada propia, pre-carga de anterior/siguiente, panel de detalles (temática, personas, similares, acciones), y `FaceOverlayView` oculto por defecto (`showFaceBoxes = false`) con toggle explícito, enfoque temporal al hacer clic en un minuto del vídeo y modo de dibujo manual de caja facial.»

### Hito M5 — Álbumes, Personas, Carpetas Reales en Disco y Papelera
- **Objetivo:** vistas internas completas de **Álbumes** (contenedor interno sin redirigir a galería, selección múltiple), **Personas** (índice virtualizado, detalle interno, renombrar, fusionar con buscador, elegir portada, «No pertenece» / «No es persona» y «Solo estas personas…»), **Carpetas** (crear, renombrar, agrupar, mover con `Cmd+arrastre`, sacar a padre en disco + SQLite, sincronizar con `FSEvents`) y **Papelera** (restaurar y vaciado definitivo con confirmación segura).
- **Archivos:** `SaturnApp/Views/Albums/*`, `SaturnApp/Views/People/*`, `SaturnApp/Views/Folders/*`, `SaturnApp/Views/Trash/*`, `SaturnMedia/FolderOperations.swift`.
- **Aceptación:** todas las acciones ligeras funcionan sin bloquearse aunque haya una tarea de IA en curso; `Cmd+Z` deshace cambios de catálogo; mover/renombrar en Carpetas se refleja en Finder y en `catalog.db`.

### Hito M6 — `SaturnAI` Perfil Ligero M1 8 GB (Vision + CoreML + Accelerate)
- **Objetivo:** implementar `AIModelCoordinator` (un modelo a la vez + presión de memoria + control térmico) y los 4 motores ligeros:
  1. `VisionClassifier` (`VNClassifyImageRequest` → temáticas en español + `MobileCLIP-S0` opcional).
  2. `FaceEngine` (`VNDetectFaceRectanglesRequest` + `VNDetectFaceLandmarksRequest` + `MobileFaceNet` CoreML + clustering coseno con `vDSP`, en fotos y keyframes de vídeo).
  3. `DedupEngine` (embudo 3 etapas: `size` → SHA-256 parcial/completo `CryptoKit` → `VNGenerateImageFeaturePrintRequest` para similares, soportando biblioteca completa, dentro de una carpeta y carpeta protegida contra el resto).
  4. `QualityEngine` (`Accelerate/vImage` borrosidad y exposición).
- **Archivos:** `SaturnAI/AIModelCoordinator.swift`, `SaturnAI/VisionClassifier.swift`, `SaturnAI/FaceEngine.swift`, `SaturnAI/DedupEngine.swift`, `SaturnAI/QualityEngine.swift`, `SaturnApp/Views/Duplicates/*`, `SaturnApp/Views/Report/*`.
- **Aceptación:** procesar 1.000 fotos seguidas en MacBook Air M1 8 GB mantiene **RAM ≤ 1,6 GB**, sin swap crítico, y genera temáticas, rostros y duplicados guardados en `catalog.db`.

### Hito M7 — Mejorar IA Ligero + Cliente Remoto Saturn (conexión a RTX 5070 Ti)
- **Objetivo:**
  1. **Mejorar IA local para M1 8 GB:** comparativa Antes/Después con deslizador, perfil **Rápido Metal** (`CoreImage`, < 100 ms) y perfil **IA Ligero CoreML** (`realesr-general-x4v3` / `RealESRGAN_x2plus` por tiles de 256×256 px con solape 16 px y `autoreleasepool` por tile).
  2. **Cliente Remoto Saturn:** pantalla de conexión en Ajustes para enlazar el MacBook Air M1 con tu PC Windows (RTX 5070 Ti) vía LAN o Tailscale, navegar su biblioteca, editar etiquetas/personas/álbumes y lanzar **Mejorar IA / SeedVR2 / SigLIP 2 en la RTX 5070 Ti** desde el Mac.
- **Archivos:** `SaturnAI/EnhanceEngine.swift`, `SaturnRemote/SaturnRemoteClient.swift`, `SaturnApp/Views/Enhance/*`, `SaturnApp/Views/Settings/*`.
- **Aceptación:** mejorar una foto 1080p → 4K en M1 8 GB por tiles no supera 1,5 GB de RAM; conectar al PC Windows muestra la galería remota y reproduce vídeos sin descargarlos completos.

### Hito M8 — Empaquetado `.app` / `.dmg`, Rendimiento y Perfilado Final en M1 8 GB
- **Objetivo:** pulir arranque (< 600 ms hasta primeros píxeles), precarga asíncrona de pestañas, creación de `Saturn.app` + instalador `.dmg` (`hdiutil` / `create-dmg`) y verificación con Instruments.
- **Aceptación (checklist de cierre):**
  - Arranque en frío a galería interactiva: **< 0,7 s** en M1 8 GB.
  - RAM en reposo con catálogo de 90k+ archivos: **< 450 MB**.
  - RAM pico durante IA (Vision + CoreML): **< 1,8 GB**.
  - 0 errores de contraste WCAG AA en los 5 temas × 2 modos.
  - Scroll de galería estable a 60 FPS sin saltos ni huecos.

---

## 8. Trampas frecuentes de LLMs locales en Swift/macOS (revisa esto siempre)

Cuando Qwen o Inkling te entregue código, vigila estos 7 fallos clásicos antes de aceptarlo:

1. **Olvidar `autoreleasepool` en bucles de imágenes:** en Swift sobre Objective-C/CoreGraphics/Vision, los objetos `CIImage`/`VNImageRequestHandler`/`CGImage` se acumulan hasta que termina el hilo → fuga instantánea de varios GB en M1 8 GB. **Solución:** envolver cada iteración del bucle en `autoreleasepool { ... }`.
2. **Usar `LazyVGrid` de SwiftUI para la galería principal:** funciona con 200 fotos pero colapsa con 50.000. **Solución:** exigir siempre `NSCollectionView` en el Hito M3.
3. **Cargar modelos CoreML con `.all` en M1 8 GB:** compite con Metal de la UI y provoca micro-tirones. **Solución:** usar `.cpuAndNeuralEngine` en tareas de fondo del perfil Ligero.
4. **Cargar dos `MLModel` a la vez:** nunca instanciar `MobileFaceNet` y `MobileCLIP` o `RealESRGAN` fuera de `AIModelCoordinator`.
5. **Bloquear el `@MainActor` con SQLite o `FileManager`:** todas las consultas de `CatalogDB` y operaciones de disco deben ejecutarse en actores/colas en segundo plano (`dbQueue.read` / `Task.detached`), devolviendo solo structs `Sendable` ligeros a la UI.
6. **Ignorar los Security-Scoped Bookmarks:** tras reiniciar la app macOS deniega `FileManager` si no se llamó `url.startAccessingSecurityScopedResource()` desde el bookmark guardado.
7. **Usar `VNImageRequestHandler(url:)` sobre vídeos completos o fotos gigantes sin reescalar:** para clasificación/calidad/duplicados, pasa una miniatura/CGImage ya acotada (p. ej. 512 px) en vez de una foto RAW de 48 MP — ahorra **10× de RAM** y **5× de tiempo** sin perder precisión.

---

## 9. Conversión rápida de los 2 modelos CoreML ligeros (solo una vez)

Apple Vision ya cubre **clasificación, detección de rostros, landmarks y duplicados visuales** con **0 descargas**. Solo necesitas convertir 2 (o 3) modelos ligeros a `.mlpackage` usando `coremltools` en tu PC o en el Mac:

1. **MobileFaceNet / EdgeFace-S** (embeddings faciales 512-d, ~18 MB FP16) → entrada `1×3×112×112` → salida vector 512-d.
2. **Real-ESRGAN Compact (`realesr-general-x4v3`)** (mejora IA por tiles, ~35 MB FP16) → entrada fija `1×3×256×256` (óptima para ANE) → salida `1×3×1024×1024`.
3. *(Opcional)* **MobileCLIP-S0** (búsqueda semántica texto↔imagen, ~150 MB INT8/FP16 — Apple publica el conversor oficial `apple/ml-mobileclip` listo para CoreML).

> **Consejo final para el M1 8 GB:** empieza compilando los hitos **M0 → M5** primero (tendrás una app nativa macOS rapidísima para 100.000+ fotos con Galería, Visor, Vídeo Hardware, Álbumes, Personas, Carpetas y Papelera, consumiendo ~250 MB de RAM). Luego activa **M6** (Apple Vision nativo, casi sin RAM) y **M7** (Cliente Remoto hacia tu RTX 5070 Ti + mejora local ligera). Así tu MacBook Air M1 será rapidísimo de forma independiente **y** tendrá toda la potencia de tu 5070 Ti cuando esté en casa o por Tailscale.
