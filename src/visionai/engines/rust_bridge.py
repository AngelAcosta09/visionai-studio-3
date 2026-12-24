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


def _norm_folder_py(p: str) -> str:
    s = os.path.normpath(str(p))
    return os.path.normcase(s.rstrip("\\/") or s)


def _en_excluida_py(ruta: str, excl_norm: list[str]) -> bool:
    if not excl_norm:
        return False
    r = _norm_folder_py(ruta)
    for ex in excl_norm:
        if r == ex or r.startswith(ex + os.sep):
            return True
    return False


def _probe_image_dims_one_python(path: str | Path) -> tuple[int | None, int | None]:
    p = Path(path)
    ext = p.suffix.lower()
    if ext in _VIDEO_EXTS:
        return None, None
    try:
        from PIL import Image
        with Image.open(p) as im:
            w, h = im.size
            if ext in {".jpg", ".jpeg", ".tif", ".tiff", ".webp"}:
                try:
                    orient = im.getexif().get(274)
                except Exception:
                    orient = None
                if orient in {5, 6, 7, 8}:
                    w, h = h, w
            return int(w), int(h)
    except Exception:
        return None, None


def probe_image_dims_batch(paths) -> list[tuple[int | None, int | None]]:
    """Lee `(ancho, alto)` solo desde cabeceras con giro EXIF (paralelo en Rust)."""
    lista = [str(p) for p in paths]
    if not lista:
        return []
    if _rs is not None and hasattr(_rs, "probe_image_dims_batch"):
        return list(_rs.probe_image_dims_batch(lista))
    return [_probe_image_dims_one_python(p) for p in lista]


def scan_media_filtered(
    root: str | Path,
    exts,
    *,
    excluded_dirs=(),
    ignore_names=(),
    probe_dims: bool = False,
) -> list[tuple[str, int, float, bool, int | None, int | None]]:
    """Escaneo paralelo con poda de carpetas excluidas/ignoradas y dimensiones opcionales."""
    ext_list = [str(e) for e in exts]
    excl_list = [str(e) for e in excluded_dirs if str(e or "").strip()]
    ign_list = [str(n) for n in ignore_names if str(n or "").strip()]
    if _rs is not None and hasattr(_rs, "scan_media_filtered"):
        return list(_rs.scan_media_filtered(str(root), ext_list, excl_list, ign_list, bool(probe_dims)))

    permitidas = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in ext_list}
    excl_norm = [_norm_folder_py(e) for e in excl_list]
    ign_set = {n.lower() for n in ign_list}
    out: list[tuple[str, int, float, bool, int | None, int | None]] = []
    if _en_excluida_py(str(root), excl_norm):
        return out
    pila = [str(root)]
    while pila:
        actual = pila.pop()
        if _en_excluida_py(actual, excl_norm):
            continue
        try:
            with os.scandir(actual) as it:
                for ent in it:
                    nom = ent.name
                    if nom.lower() in ign_set or nom.startswith(".ckpt_"):
                        continue
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            if not _en_excluida_py(ent.path, excl_norm):
                                pila.append(ent.path)
                        elif ent.is_file(follow_symlinks=False):
                            ext = os.path.splitext(nom)[1].lower()
                            if permitidas and ext not in permitidas:
                                continue
                            st = ent.stat(follow_symlinks=False)
                            is_v = ext in _VIDEO_EXTS
                            w, h = (None, None)
                            if probe_dims and not is_v:
                                w, h = _probe_image_dims_one_python(ent.path)
                            out.append((ent.path, int(st.st_size), float(st.st_mtime), is_v, w, h))
                    except OSError:
                        continue
        except OSError:
            continue
    out.sort(key=lambda t: t[0])
    return out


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


