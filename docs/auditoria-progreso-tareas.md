# Auditoría · Barra de progreso y estado de tareas (Saturn / VisionAI 3)

**29 de diciembre de 2026** · base local `C:\Users\aenri\visionai_v3` · **sin cambios aplicados todavía**

Este documento recoge el fallo observado en directo (la barra de «Indexando…» clavada en 100 %) y todos los
demás puntos del mismo tipo encontrados al revisar la app: **fases que no reportan, barras que retroceden,
progreso que miente y tareas en segundo plano sin estado visible**. La idea es corregirlos todos juntos en
una sola pasada.

Incluye además dos funciones nuevas pedidas para el mismo lote de cambios (**B01 · Blur +18 manual** → §8,
**B02 · re-pulsar la categoría activa de la barra lateral** → §9) y un arreglo ya aplicado
(**§10 · «Saturn» en el Administrador de tareas en vez de «python»**).

---

## 1. Síntoma observado (evidencia en vivo)

- La UI mostró **«Indexando… · 142644 de 142644 archivos · 100 %»** durante más de 13 minutos sin quitarse.
- La última fila de `analyses` se escribió a las **13:46:28**; a las 14:00 la tarea seguía activa.
- `py-spy dump --pid 24168` (29/12 13:56) mostró el hilo `tarea-indexar` en:

  ```
  Api.indexar.<locals>.fn      gui_web/api.py:1058
  Pipeline.run                 core/organize.py:745
  Pipeline._dedup              core/organize.py:665
  catalog_groups_typed         core/duplicates.py:238
  calcular_hashes              engines/dedup.py:363   (hilos visionai-phash-io_0..5)
  ```

- Medido durante la fase de dedup: **470 % de un núcleo**, 22 MB/s de lectura, 45 609 fotos (22,0 GB) sin
  huella visual en caché de 142 644 analizadas. No estaba colgado: **trabajaba sin decírselo a la UI**.

---

## 2. Causa raíz del fallo principal (E01)

`Pipeline._dedup` no acepta ni reenvía el callback de progreso:

```python
# core/organize.py:648
def _dedup(self, results, cancelar=None, workers=1):
    ...
    # core/organize.py:665-667
    grupos, _, _ = catalog_groups_typed(
        self.catalog,
        ({"id": r.file_id, "path": r.path} for r in imgs),
        workers=min(workers_duplicados(), workers), cancelar=cancelar,
    )   # <-- falta reportar=...
```

`catalog_groups_typed` (core/duplicates.py:205) **sí** sabe reportar (`reportar(n, total, "Calculando
huellas visuales…")`, "Comparando similares…", "Confirmando similares en GPU (DINOv2)…"), y las tareas de
duplicados de `api_duplicados.py` se lo pasan. Solo el pipeline de indexado lo omite. Resultado: la UI
recibe el último evento del análisis por archivo (142 644/142 644) y no vuelve a recibir nada hasta que
termina todo el pipeline.

`Pipeline.run` (organize.py:734-757) además no reporta nada en:
`self.scan(folder)` (219-224), precarga de motores (552-556), `register_linked_folder` (748-749),
`_build_manifest` + escritura del manifiesto (751-755; `salida/ultimo_manifest.json` pesa 195 MB),
y `_export` (756-757 / 719-732, copia archivo a archivo).

---

## 3. Hallazgos

| ID | Prioridad | Hallazgo | Dónde | Condición para cerrar |
| --- | --- | --- | --- | --- |
| E01 | P1 · reproducido | La fase de dedup del indexado no reporta: la barra queda en 100 % hasta el final | `core/organize.py:648,665,745`; `gui_web/api.py:1055-1061` | Durante la dedup la UI muestra subfase y avance, y el % no se queda fijo en 100 |
| E02 | P1 | Fases del pipeline sin ningún evento: escaneo, precarga de modelos, manifiesto (195 MB), exportación | `core/organize.py:219,552,719,748-756` | Cada fase emite al menos un evento con su etiqueta |
| E03 | P1 | `folder_vs_others_groups` hashea sin reportar: fija «0 de N» y no avanza | `core/duplicates.py:451-453,480` | `calcular_hashes` recibe `on_progress` en ambos sitios |
| E04 | P1 | Las subfases de duplicados reinician la barra a 0; `reportar(0, 0)` deja el total en 0 | `core/duplicates.py:91-103,123-124,144-145,156-160,237,240,257,267,288,311`; `gui_web/api_organizacion.py:369` | El progreso de la tarea es monótono (nunca baja) y `total` nunca es 0 con trabajo pendiente |
| E05 | P1 | Rostros: `agrupar_pendientes` reinicia a 0 tras llegar al 100 %; `reorganizar_rostros` mezcla escala 0..3 con 0..N y nunca reporta 3/3 | `core/library_analysis.py:559,797,824,890,942-943` | Escalas separadas por fase; sin retrocesos; último evento = 100 % |
| E06 | P1 | `sincronizar_disco` congela la barra al registrar nuevos y salta a 100 % con `reportar(1,1)` | `core/sync_disco.py:266-267,283-317,333` | Los lotes de inserción reportan sobre el total de la tarea |
| E07 | P1 | Frontend: con `total == 0` pinta **4 %** en vez de «indeterminado»; toda fase muda se queda en 4 % | `gui_web/web/app.js:4529` | `total <= 0 && activa` → barra indeterminada con `aria-busy`, sin porcentaje falso |
| E08 | P1 | Vaciado de papelera en segundo plano sin estado visible; `papelera_estado_vaciado` no lo consume nadie | `gui_web/api_organizacion.py:323,568-637`; `gui_web/web/app.js:6631-6646`; `gui_web/saturn_server.py:134` | La UI consulta el estado y avisa al terminar o si falla |
| E09 | P2 | Varias carpetas en una tarea reinician la barra en cada una (`[2/3] …` vuelve a 0 %) | `gui_web/api.py:1050-1061,1115-1122` | Cada carpeta ocupa 1/N del tramo total de la tarea |

