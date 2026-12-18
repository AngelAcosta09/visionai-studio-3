# Spec 001 — Núcleo VisionAI Studio 3

Estado: **borrador R10 para revisión del usuario** (gate humano antes de construir).
Revisión **R10** (DD-16): etiquetado por lotes en la app (ETQ-5/GUI-9) para curar sets desde
la propia galería; benchmark A2 sobre dataset externo **Oxford-IIIT Pets** (CC BY-SA 4.0).
Fecha: 2026-12-17. Revisión **R9**: correcciones de rostros por selección — asociar N
fotos a una persona o marcar «no pertenecen a esa persona» como **correcciones de
catálogo** (persisten ante rescans); sin reentrenamiento de modelos (DD-15).
Revisión **R8**: DD-8 resuelta — el usuario elige **Aurora** como diseño
primario de la GUI y exige que Vaporwave, Neumorphism y Horror Neo **no se descarten:
se integran como temas adicionales** con modo dual en las 4 estéticas (DD-14 del plan;
GUI-7). Revisión **R7**: el usuario retiró Liquid Glass, Flora,
Gothic Art y Survival (DD-13) y pidió una fusión de «Horror/Gothic Dark»
(designmd.app) con Neumorphism → entra **Horror Neo** (base monocroma #1A0000,
relieve dual, blackletter Pirata One, rojo sangre solo en impacto; solo oscuro).
El mockup 5 queda con **4 estéticas**: Aurora, Vaporwave, Neumorphism, Horror Neo.
Revisión **R6**: mockup 5 rehecho — antiguo tema **Gótico** retirado (DD-12;
`docs/referencias-gotico.md` eliminado) y sustituido por 6 estéticas de las
referencias del usuario. Revisión **R5**: avance de F6 — lote 5 de mockups
(`docs/mockups-ui-5.html`: base glassmorphism «Nuvora», chrome Windows 11);
estética japonesa **retirada** (DD-11). Revisión **R4** (13 dic):
etiquetas automáticas (ETQ) + álbumes personalizados (ALB); D-1, D-2 y D-3
**resueltas** (ver "Decisiones resueltas"); toggle claro/oscuro obligatorio en
todos los diseños; lote 2 de mockups con opción Fluent nativa de Windows.
Revisión **R3**: pivote a galería con borrado reversible. Revisión **R2**:
análisis de diseño con evidencia de sondas.
Se rige por `memory/constitution.md` (enmiendas E1 y E2 vigentes).

## Producto

App de **galería local** (Windows, GPU NVIDIA) para ver y gobernar toda la
biblioteca de fotos y vídeos del usuario: indexa sus carpetas en un catálogo,
organiza por **categorías, personas, etiquetas automáticas y álbumes
personalizados** (clasificación con IA), detecta **duplicados casi-idénticos**
y permite borrarlos —individual o masivamente— siempre de forma **reversible**
(papelera de la app, 30 días). UI moderna estilo Apple con **toggle claro/oscuro**,
adaptada a Windows (opción Fluent nativa en evaluación, mockups lote 2). Los
originales nunca se tocan sin acción explícita del usuario.

## Actor

Usuario de escritorio (español) con colecciones grandes de fotos/vídeos repartidas
en varias carpetas.

## Requisitos funcionales

### ORG — Organización de carpetas
- ORG-1. El sistema acepta N carpetas de entrada con imágenes y vídeos.
- ORG-2 (R3, ver D-1). Organización **virtual** por defecto (etiquetas en el catálogo; los archivos permanecen en su sitio) + acción opcional de **exportación física**: copiar el material a `salida/organizado_<ts>/` con subcarpetas `categorias/<categoría>/` y `personas/persona_NN/`.
- ORG-3. Progreso archivo a archivo, registro en vivo y cancelación en cualquier momento.
- ORG-4. Al terminar genera un informe: recuentos por categoría/persona, cola de revisión y decisiones tomadas.
- ORG-5 (R2). Cada corrida escribe `manifest.json` en la carpeta de salida: por archivo — hash, categoría asignada (o motivo de revisión), confianza, grupo de duplicados, flags de calidad, destino y timestamps. El manifest hace la corrida **auditable** y **reanudable** (re-correr la misma entrada salta por hash lo ya procesado).
- ORG-6 (R2). Tolerancia a fallos: un archivo ilegible, corrupto o en formato no soportado va a `revision/` con su motivo; nunca aborta la corrida. Toda la E/S es unicode-safe (rutas con acentos/ñ en Windows) y respeta la orientación EXIF.

