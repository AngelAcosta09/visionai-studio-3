# Guía de uso y modelos · Saturn

[Portada e instalación](README.md) · [Temas personalizados](src/visionai/gui_web/web/themes/README.md) · [Auditoría técnica](docs/auditoria.md) · [Contribuir](CONTRIBUTING.md) · [Privacidad](SECURITY.md)

## Inicio en Windows

Para la mayoría de usuarios, descarga **`Saturn-Setup.exe`** desde [GitHub Releases](https://github.com/AngelAcosta09/visionai-studio-3/releases/latest): instala la app en `%LOCALAPPDATA%\Saturn`, configura Python 3.12 + GPU/CPU + Rust automáticamente y crea accesos directos con el icono oficial de Saturn.

Si trabajas desde el repositorio fuente, sigue la [instalación desde código fuente](README.md#opción-2--desde-el-código-fuente-desarrolladores) con el entorno `.venv` en la raíz del proyecto:

| Entrada | Uso |
| :--- | :--- |
| `Saturn.exe` | Lanzador nativo de Windows sin consola y con el icono oficial (si falta `.venv`, abre el asistente gráfico). |
| `VisionAI_Studio.bat` | Abre la ventana con consola para diagnóstico. |
| `.venv\Scripts\pythonw.exe launcher.pyw` | Inicia en modo escritorio sin ventana de consola (`salida/error.log` registra incidencias). |
| `.venv\Scripts\python.exe -m visionai.gui_web` | Inicia desde CMD directamente (tras `uv pip install --no-deps -e .`, también disponible como comando `saturn`). |

No abras `web/index.html` por separado: la interfaz requiere el puente `pywebview` y el servidor multimedia loopback.

## Modelos

El registro rápido de carpetas, los álbumes y la navegación no requieren inferencia. Los pesos de los modelos nunca se versionan en Git; colócalos en `models/` o prepáralos una sola vez con conexión:

| Motor | Ubicación desde la raíz | Uso |
| :--- | :--- | :--- |
| **SigLIP 2** | `models/ViT-B-16-SigLIP2/` | Clasificación de temáticas y búsqueda semántica en GPU (verificación SHA-256). |
| **DINOv2-small** | `models/dinov2-small/` | Similitud visual fina y confirmación de duplicados visuales en GPU (Apache 2.0, ~86 MB). |
| **buffalo_l** | `models/buffalo_l/` | Detección y embeddings faciales en fotos y vídeos (InsightFace, licencia de investigación). |
| **Mejorar IA (SR)** | `models/enhance/` | Pesos `.pth` locales (`RealESRGAN_x4plus.pth`, `4x-UltraSharp.pth`) y opcionalmente SeedVR2. |

### Preparación única de SigLIP 2 y DINOv2

```bat
set "PYTHONPATH=src"
.venv\Scripts\python.exe -c "from visionai.engines.classify import download_weights; print(download_weights())"
.venv\Scripts\python.exe -c "from visionai.engines.visual_embed import download_weights; print(download_weights())"
```

Una vez preparados los directorios en `models/`, la aplicación trabaja **100 % sin conexión**.

## Temas personalizados

Saturn incluye **5 temas oficiales** en claro y oscuro (**Aurora**, **Vaporwave**, **Neumorphism**, **Horror Neo** y **HyperGlass GPU** con refracción óptica Direct3D 11 en Windows). Las configuraciones heredadas de *Liquid Glass* migran automáticamente a *HyperGlass*. Para añadir tus propios temas sin tocar código, copia la plantilla en `src/visionai/gui_web/web/themes/custom/` siguiendo [la guía de temas](src/visionai/gui_web/web/themes/README.md) y pulsa **Recargar temas** en Ajustes.

## CLI

En CMD, las opciones globales `--catalog` y `--json` van **antes** del subcomando:

```bat
set "PYTHONPATH=src"
.venv\Scripts\python.exe -m visionai.cli --help
.venv\Scripts\python.exe -m visionai.cli --catalog "%TEMP%\visionai-demo.db" --json albums
.venv\Scripts\python.exe -m visionai.cli --catalog "%TEMP%\visionai-demo.db" indexar "C:\FotosDemo" --manifest "%TEMP%\visionai-demo.json"
.venv\Scripts\python.exe -m visionai.cli informe --manifest "%TEMP%\visionai-demo.json"
```

## Datos y recuperación

- `salida/` almacena el catálogo SQLite (`catalog.db`), los ajustes, los resúmenes y las cachés de miniaturas y vídeo.
- Cierra la aplicación antes de copiar `salida/` (incluye `catalog.db-wal` y `catalog.db-shm` si existen).
- **Seguridad de la papelera**: al enviar archivos a la papelera de la app, se registra su huella (`mtime_ns + size + sha256`). Antes de cualquier borrado definitivo o vaciado, el backend comprueba instantánea, firma e identidad física para nunca eliminar un archivo sustituido en disco.

## Diagnóstico

| Síntoma | Comprobación |
| :--- | :--- |
| Faltan módulos | Ejecuta `.venv\Scripts\python.exe --version` y `uv pip check --python .venv\Scripts\python.exe`. |
| Ventana vacía | Verifica WebView2 instalado y abre `VisionAI_Studio.bat` para inspeccionar el log. |
| Vídeo sin imagen | Ejecuta `ffmpeg -version` y `ffprobe -version`. |
| DINOv2 / SigLIP 2 en alerta | Verifica en **Ajustes → Motores de IA** que existan los pesos en `models/`. |

## Licencias

Consulta las condiciones de cada componente de terceros antes de redistribuir:

- **[rf-glass / RustyFiles](THIRD_PARTY_LICENSES/rf-glass-LICENSE.txt)** (Licencia MIT, © 2026 Özer Güzel / `gelenmedya`, modelo óptico basado en `amazing-glass`): compositor GPU de HyperGlass incluido en `visionai_rust` y en los paquetes redistribuidos.
- **[InsightFace (`buffalo_l`)](https://github.com/deepinsight/insightface#license)**: restricciones de investigación / uso no comercial para los pesos preentrenados.
- **[OpenCLIP](https://github.com/mlfoundations/open_clip)**, **SigLIP 2** y **DINOv2** (`facebook/dinov2-small`, Apache 2.0): consulta cada ficha de modelo.
- **[hls.js 1.5.13](https://github.com/video-dev/hls.js/tree/v1.5.13)** (Apache 2.0) y las fuentes tipográficas locales en `gui_web/web/`: conserva los avisos originales al redistribuir.
- **[Oxford-IIIT Pet Dataset](https://www.robots.ox.ac.uk/~vgg/data/pets/)**: referencia del benchmark A2 (no incluido en el repositorio).
