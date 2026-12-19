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
    files = []
    stats = dict(candidates=0, partial_files=0, full_files=0, read_bytes=0,
                 unavailable=0, workers=workers)
    for row in rows:
        comprobar(cancelar)
        path = Path(row["path"])
        try:
            st = path.stat()
            if not S_ISREG(st.st_mode):
                stats["unavailable"] += 1
                continue
        except OSError:
            stats["unavailable"] += 1
            continue
        files.append(_File(int(row["id"]), path, st.st_size, fp.signature(st)))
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


def catalog_groups(cat, rows, *, workers=None, cancelar=None, reportar=None):
    """Coteja copias exactas y luego similares, sin perder los grupos visuales."""
    import time
    from ..engines import dedup

    start = time.perf_counter()
    exact, stats, files = exact_groups(cat, rows, workers=workers,
                                      cancelar=cancelar, reportar=reportar)
    by_path = {str(f.path): f for f in files}
    reps = {str(p): str(g[0]) for g in exact for p in g}
    # Conservar el orden de entrada del BK-tree. Reusar el pHash de un archivo
    # exacto evita otro decode pero conserva el comportamiento perceptual.
    cache = {p: f.visual for p, f in by_path.items() if f.visual and len(f.visual) == 8}
    for key, rep in reps.items():
        # Un contenedor con otra extensión puede entrar en otra ruta de decode.
        if key in cache and Path(key).suffix.lower() == Path(rep).suffix.lower():
            cache.setdefault(rep, cache[key])
    rutas = [f.path for f in files]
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
        reportar(0, len(rutas), "Comparando similares…")

    def embeddings(paths):
        ids = {by_path[str(p)].id: str(p) for p in paths}
        return {ids[k]: v for k, v in cat.embedding_lote(list(ids), "clip").items()}

    visual = dedup.find_duplicates(
        rutas, embeddings=embeddings, cancelar=cancelar, hashes=hashes,
        on_progress=(lambda n, total: reportar(n, total, "Comparando similares…"))
        if reportar else None)
    # Si un grupo exacto cruza grupos perceptuales, unir sólo esos grupos.
    # La identidad binaria no depende del embedding ni de poder decodificar.
    parent = {}
    def root(path):
        while path in parent and parent[path] != path:
            parent[path] = parent.get(parent[path], parent[path])
            path = parent[path]
        return path
    for group in visual + exact:
        comprobar(cancelar)
        base = root(group[0])
        parent.setdefault(base, base)
        for path in group[1:]:
            parent[root(path)] = base
    groups = defaultdict(list)
    for path in rutas:
        comprobar(cancelar)
        if path in parent and by_path[str(path)].unchanged():
            groups[root(path)].append(path)
    stats["seconds"] = round(time.perf_counter() - start, 4)
    return [g for g in groups.values() if len(g) >= 2], stats, by_path
