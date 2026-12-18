# Plan 001 — Núcleo VisionAI Studio 3 (R7)

Spec: `spec.md` (R10). Constitución: `memory/constitution.md` (enmienda E1).
R2 = enmiendas del análisis de diseño del 2026-12-13 (apéndice de evidencias al final).
R3 = 17 dic 2026: avance de F6 (lotes 4 y 5 de mockups), retiro de la estética
japonesa (DD-11) y referencias góticas curadas.
R4 = 17 dic 2026: DD-12 — retirado el tema Gótico del mockup 5 (rechazado por el
usuario) y eliminado `docs/referencias-gotico.md`; entran 6 estéticas nuevas.
R5 = 17 dic 2026: DD-13 — retiradas Liquid Glass, Flora, Gothic Art y Survival;
entra **Horror Neo** (fusión «Horror/Gothic Dark» de designmd.app × Neumorphism).
R6 = 17 dic 2026: DD-8/DD-14 — el usuario elige **Aurora** como diseño primario y
las demás estéticas del lote 5 entran como **temas adicionales con modo dual**
(spec GUI-7). F6 cerrada; gate de F7 despejado.
R7 = 17 dic 2026: DD-15 — correcciones de rostros por selección (asociar N fotos a una
persona; «no pertenece a esta persona») como **correcciones de catálogo** (FAC-5/6, GUI-8,
T10b/T16c/T22c); los rechazos persisten ante rescans; sin reentrenamiento.
R10 = 17 dic 2026: DD-16 — etiquetado por lotes en la app (ETQ-5/GUI-9/T22d/A15) para curar
etiquetas desde la propia galería; benchmark A2 sobre dataset externo Oxford-IIIT Pets
(categorías estándar).

## Stack