> Función nueva solicitada (no es un hallazgo de la auditoría): **B01 · Blur +18 manual** → §8.

Notas de evidencia por hallazgo:

- **E03** ya reporta `reportar(0, len(orig_files), "Calculando huellas visuales de la carpeta origen…")` y
  justo después llama a `dedup.calcular_hashes(...)` sin `on_progress`; igual en `faltan_other` (≤ 500).
- **E04** `exact_groups` reporta con 3 escalas distintas (stat 0..N, cabeceras 0..M, SHA-256 0..K) y
  `catalog_groups_typed` añade pHash 0..V y comparación 0..N. Cada `reportar(0, …)` tira la barra al 0 %.
  Además, si `visual_files == 0` se emite `reportar(0, 0, …)` → `total = 0` → 4 % (E07).
- **E05** `reorganizar_rostros` emite 0/3, 1/3, 2/3 y luego `agrupar_pendientes(cat, reportar, cancelar)`
  emite 0..N sobre el mismo contador. `agrupar_pendientes` emite `reportar(0, len(ids))`, que es `(0, 0)`
  cuando no hay vínculos pendientes.
- **E08** `app.js` solo trata `r.directo` (toast + refresco); cuando la respuesta es
  `{directo: true, en_segundo_plano: true}` no hay sondeo ni aviso final. El endpoint
  `papelera_estado_vaciado` existe en la API y en la lista blanca de `saturn_server.py:134`, pero no tiene
  consumidor en `web/`.

Invariantes que **no** se deben romper al corregir:

- `on_progress` del pipeline mantiene su firma de 2 argumentos y su valor de retorno booleano (lo usa
  `tests/test_pipeline.py:229`, `test_run_cancela_via_on_progress`).
- Los nombres de `tipo` que despacha `app.js:4530-4539` y las claves de `resultado` que leen los
  `toast` (`app.js:4551-4581`) se quedan como están.
- Los endpoints `progreso` y `cancelar` (api.py:1211-1223) no cambian de forma.
- Nada de esto toca originales, catálogo ni papelera: es solo instrumentación de progreso.

---

## 4. Cambio propuesto

### 4.1 Un único contrato de progreso: `EscalaProgreso`

Nuevo helper (sugerido `src/visionai/core/progreso.py`, sin dependencias):

```python
class EscalaProgreso:
    """Traduce el avance de cada fase a una sola escala 0..1000, monótona.

    emitir(hecho, total, etiqueta)  ->  int 0..1000
    Nunca devuelve un valor menor que el anterior. Si total <= 0, no emite.
    """
    def __init__(self, emitir, fases):  # fases: [(clave, peso), ...]
        ...
    def fase(self, clave, hecho, total, etiqueta=None):  # emite dentro del tramo de la fase
        ...
    def fin(self):  # emite 1000, "Completado"
        ...
```

- Se emite siempre como `reportar(permil, 1000, etiqueta)` → el `pct` actual del frontend
  (`100 * hecho / total`, app.js:4529) sigue funcionando sin cambios.
- Reparto por defecto (ajustable):

  | Fase | Tramo (‰) |
  | --- | --- |
  | escaneo | 0–20 |
  | análisis por archivo | 20–820 |
  | dedup | 820–960 |
  | manifiesto | 960–990 |
  | exportación | 990–1000 |

- Dentro de dedup, subfases por etiqueta (peso sobre los 140 ‰ del tramo): comprobación de archivos 5 %,
  cabeceras/colas 10 %, SHA-256 15 %, huellas visuales 50 %, comparación de similares 15 %,
  confirmación DINOv2 5 %. Etiqueta desconocida → se reparte el resto a partes iguales.

### 4.2 `core/organize.py`

```python
def _dedup(self, results, cancelar=None, workers=1, reportar=None):
    ...
    grupos, _, _ = catalog_groups_typed(
        self.catalog,
        ({"id": r.file_id, "path": r.path} for r in imgs),
        workers=min(workers_duplicados(), workers),
        cancelar=cancelar,
        reportar=reportar,          # <-- E01
    )
```

