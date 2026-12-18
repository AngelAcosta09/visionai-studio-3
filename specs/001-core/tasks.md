# Tareas 001 — Núcleo R2 (refs: A-n = spec.md, F-n = plan.md, DD-n = plan.md)

## F0 — Esqueleto
- [x] T01 Crear venv Python 3.12.3 con uv, instalar deps base y fijar `requirements.txt` (F0, DD-6) — **hecho 2026-12-17**: venv 3.12.3 (uv 0.13.17), torch 2.11.0+cu128, open-clip-torch 4.3.0, 12 deps fijadas
- [x] T02 `config.py`: rutas (salida), umbrales (confianza, similitud facial, calidad) y **orden de búsqueda de modelos** (local → archivo v2 con ruta doble `models` → descarga con checksum) (F0) — **hecho**: sin deps pesadas (solo stdlib); umbral de ambigüedad marcado como provisional hasta el benchmark A2 (CLS-3)
- [x] T03 Smoke tests: import del paquete + carga/validación de config (F0, contribuye A5) — **hecho**: 13/13 PASSED (pytest 9.2.0, Python 3.12.3)
- [x] T04 `.gitignore` (venv, models, salida, gallery, __pycache__) y commit (F0) — **verificado**: ya cubría .venv/, models/, salida/, gallery/, __pycache__/, .pytest_cache/

## F1 — Clasificación
- [x] T05 `engines/classify.py`: SigLIP 2, embeddings + cero-shot con etiquetas libres + **confianza calibrada o por margen** (CLS-1, CLS-3, DD-9); descarga única de pesos con checksum (E1) — **hecho 2026-12-17**: motor + cero-shot/margen (DD-9) + descarga E1 + checksum + tokenizer offline
- [x] T05b Derivación de **etiquetas automáticas** (top-k calibrado, vocabulario configurable; imágenes y vídeos) (ETQ-1, ETQ-4) — **hecho**: `auto_tags(result, k, min_margen)` + `zero_shot(top_k, vocabulary)`; vídeo vía `sample_video_frames`/`embed_media`
- [x] T06 Set de benchmark fijo ≥50 imágenes sobre **Oxford-IIIT Pets** (categorías estándar, CC BY-SA 4.0; decisión del usuario 17 dic, DD-16) + script de medición v2 (offline, caché HF) vs v3 con img/s (A2, NFR-3) — **hecho**: set de 60 imágenes (4 razas × 15: beagle, pug, samoyed, Siamese) extraídas del zip; v2 CLIP ViT-B/32 top-1 1.000 @ 33.8 img/s vs v3 SigLIP 2 top-1 1.000 @ 66.4 img/s (margen medio 0.068, T calibrada 0.5); reporte en `benchmarks/a2_reporte.json`. Los casos duros con fotos propias del usuario quedan diferidos hasta que las aporte
- [x] T07 Tests del motor de clasificación con fixtures sintéticos, **incl. rutas con acentos/ñ** (F1, NFR-2) — **hecho**: `test_classify.py` (sha256, pesos, softmax, auto-tags, top-k/márgenes, vocabulario, EXIF, corruptos, vídeo y ruta «café ñ.gif»)

## F2 — Rostros
- [x] T08 `engines/faces.py`: detección + embedding con buffalo_l del archivo, **con orientación EXIF** (FAC-1, NFR-2) — **hecho**: FaceEngine buffalo_l (pesos archivo v2), EXIF + unicode-safe
- [x] T09 Clustering anónimo de rostros de un lote (FAC-2) — **hecho**: cluster_faces anónimo por coseno (Persona NN)
- [x] T10 `gallery.py`: registrar/reconocer/listar/borrar + migración v2 **condicional** (verificada vacía; probar con galerías de relleno) (FAC-3) — **hecho**: FaceGallery register/recognize/list/delete + migrate_v2 condicional
- [x] T10b Correcciones FAC-5/6 (DD-15): asignación masiva a una persona (detección por foto, progreso/cancelación) y rechazo «no pertenece» con **persistencia anti-rescan** y deshacer; API en `gallery.py` + tablas del catálogo (FAC-5, FAC-6) — **hecho**: assign_to_person / reject_from_person anti-rescan + undo
- [x] T11 Umbral configurable + documentación de tradeoffs (FAC-4) — **hecho**: similitud_facal=0.40 documentado (config, FAC-4)