- Python 3.12.3 del host (verificado `py -3.12`) en venv dedicado creado con
  **uv** (instalado en el host, verificado): creación e instalación rápidas.
  Todo comando con prefijo `PYTHONPATH=` (constitución #7).
- torch 2.x + cu128 — verificado funcional con la GPU del host (RTX 5070 Ti 16 GB,
  driver 617.14, `torch.cuda.is_available() == True`).
- SigLIP 2 vía `open_clip_torch` — verificado: open_clip 4.3.0 lista las
  variantes SigLIP2 y `create_model('ViT-B-16-SigLIP2')` instancia OK (375M
  params). Fijar `open_clip_torch>=4.3.0` en requirements.
- InsightFace `buffalo_l` + onnxruntime (pesos del archivo v2, DD-2).
- opencv-python, numpy, scipy, pillow, scikit-image, imagehash (phash, DD-4).
- customtkinter 6.x (solo fase F7).
- pytest + fixtures de imágenes sintéticas pequeñas (incl. rutas con acentos, NFR-2).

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
├── docs/estructura.html            # diagrama (commit bb76c37)
├── src/visionai/
│   ├── __init__.py / __main__.py   # entrada CLI
│   ├── config.py                   # rutas, umbrales, orden de búsqueda de modelos
│   ├── cli.py
│   ├── gallery.py                  # galería con nombre (migra v2 si existe) + correcciones FAC-5/6 (asociar/rechazar por selección)
│   ├── core/
│   │   ├── catalog.py              # SQLite: archivos, etiquetas, álbumes, personas, face_links (estado), correcciones (undo) + caché de embeddings
│   │   ├── organize.py             # escanear → clasificar → rostros → decidir → copiar → manifest
│   │   └── report.py               # informe + cola de revisión
│   ├── engines/
│   │   ├── classify.py             # SigLIP 2: embeddings + cero-shot + confianza calibrada
│   │   ├── faces.py                # InsightFace: detectar, embedding, clustering
│   │   ├── quality.py              # borrosidad, exposición, resolución, screenshot
│   │   └── dedup.py                # phash prefiltro + coseno de embeddings
│   └── gui/                        # solo F7, tras aprobar diseño (GUI-1)
├── tests/                          # pytest por módulo + E2E
├── scripts/                        # QA (capturas, benchmark v2 vs v3)
├── models/                         # gitignored; ver orden de búsqueda abajo
├── requirements.txt
└── README_es.md
```

**Orden de búsqueda de modelos (config.py):**
1. `models/` local del proyecto;
2. archivo v2: `C:\Users\aenri\vision_ai_v2_archived\models\models\buffalo_l`
   (ruta verificada; ojo con el doble `models`);
3. descarga única iniciada por el usuario con checksum (constitución #5-E1).

## Fases (cada una termina en tests verdes + commit — constitución #1/#8)

- **F0 Esqueleto**: carpeta, git, venv (uv), `requirements.txt`, `config.py`
  (incl. orden de búsqueda de modelos), smoke tests (import + carga/validación
  de config). Done: `pytest` verde + commit.
- **F1 Motor de clasificación**: wrapper SigLIP 2 con **confianza calibrada o
  por margen** (DD-9); descarga única de pesos con checksum (E1); set de
  benchmark fijo ≥50 imágenes con el usuario; medir v2 (CLIP, offline desde
  caché HF) vs v3 en el mismo set + img/s. Done: A2 medido y registrado +
  tests verdes + commit.
- **F2 Motor facial**: wrapper InsightFace (con orientación EXIF, NFR-2),
  clustering anónimo, migración de galería **condicional** (v2 verificada
  vacía; probar con galerías de relleno). Done: tests FAC verdes + commit.
- **F3 Capa de decisión**: `quality.py` + `dedup.py` (phash → coseno, DD-4) +
  routing de confianza calibrada. Done: A3 y A4 medidos sobre sets inyectados
  (incl. archivo corrupto → `revision/`, no aborta) + commit.
- **F4 Pipeline + CLI**: `organize` completo con **manifest.json** (ORG-5,
  resume por hash), informe, cola de revisión, `--json`, catálogo SQLite con etiquetas/álbumes
(T16c). Done: A1, A6, A8, A11 y A12
  verdes + commit. **El contrato de eventos core→GUI se congela al final de
  esta fase** (prerequisito de F7 sin rehacer el core).
- **F5 Endurecimiento**: E2E reproducible + fixtures (rutas con acentos).
  Done: A5 verde + commit.
- **F6 Exploración de diseño**: mockups HTML de la GUI (lote 1: A–C en
  `docs/mockups-ui.html`; lote 2: D–H layouts con toggle en
  `docs/mockups-ui-2.html`; lote 3: I–VII tematizaciones —caballero ASCII,
  cyberpunk, vaporwave, gótica, anime, japonesa (retirada, DD-11), fantasía— con
  versión clara y obscura en `docs/mockups-ui-3.html`; lote 4: 7 temas en
  `docs/mockups-ui-4.html`; lote 5: `docs/mockups-ui-5.html` — base
  glassmorphism «Nuvora» con chrome Windows 11 (esquinas 12 px, caption
  buttons), **4 estéticas** (R7: Aurora + Vaporwave + Neumorphism + Horror Neo;
  antes retirados la japonesa (DD-11), el Gótico (DD-12) y Liquid Glass/Flora/
  Gothic Art/Survival (DD-13)),
  scrollbars teñidas por tema y borrado masivo de duplicados con confirmación),
  el usuario elige; la elección se registra como DD-8. **Paralelizable
  con F1–F5** (los mockups no dependen de los engines); el gate sigue siendo
  previo a F7. Done (R6): **aprobación explícita del usuario — DD-8/DD-14:
  Aurora como diseño primario + Vaporwave, Neumorphism y Horror Neo como temas
  adicionales con modo dual**. Cero código de GUI antes de este gate.
- **F7 GUI**: capa fina sobre la API del core (contrato congelado en F4).
  Done: A7 verde + commit.
- **F8 Lanzador y docs**: `.bat`, `README_es.md` (incl. nota de licencia: los
  pesos buffalo_l son de uso no-comercial/investigación — aplica a uso personal),
  acceso directo. Done: doble clic abre la app + commit.

## Registro de decisiones de diseño

- **DD-1 (F1)**: SigLIP 2 en vez de CLIP ViT-B-32. Evidencia: open_clip 4.3.0
  instalado ya lista y carga la arquitectura SigLIP2 (sonda 2026-12-13);
  búsqueda dic 2026 — supera a CLIP en cero-shot y multilingüe, Apache 2.0.
  Fallback: DINOv3 si aparecen datos etiquetados propios.
- **DD-2 (F2)**: mantener InsightFace `buffalo_l`. Evidencia: sigue siendo la
  referencia en 2026 (~99.8% LFW); alternativas (AdaFace, TopoFR) sin madurar.
  Reutilizar los pesos del archivo (601 MB, ruta verificada) — no re-descargar.
- **DD-3 (F3)**: capa de decisión 100% local. Evidencia: promesa de privacidad
  (constitución #5); Jev y APIs externas quedan fuera. Un LLM local
  (Strata/Qwen) como juez opcional es candidato a spec 002.
- **DD-4 (F3)**: dedup en dos etapas: phash como prefiltro + coseno de
  embeddings como confirmación. Evidencia: los embeddings ya se calculan para
  clasificación (coste marginal ~cero); el phash acota candidatos y acota el
  O(n²) (NFR-1).
- **DD-5 (F6)**: proceso diseño-primero con mockups aprobados antes de código.
  Evidencia: 3 rediseños rechazados en el v2 (13 dic).
- **DD-6 (F0)**: venv con uv, `requirements.txt` fijado, disciplina
  `PYTHONPATH=`. Evidencia: contaminación del PYTHONPATH del host + v2 sin
  requirements.
- **DD-7 (global)**: proyecto nuevo en `C:\Users\aenri\visionai_v3`; v2
  archivado intacto en `C:\Users\aenri\vision_ai_v2_archived`. Decisión del
  usuario, 13 dic 2026.
- **DD-9 (F1, R2)**: confianza **calibrada o por margen**, nunca softmax crudo
  con temperatura arbitraria. Evidencia: el v2 usa `softmax(100.0 * cosine)`
  (`clip_classifier.py:91`, constante de OpenAI sin calibrar); sobre
  probabilidades no calibradas, los umbrales DEC-1 son inoperantes.
- **DD-10 (F4, R2)**: `manifest.json` por corrida como artefacto de primera
  clase (auditoría, resume por hash, insumo de spec 002 "aprender de
  correcciones"). Evidencia: sin él, una corrida interrumpida a mitad de una
  colección grande se pierde entera y el informe ORG-4 no es verificable.
- **DD-11 (F6, R5)**: retiro de la estética japonesa del alcance de diseño.
  Evidencia: decisión explícita del usuario, 17 dic 2026 («quita la japonesa»).
  Aplicado en mockup 5: fuera botón, CSS del tema, sello hanko 写真 y banda
  seigaiha; el guard de `localStorage` ignora el valor obsoleto `'jp'` y cae a
  Aurora. El lote 3 (tema VI) queda como archivo histórico, sin tocar.
- **DD-12 (F6, R6)**: retiro del tema «Gótico» del mockup 5 y de sus referencias.
  Evidencia: decisión explícita del usuario, 17 dic 2026 («borra el tema gotico
  que hiciste y borra las referencias con la que lo hiciste ese diseño es pesimo»).
  Aplicado: fuera CSS/botón/JS del tema y `docs/referencias-gotico.md` (git rm);
  en su lugar 6 estéticas nuevas de referencias del usuario (Vaporwave/Neon Retro,
  Liquid Glass/Apple, Neumorphism, Flora/Flora Branch, Gothic Art/Blacklead,
  Survival/RE Code Veronica), cada una fiel a los tokens y motion de su fuente.
  Las de modo único desactivan el toggle claro/oscuro (tensión con D-3 anotada en
  GUI-4; la resuelve DD-8).
- **DD-13 (F6, R7)**: segunda poda de estéticas por petición explícita del usuario
  (17 dic 2026): fuera Liquid Glass, Flora, Gothic Art y Survival; entra **Horror
  Neo** = fusión de «Horror/Gothic Dark» (designmd.app/library/horror-gothic-dark)
  con Neumorphism. El mockup 5 queda con 4 estéticas (Aurora, Vaporwave,
  Neumorphism, Horror Neo). Notas de la fusión: la referencia de Neumorphism
  prohíbe fondo oscuro («no hay luz que modelar») — el usuario pide la fusión
  explícitamente, así que se adapta el par de luces (brillo #3A0808 arriba-
  izquierda / sombra #050000 abajo-derecha sobre base #1A0000) y se documenta la
  excepción; el rojo sangre #FF5050 se reserva a momentos de impacto (activo,
  badge, focus, confirmación destructiva) según designmd («blood red is earned»);
  blackletter Pirata One en títulos (Google Fonts solo en mockup; en la app real
  empaquetada — constitución #5). QA visual aprobado (relieve percibido, AA del
  secundario medido, modal sin ambigüedad).
- **DD-14 (F6, R8):** DD-8 resuelta por el usuario (17 dic 2026): **Aurora**
  (pista «Nuvora» + chrome Windows 11 del lote 5) como diseño primario de la GUI,
  y **Vaporwave, Neumorphism y Horror Neo no se descartan: se integran como temas
  adicionales** del selector (spec GUI-7). Consecuencia sobre D-3: las 4 estéticas
  pasan a **modo dual** — variante clara de Vaporwave («neón de día», acentos
  oscurecidos con AA medido), variante oscura de Neumorphism (base grafito #26292F;
  la referencia prohíbe fondo oscuro — excepción documentada), variante clara de
  Horror Neo («horror de hueso» #E4DCD2, rojo #A31220 con AA medido; designmd
  marca ✗ claro — excepción documentada); Aurora ya era dual. Evidencia: mockup 5
  con las 4 variantes implementadas y contrastes AA medidos.
- **DD-15 (F2/F4/F7, R7):** correcciones de rostros por selección del usuario (asociar N fotos
  a una persona; rechazar selección «no pertenece a esta persona») implementadas como
  **correcciones de catálogo**: los rechazos se persisten y **nunca se sobrescriben en
  rescans** (misma semántica que ETQ-2); son deshacibles; buffalo_l no se reentrena (todo
  permanece local, constitución #5). Evidencia: petición explícita del usuario, 17 dic 2026.
- **DD-16 (F1/F4/F7, R10):** etiquetado por lotes en la app — selección múltiple de fotos y
  añadir/quitar etiquetas (existentes o nuevas) desde la propia galería, como **correcciones de
  catálogo**: persisten, las manuales nunca se sobrescriben en rescans (ETQ-2), son deshacibles y
  los originales quedan intactos. Benchmark A2 sobre dataset externo **Oxford-IIIT Pets** (categorías
  estándar, CC BY-SA 4.0) en vez de etiquetado manual inicial. Evidencia: petición explícita del
  usuario, 17 dic 2026.

## Apéndice — Evidencia de sondas (2026-12-13)

| Sonda | Resultado | Implicación |
|---|---|---|
| open_clip 4.3.0 (venv v2) | 206 modelos; variantes SigLIP2 presentes (ViT-B-16-SigLIP2, ViT-B-32-SigLIP2-256, ViT-L-16-SigLIP2-*) | DD-1 viable sin transformers |
| Instancia ViT-B-16-SigLIP2 | OK, 375M params; torch 2.11+cu128, CUDA True, RTX 5070 Ti 16 GB, driver 617.14 | La arquitectura carga hoy; faltan los pesos |
| Caché HF (`~/.cache/huggingface`) | 580 MB; incluye `vit_base_patch32_clip_224.openai` | El benchmark v2 (A2) corre offline |
| Pesos SigLIP2 en caché | No están | Descarga única en setup (constitución #5-E1) |
| Python del host | 3.12.3 (`py -3.12`); uv instalado | F0: venv 3.12 con uv |
| Disco C: | 149 GB libres (85% usado) | venv nuevo + pesos caben; vigilar crecimiento |
| `gallery/` del v2 | `{"threshold": 0.4, "people": {}}` — vacía | FAC-3: migración condicional |
| `salida/` del v2 | 118 archivos media (~45 MB) en 4 corridas organizadas | Material de prueba E2E local (no va a git) |
| `clip_classifier.py` del v2 | `softmax(100.0 * cosine)` sin calibrar (línea 91) | DD-9 |
| `media.py` del v2 | imread_unicode OK; sin EXIF orientation | NFR-2 |
| Pesos buffalo_l (archivo) | 601 MB en `models/models/buffalo_l` (doble `models`) | Orden de búsqueda en config |