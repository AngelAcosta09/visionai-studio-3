<div align="center">

# VisionAI Studio 3

**Gestor local de fotos y vídeos con IA acelerada por GPU y Rust — 100 % offline, tus originales nunca se mueven ni se suben a la nube.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Rust PyO3](https://img.shields.io/badge/Rust-PyO3%20%2B%20Rayon-CE422B?style=for-the-badge&logo=rust&logoColor=white)](rust/visionai_rust/)
[![CUDA GPU](https://img.shields.io/badge/CUDA-PyTorch%20%2B%20NVENC-76B900?style=for-the-badge&logo=nvidia&logoColor=white)](https://developer.nvidia.com/cuda-toolkit)
[![SQLite WAL](https://img.shields.io/badge/SQLite-WAL%20Local-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%2F%2011%20WebView2-0078D6?style=for-the-badge&logo=windows&logoColor=white)](https://developer.microsoft.com/microsoft-edge/webview2/)
[![100% Local](https://img.shields.io/badge/Privacidad-100%25%20Local-16A34A?style=for-the-badge)](SECURITY.md)

[Instalación](#-instalación-rápida) · [Características](#-características-principales) · [Arquitectura](#-arquitectura) · [Rendimiento](#-rendimiento-medido) · [Guía y modelos](README_es.md) · [Temas](src/visionai/gui_web/web/themes/README.md) · [Auditoría](docs/auditoria.md)

<br>

![Interfaz de VisionAI Studio 3 con galería de demostración, temáticas y barra de acciones](docs/assets/revision.png)

*Interfaz con catálogo de demostración de ilustraciones del proyecto. [Ver vista de referencia clásica](docs/assets/galeria.png).*

</div>

---

## ✨ Características principales

| Módulo | Qué hace |
| :--- | :--- |
| **Galería ultrarrápida** | Masonry en proporción real o **Cuadrícula perfecta**, scroll infinito con paginación keyset, **virtualización bidireccional** (descarga bloques fuera de pantalla y libera RAM/VRAM) e **hibernación automática de pestañas**. |
| **Modo Etiquetar** | Flujo de revisión rápida para asignar temáticas, asociar personas o confirmar el etiquetado de la IA; los elementos revisados se ocultan de pendientes sin borrarse y su estado persiste en SQLite. |
| **Carpetas y Álbumes** | Exploración por estructura real en disco (agrupando subcarpetas `Fotos` / `Vídeos`), desvinculación selectiva de carpetas/subcarpetas sin tocar el disco, y álbumes virtuales con selección múltiple por arrastre. |
| **Personas y Rostros** | Detección en fotos y vídeos con `buffalo_l`, agrupación por centroides L2 (sin efecto bola de nieve), **Reorganizar rostros**, recorte facial centrado en tarjetas, elección de portada y recuadros interactivos estilo Facebook en el visor. |
| **Duplicados seguros** | Separación estricta entre copias exactas (**SHA-256**) y visualmente similares (**pHash CUDA + DINOv2**). Filtrado instantáneo por carpeta protegida sobre resultados previos y borrado masivo limitado a exactos. |
| **Mejorar IA en GPU** | Restauración y escalado local de fotos y vídeos (1080p / 4K) con **Real-ESRGAN**, **4x-UltraSharp**, filtros FFmpeg NVENC y soporte **SeedVR2**, con comparativa Antes/Después sin tocar el original. |
| **Motor híbrido Rust + GPU** | Extensión nativa `visionai_rust` (PyO3 + Rayon + `zune-jpeg` SIMD + `fast_image_resize`) con fallback transparente a Python puro. Análisis paralelo **Duplicados + Rostros a la vez**. |
| **Temas extensibles** | 6 temas integrados en modo claro y oscuro (**Aurora**, **Liquid Glass**, **Neumórfico**, **Vaporwave**, **Horror Neo** y **Minimal**), más registro automático de temas JSON en `web/themes/custom/`. |

---

## 🏗 Arquitectura

El proyecto mantiene una separación estricta por capas: `engines/` nunca importa `core/` ni la interfaz, y `core/` nunca depende de la GUI.

```mermaid
flowchart LR
    UI["WebView2 UI\n(HTML/CSS + JS modular\n+ virtual_chunks.js)"] <-->|"puente pywebview"| API["Capa Api\n(gui_web/api*.py)"]
    UI <-->|"HTTP loopback 127.0.0.1\nRange / HLS / ?face="| MS["MediaServer\n(pool SQLite RO +\ncaché miniaturas)"]
    API --> CORE["Núcleo\n(Catalog SQLite WAL,\nduplicates, library_analysis,\nsync_disco)"]
    API --> ENG["Motores IA y Rust\n(SigLIP 2 · DINOv2 · buffalo_l\nReal-ESRGAN · SeedVR2\nvisionai_rust SIMD/Rayon)"]
    CORE --> DB[("salida/catalog.db\n(SQLite WAL)")]
    MS --> DB
```

---

## ⚡ Rendimiento medido

Mediciones reales sobre un catálogo de **~66 000 archivos** en Windows 11 (Python 3.12 · RTX 5070 Ti · extensión `visionai_rust` compilada):

| Operación | Antes (Python base) | Ahora (Optimizado + Rust) | Mejora |
| :--- | ---: | ---: | ---: |
| Arranque completo de API (`estado` + `facetas`) | 1 596,9 ms | **477,9 ms** | **3,3×** |
| Lectura de dimensiones en lote (`probe_image_dims`) | 100 % | Rust `imagesize` + EXIF | **100,2×** |
| Huellas SHA-256 por archivo (`fingerprint_batch`) | 100 % | Rust `rayon` + `sha2` | **25,6×** |
| Búsqueda pHash exacta (`find_phash_pairs`, 10k) | 100 % | Rust bandas disjuntas | **15,4×** |
| Generación de miniaturas JPEG (`thumb_bytes_fast`) | 100 % | Rust `zune-jpeg` SIMD | **2,9×** |
| Scroll profundo (foto #48 755, keyset cursor) | 77–320 ms | **16,9 ms** | **~12×** |
| Apertura de persona grande (1 003 fotos) | 8 138 ms | **< 1 ms** | **> 8 000×** |

---

## 🚀 Instalación rápida

Requisitos en Windows 10/11: **Python 3.12**, **[uv](https://docs.astral.sh/uv/)**, **[WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)** y **FFmpeg / ffprobe** en `PATH` (para reproducción HLS y restauración de vídeo).

```bat
git clone https://github.com/AngelAcosta09/visionai-studio-3.git
cd visionai-studio-3
set "PYTHONPATH="
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
VisionAI_Studio.bat
```

### Extensión nativa en Rust *(opcional, muy recomendada)*

Si tienes [Rust](https://rustup.rs/) y MSVC Build Tools instalados, compila el módulo nativo en el entorno virtual (si no está compilado, la app usa automáticamente Python puro):

```bat
uv pip install --python .venv\Scripts\python.exe maturin
.venv\Scripts\maturin.exe develop --release --manifest-path rust\visionai_rust\Cargo.toml
```

### Modelos locales

La exploración y el registro rápido funcionan al instante sin descargar modelos. Para clasificación, duplicados visuales, rostros y restauración en GPU, consulta las rutas y comandos de preparación única en **[README_es.md](README_es.md#modelos)**.

---

## 📁 Estructura del repositorio

```text
visionai-studio-3/
├── src/visionai/
│   ├── config.py              # Rutas, umbrales y configuración central
│   ├── cli.py                 # Interfaz de línea de comandos (salida JSON)
│   ├── gallery.py             # Coordinación de galería facial y correcciones
│   ├── core/                  # Catálogo SQLite WAL, registro, sync, duplicados e informes
│   ├── engines/               # SigLIP 2, DINOv2, buffalo_l, Real-ESRGAN, SeedVR2 y puente Rust
│   └── gui_web/               # Ventana pywebview, API modular, MediaServer HTTP y frontend
│       └── web/               # HTML/CSS, js/ (virtual_chunks, personas, mejorar, ajustes, themes)
│                              # y themes/ (registry.json + carpeta custom/)
├── rust/visionai_rust/        # Crate Rust (PyO3 + Rayon + zune-jpeg + fast_image_resize)
├── tests/                     # Suite de pruebas unitarias, integración, seguridad y paridad Rust
├── benchmarks/                # Benchmarks reproducibles Rust vs Python
├── docs/                      # Auditoría técnica, activos de demostración y especificaciones
├── VisionAI_Studio.bat        # Lanzador con consola de diagnóstico
└── launcher.pyw               # Lanzador silencioso para escritorio de Windows
```

---

## 🔒 Privacidad y seguridad de tus originales

- **100 % local en ejecución**: no se envía ninguna imagen, metadato ni telemetría fuera de tu equipo; el servidor multimedia interno escucha exclusivamente en `127.0.0.1` con token aleatorio y CORS limitado a loopback.
- **Originales protegidos**: añadir carpetas, crear álbumes, etiquetar o mover a la papelera de la app nunca mueve ni renombra tus archivos. El borrado definitivo desde la papelera exige doble confirmación y verifica la huella del archivo (`mtime_ns + size + sha256`) antes de tocar el disco.
- Consulta [SECURITY.md](SECURITY.md) y [README_es.md#licencias](README_es.md#licencias) para detalles de privacidad y licencias de modelos de terceros.