def _fingerprint_one_python(path: str, expected_size: int, expected_mtime_ns: int, partial: bool) -> tuple[str | None, int]:
    sample = 64 << 10
    block = 512 << 10
    read = 0
    try:
        with open(path, "rb", buffering=0) as f:
            st = os.fstat(f.fileno())
            if st.st_size != expected_size or st.st_mtime_ns != expected_mtime_ns:
                return None, 0
            h = hashlib.sha256()
            if partial:
                head = f.read(sample)
                h.update(head)
                read += len(head)
                if expected_size > sample:
                    f.seek(max(sample, expected_size - sample))
                    tail = f.read(sample)
                    h.update(tail)
                    read += len(tail)
            else:
                buf = memoryview(bytearray(block))
                while True:
                    n = f.readinto(buf)
                    if not n:
                        break
                    read += n
                    h.update(buf[:n])
                if read != expected_size:
                    return None, read
            st2 = os.fstat(f.fileno())
            if st2.st_size != expected_size or st2.st_mtime_ns != expected_mtime_ns:
                return None, read
        st3 = os.stat(path)
        if st3.st_size != expected_size or st3.st_mtime_ns != expected_mtime_ns:
            return None, read
        return h.hexdigest(), read
    except OSError:
        return None, read


def fingerprint_batch(jobs, *, partial: bool = True) -> list[tuple[str | None, int]]:
    """Huella parcial (64 KB inicio+fin) o completa (SHA-256) en lote paralelo."""
    norm = [(str(p), int(sz), int(mt_ns)) for p, sz, mt_ns in jobs]
    if not norm:
        return []
    if _rs is not None and hasattr(_rs, "fingerprint_batch"):
        return list(_rs.fingerprint_batch(norm, bool(partial)))
    return [_fingerprint_one_python(p, sz, mt_ns, partial) for p, sz, mt_ns in norm]


def thumb_bytes_fast(src: str | Path, max_side: int = 320, quality: int = 78) -> bytes | None:
    """Miniatura JPEG en memoria acelerada en Rust (`zune-jpeg` + `fast_image_resize`).

    Devuelve `None` si Rust no está compilado o el formato requiere fallback
    (vídeos, RAW/HEIC, etc.).
    """
    if _rs is not None and hasattr(_rs, "thumb_bytes_fast"):
        raw = _rs.thumb_bytes_fast(str(src), int(max_side), int(quality))
        return bytes(raw) if raw is not None else None
    return None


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

_POP16_LUT: np.ndarray | None = None


def _pop16_lut() -> np.ndarray:
    global _POP16_LUT
    if _POP16_LUT is None:
        _POP16_LUT = np.array([i.bit_count() for i in range(65536)], dtype=np.uint8)
    return _POP16_LUT


def _emitir_cruce(
    out: list[tuple[int, int, int]],
    g_a: list[tuple[int, int]],
    g_b: list[tuple[int, int]],
    dist: int,
) -> None:
    for idx_a, id_a in g_a:
        for idx_b, id_b in g_b:
            if idx_a < idx_b:
                out.append((id_a, id_b, dist))
            else:
                out.append((id_b, id_a, dist))