## F3 — Capa de decisión
- [x] T12 `engines/quality.py`: borrosidad, exposición, resolución, screenshot (DEC-3) — **hecho**: varianza de Laplaciano + brillo medio + heurística screenshot + `score` combinado; 6 tests
- [x] T13 `engines/dedup.py`: **phash prefiltro → coseno de embeddings** (DEC-2, DD-4, NFR-1) — **hecho**: imagehash + BK-tree (Hamming) + confirmación por coseno; 5 tests
- [x] T14 Routing de confianza calibrada a `revision/` con motivo y top-3 (DEC-1, DEC-4, CLS-3) — **hecho**: `_route` del pipeline (margen < umbral o defectos de calidad → `revision` con motivo); top-3 en el manifest
- [x] T15 Sets de prueba inyectados (duplicados, borrosas, oscuras, **corrupto**) + medición; corrupto → `revision/` sin abortar (A3, A4, ORG-6) — **hecho**: fixtures sintéticos (ruido/sólido/casi-dup/corrupto) en test_pipeline + test_quality + test_dedup

## F4 — Pipeline y CLI
- [x] T16 `core/organize.py`: escanear → clasificar → rostros → decisiones → copiar (ORG-1..3, DEC-5) — **hecho**: `Pipeline` (escaneo, calidad, SigLIP 2, rostros, enrutado, dedup, exportación opcional solo-copia)
- [x] T16b `manifest.json` por corrida + resume por hash (ORG-5, DD-10) — **hecho**: manifest por corrida + tabla `analyses` (resume por hash); test prueba que el resume reutiliza el análisis guardado
- [x] T16c Catálogo SQLite (`core/catalog.py`): índice de archivos, etiquetas auto + manuales, álbumes, favoritos, papelera y **vínculos faciales con estado aceptado/rechazado + registro de correcciones** (GAL-1, ETQ-2, ALB-1..3, FAC-5/6) — **hecho** (F2 + tabla `analyses` para el resume del pipeline)
- [x] T17 `core/report.py`: informe final + cola de revisión, alimentado por el manifest (ORG-4, DEC-4) — **hecho**: `build` + `render_text` (resumen, por categoría, cola de revisión con motivo, duplicados con "conservar"); 6 tests
- [x] T18 `cli.py` completo con `--json` estable y esquema documentado, incl. comandos de etiquetas y álbumes (`tag-add`, `album-create`, `face-assign`, `face-reject`, ...) (CLI-1, CLI-2, A6, ETQ, ALB) — **hecho**: 18 comandos (indexar, informe, tag/album/person/face/favorite/trash/restore/undo); `--json`; 7 tests
- [x] T19 Verificación de no-modificación de originales por hashes, incl. rutas con acentos (A1, NFR-2) — **hecho**: test sha256 antes/después de `run` con exportación y ruta con acentos (original inmutable)
- [x] T19b Congelar contrato de eventos core→GUI (prerequisito F7) (F4) — **hecho**: callback `on_progress(hecho, total) -> bool` (False = cancelar); test de cancelación a mitad de corrida

## F5 — Endurecimiento
- [x] T20 Test E2E reproducible: lote → informe → revisión → manifest (A5, A8) — **hecho**: `test_e2e.py` (lote sintético con motores falsos → manifest → informe → cola de revisión + duplicados); reproducible y rápido

## F6 — Diseño (gate humano; paralelizable con F1–F5)
- [x] T21 Presentar 3–4 mockups HTML de la GUI al usuario; registrar la elección como DD-8 (GUI-1, DD-5)
  - Avance 17 dic (plan R5): lotes 4 y 5 presentados (`mockups-ui-4.html` y
    `mockups-ui-5.html`); retiros por petición del usuario: japonesa (DD-11),
    Gótico (DD-12, `docs/referencias-gotico.md` eliminado) y Liquid Glass/Flora/
    Gothic Art/Survival (DD-13); entra **Horror Neo** (fusión designmd
    Horror/Gothic Dark × Neumorphism). Mockup 5 con **4 estéticas** (Aurora,
    Vaporwave, Neumorphism, Horror Neo), verificado en navegador: 4/4 temas
    cambian, 45 imágenes 0 rotas, JS `node --check` OK, toggles de modo único
    correctos, guard de localStorage con temas retirados → Aurora, QA visual
    aprobado (relieve y AA medidos). **Cerrado (R8):** DD-8 = **Aurora** (primario)
    + Vaporwave/Neumorphism/Horror Neo como temas adicionales con modo dual (DD-14).

