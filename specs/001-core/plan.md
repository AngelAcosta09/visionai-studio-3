# Plan 001 — Núcleo VisionAI Studio 3

Spec: `spec.md`. Constitución: `memory/constitution.md`.

## Stack

- Python 3.12 en venv dedicado (todo comando con prefijo `PYTHONPATH=`; constitución #7)
- torch 2.x + cu128 (GPU del host)
- SigLIP 2 vía `open_clip_torch` (o `transformers` si open_clip aún no lo expone — verificar en F1)
- InsightFace `buffalo_l` + onnxruntime (pesos reutilizados del archivo v2, DD-2)
- opencv-python, numpy, scipy, pillow, scikit-image
- customtkinter 6.x (solo fase F7)
- pytest + fixtures de imágenes sintéticas pequeñas

## Árbol de módulos (regla de dependencia unidireccional)

```
gui → cli → core → engines → libs externas
```

- `engines/` NO importa `core/` ni `gui/`; `core/` NO importa `gui/`.
- Estado compartido únicamente vía `config.py`.

```
visionai_v3/
├── memory/constitution.md
├── specs/001-core/{spec.md, plan.md, tasks.md}
├── src/visionai/
│   ├── __init__.py / __main__.py     # entrada CLI
│   ├── config.py                     # rutas, umbrales, caché de modelos
│   ├── cli.py
│   ├── gallery.py                    # galería con nombre (migra v2)
│   ├── core/
│   │   ├── organize.py               # escanear → clasificar → rostros → decisiones → copiar
│   │   └── report.py                 # informe + cola de revisión
│   ├── engines/
│   │   ├── classify.py               # SigLIP 2: embeddings + cero-shot + confianza
│   │   ├── faces.py                  # InsightFace: detectar, embedding, clustering
│   │   ├── quality.py                # borrosidad, exposición, resolución, screenshot
│   │   └── dedup.py                  # casi-duplicados (embedding + phash)
│   └── gui/                          # solo F7, tras aprobar diseño (GUI-1)
├── tests/                            # pytest por módulo + E2E
├── scripts/                          # QA (capturas, benchmark v2 vs v3)
├── models/                           # gitignored; reutiliza del archivo vía config
├── requirements.txt
└── README_es.md
```

## Fases (cada una termina en tests verdes + commit — constitución #1/#8)

- **F0 Esqueleto**: carpeta, git, venv, `requirements.txt`, `config.py`, smoke tests (import + carga/validación de config). Done: `pytest` verde + commit inicial.
- **F1 Motor de clasificación**: wrapper SigLIP 2 + set de benchmark fijo; medir v2 (CLIP ViT-B-32, ejecutado desde el archivo) vs v3 en el mismo set. Done: A2 medido y registrado + tests verdes + commit.
- **F2 Motor facial**: wrapper InsightFace, clustering anónimo, migración de galería con verificación de hashes. Done: tests FAC verdes + galería migrada y verificada + commit.
- **F3 Capa de decisión**: `quality.py` + `dedup.py` + routing de confianza. Done: A3 y A4 medidos sobre sets inyectados + commit.
- **F4 Pipeline + CLI**: `organize` completo, informe, cola de revisión, `--json`. Done: A1 y A6 verdes + commit.
- **F5 Endurecimiento**: E2E reproducible + fixtures. Done: A5 verde + commit.
- **F6 Exploración de diseño**: 3–4 mockups HTML de la GUI (visibles en el preview), el usuario elige; la elección se registra como DD-8. Done: aprobación explícita del usuario. **Cero código de GUI antes.**
- **F7 GUI**: capa fina sobre la API del core. Done: A7 verde + commit.
- **F8 Lanzador y docs**: `.bat`, `README_es.md`, acceso directo. Done: doble clic abre la app + commit.

## Registro de decisiones de diseño

- **DD-1 (F1)**: SigLIP 2 en vez de CLIP ViT-B-32. Evidencia: búsqueda dic 2026 — SigLIP 2 supera a CLIP en cero-shot y multilingüe, licencia Apache 2.0. Fallback: DINOv3 si aparecen datos etiquetados propios.
- **DD-2 (F2)**: mantener InsightFace `buffalo_l`. Evidencia: sigue siendo la referencia en 2026 (~99.8% LFW); alternativas (AdaFace, TopoFR) sin madurar. Reutilizar los pesos del archivo (600 MB) para no re-descargar.
- **DD-3 (F3)**: capa de decisión 100% local. Evidencia: promesa de privacidad (constitución #5); Jev y APIs externas quedan fuera. Un LLM local (Strata/Qwen) como juez opcional es candidato a spec 002.
- **DD-4 (F3)**: duplicados por similitud coseno de embeddings (ya calculados para clasificación) + phash como respaldo barato. Evidencia: coste marginal ~cero.
- **DD-5 (F6)**: proceso diseño-primero con mockups aprobados antes de código. Evidencia: 3 rediseños rechazados en el v2 (13 dic).
- **DD-6 (F0)**: layout `src/`, `requirements.txt` fijado, disciplina `PYTHONPATH=`. Evidencia: contaminación del PYTHONPATH del host + v2 sin requirements.
- **DD-7 (global)**: proyecto nuevo en `C:\Users\aenri\visionai_v3`; v2 archivado intacto en `C:\Users\aenri\vision_ai_v2_archived`. Decisión del usuario, 13 dic 2026.