```python
def run(self, folder, *, on_progress=None, on_avance=None, export=False, ...):
    esc = EscalaProgreso(on_avance, FASES_INDEXADO)       # on_avance: (hecho, total, msg) -> None
    paths = self.scan(folder)
    esc.fase("escaneo", 1, 1, f"{len(paths)} archivo(s) encontrado(s)")
    ...
    def prog_archivo(h, t):                                # conserva contrato 2-args + bool
        esc.fase("analisis", h, t, f"{h} de {t} archivos")
        return on_progress(h, t) if on_progress else True
    results, cancelado = self._run_paralelo(paths, prog_archivo, cancelar, workers)  # o _run_serial
    ...
    if not cancelado:
        self._dedup(results, cancelar=cancelar, workers=max(1, int(workers or 1)),
                    reportar=lambda h, t, m=None: esc.fase("dedup", h, t, m))
    esc.fase("manifiesto", 0, 1, "Escribiendo manifiesto…")
    ...  # manifest
    esc.fase("manifiesto", 1, 1, "Manifiesto escrito")
    if export and output_dir:
        self._export(results, Path(output_dir),
                     reportar=lambda h, t: esc.fase("exportacion", h, t, f"Copiando {h} de {t}…"))
    esc.fin()
```

`_export(results, output_dir, reportar=None)`: contador `h` sobre `results` válidos, un evento cada 50
copias y al final. `_run_paralelo`/`_run_serial` no cambian.

### 4.3 `gui_web/api.py` (tarea `indexar`)

```python
def fn(reportar, cancelar):
    ...
    def prog_msg(hecho, total, msg=None):
        reportar(hecho, total, f"{pref}{msg}" if msg else f"{pref}{hecho} de {total} archivos")
    def prog_bool(hecho, total):
        prog_msg(hecho, total)
        return not cancelar()
    man = pipe.run(carp, on_progress=prog_bool, on_avance=prog_msg, ...)
```

Varias carpetas (E09): `on_avance` de cada carpeta se envuelve con
`reportar(int(1000*(i-1)/n + 1000*pct/n), 1000, msg)` para que el global sea 0..1000 entre todas.
Mismo patrón en `anadir_carpeta` (api.py:1115-1122) con `registrar_carpeta` (que ya reporta por lotes).

### 4.4 `core/duplicates.py` (E03, E04)

- `folder_vs_others_groups`:
  ```python
  orig_hashes = dedup.calcular_hashes(
      [f.path for f in orig_files], workers=w, cache=orig_cache, cancelar=cancelar, compactos=True,
      on_progress=(lambda n, t: reportar(n, t, "Calculando huellas visuales de la carpeta origen…"))
      if reportar else None)
  ```
  e igual en `faltan_other` (:480) con `"Calculando huellas de otras carpetas…"`.
- `catalog_groups_typed`: sustituir `reportar(0, stats["visual_files"], ...)` por
  `reportar(0, max(stats["visual_files"], 1), ...)` y no llamar a `reportar` cuando `len(trabajo) == 0`;
  lo mismo en `exact_groups` (`stage()` con `todo` vacío no debe emitir `reportar(0, 0, …)`).
- El reinicio de escala (E04) deja de importar en el indexado porque `EscalaProgreso` lo absorbe. Para las
  tareas de `api_duplicados.py` (que reportan directas), envolver con `EscalaProgreso` en `fn` de
  `duplicados_*` para que también sean monótonas (fases: comprobación 5 %, cabeceras 10 %, SHA-256 15 %,
  huellas 45 %, comparación 20 %, confirmación 5 %).

### 4.5 `core/library_analysis.py` (E05)

- `agrupar_pendientes`: `reportar(0, max(len(ids), 1), 'Preparando agrupación de rostros…')` y no emitir
  nada si `ids` está vacío (o emitir `(0, 1, 'Sin rostros pendientes')` una vez).
- `detectar_y_agrupar_rostros`: la llamada final a `agrupar_pendientes` (:797) recibe un envoltorio que
  mapea su avance al último 10 % del total en vez de reutilizar `reportar`:
  ```python
  total_rostros = max(total, 1)
  def _rep_agrupar(h, t, m=''):
      reportar(total_rostros + int(0.1 * total_rostros * h / max(t, 1)), total_rostros, m or 'Agrupando rostros…')
  pend = agrupar_pendientes(cat, _rep_agrupar, cancelar)
  ```
- `reorganizar_rostros`: los 3 pasos son la escala (0/3 → 1/3 → 2/3) y `agrupar_pendientes` de :943
  reporta **dentro** del paso 3 (mismo envoltorio); al terminar, `reportar(3, 3, 'Reorganización completa')`.

### 4.6 `core/sync_disco.py` (E06)

- El total de la tarea pasa a ser `len(montadas) + len(nuevos_rutas)` desde el escaneo; en los bucles de
  inserción (rust y pool) emitir `reportar(base + i0 + len(lote), total, 'Registrando nuevos…')`.
- Al final, `reportar(total, total, f"Sincronización completa: …")` en vez de `reportar(1, 1, …)` (:333);
  si `total == 0`, no emitir.

### 4.7 `gui_web/api_organizacion.py` y `web/app.js` (E07, E08)

- `_borrar_lote_papelera`: `reportar(0, max(total, 1), ...)` (total 0 con papelera vacía no debe
  emitir 0/0) y no emitir si `total == 0`.
- Frontend `pollar()` (app.js:4529):
  ```js
  const indeterminada = t.activa && !(t.total > 0);
  const pct = t.total > 0 ? Math.round(100 * t.hecho / t.total) : 100;
  $("#progBar").style.width = pct + "%";
  $("#prog").classList.toggle("indeterminada", indeterminada);   // animación CSS + aria-busy
  $("#progPct").textContent = indeterminada ? "" : `${pct}%`;
  ```