def _find_phash_pairs_python(items: list[tuple[int, int]], max_dist: int) -> list[tuple[int, int, int]]:
    """Búsqueda exacta de pares por distancia de Hamming (R01).

    Sustituye el doble bucle O(N²) en Python puro por:
    1) Agrupación previa de hashes idénticos (emite d=0 al instante);
    2) Partición de 64 bits en (max_dist + 1) bandas disjuntas (principio del
       palomar, 100 % exacto sin falsos negativos) para 1 <= max_dist <= 7;
    3) Bloques vectorizados NumPy XOR + tabla popcount de 16 bits para
       umbrales altos (max_dist >= 8) en conjuntos grandes.
    Mantiene paridad exacta con el algoritmo de referencia y con Rust.
    """
    n = len(items)
    if n < 2 or max_dist < 0:
        return []
    out: list[tuple[int, int, int]] = []

    # 1) Agrupar hashes idénticos primero (O(N))
    por_hash: dict[int, list[tuple[int, int]]] = {}
    todos_u64 = True
    for idx, (fid, h) in enumerate(items):
        hi = int(h)
        if hi < 0 or hi >= (1 << 64):
            todos_u64 = False
        g = por_hash.get(hi)
        if g is None:
            por_hash[hi] = [(idx, int(fid))]
        else:
            g.append((idx, int(fid)))

    for g in por_hash.values():
        m = len(g)
        if m >= 2:
            for i in range(m):
                id_a = g[i][1]
                for j in range(i + 1, m):
                    out.append((id_a, g[j][1], 0))

    if max_dist == 0 or len(por_hash) < 2:
        out.sort(key=lambda t: (t[0], t[1]))
        return out

    unicos = list(por_hash.items())
    u_len = len(unicos)

    # Fallback simple para conjuntos diminutos o hashes fuera de 64 bits
    if not todos_u64 or u_len < 64:
        for i in range(u_len):
            h_a, g_a = unicos[i]
            for j in range(i + 1, u_len):
                h_b, g_b = unicos[j]
                d = (h_a ^ h_b).bit_count()
                if d <= max_dist:
                    _emitir_cruce(out, g_a, g_b, d)
        out.sort(key=lambda t: (t[0], t[1]))
        return out

    hs = [u[0] for u in unicos]
    grupos = [u[1] for u in unicos]

    # 2) Principio del palomar por bandas disjuntas (exacto para 1 <= max_dist <= 7)
    if max_dist <= 7:
        n_bandas = max_dist + 1
        base_w = 64 // n_bandas
        extra = 64 % n_bandas
        shifts: list[int] = []
        masks: list[int] = []
        pos = 0
        for b in range(n_bandas):
            w = base_w + (1 if b < extra else 0)
            shifts.append(pos)
            masks.append((1 << w) - 1)
            pos += w

        for b in range(n_bandas):
            sh = shifts[b]
            mk = masks[b]
            cubos: dict[int, list[int]] = {}
            for u_idx, hv in enumerate(hs):
                clave = (hv >> sh) & mk
                c = cubos.get(clave)
                if c is None:
                    cubos[clave] = [u_idx]
                else:
                    c.append(u_idx)
            for c in cubos.values():
                lc = len(c)
                if lc < 2:
                    continue
                for i in range(lc):
                    u = c[i]
                    hu = hs[u]
                    for j in range(i + 1, lc):
                        v = c[j]
                        xor = hu ^ hs[v]
                        d = xor.bit_count()
                        if d <= max_dist:
                            # Deduplicación sin tabla: solo emitir en la primera banda coincidente
                            duplicado = False
                            for k in range(b):
                                if ((xor >> shifts[k]) & masks[k]) == 0:
                                    duplicado = True
                                    break
                            if not duplicado:
                                _emitir_cruce(out, grupos[u], grupos[v], d)
        out.sort(key=lambda t: (t[0], t[1]))
        return out

    # 3) Umbrales altos (max_dist >= 8): bloques vectorizados NumPy + popcount LUT 16-bit
    arr = np.array(hs, dtype=np.uint64)
    lut = _pop16_lut()
    bloque = 256
    mask16 = np.uint64(0xFFFF)
    for start in range(0, u_len, bloque):
        end = min(start + bloque, u_len)
        a_blk = arr[start:end, None]
        b_slice = arr[start + 1:]
        if b_slice.size == 0:
            continue
        x = a_blk ^ b_slice[None, :]
        dist = (
            lut[(x & mask16).astype(np.uint16)].astype(np.uint8)
            + lut[((x >> np.uint64(16)) & mask16).astype(np.uint16)]
            + lut[((x >> np.uint64(32)) & mask16).astype(np.uint16)]
            + lut[((x >> np.uint64(48)) & mask16).astype(np.uint16)]
        )
        filas_hit, cols_hit = np.nonzero(dist <= max_dist)
        for fi, ci in zip(filas_hit.tolist(), cols_hit.tolist()):
            u = start + fi
            v = start + 1 + ci
            if v > u:
                _emitir_cruce(out, grupos[u], grupos[v], int(dist[fi, ci]))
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
            con_emb.append(int(fid))
            vecs.append(arr)
        if len(con_emb) <= 2 or not dim_ref:
            return con_emb + sin_emb
        if hasattr(_rs, "order_by_similarity_bytes"):
            buf = np.ascontiguousarray(np.stack(vecs, axis=0), dtype="<f4").tobytes()
            ordenados = list(_rs.order_by_similarity_bytes(con_emb, buf, dim_ref))
        else:
            flat = np.concatenate(vecs).tolist()
            ordenados = list(_rs.order_by_similarity(con_emb, flat, dim_ref))
        return ordenados + sin_emb
    return order_by_similarity_python(ids, embeddings)