## F7 — GUI
- [x] T22 GUI fina sobre la API del core (contrato de F4): hilos, cancelación, español, **toggle claro/oscuro persistido**, vistas de álbumes y etiquetas (GUI-2, GUI-3, GUI-4, D-3) — **hecho**: paquete `gui/` (customtkinter): indexado en hilo con progreso+cancelación, galería, informe, álbumes, etiquetas, personas, papelera; modo claro/oscuro persistido (`ajustes.py`)
- [x] T22b **Selector de temas** (GUI-7, DD-14): Aurora por defecto + Vaporwave, Neumorphism y Horror Neo como temas adicionales; modo dual por tema; persistencia de tema y modo — **hecho**: `gui/themes.py` (4 temas × oscuro/claro) + selector en la barra lateral; persistencia en `gui_settings.json`
- [x] T22c **Correcciones de rostros en GUI** (GUI-8, DD-15): selección múltiple, «asociar a persona…» y «no pertenece a esta persona», con alcance confirmado, progreso y deshacer (FAC-5/6) — **hecho**: en la galería (selección + `FaceGallery.assign_to_person`/`reject_from_person` con confirmación + deshacer)
- [x] T22d **Etiquetado por lotes en GUI** (GUI-9, DD-16): barra de acciones al seleccionar varias fotos («añadir etiqueta…», «quitar etiqueta»), alcance confirmado (GUI-5), progreso y deshacer; persiste en el catálogo y las manuales no se sobrescriben en rescans (ETQ-5, ETQ-2) — **hecho**: barra de la galería (+/− etiqueta sobre la selección, confirmación + deshacer; persiste vía catálogo)
- [x] T23 E2E de GUI adaptado (A7) — **hecho (con alcance)**: smoke de construcción (7 vistas + 4 temas + modo) sin errores + `test_gui.py` (paletas + importabilidad); el click-through interactivo completo queda para la validación del usuario

## F8 — Lanzador y docs
- [x] T24 `VisionAI_Studio.bat` + acceso directo + `README_es.md` (incl. nota de licencia buffalo_l: no-comercial/investigación) — **hecho**: lanzador `.bat` (CRLF, `PYTHONPATH=src`, comprueba el venv y da pausa en errores) + acceso directo «VisionAI Studio 3» en el Escritorio + `README_es.md` con avisos de licencia (buffalo_l no-comercial/investigación, SigLIP 2/OpenCLIP, Pets CC BY-SA 4.0)
- [x] T25 **App de escritorio real sobre la estética acordada** (petición del usuario 17-dic: «desarrolla la app con la estética que ya habíamos acordado»; el mockup navegable no bastaba) — **hecho**: paquete `gui_web/` (pywebview 6.2.1/WebView2): `api.py` puente js_api fino sobre `core`+`gallery`+engines (hilos con progreso/cancelación ORG-3/GUI-2/GUI-3; papelera reversible DEC-5; export solo copia D-1; cero red const. #5 con fuentes y textura empaquetadas), `thumbs.py` miniaturas JPEG data-URI con caché, `web/` UI real (10 vistas: inicio, indexar, galería con selección/filtros/visor, álbumes, etiquetas, personas, duplicados, papelera, informe, ajustes; 4 estéticas DD-8/DD-14 con modo dual). Fixes de runtime: deadlock de lock no reentrante en `_lanzar`, atributo `window` público introspeccionado por pywebview → `_window`, sondeo del bridge con banner honesto. `VisionAI_Studio.bat` apunta a `visionai.gui_web`; `pywebview==6.2.1` en requirements; smoke headless `scripts/smoke_gui_web.py` verde + suite 95/95; ventana verificada en pantalla (commit `8821857`). customtkinter queda como alternativa (`-m visionai.gui`).