- Vaciado en segundo plano (E08): en `_bg()` de api_organizacion.py:611-625 guardar avance en
  `_papelera_bg_estado` (`hecho`, `total`, `mensaje`) pasando `reportar` a `_borrar_lote_papelera`; la UI,
  al recibir `en_segundo_plano`, arranca un sondeo corto de `papelera_estado_vaciado` y al terminar
  refresca y lanza el toast de siempre (`r.mensaje` / `fallidos`).

### 4.8 `web/app.js` (E07, resto)

- Barra indeterminada con `total <= 0` (arriba).
- Opcional (no bloquea): mostrar tiempo transcurrido junto al mensaje, útil en fases largas y mudas.

---

## 5. Pruebas a añadir

- `tests/test_pipeline.py`
  - `test_run_reporta_fases_completas`: con catálogo temporal y 2-3 imágenes casi idénticas, capturar
    `on_avance(hecho, total, msg)`; afirmar que (a) los valores nunca decrecen, (b) hay al menos un evento
    con etiqueta de huellas/comparación **después** del último `on_progress` de archivos,
    (c) el último evento es `(1000, 1000, ...)`.
  - `test_dedup_recibe_reportar`: mono/stub de `catalog_groups_typed` que compruebe que `Pipeline._dedup`
    le pasa `reportar` no nulo.
- `tests/test_gui_web_api.py`
  - `test_indexar_progreso_no_se_queda_en_100`: Pipeline falso que emite `on_progress(1,1)` y luego
    `on_avance(500, 1000, "Calculando huellas visuales…")`; con la tarea en curso, `Api.progreso()["mensaje"]`
    contiene «huellas» y `hecho < total`.
- `tests/test_exact_dedup.py` / `test_duplicados_*`
  - `test_catalog_groups_typed_total_no_cero`: conjunto sin hashes pendientes → ningún evento con total 0.
  - `test_folder_vs_others_reporta_hashes`: `reportar` recibe eventos durante `calcular_hashes` del origen.
- `tests/test_library_analysis.py`
  - `test_agrupar_pendientes_sin_ids_no_reporta_cero`.
  - `test_detectar_rostros_no_retrocede`: capturar eventos y comprobar monotonía.
- `tests/gui_web_loading.test.cjs` (o nuevo `gui_web_progreso.test.cjs`)
  - `pollar()` con `{activa:true, total:0}` → clase `indeterminada`, sin texto «4%».

## 6. Verificación manual (tras aplicar)

1. Añadir una carpeta con fotos repetidas y lanzar «Indexar». Durante la dedup la barra debe mostrar
   «Calculando huellas visuales… n de m» y moverse; nunca quedarse en 100 % con «Indexando…».
2. `py-spy dump --pid <pythonw>` durante la fase: debe seguir en `visionai-phash-io_*` y la UI reflejarlo.
3. Repetir con 2 carpetas: la barra no debe reiniciarse a 0 al pasar a `[2/2]`.
4. Duplicados → «dentro de esta carpeta» y «en otras carpetas»: la barra no baja en cada subfase.
5. Vaciar la papelera con una tarea de rostros en marcha: aparece estado del vaciado en segundo plano y
   aviso al terminar.
6. `pytest -q` y `node --test tests/` en verde.

## 7. Referencias

- `src/visionai/core/organize.py:219-224, 505-535, 536-625, 648-702, 719-732, 734-757`
- `src/visionai/core/duplicates.py:71-182, 205-330, 381-500`
- `src/visionai/core/library_analysis.py:276-535, 539-603, 605-802, 804-946`
- `src/visionai/core/sync_disco.py:117-336`
- `src/visionai/core/registrar.py:98-211`
- `src/visionai/engines/dedup.py:300-408`
- `src/visionai/gui_web/api.py:308-342, 1016-1088, 1106-1141, 1211-1223`
- `src/visionai/gui_web/api_organizacion.py:323-333, 335-560, 568-637`
- `src/visionai/gui_web/web/app.js:4478-4588, 6626-6646`

---

## 8. Función nueva · B01 · Blur +18 manual (imágenes y vídeos)

**Pedido:** difuminar imágenes y vídeos marcados como +18. **No es automático**: el usuario elige qué
archivos llevan blur. Se activa y desactiva desde Ajustes.

### 8.0 Reglas de diseño

- **Solo marca el usuario** (uno a uno o en lote, con acción explícita). Nada de detección automática: no se
  usa ningún clasificador, modelo NSFW ni inferencia de ningún tipo para proponer o marcar archivos.
- **La marca persiste en el catálogo** (columna `blur18` en `files`) y es independiente del interruptor.
- **Interruptor global en Ajustes** (`blur18_activo`, bool en `gui_settings.json`), **desactivado por
  defecto**: si la clave no existe (instalación nueva o ajustes sin migrar) se lee como `false`. Su estado
  **se guarda**: si cierras la app con el blur activado, al abrirla vuelve activado (y si lo cierras
  desactivado, vuelve desactivado). Apagado → nada se ve borroso y no se muestra el chip «18+», pero las
  marcas siguen guardadas; al reactivarlo vuelven a taparse.