### GAL — Galería (R3)
- GAL-1. Catálogo local (índice SQLite) de fotos/vídeos de N carpetas del usuario: escaneo inicial y rescan bajo demanda. Los archivos permanecen en su sitio; la organización es por etiquetas (ver D-1).
- GAL-2 (R4). Navegación en cuadrícula agrupada por fecha, con filtros por categoría, persona, **etiqueta**, **álbum**, duplicados y favoritos; búsqueda por texto y por etiqueta.
- GAL-3. Miniaturas generadas y cacheadas (rápidas con ≥10.000 archivos, NFR-1); vídeos con badge de duración y reproductor en la vista de detalle.
- GAL-4. Vista de detalle: metadatos (fecha, tamaño, ruta), sugerencias de la IA (categorías con confianza calibrada, caras), fotos similares y acciones (favorita, papelera).
- GAL-5. Vista de duplicados: grupos de casi-idénticos con el mejor marcado por calidad, selección individual o del grupo, y borrado → papelera (DEC-5, D-2); acción por grupo "conservar solo la mejor".

### CLS — Clasificación
- CLS-1. Clasificación cero-shot de imágenes con etiquetas personalizadas en lenguaje natural (modelo SigLIP 2, ver DD-1 del plan).
- CLS-2. Clasificación de vídeos por muestreo de fotogramas + agregación (top global + línea de tiempo por fragmentos). Muestreo uniforme configurable; el muestreo consciente de escenas es fuera de alcance 001.
- CLS-3 (R2, modificado). Toda clasificación devuelve confianza [0,1] **calibrada o basada en margen** (top1 − top2). Prohibido el softmax crudo con temperatura arbitraria: el v2 usaba escala 100.0 sin calibrar (`clip_classifier.py:91`), lo que invalida cualquier umbral absoluto. El umbral de ambigüedad de DEC-1 se mide en el benchmark (A2), no se elige a ojo.

### ETQ — Etiquetas automáticas (R4)
- ETQ-1. Cada foto y vídeo recibe **etiquetas automáticas** al indexarse: top-k del clasificador con confianza calibrada ≥ umbral (CLS-3); vocabulario base configurable + términos del usuario.
- ETQ-2. Etiquetas **manuales**: el usuario añade/quita etiquetas desde GUI/CLI; las manuales **nunca se sobrescriben** en rescans (solo se recalculan las automáticas).
- ETQ-3. Etiquetas (auto y manuales) persisten en el catálogo SQLite y son filtrables (GAL-2) y buscables.
- ETQ-4. En vídeos, las etiquetas se agregan desde los fotogramas muestreados (CLS-2) con el mismo criterio de confianza calibrada.
- ETQ-5 (R10, DD-16). **Flujo de etiquetado por lotes en la app**: selección múltiple (clic/rango)
  → «añadir etiqueta…» (existente o nueva) / «quitar etiqueta»; se aplica a toda la selección,
  persiste en el catálogo (ETQ-3) y las manuales **nunca se sobrescriben** en rescans (ETQ-2).
  Muestra su alcance antes de aplicarse (patrón GUI-5) y es deshacible. Sirve para curar cualquier
  set (p. ej. el benchmark A2) desde la propia galería.

### ALB — Álbumes personalizados (R4)
- ALB-1. El usuario crea, renombra y borra **álbumes personalizados**. Borrar un álbum NUNCA borra las fotos (solo disuelve la colección) — verificable por hashes.
- ALB-2. Añadir/quitar fotos y vídeos a álbumes por selección múltiple o arrastrar; un archivo puede estar en N álbumes.
- ALB-3. Portada del álbum: la foto de mayor puntuación de calidad (DEC-3) salvo elección manual del usuario.

### FAC — Rostros
- FAC-1. Detección + embeddings faciales con InsightFace `buffalo_l` (DD-2; pesos reutilizados del archivo v2).
- FAC-2. Agrupación anónima de rostros de toda la colección (Persona 01, 02, …) sin nombres.
- FAC-3 (R2, anotado). Galería opcional con nombre: registrar, reconocer, listar y borrar; migra la galería del v2 **si existe**. Verificado 2026-12-13: `gallery/people.json` del v2 está vacío (`{"people": {}}`) — la migración es condicional y se prueba con galerías de relleno, no persigue datos inexistentes.
- FAC-4. Umbral de similitud configurable con default documentado (0.40) y tradeoffs explicados.
- FAC-5 (R9, DD-15). **Asociación masiva**: el usuario selecciona N fotos/vídeos y los asocia
  a una persona (existente o nueva); el motor detecta los rostros de la selección y los vincula
  a esa persona en el catálogo, con progreso y cancelación (patrón ORG-3).
