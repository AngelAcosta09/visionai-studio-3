# VisionAI Studio 3

**Organiza fotos y vídeos en Windows sin subir tu biblioteca a un servicio de análisis.** Añade una carpeta para explorarla al instante y decide después si quieres clasificarla, buscar duplicados o agrupar rostros. El catálogo se guarda en SQLite y los modelos se ejecutan en tu equipo.

[Instalación y modelos](README_es.md) · [Auditoría técnica](docs/auditoria.md) · [Pruebas y contribuciones](CONTRIBUTING.md) · [Privacidad](SECURITY.md)

![Galería de VisionAI con ilustraciones de paisajes, filtros y panel de etiquetas](docs/assets/galeria.png)

*Interfaz de `main` en Edge con un catálogo temporal de 14 ilustraciones del proyecto. [Ver la interfaz en revisión](docs/assets/revision.png).*

> [!WARNING]
> **Evita el borrado definitivo y el vaciado de la papelera.** Si sustituyes una foto en disco, la aplicación puede borrar el archivo nuevo que ocupa la misma ruta. Trabaja con copias y conserva una copia de seguridad fuera de la biblioteca. [Detalles de la revisión](docs/auditoria.md#papelera).

## Primeros pasos

Necesitas Windows 10/11, Git, [uv](https://docs.astral.sh/uv/), Python 3.12 y [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/). La instalación descarga dependencias grandes, incluida la compilación de PyTorch para CUDA 12.8. Para vídeo, instala también FFmpeg y ffprobe en `PATH`.

```bat
git clone https://github.com/AngelAcosta09/visionai-studio-3.git
cd visionai-studio-3
set "PYTHONPATH="
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
VisionAI_Studio.bat
```

1. En **Indexar**, elige una carpeta de prueba y pulsa **Añadir carpeta**. Puedes usar una copia de `docs/mockups-fotos/`.
2. En **Galería**, busca con `Ctrl+K`, marca favoritas o crea un álbum virtual. Los álbumes no requieren duplicar archivos.
3. Prepara los [modelos](README_es.md#modelos) antes de analizar. Revisa las sugerencias y las coincidencias de rostros o duplicados antes de actuar.

## Qué incluye

| Tarea | Cómo funciona |
| --- | --- |
| Explorar | Miniaturas bajo demanda, filtros, visor y reproducción local de vídeo. |
| Organizar | Álbumes, etiquetas y correcciones guardadas en el catálogo. Exportar crea copias. |
| Analizar | Clasificación con SigLIP 2, detección facial con InsightFace y revisión de nitidez y exposición. |
| Comparar | Duplicados exactos y candidatos visuales. El parecido no demuestra que dos archivos sean intercambiables. |
| Automatizar | CLI con salida JSON. [Ejemplos para Windows](README_es.md#cli). |

## Estado del desarrollo

`main` conserva la aplicación de referencia. La [rama de revisión](https://github.com/AngelAcosta09/visionai-studio-3/tree/revision/visionai-3) contiene el trabajo en desarrollo: temáticas, mejora multimedia, DINOv2 opcional y una extensión Rust. **No es una versión estable.** Consulta los [resultados comparativos y bloqueos](docs/auditoria.md) antes de probarla; usa otro catálogo.

El análisis es local, pero **la instalación y la obtención inicial de modelos pueden usar Internet**. No se distribuyen catálogos ni pesos. Consulta los [términos de terceros](README_es.md#licencias); este repositorio no declara una licencia general para el código propio.