- **El «Mostrar» es temporal y por sesión**: revela ese ítem hasta que se cierre el visor o se re-renderice
  la vista; no borra la marca ni la revelación de otros ítems.
- El desenfoque es **de presentación (CSS)**: no se tocan originales, ni miniaturas en caché, ni el archivo
  en disco. El archivo crudo sigue siendo accesible en local (app de escritorio de un solo usuario); si en
  el futuro se quiere privacidad real en remoto, ver §8.5.
- Mismo criterio en galería, visor, miniaturas de álbumes/personas/duplicados y resultados de búsqueda
  (todos pasan por `_item` y por la tarjeta).

### 8.1 Almacenamiento y API (backend)

1. **`core/catalog.py`** — columna nueva en `files`:
   - En el `CREATE TABLE files` (junto a `favorite`, ~línea 77): `blur18 INTEGER NOT NULL DEFAULT 0`.
   - Migración: `ALTER TABLE files ADD COLUMN blur18 INTEGER NOT NULL DEFAULT 0` en el bloque de
     migraciones (~líneas 244-260, junto a `size`/`duration`/`dir_path`).
   - Método `set_blur18(self, file_ids, activo: bool) -> int`, calcado de `set_favorites`
     (catalog.py:479-495): transacción `BEGIN IMMEDIATE`, `UPDATE files SET blur18=? WHERE id IN (...)` en
     lotes de 500, devuelve cuántos ids se tocaron.
2. **`gui_web/api_organizacion.py`** — método `blur18_marcar(self, ids, valor) -> dict` copiando
   `favorito()` (líneas 187-211):
   - normaliza y deduplica ids; lee los `blur18` previos; llama a `cat.set_blur18`; si hay cambios,
     `cat.record_correction("blur18_batch", payload={"cambios": [...], "valor": bool(valor)})` para que
     Ctrl+Z lo deshaga.
   - añadir `"blur18_batch"` a la lista de kinds aceptados por `deshacer` (api_organizacion.py:664) y al
     `elif` que revierte (api_organizacion.py:737-741: `UPDATE files SET blur18=? WHERE id=?`).
   - devolver `{"ok": True, "n": n, "valor": bool(valor)}`.
3. **`gui_web/api.py`**:
   - `_item()` (1872-1890): `"blur18": bool(r["blur18"]) if "blur18" in claves else False`.
   - Añadir `f.blur18` a los `SELECT` de `listar`/`listar_ids` y de la búsqueda semántica que enumeren
     columnas (si usan `f.*`, no hay que tocar nada).
   - `_ajustes_web()` (396-404): `"blur18_activo": bool(data.get("blur18_activo", False))` — clave ausente
     = `False` (por defecto desactivado en instalaciones nuevas).
   - `guardar_ajustes(self, tema, modo, tam=None, blur18=None)` (427-436): si `blur18 is not None`,
     `campos["blur18_activo"] = bool(blur18)` (mergea como los demás; no pisa tema/modo/tam). Se persiste
     al momento en `salida/gui_settings.json` con `_escribir_ajustes` (api.py:389-394), así que el estado
     sobrevive al cierre de la app sin lógica extra.
4. **`gui_web/api_gestor.py:757-770`**: añadir `"blur18": bool(r["blur18"])` al dict del ítem si el gestor
   también lista archivos (coherencia con `_item`).
5. **`gui_web/saturn_server.py`**: `blur18_marcar` no entra en `METODOS_SOLO_LOCAL`, `METODOS_BORRADO_DISCO`
   ni `METODOS_SOLO_LECTURA`; queda disponible en remoto igual que `favorito` (si se quiere que un cliente
   en solo-lectura no pueda marcar, añadirlo a las comprobaciones de escritura existentes, no a la lista
   blanca).
6. Al marcar/desmarcar, invalidar lo que corresponda (`self._invalidar_caches_catalogo(limpiar_dups=False)`)
   para que la galería y los contadores reflejen el estado sin recargar la app.

### 8.2 Interfaz

- **Ajustes** (`web/js/ajustes.js`, `renderAjustes()` ~214): interruptor «Blur +18» (sección de
  apariencia/privacidad) con `id="swBlur18"`, `aria-checked`. Al cambiarlo:
  `api("guardar_ajustes", S.tema, S.modo, null, activo)` → `S.blur18Activo = activo` → repintar vista.
  El arranque lee `est.ajustes.blur18_activo` en `app.js:8078-8092` (junto a `tema`/`modo`/`tam_thumb`):
  `S.blur18Activo = !!est.ajustes.blur18_activo;` **antes del primer render**, para que al reabrir la app
  el estado guardado se aplique desde el primer pintado (activado si se cerró activado; desactivado si se
  cerró desactivado o si la clave no existe). El interruptor se pinta con `aria-checked` según ese valor.
- **Tarjeta de galería** (`app.js:2550-2650` y cualquier tarjeta que use `attrsThumb`): si
  `it.blur18 && S.blur18Activo`, añadir clase `blur18` al contenedor y chip `<span class="chip-18">18+</span>`;
  botón/click «Mostrar» que añade el id a `S.blur18Revelados` (Set por sesión) y repinta esa tarjeta.
  CSS:
  ```css
  .card.blur18 { overflow: hidden; }
  .card.blur18:not(.revelado) img { filter: blur(22px) saturate(.6); transform: scale(1.06); }
  ```