- FAC-6 (R9, DD-15). **Rechazo por selección**: el usuario marca fotos que la IA asoció a una
  persona como «no pertenecen a esa persona»; el rechazo se persiste y **nunca se sobrescribe
  en rescans** (misma semántica que ETQ-2 para etiquetas manuales). Es deshacible.

### DEC — Capa de decisión (nueva en v3)
- DEC-1. Ambigüedad: si la confianza (calibrada, ver CLS-3) es < umbral configurable, el archivo NO se asigna a categoría; va a `revision/` con el motivo y su top-3.
- DEC-2 (R2, modificado). Detección de casi-duplicados en dos etapas: **prefiltro phash** (barato, acota candidatos) → **confirmación por coseno de embeddings** (cota el coste O(n²) en colecciones grandes). Agrupa y propone conservar el de mayor calidad.
- DEC-3. Calidad: marca borroso (varianza laplaciana), sub/sobreexpuesto (histograma), resolución mínima y captura-de-pantalla (heurística); genera reporte y opción de excluir.
- DEC-4. Explicabilidad: todo archivo enviado a revisión o marcado trae su porqué (scores, grupo de duplicado, flags de calidad) — persistido en el manifest (ORG-5).
- DEC-5 (R3, ver D-2). Las exclusiones y los borrados de duplicados son **siempre reversibles**: los archivos van a la **papelera de la app** (carpeta aislada con retención configurable, default 30 días) o a la papelera de Windows; el vaciado definitivo exige una confirmación explícita adicional. Nunca se borra sin acción del usuario.

### CLI
- CLI-1 (R4). Toda funcionalidad accesible por CLI: `organize`, `classify`, `classify-video`, `review`, `register-face`, `recognize`, `faces-list`, `report`, `tag-add`, `tag-list`, `album-create`, `album-add`, `album-list` y (R9) `face-assign`, `face-reject`.
- CLI-2. Salida `--json` estable y parseable en todos los comandos; utilizables sin interacción (scripts).

