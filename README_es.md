# Guía de uso · VisionAI Studio 3

[Portada e instalación](README.md) · [Contribuciones](CONTRIBUTING.md) · [Auditoría](docs/auditoria.md)

## Inicio en Windows

Sigue la [instalación](README.md#primeros-pasos) en CMD desde una ubicación con permisos de escritura. El entorno `.venv` debe estar en la raíz. La [lista de dependencias](requirements.txt) incluye PyTorch para CUDA 12.8 incluso si el clasificador acaba usando CPU. No se ha probado aquí una distribución alternativa solo para CPU.

| Entrada | Uso |
| --- | --- |
| `VisionAI_Studio.bat` | Abre la ventana con consola para diagnóstico. |
| `.venv\Scripts\pythonw.exe launcher.pyw` | Inicia sin consola; revisa `salida/error.log` localmente si falla. |
| `.venv\Scripts\python.exe -m visionai.gui_web` | Inicia desde CMD tras `set "PYTHONPATH=src"`. |

No abras `web/index.html` por separado: requiere el puente de pywebview. Copia las ilustraciones de `docs/mockups-fotos/` a una carpeta temporal y añádela desde **Indexar** para probar la galería sin archivos personales.

## Modelos

El registro rápido no requiere inferencia. Para analizar imágenes, prepara los modelos necesarios. Los pesos no se versionan.

| Función | Ubicación desde la raíz | Preparación |
| --- | --- | --- |
| Clasificación | `models/ViT-B-16-SigLIP2/` | [Modelo y tokenizador](https://huggingface.co/timm/ViT-B-16-SigLIP2). El cargador comprueba el SHA-256 de los pesos frente a `config.py`. |
| Rostros | `models/buffalo_l/` | Coloca los archivos ONNX del [paquete de InsightFace](https://github.com/deepinsight/insightface/tree/master/model_zoo) directamente en esa carpeta. |
| Similitud fina, solo rama de revisión | `models/dinov2-small/` | [DINOv2-small](https://huggingface.co/facebook/dinov2-small), incluidos configuración, procesador y pesos. Opcional. |

Para preparar SigLIP 2 explícitamente con conexión:

```bat
set "PYTHONPATH=src"
.venv\Scripts\python.exe -c "from visionai.engines.classify import download_weights; print(download_weights())"
```

El cargador también puede iniciar la descarga si faltan los pesos al pedir clasificación. Para trabajar sin conexión, prepara primero el directorio completo. No omitas la verificación de integridad.

## CLI

En CMD, las opciones globales `--catalog` y `--json` van **antes** del subcomando. La última orden abre o crea una base de ejemplo.

```bat
set "PYTHONPATH=src"
.venv\Scripts\python.exe -m visionai.cli --help
.venv\Scripts\python.exe -m visionai.cli indexar --help
.venv\Scripts\python.exe -m visionai.cli --catalog "%TEMP%\visionai-demo.db" --json albums
```

Para analizar una carpeta de prueba, sustituye la ruta por una que contenga solo copias. Utiliza un catálogo y un manifiesto independientes:

```bat
.venv\Scripts\python.exe -m visionai.cli --catalog "%TEMP%\visionai-demo.db" indexar "C:\FotosDemo" --manifest "%TEMP%\visionai-demo.json"
.venv\Scripts\python.exe -m visionai.cli informe --manifest "%TEMP%\visionai-demo.json"
```

## Datos y recuperación

- `salida/` contiene por defecto el catálogo, ajustes, manifiestos y cachés. Si cambiaste de catálogo en Ajustes, respalda la ubicación elegida.
- Cierra la aplicación antes de copiar la carpeta de datos. Incluye los archivos auxiliares de SQLite si existen y conserva una copia separada de tus fotos y vídeos. **El catálogo no sustituye a los originales.**
- Para volver a una versión anterior, utiliza otra carpeta de proyecto y una copia del catálogo anterior. No compartas la misma base entre ramas ni instancias simultáneas.
- La papelera permite restaurar referencias. No uses Borrar ni Vaciar mientras siga abierto el [problema de identidad de archivos](docs/auditoria.md#papelera).

## Diagnóstico

| Síntoma | Comprobación |
| --- | --- |
| Faltan módulos | Ejecuta `.venv\Scripts\python.exe --version` y `uv pip check --python .venv\Scripts\python.exe`. No mezcles paquetes globales. |
| Ventana vacía | Comprueba WebView2 y abre el `.bat` para ver la excepción. |
| Vídeo sin imagen | Ejecuta `ffmpeg -version` y `ffprobe -version`. El contenedor no garantiza compatibilidad del códec. |
| No aparecen rostros | Revisa `models/buffalo_l/`, ONNX Runtime y los avisos de consola. |

## Licencias

El repositorio no declara una licencia general de redistribución para el código propio. Consulta las condiciones de cada componente antes de distribuirlo:

- [InsightFace](https://github.com/deepinsight/insightface#license): los pesos preentrenados, incluido `buffalo_l`, tienen restricciones de investigación no comercial. No confundas la licencia del código con la de los pesos.
- [OpenCLIP](https://github.com/mlfoundations/open_clip), SigLIP 2 y DINOv2: consulta las condiciones de cada modelo por separado.
- [hls.js 1.5.13](https://github.com/video-dev/hls.js/tree/v1.5.13) y las fuentes JetBrains Mono, Space Grotesk y Pirata One se sirven desde `gui_web/web/`. Conserva los avisos de sus autores al redistribuir.
- [Oxford-IIIT Pet Dataset](https://www.robots.ox.ac.uk/~vgg/data/pets/): referencia del benchmark A2, no incluido. Revisa sus condiciones de atribución y uso.