- **Visor** (`web/js/visor.js:466` para `<video class="vp-video">` y `:476` para `<img class="visor-pic">`):
  clase `blur18` al media + capa `.visor-blur18` con texto «Contenido marcado +18» y botón «Mostrar».
  Mientras está tapado, el vídeo no se reproduce (`preload="none"` y pausa) y al revelar sí.
- **Acción de marcado**:
  - Barra de selección (`#selbar`): botón «Blur +18» / «Quitar blur» con `aria-pressed`; llama a
    `api("blur18_marcar", [...S.sel], true|false)`. Estado inicial según la selección (todos marcados →
    ofrecer quitar).
  - Visor: mismo botón para el ítem abierto.
  - Después de marcar: toast («N archivo(s) marcados con blur +18 · Ctrl+Z para deshacer») y refresco.
- `S.blur18Revelados` se limpia al cerrar el visor y al cambiar de vista.

### 8.3 Pruebas

- `tests/test_catalog.py`: `set_blur18` marca/desmarca en lote; persiste al reabrir el catálogo; ids
  inexistentes se ignoran.
- `tests/test_gui_web_api.py`:
  - `blur18_marcar([id], True)` → `listar()` devuelve `blur18: True`; `blur18_marcar([id], False)` → `False`.
  - `guardar_ajustes("aurora", "oscuro", None, True)` → `_ajustes_web()["blur18_activo"] is True`; con
    `False` vuelve a `False`; `tema`/`modo`/`tam_thumb` no se pisan.
  - `test_blur18_por_defecto_desactivado`: `gui_settings.json` sin la clave → `_ajustes_web()["blur18_activo"] is False`.
  - `test_blur18_persiste_al_reabrir`: `guardar_ajustes(..., blur18=True)` → construir un `Api` nuevo
    (o releer `gui_settings.json`) → `blur18_activo is True`; repetir con `False` → `False`.
  - `deshacer()` tras `blur18_marcar` revierte la marca.
- JS (`tests/gui_web_*.test.cjs`): con `blur18_activo=false` una tarjeta marcada **no** lleva clase `blur18`
  ni chip; con `true`, sí; «Mostrar» añade `revelado` solo a ese id.

### 8.4 Verificación manual

1. **Por defecto**: con `gui_settings.json` sin `blur18_activo` (o borrándolo), abrir la app → el
   interruptor está desactivado y nada se ve borroso aunque haya archivos marcados.
2. Ajustes → activar «Blur +18» **y cerrar la app**; al abrirla de nuevo vuelve a estar activado y lo
   marcado se ve borroso desde el primer pintado. Desactivar → cerrar → abrir: vuelve desactivado.
3. Seleccionar 2 fotos y 1 vídeo → «Blur +18» → toast y aviso.
4. Galería: los tres salen borrosos con chip «18+». Abrir el vídeo: tapado y sin reproducir; pulsar
   «Mostrar»: se ve y reproduce; cerrar y reabrir: vuelve a taparse. Lo marcado sigue borroso tras
   re-renderizar la galería.
5. Ajustes → desactivar «Blur +18»: todo se ve normal y sin chip; reactivar: vuelven a taparse.
6. Ctrl+Z tras marcar: la marca se deshace.
7. `pytest -q` y `node --test tests/` en verde.

### 8.5 Fuera de alcance (anotado por si se pide después)

- **Blur en el propio JPEG de la miniatura** (`thumbs.generar_bytes`, thumbs.py:311, con parámetro `blur=1`
  y sufijo en `ruta_cache`, thumbs.py:162): solo sería necesario si clientes remotos/móviles no aplican el
  CSS o si se quiere que el archivo servido ya vaya difuminado. No es necesario para el uso local.
- **Contraseña/PIN para revelar**: no pedido; se puede añadir sobre la capa `.visor-blur18`.
- **Marcar carpetas enteras**: se puede resolver desde la selección actual (seleccionar todo + botón);
  no requiere endpoint nuevo.
- **SaturnMac (Swift) y `mobile.js`**: deben respetar `blur18_activo` en el futuro; esta especificación
  cubre la app web/escritorio.

### 8.6 Referencias de B01

- `src/visionai/core/catalog.py:77, 244-260, 475-495`
- `src/visionai/gui_web/api_organizacion.py:187-211, 664, 737-741`
- `src/visionai/gui_web/api.py:396-404, 427-436, 1872-1890`
- `src/visionai/gui_web/api_gestor.py:757-770`
- `src/visionai/gui_web/web/js/ajustes.js:214`
- `src/visionai/gui_web/web/js/visor.js:466, 476`
- `src/visionai/gui_web/web/app.js:568-573, 2550-2650, 8078-8092`

---

## 9. Función nueva · B02 · Re-pulsar la categoría activa vuelve a su pantalla base

**Pedido:** estando dentro de una categoría de la barra lateral (p. ej. Personas → una persona abierta, o
Carpetas → dentro de una carpeta), pulsar otra vez el icono de esa misma categoría devuelve a la
**pantalla básica** de la categoría (`personas` → índice de personas, `carpetas` → raíces, etc.).

### 9.0 Comportamiento actual

