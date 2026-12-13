# Spec 001 — Núcleo VisionAI Studio 3

Estado: **borrador R2 para revisión del usuario** (gate humano antes de construir).
Fecha: 2026-12-13. Revisión **R2**: enmiendas del análisis de diseño (evidencia
de sondas en `plan.md`, apéndice). Se rige por `memory/constitution.md`
(enmienda E1 vigente).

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
- ORG-5 (R2). Cada corrida escribe `manifest.json` en la carpeta de salida: por archivo — hash, categoría asignada (o motivo de revisión), confianza, grupo de duplicados, flags de calidad, destino y timestamps. El manifest hace la corrida **auditable** y **reanudable** (re-correr la misma entrada salta por hash lo ya procesado).
- ORG-6 (R2). Tolerancia a fallos: un archivo ilegible, corrupto o en formato no soportado va a `revision/` con su motivo; nunca aborta la corrida. Toda la E/S es unicode-safe (rutas con acentos/ñ en Windows) y respeta la orientación EXIF.

### CLS — Clasificación
- CLS-1. Clasificación cero-shot de imágenes con etiquetas personalizadas en lenguaje natural (modelo SigLIP 2, ver DD-1 del plan).
- CLS-2. Clasificación de vídeos por muestreo de fotogramas + agregación (top global + línea de tiempo por fragmentos). Muestreo uniforme configurable; el muestreo consciente de escenas es fuera de alcance 001.
- CLS-3 (R2, modificado). Toda clasificación devuelve confianza [0,1] **calibrada o basada en margen** (top1 − top2). Prohibido el softmax crudo con temperatura arbitraria: el v2 usaba escala 100.0 sin calibrar (`clip_classifier.py:91`), lo que invalida cualquier umbral absoluto. El umbral de ambigüedad de DEC-1 se mide en el benchmark (A2), no se elige a ojo.

### FAC — Rostros
- FAC-1. Detección + embeddings faciales con InsightFace `buffalo_l` (DD-2; pesos reutilizados del archivo v2).
- FAC-2. Agrupación anónima de rostros de toda la colección (Persona 01, 02, …) sin nombres.
- FAC-3 (R2, anotado). Galería opcional con nombre: registrar, reconocer, listar y borrar; migra la galería del v2 **si existe**. Verificado 2026-12-13: `gallery/people.json` del v2 está vacío (`{"people": {}}`) — la migración es condicional y se prueba con galerías de relleno, no persigue datos inexistentes.
- FAC-4. Umbral de similitud configurable con default documentado (0.40) y tradeoffs explicados.

### DEC — Capa de decisión (nueva en v3)
- DEC-1. Ambigüedad: si la confianza (calibrada, ver CLS-3) es < umbral configurable, el archivo NO se asigna a categoría; va a `revision/` con el motivo y su top-3.
- DEC-2 (R2, modificado). Detección de casi-duplicados en dos etapas: **prefiltro phash** (barato, acota candidatos) → **confirmación por coseno de embeddings** (cota el coste O(n²) en colecciones grandes). Agrupa y propone conservar el de mayor calidad.
- DEC-3. Calidad: marca borroso (varianza laplaciana), sub/sobreexpuesto (histograma), resolución mínima y captura-de-pantalla (heurística); genera reporte y opción de excluir.
- DEC-4. Explicabilidad: todo archivo enviado a revisión o marcado trae su porqué (scores, grupo de duplicado, flags de calidad) — persistido en el manifest (ORG-5).
- DEC-5. Las exclusiones son reversibles: los archivos se aíslan en `descartados/` o se omiten de la copia; nunca se borran.

### CLI
- CLI-1. Toda funcionalidad accesible por CLI: `organize`, `classify`, `classify-video`, `review`, `register-face`, `recognize`, `faces-list`, `report`.
- CLI-2. Salida `--json` estable y parseable en todos los comandos; utilizables sin interacción (scripts).

### GUI
- GUI-1. Ninguna GUI se implementa sin aprobación previa de diseño: varias propuestas (mockups) → elección explícita del usuario (constitución #4).
- GUI-2. La interfaz nunca se congela (trabajo en hilos/procesos) y es cancelable.
- GUI-3. UI 100% en español.

## Requisitos no funcionales (R2)

- NFR-1. Diseño para colecciones ≥ 10.000 archivos: embeddings y detección por lotes, memoria acotada, prefiltro en dedup (DEC-2).
- NFR-2. E/S unicode-safe y EXIF-orientada en todos los engines y el pipeline. Lección v2: `media.py` ya resolvía rutas unicode, pero la orientación EXIF no se respetaba (cv2 puro).
- NFR-3. El benchmark (A2) registra throughput (img/s) de v2 vs v3 en el mismo hardware; no se fijan objetivos numéricos sin medición previa.

## Fuera de alcance (spec 001)

- Sincronización o APIs externas (incl. modelos de decisión tipo Jev; constitución #5).
- Análisis de audio de vídeos.
- Renombrar, mover o eliminar originales.
- Aprendizaje de correcciones del usuario (candidato a spec 002; el manifest ORG-5 es su prerequisito).
- Rastreo y anotación de rostros en vídeo (candidato a spec 002).
- Muestreo de vídeo consciente de escenas (candidato a spec 002).
- Linux/macOS/móvil; entrenamiento de modelos propios.

## Criterios de aceptación (medibles)

- A1. `organize` sobre carpeta de prueba (≥30 imágenes variadas + duplicados inyectados + ≥2 borrosas, incluyendo rutas con acentos) produce `categorias/`, `personas/` y `revision/` correctos; hashes de los originales idénticos antes/después.
- A2 (R2, modificado). Benchmark fijo ≥ 50 imágenes variadas etiquetadas a mano con el usuario, incluyendo casos duros (contenido mixto/ambiguo). Mide top-1 global v3 vs v2 sobre el mismo set (no por-clase: 50 imágenes no cubren ~35 clases por igual). El benchmark del v2 corre offline (pesos CLIP ViT-B/32 verificados en la caché HF del host). Se registra img/s de ambos (NFR-3).
- A3. Duplicados: sobre set con ≥10 pares casi-duplicados inyectados, recall ≥ 90% y 0 fusiones erróneas entre fotos de personas distintas.
- A4. Calidad: sobre set con imágenes borrosas/oscuras inyectadas, detección ≥ 80%.
- A5. Test E2E reproducible (organizar lote pequeño → informe → cola de revisión → manifest) verde.
- A6. `--json` parseable con esquema documentado en todos los comandos CLI.
- A7. (Fase GUI) E2E de GUI equivalente al `test_gui_organizar` del v2, adaptado a la API nueva, verde.
- A8 (R2, nuevo). El `manifest.json` de una corrida existe, parsea como JSON válido y cubre el 100% de los archivos procesados; re-correr la misma entrada sin cambios no reprocesa archivos (skip por hash).
