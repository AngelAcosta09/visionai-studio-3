<div align="center">

<img src="src/visionai/gui_web/web/assets/visionai.png" alt="Icono de Saturn" width="96" height="96">

# Saturn

**Gestor local de fotos y vídeos con IA acelerada por GPU y Rust — 100 % offline, tus originales nunca se suben a la nube.**

[![Descargar Instalador Windows](https://img.shields.io/badge/Descargar%20Instalador-Windows%2010%2F11-B967FF?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/AngelAcosta09/visionai-studio-3/releases/latest)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Rust PyO3](https://img.shields.io/badge/Rust-PyO3%20%2B%20Rayon-CE422B?style=for-the-badge&logo=rust&logoColor=white)](rust/visionai_rust/)
[![CUDA GPU](https://img.shields.io/badge/CUDA-PyTorch%20%2B%20NVENC-76B900?style=for-the-badge&logo=nvidia&logoColor=white)](https://developer.nvidia.com/cuda-toolkit)
[![100% Local](https://img.shields.io/badge/Privacidad-100%25%20Local-16A34A?style=for-the-badge)](SECURITY.md)

[Descargar e instalar](#-descarga-e-instalación-para-windows) · [Vistas y temas](#-vistas-y-temas) · [Características](#-características-principales) · [Rendimiento](#-rendimiento-medido) · [Guía y modelos](README_es.md) · [Agentes MCP](docs/AGENT_INTERFACE.md)

<br>

![Galería principal de Saturn con tema Aurora claro](docs/assets/galeria-aurora.png)

*Vista principal de **Galería** (tema **Aurora claro**) con diseño Masonry en proporción real, búsqueda instantánea, modo etiquetar y barra de tamaño.*

</div>

---

## 🎨 Vistas y temas

Saturn incluye **5 temas oficiales** en modo **claro y oscuro** (*Aurora*, *Vaporwave*, *Neumorphism*, *Horror Neo* y **HyperGlass GPU** con refracción óptica Direct3D 11 vía `rf-glass`, licencia MIT) además de temas personalizados JSON en `web/themes/custom/`:

| **Carpetas en Rust** *(tema oscuro)* | **Personas y Rostros** *(Vaporwave · oscuro)* |
| :---: | :---: |
| ![Carpetas vinculadas en Rust](docs/assets/carpetas-glass.png) | ![Personas y rostros con tema Vaporwave oscuro](docs/assets/personas-vaporwave.png) |

| **Duplicados seguros** *(Horror Neo · oscuro)* | **Mejorar IA en GPU** *(Neumorphism · claro)* |
| :---: | :---: |
| ![Duplicados exactos y visuales con tema Horror Neo oscuro](docs/assets/duplicados-hneu.png) | ![Mejorar con IA en GPU con tema Neumorphism claro](docs/assets/mejorar-neu.png) |

---

## 📦 Descarga e instalación para Windows

### Opción 1 · Instalador fácil *(recomendado para cualquier usuario)*

No necesitas instalar Python, Git ni compiladores manualmente:

1. Descarga **`Saturn-Setup.exe`** desde la página de **[Último lanzamiento (Releases)](https://github.com/AngelAcosta09/visionai-studio-3/releases/latest)**.
2. Ejecuta el instalador (instala en `%LOCALAPPDATA%\Saturn`, sin permisos de administrador).
3. Al finalizar, el **asistente visual automático** detecta si tienes GPU NVIDIA (CUDA) o CPU estándar, prepara Python 3.12, activa la extensión nativa en **Rust precompilada** y crea los accesos directos en el **Escritorio** y **Menú Inicio** con el icono oficial de Saturn.

> También encontrarás **`Saturn-Portable-win64.zip`** en Releases si prefieres descomprimir y abrir `Saturn.exe` sin instalador.

### Opción 2 · Desde el código fuente *(desarrolladores)*

Requisitos en Windows 10/11: **Python 3.12** *(3.12–3.13 para compilar la extensión nativa Rust `visionai_rust`)*, **[uv](https://docs.astral.sh/uv/)** y **[WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)**.

```bat
git clone https://github.com/AngelAcosta09/visionai-studio-3.git
cd visionai-studio-3
set "PYTHONPATH="
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
uv pip install --python .venv\Scripts\python.exe --no-deps -e .
.venv\Scripts\python.exe -m visionai.gui_web
```

También puedes iniciar con `VisionAI_Studio.bat` o `Saturn.exe`.

Para compilar la extensión nativa en Rust (`visionai_rust` + `rf-glass` HyperGlass GPU) y generar el instalador `.exe` y el `.zip` portátil:

```bat
uv pip install --python .venv\Scripts\python.exe maturin
powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1 -RebuildRust
```

---

## ✨ Características principales

| Módulo | Qué hace |
| :--- | :--- |
| **Galería ultrarrápida** | Masonry en proporción real o **Cuadrícula perfecta**, scroll infinito keyset, **virtualización bidireccional** (libera RAM/VRAM fuera de pantalla), búsqueda instantánea **FTS5 trigram**, **búsqueda semántica local con SigLIP 2**, orden por temáticas y **Modo Etiquetar**. |
| **Servidor Saturn & PWA móvil** | Accede a tu biblioteca y a la GPU del PC desde móvil, tablet u otro PC por LAN o Tailscale, con **interfaz móvil nativa instalable (PWA)**, **subida de fotos y vídeos al PC** y **HTTPS local opcional (TLS)**. |
| **Carpetas en Rust** | Gestor nativo restringido a carpetas vinculadas con mosaicos 2×2, arrastrar y soltar para mover, crear/renombrar/agrupar/sacar de carpeta en disco, duplicados por carpeta y **actualización automática ante cambios externos en disco**. |
| **Personas y Rostros** | Detección en fotos y vídeos (`buffalo_l`), agrupación por centroides L2, selección de minutos detectados con recuadro azul interactivo, dibujo manual de rostros, coexistencia de varias personas y fusión rápida. |
| **Reproductor interno GPU** | Decodificación y transmisión fMP4 en proceso (PyAV/FFmpeg NVENC) para reproducir `.MOV`, HEVC, 10-bit y cualquier vídeo al instante sin saltos ni bloqueos al avanzar en la línea de tiempo. |
| **Duplicados seguros** | Separación estricta entre copias exactas (**SHA-256**) y similares visuales (**pHash CUDA + DINOv2**), búsqueda dentro de una carpeta o de una carpeta contra el resto, y cálculo real de espacio a liberar. |
| **Mejorar IA en GPU** | Restauración y escalado local de fotos y vídeos (1080p / 4K) con **Real-ESRGAN**, **4x-UltraSharp**, filtros NVENC y **SeedVR2**, con pausa/reanudación, cancelación y comparativa Antes/Después. |
| **Motor híbrido Rust + MCP** | Extensión `visionai_rust` (PyO3 + Rayon + `zune-jpeg` SIMD) con fallback automático a Python puro, más interfaz **CLI y servidor MCP** lista para agentes en [docs/AGENT_INTERFACE.md](docs/AGENT_INTERFACE.md). |

---

## 🏗 Arquitectura

Separación estricta por capas: `engines/` nunca importa `core/` ni la interfaz, y `core/` nunca depende de la GUI.

```mermaid
flowchart LR
    UI["WebView2 UI\n(HTML/CSS + JS modular\n+ virtual_chunks.js)"] <-->|"puente pywebview"| API["Capa Api\n(gui_web/api*.py)"]
    UI <-->|"HTTP loopback 127.0.0.1\nRange / fMP4 / ?face="| MS["MediaServer\n(pool SQLite RO +\nvideo_engine GPU)"]
    API --> CORE["Núcleo\n(Catalog SQLite WAL,\nduplicates, library_analysis,\nsync_disco)"]
    API --> ENG["Motores IA y Rust\n(SigLIP 2 · DINOv2 · buffalo_l\nReal-ESRGAN · SeedVR2\nvisionai_rust SIMD/Rayon)"]
    AGENT["Agente CLI / MCP\n(visionai.agent)"] --> API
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

## 📁 Estructura del repositorio

```text
visionai-studio-3/
├── src/visionai/
│   ├── config.py              # Rutas, umbrales y configuración central
│   ├── cli.py                 # Interfaz de línea de comandos (salida JSON)
│   ├── agent/                 # Servidor MCP stdio y CLI JSON para agentes
│   ├── core/                  # Catálogo SQLite WAL, registro, sync, duplicados e informes
│   ├── engines/               # SigLIP 2, DINOv2, buffalo_l, Real-ESRGAN, SeedVR2 y puente Rust
│   └── gui_web/               # Ventana pywebview, API modular, MediaServer, video_engine y web/
├── rust/visionai_rust/        # Crate Rust (PyO3 + Rayon + zune-jpeg + file_manager)
├── installer/                 # Instalador Inno Setup 6, lanzador .exe nativo y asistente GUI
├── scripts/                   # Generador del icono oficial, benchmarks y smoke tests
├── tests/                     # Suite de pruebas unitarias, integración, seguridad y paridad Rust
├── docs/                      # Auditoría técnica, guía MCP y capturas de demostración
├── VisionAI_Studio.bat        # Lanzador con consola de diagnóstico
└── launcher.pyw               # Lanzador silencioso para escritorio de Windows
```

---

## 🔒 Privacidad y seguridad de tus originales

- **100 % local en ejecución**: no se envía ninguna imagen, metadato ni telemetría fuera de tu equipo; el servidor multimedia interno escucha exclusivamente en `127.0.0.1` con token aleatorio y CORS limitado a loopback.
- **Originales protegidos**: añadir carpetas, crear álbumes, etiquetar o mover a la papelera de la app nunca borra del disco hasta que confirmes en la Papelera (doble confirmación + verificación de huella `mtime_ns + size + sha256`).
- Consulta [SECURITY.md](SECURITY.md) y [README_es.md](README_es.md) para modelos locales, diagnóstico y licencias de terceros.