- La barra lateral (`web/index.html:144-152`) tiene 9 categorías: `galeria`, `albumes`, `personas`,
  `duplicados`, `carpetas`, `mejorar`, `papelera`, `informe`, `ajustes`.
- El clic está delegado en `web/app.js:7593`: `if (navA) { ev.preventDefault(); await go(navA.dataset.vista); return; }`.
- `go(vista)` (`app.js:1437`) con la misma vista y sin filtros nuevos cae en `puedeRestaurar`
  (`app.js:1508-1511`) y solo restaura scroll/estado → **pulsar el icono activo hoy no hace nada**.
- La barra móvil (`web/js/mobile.js:118-135`) llama a `go(v)` igual (pestañas Galería/Álbumes/Personas/
  Carpetas), así que debe tener el mismo comportamiento.

### 9.1 Pantalla base de cada categoría (qué se resetea)

| Vista | Estado de profundidad | Acción al re-pulsar (volver a la raíz) |
| --- | --- | --- |
| `personas` | `S.pers.abierta` (persona abierta) | `S.pers.abierta = null; S.pers.items = []; S.pers.total = 0; sincronizarEstiloVista("personas"); await renderPersonas(...); renderRight()` (igual que `pers-volver`, app.js:5898-5904 / 1691-1696) |
| `albumes` | `S.alb.abierto` (álbum abierto) | `S.alb.abierto = null; S.alb.items = []; S.alb.total = 0; sincronizarEstiloVista("albumes"); await renderAlbumes(...); renderRight()` (app.js:1697-1703) |
| `carpetas` | `S.fm.ruta` ≠ `""` (navegando dentro) | `fmCargar("", false)` (raíces; gestor_archivos.js:86-150) y limpiar `fm.q = ""`, `fm.tipo = "todo"`, `fm.orden = "nombre"`; el propio `fmCargar` ya limpia selección y modo selección |
| `galeria` | `S.filtros` con búsqueda/categoría/etiqueta/favorito/tipo/album_id/persona_id, `S.ctxNombre`, `S.modoEtiquetar`, `S.modoSel` | resetear `S.filtros` a los valores base (`app.js:1449-1450`: `{q:"", categoria:null, etiqueta:null, album_id:null, persona_id:null, favorito:false, video:false, imagen:false, orden:"recientes"}`), `S.ctxNombre = null`, `S.modoEtiquetar = false`, limpiar `S.sel`, `renderVista("galeria")` |
| `duplicados` | `S.dups.fuente` en `"carpeta"`/`"carpeta_interna"` (carpeta protegida activa) y/o `S.dupsFiltro ≠ "todos"` | si hay carpeta protegida: `await safe("duplicados_quitar_carpeta")` → `refrescar()` (igual que `dups-quitar-carpeta`, app.js:6315-6319); `S.dupsFiltro = "todos"`; `renderVista("duplicados")` |
| `mejorar` | `S.mej.pickMode`, `S.mej.fileId`, `S.mej.lote` | `S.mej.pickMode = false; S.mej.lote = []; S.mej.fileId = null; renderVista("mejorar")` |
| `papelera` | selección (`S.sel`, modo selección) | limpiar selección y `mid.scrollTop = 0` |
| `informe`, `ajustes` | sin profundidad | solo `mid.scrollTop = 0` (smooth); no re-renderizar |

Si ya se está en la raíz (sin profundidad ni filtros), el clic solo sube el scroll arriba (`scrollTo({top:0,
behavior:"smooth"})`) — nunca deja la vista en blanco ni recarga datos innecesariamente.

### 9.2 Cambios

1. **`web/app.js`** — nueva función `async function volverRaizVista(vista)` (junto a `go`, ~línea 1575) que
   aplica la tabla de §9.1 y devuelve `true` si hizo algo; si no había profundidad, hace scroll arriba.
   - En el clic delegado (`app.js:7593`):
     ```js
     if (navA) {
       ev.preventDefault();
       if (navA.dataset.vista === S.vista) return volverRaizVista(S.vista);
       return go(navA.dataset.vista);
     }
     ```
   - No cambia `go()` ni el historial (`registrarHistorialNav`): la vuelta a la raíz no apila una entrada
     nueva de historial (el botón Atrás del ratón sigue haciendo lo mismo que antes, app.js:1689-1704).
2. **`web/js/mobile.js:118-135`** — en el clic de la barra inferior:
   `if (v === S.vista) { global.volverRaizVista(v); return; }` antes de `global.go(v)`.
3. Cualquier sub-vista que se añada en el futuro a estas categorías debe ampliar `volverRaizVista`; dejar un
   comentario en la función con la tabla de §9.1.

### 9.3 Pruebas

- JS (`tests/gui_web_*.test.cjs`): con `S.vista = "personas"` y `S.pers.abierta` definido →
  `volverRaizVista("personas")` deja `S.pers.abierta === null`; con `S.vista = "galeria"` y filtros activos →
  `S.filtros` vuelve a los valores base; con `S.vista = "duplicados"` y `S.dupsFiltro = "exacto"` → `"todos"`;
  clic en `#nav a[data-vista="personas"]` estando ya en Personas con una persona abierta → índice visible.
