"""Duplicados del catálogo: huellas incrementales y candidatos perceptuales."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG

from ..engines import file_fingerprint as fp
from ..engines.work_queue import comprobar, completar, workers_duplicados

_SCHEMA = """CREATE TABLE IF NOT EXISTS duplicate_fingerprints (
    file_id INTEGER PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE,
    signature TEXT NOT NULL, partial TEXT, full TEXT, visual BLOB, path TEXT NOT NULL)"""


@dataclass(slots=True)
class _File:
    id: int
    path: Path
    size: int
    sig: str
    mtime_ns: int = 0
    partial: str | None = None
    full: str | None = None
    visual: bytes | None = None
    dirty: bool = False

    def unchanged(self):
        try:
            return fp.signature(self.path.stat()) == self.sig
        except OSError:
            return False


def _cached(cat, ids):
    # Cache versionada por el nombre/esquema de la tabla y los algoritmos fijos.
    # No ejecutar DDL en cada apertura del catálogo desde la UI.
    cat.con.execute(_SCHEMA)
    for i in range(0, len(ids), 900):
        batch = ids[i:i+900]
        yield from cat.con.execute(
            f"SELECT * FROM duplicate_fingerprints WHERE file_id IN ({','.join('?'*len(batch))})", batch)


def _save(cat, files):
    changed = [f for f in files if f.dirty]
    for i in range(0, len(changed), 256):
        batch = changed[i:i+256]
        with cat.con:
            cat.con.executemany("""INSERT INTO duplicate_fingerprints
                (file_id, signature, partial, full, visual, path)
                SELECT id, ?, ?, ?, ?, path FROM files WHERE id=? AND path=?
                ON CONFLICT(file_id) DO UPDATE SET signature=excluded.signature,
                partial=excluded.partial, full=excluded.full, visual=excluded.visual,
                path=excluded.path""", ((f.sig, f.partial, f.full, f.visual, f.id, str(f.path)) for f in batch))
        for f in batch:
            f.dirty = False


def _buckets(files, key):
    by_key = defaultdict(list)
    for f in files:
        k = key(f)
        if k is not None:
            by_key[k].append(f)
    return [bucket for bucket in by_key.values() if len(bucket) > 1]


def exact_groups(cat, rows, *, workers=None, cancelar=None, reportar=None):
    """Devuelve (grupos exactos, contadores de I/O, inventario con huellas)."""
    workers = workers_duplicados(workers)
    rows_list = list(rows)
    files = []
    stats = dict(candidates=0, partial_files=0, full_files=0, read_bytes=0,
                 unavailable=0, workers=workers)

    def _stat_par(par):
        idx, row = par
        path = Path(row["path"])
        try:
            st = path.stat()
            if not S_ISREG(st.st_mode):
                return idx, None
            return idx, _File(int(row["id"]), path, st.st_size, fp.signature(st), int(st.st_mtime_ns))
        except OSError:
            return idx, None

    if len(rows_list) >= 64 and workers > 1:
        if reportar:
            reportar(0, len(rows_list), "Comprobando archivos del catálogo…")
        por_idx = {}
        with closing(completar(_stat_par, enumerate(rows_list), workers=workers,
                               cancelar=cancelar, nombre="visionai-stat")) as done:
            for count, (_par, fut) in enumerate(done, 1):
                idx, item = fut.result()
                if item is None:
                    stats["unavailable"] += 1
                else:
                    por_idx[idx] = item
                if reportar and (count % 512 == 0 or count == len(rows_list)):
                    reportar(count, len(rows_list), "Comprobando archivos del catálogo…")
        files = [por_idx[i] for i in sorted(por_idx)]
    else:
        for row in rows_list:
            comprobar(cancelar)
            _idx, item = _stat_par((0, row))
            if item is None:
                stats["unavailable"] += 1
            else:
                files.append(item)
    by_id = {f.id: f for f in files}
    for row in _cached(cat, list(by_id)):
        comprobar(cancelar)
        f = by_id[row["file_id"]]
        if row["signature"] == f.sig and row["path"] == str(f.path):
            f.partial, f.full, f.visual = row["partial"], row["full"], row["visual"]

    def stage(buckets, name, label):
        candidates = [f for bucket in buckets for f in bucket]
        todo = [f for f in candidates if getattr(f, name) is None]
        if reportar and todo:  # E04: sin trabajo que medir no se emite (nada de 0/0 → 4 % falso)
            reportar(0, len(todo), label)
        from ..engines import rust_bridge
        if rust_bridge.rust_disponible() and fp.digest is fp._DIGEST_NATIVO and len(todo) >= 8:
            es_parcial = (name == "partial")
            paso = 64 if es_parcial else 16
            hecho = 0
            for i0 in range(0, len(todo), paso):
                comprobar(cancelar)
                lote = todo[i0:i0 + paso]
                jobs = [(str(f.path), f.size, f.mtime_ns) for f in lote]
                resultados = rust_bridge.fingerprint_batch(jobs, partial=es_parcial)
                for f, (huella, read) in zip(lote, resultados):
                    stats[name + "_files"] += 1
                    stats["read_bytes"] += int(read)
                    if huella is not None and f.unchanged():
                        setattr(f, name, huella)
                        f.dirty = True
                    else:
                        stats["unavailable"] += 1
                hecho += len(lote)
                if reportar:
                    reportar(hecho, len(todo), label)
        else:
            def calculate(f):
                return fp.digest(f.path, f.sig, partial=(name == "partial"), cancelar=cancelar)
            with closing(completar(calculate, todo, workers=workers, cancelar=cancelar)) as done:
                for count, (f, future) in enumerate(done, 1):
                    huella, read = future.result()
                    stats[name + "_files"] += 1
                    stats["read_bytes"] += read
                    if huella is not None:
                        setattr(f, name, huella)
                        f.dirty = True
                    else:
                        stats["unavailable"] += 1
                    if reportar and (count % 32 == 0 or count == len(todo)):
                        reportar(count, len(todo), label)
        comprobar(cancelar)
        _save(cat, todo)
        return [f for f in candidates if getattr(f, name) is not None]

    # Orden del trabajo, no del resultado: priorizar candidatos grandes.
    sizes = sorted(_buckets(files, lambda f: f.size), key=lambda b: -b[0].size)
    stats["candidates"] = sum(map(len, sizes))
    sampled = stage(sizes, "partial", "Comparando cabeceras y colas…")
    candidates = _buckets(sampled, lambda f: (f.size, f.partial))
    hashed = stage(candidates, "full", "Verificando copias byte a byte (SHA-256)…")
    comprobar(cancelar)
    if stats["candidates"]:
        stable = []
        for f in hashed:
            comprobar(cancelar)
            if f.unchanged():
                stable.append(f)
            else:
                stats["unavailable"] += 1
        hashed = stable
    exact = [[f.path for f in b] for b in _buckets(hashed, lambda f: (f.size, f.full))]
    return exact, stats, files


def _cargar_metadatos_dedup(cat, files) -> dict:
    """Metadatos (is_video, width, height, duration) para filtrado seguro (Fase 5.4)."""
    by_id = {f.id: str(f.path) for f in files}
    meta: dict = {}
    ids = list(by_id)
    for i in range(0, len(ids), 900):
        trozo = ids[i:i + 900]
        ph = ",".join("?" * len(trozo))
        for r in cat.con.execute(
                f"SELECT id, is_video, width, height, duration FROM files WHERE id IN ({ph})",
                trozo):
            meta[by_id[int(r["id"])]] = {
                "is_video": bool(r["is_video"]),
                "width": r["width"],
                "height": r["height"],
                "duration": r["duration"],
            }
    return meta


def catalog_groups_typed(cat, rows, *, workers=None, cancelar=None, reportar=None):
    """Separa estrictamente copias exactas (SHA-256) de similares visuales (Fase 5.4).

    Devuelve ``(grupos_tipados, stats, by_path)`` donde cada grupo es
    ``{"tipo": "exacto" | "similar", "paths": [Path, ...]}``.
    - Los grupos ``"exacto"`` contienen ÚNICAMENTE archivos idénticos byte a byte.
    - Los grupos ``"similar"`` comparan representantes de archivos distintos por
      pHash (<= 6), separación foto/vídeo, aspecto (<= 10 %) / duración (<= 2 s o <= 5 %),
      y confirmación por coseno DINOv2 (>= 0.95) o CLIP (>= 0.94). Sin embeddings
      en catálogo para los candidatos, exige pHash ultraestricto (<= 2) para no
      generar falsos positivos.
    """
    import time
    from ..engines import dedup

    start = time.perf_counter()
    exact, stats, files = exact_groups(cat, rows, workers=workers,
                                      cancelar=cancelar, reportar=reportar)
    by_path = {str(f.path): f for f in files}
    reps = {str(p): str(g[0]) for g in exact for p in g}
    cache = {p: f.visual for p, f in by_path.items() if f.visual and len(f.visual) == 8}
    for key, rep in reps.items():
        if key in cache and Path(key).suffix.lower() == Path(rep).suffix.lower():
            cache.setdefault(rep, cache[key])

    rutas = [f.path for f in files]
    # Solo los representantes únicos (1 por grupo exacto + archivos sin copia exacta)
    # necesitan decodificación perceptual y comparación visual entre sí.
    trabajo = [p for p in rutas if str(p) not in reps or reps[str(p)] == str(p)
               or p.suffix.lower() != Path(reps[str(p)]).suffix.lower()]
    stats.update(exact_groups=len(exact), visual_files=sum(str(p) not in cache for p in trabajo))
    if reportar and trabajo:  # E04: total jamás 0 con trabajo pendiente (y sin eventos vacíos)
        reportar(0, max(stats["visual_files"], 1), "Calculando huellas visuales…")
    hashes = dedup.calcular_hashes(
        trabajo, workers=stats["workers"], cache=cache, cancelar=cancelar, compactos=True,
        on_progress=(lambda n, total: reportar(n, total, "Calculando huellas visuales…"))
        if reportar else None)
    for key, rep in reps.items():
        if key not in hashes:
            hashes[key] = hashes.get(rep)
    for f in files:
        comprobar(cancelar)
        h = hashes.get(str(f.path))
        if h is not None and h != f.visual:
            if f.unchanged():
                f.visual = h
                f.dirty = True
            else:
                hashes[str(f.path)] = None
    _save(cat, files)

    if reportar and trabajo:  # E04: sin representantes que comparar no se emite (nada de 0/0)
        reportar(0, len(trabajo), "Comparando similares…")

    # Comparación visual solo entre representantes (para no duplicar los exactos)
    candidatos_vis = [p for p in rutas if str(p) not in reps or reps[str(p)] == str(p)]
    metadata = _cargar_metadatos_dedup(cat, files)

    # 1) Prefiltro pHash <= 6 + separación foto/vídeo + aspecto/duración
    cand_grupos = dedup.find_duplicates(
        candidatos_vis, embeddings=None, phash_threshold=6,
        cancelar=cancelar, hashes=hashes, metadata=metadata,
        on_progress=(lambda n, total: reportar(n, total, "Comparando similares…"))
        if reportar else None)

    # 2) Confirmación por coseno: DINOv2 (>= 0.95) -> CLIP (>= 0.94) -> pHash <= 2 si no hay embeddings
    # Precarga en lote de TODOS los embeddings de candidatos (2 consultas SQL en vez de 2 por grupo).
    all_cand_ids = sorted({by_path[str(p)].id for g in cand_grupos for p in g})
    all_dino = cat.embedding_lote(all_cand_ids, "dino") if all_cand_ids else {}
    # Aceleración GPU bajo demanda: si hay candidatos sin embedding DINOv2 y
    # existen pesos locales + GPU CUDA, se calculan por lotes en GPU y se
    # cachean en SQLite para confirmaciones rápidas y precisas.
    faltan_dino = [
        p for g in cand_grupos for p in g
        if by_path[str(p)].id not in all_dino and not metadata.get(str(p), {}).get("is_video")
    ]
    if faltan_dino:
        try:
            import torch
            from .. import config
            if torch.cuda.is_available() and config.find_model(config.DINOV2_ARCH):
                from ..engines.visual_embed import VisualEmbedder
                unicos = list(dict.fromkeys(faltan_dino))
                if reportar:
                    reportar(0, len(unicos), "Confirmando similares en GPU (DINOv2)…")
                ve = VisualEmbedder.load(device="cuda")
                try:
                    filas_guardar = []
                    for b0 in range(0, len(unicos), 32):
                        comprobar(cancelar)
                        lote = unicos[b0:b0 + 32]
                        try:
                            vecs = ve.embed_images(lote, batch_size=32)
                            for pp, vec in zip(lote, vecs):
                                fid_d = by_path[str(pp)].id
                                all_dino[fid_d] = vec
                                filas_guardar.append((fid_d, "dino", vec.astype("float32").tobytes()))
                        except Exception:
                            for pp in lote:
                                try:
                                    vec = ve.embed_media(pp)
                                    fid_d = by_path[str(pp)].id
                                    all_dino[fid_d] = vec
                                    filas_guardar.append((fid_d, "dino", vec.astype("float32").tobytes()))
                                except Exception:
                                    continue
                        if reportar:
                            reportar(min(b0 + 32, len(unicos)), len(unicos),
                                     "Confirmando similares en GPU (DINOv2)…")
                    if filas_guardar:
                        cat.store_embeddings_lote(filas_guardar)
                finally:
                    ve = None
                    torch.cuda.empty_cache()
        except Exception:
            pass
    # CLIP perezoso: solo pedir embeddings CLIP para grupos candidatos que no
    # alcancen 2 embeddings DINOv2 (evita leer blobs innecesarios de SQLite).
    ids_clip_nec = sorted({
        by_path[str(p)].id
        for g in cand_grupos
        if sum(1 for pp in g if by_path[str(pp)].id in all_dino) < 2
        for p in g
    })
    all_clip = cat.embedding_lote(ids_clip_nec, "clip") if ids_clip_nec else {}
    similares_validados: list[list[Path]] = []
    for g in cand_grupos:
        comprobar(cancelar)
        g_ids = [by_path[str(p)].id for p in g]
        dino = {fid: all_dino[fid] for fid in g_ids if fid in all_dino}
        if len(dino) >= 2:
            embs = {str(p): dino[by_path[str(p)].id] for p in g if by_path[str(p)].id in dino}
            base = embs.get(str(g[0]))
            if base is None:
                # elegir el primer miembro con embedding como base
                con_emb = [p for p in g if str(p) in embs]
                base = embs[str(con_emb[0])]
                keep = [p for p in con_emb if dedup._cos(embs.get(str(p)), base) >= 0.95]
            else:
                keep = [p for p in g if dedup._cos(embs.get(str(p)), base) >= 0.95]
        else:
            clip = {fid: all_clip[fid] for fid in g_ids if fid in all_clip}
            if len(clip) >= 2:
                embs = {str(p): clip[by_path[str(p)].id] for p in g if by_path[str(p)].id in clip}
                con_emb = [p for p in g if str(p) in embs]
                base = embs[str(con_emb[0])]
                keep = [p for p in con_emb if dedup._cos(embs.get(str(p)), base) >= 0.94]
            else:
                # Sin embeddings en el catálogo: exigir pHash casi idéntico (<= 2 bits)
                h0 = hashes.get(str(g[0]))
                if h0 is None:
                    keep = []
                else:
                    i0 = int.from_bytes(h0, "big")
                    keep = [
                        p for p in g
                        if hashes.get(str(p)) is not None
                        and dedup._hamming(int.from_bytes(hashes[str(p)], "big"), i0) <= 2
                    ]
        estables = [p for p in keep if by_path[str(p)].unchanged()]
        if len(estables) >= 2:
            similares_validados.append(estables)

    grupos_tipados: list[dict] = []
    for g in exact:
        estables = [p for p in g if by_path[str(p)].unchanged()]
        if len(estables) >= 2:
            grupos_tipados.append({"tipo": "exacto", "paths": estables})
    for g in similares_validados:
        grupos_tipados.append({"tipo": "similar", "paths": g})

    stats["similar_groups"] = len(similares_validados)
    stats["seconds"] = round(time.perf_counter() - start, 4)
    return grupos_tipados, stats, by_path


def folder_vs_others_groups(cat, origin_rows, other_rows, *, workers=None, cancelar=None, reportar=None):
    """Busca duplicados de `origin_rows` (carpeta protegida) dentro de `other_rows`
    (otras carpetas del catálogo) — optimizado para bibliotecas de 100k+ archivos.

    - Exactos (SHA-256): prefiltra `other_rows` por tamaño exacto coincidente con
      `origin_rows` antes de leer un solo byte de otras carpetas (descarta >99 %).
    - Similares (pHash + DINOv2/CLIP): indexa los pHash de la carpeta origen en 7
      bandas disjuntas y sonda las huellas visuales cacheadas de otras carpetas en
      O(N_origen + N_otras_cacheadas); si `other_rows` es pequeño (<=500) calcula
      también los pHash faltantes.
    - Cada grupo devuelto garantiza >=1 miembro en la carpeta origen y >=1 miembro
      en otra carpeta, listo para borrar solo las copias de otras carpetas.
    """
    import time
    from ..engines import dedup

    start = time.perf_counter()
    orig_list = list(origin_rows)
    other_list = list(other_rows)
    if not orig_list or not other_list:
        return [], {"exact_groups": 0, "similar_groups": 0, "seconds": 0.0}, {}

    origin_ids = {int(r["id"]) for r in orig_list}
    w = workers_duplicados(workers)

    # 1) Recolectar tamaños exactos de la carpeta origen (stat rápido solo para esta carpeta)
    if reportar:
        reportar(0, len(orig_list), "Analizando tamaños de la carpeta origen…")
    orig_sizes: set[int] = set()
    for r in orig_list:
        comprobar(cancelar)
        sz = r["size"] if "size" in r.keys() else None
        if sz is None:
            try:
                sz = Path(r["path"]).stat().st_size
            except OSError:
                continue
        orig_sizes.add(int(sz))

    # Filtrar `other_rows` a SOLO los archivos cuyo tamaño coincide con la carpeta origen
    other_size_match = []
    for r in other_list:
        sz = r["size"] if "size" in r.keys() else None
        if sz is None or int(sz) in orig_sizes:
            other_size_match.append(r)

    # 2) Exactos SHA-256 solo sobre origen + candidatos de mismo tamaño en otras carpetas
    exact_raw, stats, files_exact = exact_groups(
        cat, orig_list + other_size_match, workers=w, cancelar=cancelar, reportar=reportar
    )
    by_path = {str(f.path): f for f in files_exact}
    exact_cruzados: list[list[Path]] = []
    exact_pares: set[tuple[int, int]] = set()
    for g in exact_raw:
        estables = [p for p in g if by_path[str(p)].unchanged()]
        hay_orig = any(by_path[str(p)].id in origin_ids for p in estables)
        hay_otra = any(by_path[str(p)].id not in origin_ids for p in estables)
        if hay_orig and hay_otra:
            exact_cruzados.append(estables)
            g_ids = [by_path[str(p)].id for p in estables]
            for a in g_ids:
                for b in g_ids:
                    if a < b:
                        exact_pares.add((a, b))

    # 3) Similares visuales (pHash por bandas en origen vs huellas cacheadas en otras carpetas)
    similares_cruzados: list[list[Path]] = []
    orig_files = [f for f in files_exact if f.id in origin_ids]
    if orig_files:
        orig_cache = {str(f.path): f.visual for f in orig_files if f.visual and len(f.visual) == 8}
        if reportar:
            reportar(0, len(orig_files), "Calculando huellas visuales de la carpeta origen…")
        orig_hashes = dedup.calcular_hashes(
            [f.path for f in orig_files], workers=w, cache=orig_cache, cancelar=cancelar, compactos=True,
            # E03: reportar el cálculo de huellas (antes corría en silencio dentro de la fase).
            on_progress=(lambda n, t: reportar(n, t, "Calculando huellas visuales de la carpeta origen…"))
            if reportar else None)
        # Guardar huellas visuales nuevas de origen en SQLite
        for f in orig_files:
            h = orig_hashes.get(str(f.path))
            if h is not None and h != f.visual and f.unchanged():
                f.visual = h
                f.dirty = True
        _save(cat, orig_files)

        # Cargar huellas visuales ya cacheadas para `other_rows`
        other_by_id = {int(r["id"]): r for r in other_list}
        other_visual: dict[int, bytes] = {}
        cat.con.execute(_SCHEMA)
        for row_fp in cat.con.execute(
            "SELECT file_id, visual FROM duplicate_fingerprints WHERE visual IS NOT NULL"
        ):
            fid = int(row_fp["file_id"])
            v = row_fp["visual"]
            if fid in other_by_id and v and len(v) == 8:
                other_visual[fid] = v

        # Si el resto del catálogo es pequeño (<=500 archivos), calcular pHash faltantes
        if len(other_list) <= 500:
            faltan_other = [Path(r["path"]) for r in other_list if int(r["id"]) not in other_visual]
            if faltan_other:
                oh = dedup.calcular_hashes(
                    faltan_other, workers=w, cancelar=cancelar, compactos=True,
                    on_progress=(lambda n, t: reportar(n, t, "Calculando huellas de otras carpetas…"))
                    if reportar else None)
                path_to_id = {str(Path(r["path"])): int(r["id"]) for r in other_list}
                for p_str, hv in oh.items():
                    if hv and len(hv) == 8 and p_str in path_to_id:
                        other_visual[path_to_id[p_str]] = hv

        # Indexar los pHash de la carpeta origen en 7 bandas disjuntas (principio del palomar, d<=6)
        orig_ints: list[tuple[int, Path, int, dict]] = []
        orig_row_map = {int(r["id"]): r for r in orig_list}
        for f in orig_files:
            hv = orig_hashes.get(str(f.path))
            if hv and len(hv) == 8:
                r = orig_row_map.get(f.id)
                meta_o = {
                    "is_video": bool(r["is_video"]) if r else False,
                    "width": r["width"] if r else None,
                    "height": r["height"] if r else None,
                    "duration": r["duration"] if r else None,
                }
                orig_ints.append((f.id, f.path, int.from_bytes(hv, "big"), meta_o))

        if orig_ints and other_visual:
            shifts = (0, 10, 19, 28, 37, 46, 55)
            masks = (0x3FF, 0x1FF, 0x1FF, 0x1FF, 0x1FF, 0x1FF, 0x1FF)
            bandas: list[dict[int, list[int]]] = [defaultdict(list) for _ in range(7)]
            for o_idx, (_oid, _op, oh_int, _om) in enumerate(orig_ints):
                for b in range(7):
                    bandas[b][(oh_int >> shifts[b]) & masks[b]].append(o_idx)

            # Probar cada huella cacheada de otras carpetas contra las 7 bandas (O(1) por archivo)
            cand_por_orig: dict[int, list[tuple[int, Path, int]]] = defaultdict(list)
            for other_id, hv in other_visual.items():
                comprobar(cancelar)
                h_int = int.from_bytes(hv, "big")
                vistos_o: set[int] = set()
                r_oth = other_by_id[other_id]
                oth_vid = bool(r_oth["is_video"])
                for b in range(7):
                    hits = bandas[b].get((h_int >> shifts[b]) & masks[b])
                    if not hits:
                        continue
                    for o_idx in hits:
                        if o_idx in vistos_o:
                            continue
                        vistos_o.add(o_idx)
                        oid, _op, oh_int, om = orig_ints[o_idx]
                        if om["is_video"] != oth_vid:
                            continue
                        lo_id, hi_id = (oid, other_id) if oid < other_id else (other_id, oid)
                        if (lo_id, hi_id) in exact_pares:
                            continue
                        d = (oh_int ^ h_int).bit_count()
                        if d > 6:
                            continue
                        if oth_vid:
                            if not dedup._compatible_duracion(r_oth["duration"], om["duration"]):
                                continue
                        else:
                            if not dedup._compatible_aspecto((r_oth["width"], r_oth["height"]), (om["width"], om["height"])):
                                continue
                        cand_por_orig[o_idx].append((other_id, Path(r_oth["path"]), d))

            # Confirmación por coseno DINOv2 (>=0.95) -> CLIP (>=0.94) -> pHash<=2
            if cand_por_orig:
                all_c_ids = sorted(
                    {orig_ints[o_idx][0] for o_idx in cand_por_orig}
                    | {oid2 for lst in cand_por_orig.values() for oid2, _, _ in lst}
                )
                all_dino = cat.embedding_lote(all_c_ids, "dino")
                # Calcular DINOv2 en GPU bajo demanda para candidatos fotos que falten
                id_a_path = {orig_ints[o_idx][0]: orig_ints[o_idx][1] for o_idx in cand_por_orig}
                id_a_vid = {orig_ints[o_idx][0]: orig_ints[o_idx][3]["is_video"] for o_idx in cand_por_orig}
                for lst in cand_por_orig.values():
                    for oid2, pp2, _ in lst:
                        id_a_path[oid2] = pp2
                        id_a_vid[oid2] = bool(other_by_id[oid2]["is_video"])
                faltan_d = [fid for fid in all_c_ids if fid not in all_dino and not id_a_vid.get(fid)]
                if faltan_d:
                    try:
                        import torch
                        from .. import config
                        if torch.cuda.is_available() and config.find_model(config.DINOV2_ARCH):
                            from ..engines.visual_embed import VisualEmbedder
                            ve = VisualEmbedder.load(device="cuda")
                            try:
                                guardar_d = []
                                for b0 in range(0, len(faltan_d), 32):
                                    comprobar(cancelar)
                                    sub = faltan_d[b0:b0 + 32]
                                    rutas_sub = [id_a_path[x] for x in sub]
                                    try:
                                        vecs = ve.embed_images(rutas_sub, batch_size=32)
                                        for fid_d, vec in zip(sub, vecs):
                                            all_dino[fid_d] = vec
                                            guardar_d.append((fid_d, "dino", vec.astype("float32").tobytes()))
                                    except Exception:
                                        continue
                                if guardar_d:
                                    cat.store_embeddings_lote(guardar_d)
                            finally:
                                ve = None
                                torch.cuda.empty_cache()
                    except Exception:
                        pass
                ids_clip_nec = sorted(
                    {fid for fid in all_c_ids if fid not in all_dino}
                )
                all_clip = cat.embedding_lote(ids_clip_nec, "clip") if ids_clip_nec else {}

                for o_idx, cands in cand_por_orig.items():
                    oid, opath, _oh, _om = orig_ints[o_idx]
                    validos: list[Path] = [opath]
                    for other_id, other_path, dist in cands:
                        e1 = all_dino.get(oid)
                        e2 = all_dino.get(other_id)
                        if e1 is not None and e2 is not None:
                            ok = dedup._cos(e1, e2) >= 0.95
                        else:
                            c1 = all_clip.get(oid)
                            c2 = all_clip.get(other_id)
                            if c1 is not None and c2 is not None:
                                ok = dedup._cos(c1, c2) >= 0.94
                            else:
                                ok = dist <= 2
                        if ok and other_path.is_file():
                            validos.append(other_path)
                            if str(other_path) not in by_path:
                                try:
                                    st_o = other_path.stat()
                                    by_path[str(other_path)] = _File(
                                        other_id, other_path, st_o.st_size, fp.signature(st_o)
                                    )
                                except OSError:
                                    validos.pop()
                    if len(validos) >= 2:
                        similares_cruzados.append(validos)

    grupos_tipados: list[dict] = []
    for g in exact_cruzados:
        grupos_tipados.append({"tipo": "exacto", "paths": g})
    for g in similares_cruzados:
        grupos_tipados.append({"tipo": "similar", "paths": g})

    stats["exact_groups"] = len(exact_cruzados)
    stats["similar_groups"] = len(similares_cruzados)
    stats["seconds"] = round(time.perf_counter() - start, 4)
    return grupos_tipados, stats, by_path


def catalog_groups(cat, rows, *, workers=None, cancelar=None, reportar=None):
    """Devuelve ``(grupos, stats, by_path)`` con copias exactas y similares separados (Fase 5.4)."""
    grupos_tipados, stats, by_path = catalog_groups_typed(
        cat, rows, workers=workers, cancelar=cancelar, reportar=reportar)
    return [g["paths"] for g in grupos_tipados], stats, by_path
