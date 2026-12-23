"""Puente híbrido Python <-> Rust con fallback transparente (Fase 6).

Invariantes:
- `engines/` nunca importa `core/`, `gui/` ni `gui_web/`.
- Si `visionai_rust` no está compilado (`ImportError`), todas las funciones
  caen automáticamente a su implementación equivalente en Python puro sin
  romper ninguna funcionalidad ni ningún test.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np

try:
    import visionai_rust as _rs  # type: ignore[import-not-found]
except ImportError:
    _rs = None

_VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
_SHA_BUF = 128 * 1024


def rust_disponible() -> bool:
    """True si la extensión compilada `visionai_rust` está cargada."""
    return _rs is not None


# --- 6.1: escaneo rápido + SHA-256 en lote -----------------------------------

def _scan_media_python(root: str | Path, exts: set[str]) -> list[tuple[str, int, float, bool]]:
    permitidas = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in exts}
    out: list[tuple[str, int, float, bool]] = []
    pila = [str(root)]
    while pila:
        actual = pila.pop()
        try:
            with os.scandir(actual) as it:
                for ent in it:
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            pila.append(ent.path)
                        elif ent.is_file(follow_symlinks=False):
                            ext = os.path.splitext(ent.name)[1].lower()
                            if permitidas and ext not in permitidas:
                                continue
                            st = ent.stat(follow_symlinks=False)
                            out.append((ent.path, int(st.st_size), float(st.st_mtime), ext in _VIDEO_EXTS))
                    except OSError:
                        continue
        except OSError:
            continue
    out.sort(key=lambda t: t[0])
    return out


def scan_media_fast(root: str | Path, exts) -> list[tuple[str, int, float, bool]]:
    """Escanea recursivamente `root` devolviendo `[(ruta, size, mtime, is_video), ...]`."""
    ext_list = [str(e) for e in exts]
    if _rs is not None:
        return list(_rs.scan_media_fast(str(root), ext_list))
    return _scan_media_python(root, set(ext_list))


def _sha256_one_python(path: str | Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                bloque = fh.read(_SHA_BUF)
                if not bloque:
                    break
                h.update(bloque)
        return h.hexdigest()
    except OSError:
        return None


def sha256_batch(paths) -> list[str | None]:
    """SHA-256 en lote (paralelo en Rust con rayon; secuencial 128 KB en Python)."""
    lista = [str(p) for p in paths]
    if not lista:
        return []
    if _rs is not None:
        return list(_rs.sha256_batch(lista))
    return [_sha256_one_python(p) for p in lista]


# --- 6.2: miniaturas JPEG + pHash en lote ------------------------------------

def _thumb_one_python(src: str, dst: str, max_side: int, quality: int) -> str:
    from PIL import Image, ImageOps

    p_src = Path(src)
    if p_src.suffix.lower() in _VIDEO_EXTS:
        return "unsupported"
    try:
        with Image.open(p_src) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((int(max_side), int(max_side)), Image.Resampling.LANCZOS)
            p_dst = Path(dst)
            p_dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = p_dst.with_suffix(".jpg.tmp")
            im.save(tmp, format="JPEG", quality=int(quality), optimize=True)
            os.replace(tmp, p_dst)
            return "ok"
    except Exception:
        return "error"


def generate_thumbs_batch(jobs) -> list[str]:
    """Genera miniaturas JPEG `[(src, dst, max_side, quality), ...]`.

    Devuelve lista de estados (`"ok"`, `"unsupported"`, `"error"`). Si Rust
    devuelve `"unsupported"` para un formato que Pillow sí soporta, intenta
    el fallback Python automáticamente.
    """
    norm = [(str(s), str(d), int(ms), int(q)) for s, d, ms, q in jobs]
    if not norm:
        return []
    if _rs is not None:
        res = list(_rs.generate_thumbs_batch(norm))
        for i, estado in enumerate(res):
            if estado == "unsupported":
                s, d, ms, q = norm[i]
                if Path(s).suffix.lower() not in _VIDEO_EXTS:
                    res[i] = _thumb_one_python(s, d, ms, q)
        return res
    return [_thumb_one_python(s, d, ms, q) for s, d, ms, q in norm]


def _phash_one_python(path: str) -> int | None:
    from . import dedup

    try:
        h = dedup.phash(path)
        return int.from_bytes(dedup.phash_a_blob(h), "big")
    except Exception:
        return None


def phash_batch(paths) -> list[int | None]:
    """Calcula pHash 64-bit en lote; los formatos no soportados caen a Python."""
    lista = [str(p) for p in paths]
    if not lista:
        return []
    if _rs is not None:
        res = list(_rs.phash_batch(lista))
        for i, val in enumerate(res):
            if val is None:
                res[i] = _phash_one_python(lista[i])
        return res
    return [_phash_one_python(p) for p in lista]


# --- 6.3: pares pHash (POPCNT) + orden por similitud -------------------------

def _find_phash_pairs_python(items: list[tuple[int, int]], max_dist: int) -> list[tuple[int, int, int]]:
    out: list[tuple[int, int, int]] = []
    n = len(items)
    for i in range(n):
        id_a, h_a = items[i]
        for j in range(i + 1, n):
            id_b, h_b = items[j]
            d = (int(h_a) ^ int(h_b)).bit_count()
            if d <= max_dist:
                out.append((int(id_a), int(id_b), int(d)))
    out.sort(key=lambda t: (t[0], t[1]))
    return out


def find_phash_pairs(items, max_dist: int = 6) -> list[tuple[int, int, int]]:
    """Devuelve `[(id_a, id_b, hamming), ...]` para todos los pares con distancia <= max_dist."""
    norm = [(int(i), int(h)) for i, h in items]
    if len(norm) < 2:
        return []
    if _rs is not None:
        return list(_rs.find_phash_pairs(norm, int(max_dist)))
    return _find_phash_pairs_python(norm, int(max_dist))


def order_by_similarity_python(ids: list[int], embeddings: dict[int, np.ndarray]) -> list[int]:
    """Ordenación determinista en Python puro por vecino más cercano en coseno."""
    if len(ids) <= 2 or not embeddings:
        return list(ids)

    con_emb: list[int] = []
    sin_emb: list[int] = []
    vecs: list[np.ndarray] = []
    dim_ref: int | None = None

    for fid in ids:
        v = embeddings.get(fid)
        if v is None:
            sin_emb.append(fid)
            continue
        arr = np.asarray(v, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            sin_emb.append(fid)
            continue
        if dim_ref is None:
            dim_ref = int(arr.size)
        elif arr.size != dim_ref:
            sin_emb.append(fid)
            continue
        norm = float(np.linalg.norm(arr))
        if norm <= 1e-12 or not np.isfinite(norm):
            sin_emb.append(fid)
            continue
        con_emb.append(fid)
        vecs.append(arr / norm)

    n = len(con_emb)
    if n <= 2:
        return con_emb + sin_emb

    mat = np.stack(vecs, axis=0)
    usados = np.zeros(n, dtype=bool)
    orden: list[int] = [con_emb[0]]
    actual = 0
    usados[0] = True

    for _ in range(n - 1):
        sims = mat @ mat[actual]
        sims[usados] = -2.0
        siguiente = int(np.argmax(sims))
        usados[siguiente] = True
        orden.append(con_emb[siguiente])
        actual = siguiente

    return orden + sin_emb


def order_by_similarity(ids: list[int], embeddings: dict[int, np.ndarray]) -> list[int]:
    """Ordena `ids` por similitud visual (Rust si disponible, fallback Python)."""
    if len(ids) <= 2 or not embeddings:
        return list(ids)
    if _rs is not None:
        con_emb: list[int] = []
        sin_emb: list[int] = []
        dim_ref: int | None = None
        flat: list[float] = []
        for fid in ids:
            v = embeddings.get(fid)
            if v is None:
                sin_emb.append(fid)
                continue
            arr = np.asarray(v, dtype=np.float32).reshape(-1)
            if arr.size == 0:
                sin_emb.append(fid)
                continue
            if dim_ref is None:
                dim_ref = int(arr.size)
            elif arr.size != dim_ref:
                sin_emb.append(fid)
                continue
            con_emb.append(int(fid))
            flat.extend(arr.tolist())
        if len(con_emb) <= 2 or not dim_ref:
            return con_emb + sin_emb
        ordenados = list(_rs.order_by_similarity(con_emb, flat, dim_ref))
        return ordenados + sin_emb
    return order_by_similarity_python(ids, embeddings)
