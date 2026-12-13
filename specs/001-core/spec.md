# Spec 001 — Núcleo VisionAI Studio 3

Estado: **borrador para revisión del usuario** (gate humano antes de construir).
Fecha: 2026-12-13. Se rige por `memory/constitution.md`.

## Producto

Sistema local (Windows, GPU NVIDIA) que organiza colecciones de fotos y vídeos:
los clasifica por categorías, agrupa por personas anónimas y aplica una
**capa de decisión** (calidad, duplicados, ambigüedad) para que el usuario solo
revise lo que merece la pena. Los originales nunca se tocan.

## Actor

Usuario de escritorio (español) con colecciones grandes de fotos/vídeos repartidas
en varias carpetas.

## Requisitos funcionales

### ORG — Organización de carpetas
- ORG-1. El sistema acepta N carpetas de entrada con imágenes y vídeos.
- ORG-2. Copia (nunca mueve ni borra) el material a `salida/organizado_<ts>/` con subcarpetas `categorias/<categoría>/` y `personas/persona_NN/`.
- ORG-3. Progreso archivo a archivo, registro en vivo y cancelación en cualquier momento.
- ORG-4. Al terminar genera un informe: recuentos por categoría/persona, cola de revisión y decisiones tomadas.

### CLS — Clasificación
- CLS-1. Clasificación cero-shot de imágenes con etiquetas personalizadas en lenguaje natural (modelo SigLIP 2, ver DD-1 del plan).
- CLS-2. Clasificación de vídeos por muestreo de fotogramas + agregación (top global + línea de tiempo por fragmentos).
- CLS-3. Toda clasificación devuelve confianza [0,1], no solo la etiqueta.

### FAC — Rostros
- FAC-1. Detección + embeddings faciales con InsightFace `buffalo_l` (DD-2; pesos reutilizados del archivo v2).
- FAC-2. Agrupación anónima de rostros de toda la colección (Persona 01, 02, …) sin nombres.
- FAC-3. Galería opcional con nombre: registrar, reconocer, listar y borrar; migra la galería del v2 verificada con hashes.
- FAC-4. Umbral de similitud configurable con default documentado (0.40) y tradeoffs explicados.

### DEC — Capa de decisión (nueva en v3)
- DEC-1. Ambigüedad: si la confianza es < umbral configurable, el archivo NO se asigna a categoría; va a `revision/` con el motivo y su top-3.
- DEC-2. Duplicados: detecta casi-duplicados dentro del lote (misma foto recortada/recomprimida), los agrupa y propone conservar el de mayor calidad.
- DEC-3. Calidad: marca borroso (varianza laplaciana), sub/sobreexpuesto (histograma), resolución mínima y captura-de-pantalla (heurística); genera reporte y opción de excluir.
- DEC-4. Explicabilidad: todo archivo enviado a revisión o marcado trae su porqué (scores, grupo de duplicado, flags de calidad).
- DEC-5. Las exclusiones son reversibles: los archivos se aíslan en `descartados/` o se omiten de la copia; nunca se borran.

### CLI
- CLI-1. Toda funcionalidad accesible por CLI: `organize`, `classify`, `classify-video`, `review`, `register-face`, `recognize`, `faces-list`, `report`.
- CLI-2. Salida `--json` estable y parseable en todos los comandos; utilizables sin interacción (scripts).

### GUI
- GUI-1. Ninguna GUI se implementa sin aprobación previa de diseño: varias propuestas (mockups) → elección explícita del usuario (constitución #4).
- GUI-2. La interfaz nunca se congela (trabajo en hilos/procesos) y es cancelable.
- GUI-3. UI 100% en español.

## Fuera de alcance (spec 001)

- Sincronización o APIs externas (incl. modelos de decisión tipo Jev; constitución #5).
- Análisis de audio de vídeos.
- Renombrar, mover o eliminar originales.
- Aprendizaje de correcciones del usuario (candidato a spec 002).
- Rastreo y anotación de rostros en vídeo (candidato a spec 002).
- Linux/macOS/móvil; entrenamiento de modelos propios.

## Criterios de aceptación (medibles)

- A1. `organize` sobre carpeta de prueba (≥30 imágenes variadas + duplicados inyectados + ≥2 borrosas) produce `categorias/`, `personas/` y `revision/` correctos; hashes de los originales idénticos antes/después.
- A2. Precisión de clasificación (benchmark fijo ≥20 imágenes etiquetadas a mano) ≥ la medida con CLIP ViT-B-32 del v2 sobre el mismo set; comparación registrada por escrito.
- A3. Duplicados: sobre set con ≥10 pares casi-duplicados inyectados, recall ≥ 90% y 0 fusiones erróneas entre fotos de personas distintas.
- A4. Calidad: sobre set con imágenes borrosas/oscuras inyectadas, detección ≥ 80%.
- A5. Test E2E reproducible (organizar lote pequeño → informe → cola de revisión) verde.
- A6. `--json` parseable con esquema documentado en todos los comandos CLI.
- A7. (Fase GUI) E2E de GUI equivalente al `test_gui_organizar` del v2, adaptado a la API nueva, verde.
