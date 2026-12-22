# VisionAI Studio 3

Galería local **100 % offline** para indexar, organizar y curar fotos y vídeo con IA
en tu propio equipo. No hay ninguna llamada a la nube en ejecución: el análisis
ocurre en tu GPU/CPU y todos los datos viven en un catálogo SQLite local.

## Características

- **Añadir carpetas** rápidamente para ver imágenes y vídeos antes del análisis.
- **Indexado** de carpetas (imágenes y vídeo) con escaneo recursivo, cuando lo decidas.
- **Categorías** automáticas por clasificación *zero-shot* (SigLIP 2, en local).
- **Personas y rostros**: detección (buffalo_l), agrupación anónima, registro con
  nombre y correcciones «asociar a persona…» / «no pertenece» (deshacibles).
- **Etiquetas** automáticas + manuales; las manuales nunca se sobrescriben en rescans.
- **Álbumes** virtuales (borrar un álbum jamás borra fotos).
- **Duplicados** casi-idénticos (phash + similitud) con señal de cuál conservar.
- **Papelera**: puedes restaurar elementos o eliminarlos permanentemente del disco.
- **Calidad**: borrosidad, exposición y resolución para enviar dudosos a revisión.
- **GUI de escritorio** (ventana nativa pywebview/WebView2, R8) con las 4 estéticas
  acordadas (Aurora primario; Vaporwave, Neumorphism y Horror Neo como temas) y modo
  claro/oscuro persistido; la GUI customtkinter queda como alternativa (`-m visionai.gui`).
- **CLI** completa con salida `--json` estable.

## Seguridad de los datos

- Las fotos **originales nunca se mueven, renombran ni borran** sin tu acción
  explícita. La organización es virtual (catálogo); la exportación, si se usa,
  **solo copia**.
- La papelera permite restaurar archivos. Borrar uno desde la papelera o vaciarla
  elimina los originales del disco de forma permanente, tras las confirmaciones de la app.
- Todo el análisis es local (const. #5). Los pesos de modelo se descargan una vez,
  con checksum, y se reutilizan en disco.

## Requisitos

- Windows 10/11.
- Python 3.12 (el venv del proyecto).
- GPU NVIDIA opcional (acelera SigLIP 2); sin GPU funciona en CPU.

## Instalación

```bat
uv venv .venv
uv pip install -r requirements.txt
```

> En Windows, si tu `PYTHONPATH` global apunta a otro Python, antepon `PYTHONPATH=`
> (vacío) o usa el venv directamente, como hace el lanzador.

## Uso

### GUI (recomendada)

Doble clic en **`VisionAI_Studio.bat`** (o crea un acceso directo a ese archivo).
Abre **VisionAI Studio 3**: ventana nativa con la estética acordada (Aurora como
diseño primario + Vaporwave/Neumorphism/Horror Neo conmutables desde los puntos de
la barra superior, cada una con modo claro/oscuro).
Flujo típico: abre *Indexar*, elige una carpeta y pulsa *Añadir carpeta* para verla
en *Galería* sin iniciar análisis. Cuando quieras, vuelve a *Indexar* para analizarla.
En la galería puedes seleccionar, etiquetar y organizar los archivos; *Informe*
muestra la revisión y los duplicados después del indexado.

> La interfaz necesita la ventana nativa: si la abres en un navegador normal te lo
> dirá con un aviso honesto (no hay catálogo al que hablar). La GUI anterior en
> customtkinter sigue disponible con `python -m visionai.gui`.

### CLI

```bat
set PYTHONPATH=src
.venv\Scripts\python.exe -m visionai.cli indexar "C:\Rutas\Fotos" --catalog salida\catalog.db
.venv\Scripts\python.exe -m visionai.cli informe --manifest salida\ultimo_manifest.json
.venv\Scripts\python.exe -m visionai.cli tag-add --file 12 --tag vacaciones
.venv\Scripts\python.exe -m visionai.cli album-create "Verano"
.venv\Scripts\python.exe -m visionai.cli trash --file 12
```

`--json` da una salida legible por máquina y estable; `--catalog` indica la ruta del catálogo
(antes del subcomando). `python -m visionai.cli --help` lista los 19 subcomandos.

## Estructura

```
src/visionai/
  config.py            rutas y umbrales
  engines/             classify (SigLIP 2), faces (buffalo_l), quality, dedup
  core/                catalog (SQLite), organize (pipeline), report
  gui_web/             app (pywebview), api (puente js_api), thumbs, web/ (UI real)
  gui/                 app, themes, views, views_galeria, ajustes (customtkinter)
  cli.py               interfaz de línea de comandos
salida/                catalog.db, manifest, ajustes (no se versiona)
models/                pesos locales (no se versionan)
datasets/              datos de benchmark (no se versionan)
specs/001-core/        spec, plan y tareas (SDD)
```

## Avisos de licencia (importante)

- **buffalo_l (InsightFace)**: los pesos se usan bajo su licencia de
  **no comercial / investigación**. Revisa la licencia de InsightFace antes de
  cualquier uso comercial de la detección/reconocimiento facial.
- **SigLIP 2 / OpenCLIP**: sujeto a la licencia del modelo y de sus pesos; úsalos
  conforme a los términos del autor.
- **Oxford-IIIT Pets** (benchmark A2): licencia **CC BY-SA 4.0** (atribución +
  compartir por igual). El dataset no se incluye ni se versiona.

Estas licencias afectan a los **pesos/modelos**, no al código de esta app.

## Solución de problemas

- **«No se encuentra el entorno virtual»**: ejecuta la instalación de arriba.
- **La GUI no abre**: prueba la CLI (`--help`) para descartar problemas del venv.
- **La ventana web sale en blanco o sin API**: asegúrate de tener el runtime
  WebView2 de Windows (incluido en Windows 11); arranca con `VisionAI_Studio.bat` o
  `set PYTHONPATH=src` + `python -m visionai.gui_web` (con `--debug` abre DevTools).
- **Modelos faltantes**: los pesos de SigLIP 2 y buffalo_l deben estar en `models/`;
  la primera ejecución los prepara (descarga única con checksum).