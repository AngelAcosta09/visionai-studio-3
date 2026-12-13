# Tareas 001 — Núcleo (refs: A-n = spec.md, F-n = plan.md)

## F0 — Esqueleto
- [ ] T01 Crear venv Python 3.12, instalar deps base (torch cu128, numpy, opencv, pillow, pytest) y fijar `requirements.txt` (F0)
- [ ] T02 `config.py`: rutas (salida, models con fallback al archivo v2), umbrales (confianza, similitud facial, calidad) (F0)
- [ ] T03 Smoke tests: import del paquete + carga/validación de config (F0, contribute A5)
- [ ] T04 `.gitignore` (venv, models, salida, gallery, __pycache__) y commit (F0)

## F1 — Clasificación
- [ ] T05 `engines/classify.py`: SigLIP 2, embeddings + cero-shot con etiquetas libres + confianza (CLS-1, CLS-3)
- [ ] T06 Set de benchmark fijo (≥20 imágenes etiquetadas a mano con el usuario) + script de medición v2 vs v3 (el v2 se ejecuta desde el archivo) (A2)
- [ ] T07 Tests del motor de clasificación con fixtures de imágenes sintéticas (F1)

## F2 — Rostros
- [ ] T08 `engines/faces.py`: detección + embedding con buffalo_l reutilizado del archivo (FAC-1)
- [ ] T09 Clustering anónimo de rostros de un lote (FAC-2)
- [ ] T10 `gallery.py`: registrar/reconocer/listar/borrar + migración de galería v2 con verificación de hashes (FAC-3)
- [ ] T11 Umbral configurable + documentación de tradeoffs (FAC-4)

## F3 — Capa de decisión
- [ ] T12 `engines/quality.py`: borrosidad, exposición, resolución, screenshot (DEC-3)
- [ ] T13 `engines/dedup.py`: casi-duplicados por embedding + phash (DEC-2, DD-4)
- [ ] T14 Routing de confianza a `revision/` con motivo y top-3 (DEC-1, DEC-4)
- [ ] T15 Sets de prueba inyectados (duplicados, borrosas, oscuras) + medición (A3, A4)

## F4 — Pipeline y CLI
- [ ] T16 `core/organize.py`: escanear → clasificar → rostros → decisiones → copiar (ORG-1..3, DEC-5)
- [ ] T17 `core/report.py`: informe final + cola de revisión (ORG-4, DEC-4)
- [ ] T18 `cli.py` completo con `--json` estable y esquema documentado (CLI-1, CLI-2, A6)
- [ ] T19 Verificación de no-modificación de originales por hashes (A1)

## F5 — Endurecimiento
- [ ] T20 Test E2E reproducible: lote → informe → revisión (A5)

## F6 — Diseño (gate humano)
- [ ] T21 Presentar 3–4 mockups HTML de la GUI al usuario; registrar la elección como DD-8 (GUI-1, DD-5)

## F7 — GUI
- [ ] T22 GUI fina sobre la API del core: hilos, cancelación, español (GUI-2, GUI-3)
- [ ] T23 E2E de GUI adaptado (A7)

## F8 — Lanzador y docs
- [ ] T24 `VisionAI_Studio.bat` + acceso directo + `README_es.md`
