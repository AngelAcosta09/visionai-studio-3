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
            return idx, _File(int(row["id"]), path, st.st_size, fp.signature(st))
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
        if reportar:
            reportar(0, len(todo), label)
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
    if reportar:
        reportar(0, stats["visual_files"], "Calculando huellas visuales…")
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

    if reportar:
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
    all_clip = cat.embedding_lote(all_cand_ids, "clip") if all_cand_ids else {}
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


def catalog_groups(cat, rows, *, workers=None, cancelar=None, reportar=None):
    """Devuelve ``(grupos, stats, by_path)`` con copias exactas y similares separados (Fase 5.4)."""
    grupos_tipados, stats, by_path = catalog_groups_typed(
        cat, rows, workers=workers, cancelar=cancelar, reportar=reportar)
    return [g["paths"] for g in grupos_tipados], stats, by_path