- Manual: abrir una persona → clic en el icono Personas de la barra → índice de personas; abrir un álbum →
  clic en Álbumes → índice; entrar en una carpeta → clic en Carpetas → raíces; filtrar la galería → clic en
  Galería → filtros base y scroll arriba; en cualquier vista sin profundidad, clic en su icono → solo scroll
  arriba.

---

## 10. Arreglo aplicado · B03 · «Saturn» en el Administrador de tareas (no «python»)

**Pedido:** Saturn aparecía en el Administrador de tareas como `pythonw`/`python`, no como `Saturn`.

**Causa:** el acceso directo lanza `Saturn.exe` (lanzador C#/.NET del repo,
`installer/launcher/VisionAILauncher.cs`), que arrancaba `.venv\Scripts\pythonw.exe launcher.pyw`; ese
`pythonw.exe` del venv es un **redirector** que a su vez lanza el intérprete base
`...\Programs\Python\Python312\pythonw.exe` — el proceso que de verdad ocupa 5 GB. Su imagen es
`pythonw.exe`, así que el Administrador de tareas muestra ese nombre. El `AppUserModelID` de `app.py`
(`_fijar_app_user_model_id`, `APP_USER_MODEL_ID = "Saturn.App"`, app.py:31-41) ya arreglaba icono y
agrupación en la barra de tareas, pero no el nombre del proceso.

**Solución aplicada (ya en disco; se estrena al reabrir Saturn):**

1. `.venv\Scripts\Saturn.exe` = **copia del `pythonw.exe` base** (el intérprete real, no el redirector).
   Al vivir en `.venv\Scripts`, CPython encuentra el `pyvenv.cfg` de la carpeta padre (`.venv`) y conserva
   `sys.prefix = .venv`, `site-packages` y CUDA. Comprobado con el binario ya parcheado:
   `Saturn.exe -c "import sys, torch, webview"` → `prefix C:\Users\aenri\visionai_v3\.venv`,
   `torch 2.11.0+cu128 cuda True`, `webview ok`.
2. **Recursos de versión con `rcedit` (clave del arreglo):** el Administrador de tareas de Windows 11
   muestra el `FileDescription` del recurso de versión del ejecutable, **no** el nombre de archivo
   (`pythonw.exe` declara `FileDescription = Python`, por eso el grupo salía como «Python (2)» aunque la
   imagen ya se llamara `Saturn.exe`). Se parcheó `.venv\Scripts\Saturn.exe` con
   `installer/tools/rcedit-x64.exe` (rcedit v2.0.0, descargado y añadido al repo en `installer/tools/`):
   `--set-version-string FileDescription/ProductName/OriginalFilename "Saturn"` +
   `--set-file-version/--set-product-version 3.1.0.0` + `--set-icon visionai.ico`.
   Verificado: `FileDescription=Saturn`, `OriginalFilename=Saturn.exe`, icono de Saturn.
3. `installer/launcher/VisionAILauncher.cs`: el lanzador prefiere `.venv\Scripts\Saturn.exe` y cae a
   `.venv\Scripts\pythonw.exe` si no existe (entornos antiguos). `Saturn.exe` de la raíz **recompilado**
   con `csc` (`/target:winexe /platform:x64 /win32icon:visionai.ico`, mismo comando que
   `installer/build_installer.ps1:65-73`, compilado a `.build\Saturn.exe` para que `OriginalFilename`
   salga limpio). El modo `--server` sigue usando `python.exe` (consola) a propósito.
4. `installer/setup_env.ps1` (justo después de crear el venv): copia `pythonw.exe` del `home` de
   `pyvenv.cfg` a `.venv\Scripts\Saturn.exe` y **aplica los recursos de versión con
   `installer\tools\rcedit-x64.exe`** (fallback a `rcedit.exe` en PATH; si falta, aviso en el log:
   «el proceso se verá como Python»). Así una instalación/reparación del entorno no pierde el nombre.
5. Nota: el proceso hijo del stub del venv desaparece de la cadena (el lanzador ya invoca directamente al
   intérprete real renombrado). El servidor MCP (`python -m visionai.agent mcp`, ~15 MB) sigue como `python`;
   fuera de alcance.

**Medición de RAM de Saturn (29/12, 14:28, tras terminar el indexado):** proceso pythonw/Saturn
PID 24168 → **5 202 MB de working set** (≈5,1 GB) y **7 672 MB privados** (≈7,5 GB comprometidos);
el stub del venv (PID 2648) ~6 MB. Con el cambio, ese mismo proceso aparecerá como «Saturn».

**Pendiente de verificar por el usuario:** cerrar la instancia abierta y abrir Saturn desde el acceso
directo; en el Administrador de tareas debe aparecer el grupo **«Saturn (2)»** con «Saturn» (el intérprete)
y «WebView2: Saturn», sin ninguna fila «Python» de 5 GB.

### 10.1 Referencias de B03

- `installer/launcher/VisionAILauncher.cs:35-46, 60, 110-126`
- `installer/setup_env.ps1:210-260`
- `installer/tools/rcedit-x64.exe` (nuevo, rcedit v2.0.0 — commitear)
- `installer/build_installer.ps1:65-73`
- `src/visionai/gui_web/app.py:31-41`
- `C:\Users\aenri\visionai_v3\.venv\Scripts\Saturn.exe` (nuevo + parcheado), `C:\Users\aenri\visionai_v3\Saturn.exe` (recompilado)