### GUI
- GUI-1. Ninguna GUI se implementa sin aprobación previa de diseño: varias propuestas (mockups) → elección explícita del usuario (constitución #4).
- GUI-2. La interfaz nunca se congela (trabajo en hilos/procesos) y es cancelable.
- GUI-3. UI 100% en español.
- GUI-4 (R4). Lenguaje de diseño **estilo Apple** (tipografía del sistema, esquinas continuas, hairlines, barra lateral translúcida, cuadrícula densa con hover), **adaptado a Windows** — referencia nativa Fluent/Mica incluida en el lote 2 de mockups. **Tema claro Y oscuro con toggle persistido** en todos los diseños (D-3 resuelta). (R5: el lote 5 explora una pista alternativa —glassmorphism «Nuvora» con chrome Windows 11—. R7: esa pista tiene 4 estéticas (Aurora, Vaporwave, Neumorphism, Horror Neo). R8/DD-14: DD-8 resuelta — **Aurora** como diseño primario y las otras tres como **temas adicionales** (GUI-7); las 4 pasan a **modo dual** (variante clara y oscura de cada una, con contraste AA medido), así que D-3 se conserva en todos los temas.)
- GUI-5 (R3). Todo borrado muestra su alcance antes de ejecutarse ("N archivos → papelera, recuperable 30 días") y es deshacible desde la papelera.
- GUI-6 (R4). Gestión completa de álbumes y etiquetas en GUI: crear/renombrar/borrar álbumes, añadir/quitar fotos, crear/borrar etiquetas manuales; borrar un álbum nunca borra fotos (ALB-1).
- GUI-7 (R8, DD-14). **Selector de temas**: **Aurora** (pista «Nuvora» + chrome Windows 11) como diseño primario y por defecto; **Vaporwave**, **Neumorphism** y **Horror Neo** como temas adicionales seleccionables; la elección persiste entre sesiones. Cada tema tiene **modo dual** (clara y oscura, con contraste AA medido): D-3 se cumple en los 4. Tematizar no cambia la lógica ni toca los archivos (constitución #3).
- GUI-8 (R9, DD-15). **Correcciones de rostros en la galería**: selección múltiple (clic/rango)
  con acciones «asociar a persona…» (elige existente o crea) y «no pertenece a esta persona»;
  cada acción muestra su alcance antes de ejecutarse (patrón GUI-5), con progreso y deshacer.
- GUI-9 (R10, DD-16). **Etiquetado por lotes en la galería**: barra de acciones al seleccionar
  varias fotos («añadir etiqueta…», «quitar etiqueta») con confirmación de alcance (GUI-5),
  progreso y deshacer; implementa el flujo ETQ-5.

## Requisitos no funcionales (R2)

- NFR-1. Diseño para colecciones ≥ 10.000 archivos: embeddings y detección por lotes, memoria acotada, prefiltro en dedup (DEC-2).
- NFR-2. E/S unicode-safe y EXIF-orientada en todos los engines y el pipeline. Lección v2: `media.py` ya resolvía rutas unicode, pero la orientación EXIF no se respetaba (cv2 puro).
- NFR-3. El benchmark (A2) registra throughput (img/s) de v2 vs v3 en el mismo hardware; no se fijan objetivos numéricos sin medición previa.

## Fuera de alcance (spec 001)

- Sincronización o APIs externas (incl. modelos de decisión tipo Jev; constitución #5).
- Análisis de audio de vídeos.
- Renombrar, mover o eliminar originales.
- Reentrenamiento de modelos con correcciones del usuario (candidato a spec 002; el manifest
  ORG-5 es su prerequisito). Las **correcciones de catálogo** (asociar/rechazar rostros por
  selección, FAC-5/FAC-6) sí están en alcance desde R9 (DD-15).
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
- A9 (R3). El catálogo indexa ≥1.000 archivos de prueba en <60 s; los filtros por categoría/persona/duplicado devuelven conteos correctos y verificables sobre el set de prueba.
- A10 (R3). Borrado de duplicados individual y masivo: los archivos salen del catálogo y quedan en la papelera; los originales fuera de la papelera quedan intactos (hashes); "restaurar" los devuelve al catálogo.
- A11 (R4). Sobre el benchmark A2, la etiqueta verdadera del usuario aparece en el **top-3 de etiquetas automáticas ≥ 80%** de las imágenes (se mide y registra; el umbral se ajusta con datos, no a ojo).
- A12 (R4). Álbumes: crear/renombrar/borrar y añadir/quitar fotos persiste tras reiniciar la app; borrar un álbum deja las fotos intactas (hashes idénticos antes/después).
- A13 (R9). Asociación masiva: sobre ≥20 fotos con rostro visible asignadas a una persona, `recognize` identifica a esa persona en ≥90% de esos rostros y los vínculos persisten tras reiniciar la app.
- A14 (R9). Rechazo: tras rechazar fotos de una persona, un rescan completo NO las reasocia a esa persona; deshacer restaura el vínculo anterior; los originales quedan intactos (hashes).
- A15 (R10). Etiquetado por lotes: añadir/quitar etiquetas a una selección persiste tras reiniciar
  la app, las manuales no se sobrescriben en un rescan y deshacer restaura el estado anterior;
  los originales quedan intactos (hashes).

## Decisiones resueltas (R4, 13 dic 2026 — usuario)

- **D-1 ✅ Virtual + física.** Aceptada la propuesta: organización **virtual** por defecto (catálogo; archivos en su sitio) + **exportación física opcional** a `salida/` (ORG-2).
- **D-2 ✅ Papelera de la app.** "Lo de la papelera está bien": retención **30 días** + vaciado con confirmación explícita. Enmienda **E2** aplicada a la constitución #3.
- **D-3 ✅ Tema claro Y oscuro con toggle** persistido (requerimiento explícito del usuario en todos los diseños).
- **DD-8 ✅ (R8, 17 dic 2026):** el usuario elige **Aurora** (lote 5, pista «Nuvora» + chrome Windows 11) como diseño primario de la GUI y pide que Vaporwave, Neumorphism y Horror Neo **no se descarten: se integran como temas adicionales** con modo dual (DD-14 del plan; GUI-7). Los lotes 1–4 quedan como archivo histórico; la referencia viva es `docs/mockups-ui-5.html` con las 4 estéticas en modo dual.
- **Alcance R9 (DD-15):** correcciones de rostros por selección (asociar/rechazar) en alcance
  desde R9 como correcciones de catálogo; el reentrenamiento propio sigue fuera (spec 002).