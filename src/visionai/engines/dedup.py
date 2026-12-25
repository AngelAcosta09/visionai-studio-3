"""Dedup en dos etapas (DEC-2, DD-4, T13): prefiltro phash (imagehash) y
confirmación por coseno de embeddings. Agrupa casi-idénticos; la elección del
mejor (por calidad) la hace el pipeline con `quality`.

BK-tree sobre distancias Hamming para escalar el prefiltro (NFR-1, ≥10k archivos).
`engines/` no depende de `core/` ni `gui/`.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path

from .work_queue import Cancelada, comprobar, completar, workers_duplicados

import imagehash
import numpy as np

from .faces import load_image_oriented

# extensiones de vídeo del pipeline (mismo criterio que classify.VIDEO_EXTS;
# se duplica aquí para no arrastrar torch —pesado— al importar engines.dedup)
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


def _phash_video(ruta) -> imagehash.ImageHash:
    """phash de un vídeo: «hoja de contactos» de fotogramas muestreados (3×3).

    PIL no decodifica contenedores de vídeo, así que se muestrean hasta 9
    fotogramas repartidos en la duración con OpenCV (ya dependencia del
    backend), se montan en una hoja de 192×192 y se le aplica el phash de
    siempre. Copias del mismo vídeo (aun re-codificadas) dan hojas parecidas
    → Hamming pequeño; vídeos distintos, hojas muy diferentes. El resultado
    se cachea en el catálogo como cualquier otro phash (kind='phash').
    """
    import cv2  # diferido: solo se usa con vídeos
    from PIL import Image
    # Limitar hilos internos del códec por worker para no saturar la CPU.
    opts = [cv2.CAP_PROP_N_THREADS, 2] if hasattr(cv2, "CAP_PROP_N_THREADS") else []
    cap = cv2.VideoCapture(str(ruta), cv2.CAP_FFMPEG, opts) if opts else cv2.VideoCapture(str(ruta))
    if not cap.isOpened():
        cap.release()
        cap = cv2.VideoCapture(str(ruta))
    try:
        if not cap.isOpened():
            raise ValueError("vídeo ilegible")
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        m = min(9, n) if n > 0 else 1
        idxs = [int(n * k / m) for k in range(m)] if m > 1 else [0]
        tiles = []
        for i in idxs:
            if i:
                cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            frame = cv2.resize(frame, (64, 64), interpolation=cv2.INTER_AREA)
            tiles.append(Image.fromarray(frame[:, :, ::-1]))  # BGR -> RGB
        if not tiles:
            raise ValueError("sin fotogramas legibles")
        while len(tiles) < 9:  # vídeos muy cortos: completar con negro
            tiles.append(Image.new("RGB", (64, 64), (10, 10, 10)))
        sheet = Image.new("RGB", (192, 192))
        for k, t in enumerate(tiles[:9]):
            sheet.paste(t, ((k % 3) * 64, (k // 3) * 64))
        return imagehash.phash(sheet)
    finally:
        cap.release()


def phash(ruta) -> imagehash.ImageHash:
    """phash de un archivo: foto (con orientación EXIF) u hoja de contactos
    de fotogramas si es vídeo — así vídeos y fotos comparten el BK-tree."""
    p = Path(ruta)
    ext = p.suffix.lower()
    if ext in VIDEO_EXTS:
        return _phash_video(p)
    if ext in (".jpg", ".jpeg"):
        from PIL import Image, ImageOps
        with Image.open(p) as im:
            # Decodificación DCT reducida de libjpeg (5-8x más rápida en fotos
            # de alta resolución; conserva EXIF y el phash 8x8 es equivalente).
            im.draft("RGB", (128, 128))
            im = ImageOps.exif_transpose(im)
            if im.mode != "RGB":
                im = im.convert("RGB")
            return imagehash.phash(im)
    return imagehash.phash(load_image_oriented(p))


def phash_a_blob(h: imagehash.ImageHash) -> bytes:
    """Serializa un phash a bytes empaquetados (64 bits -> 8 bytes) para el
    catálogo: el análisis de duplicados bajo demanda no recalcula lo ya hecho."""
    return np.packbits(np.asarray(h.hash).astype(np.uint8).ravel()).tobytes()


def phash_desde_blob(blob) -> imagehash.ImageHash:
    """Inverso de `phash_a_blob` (phash de hash_size=8, el valor por defecto)."""
    bits = np.unpackbits(np.frombuffer(bytes(blob), dtype=np.uint8))
    lado = int(round(len(bits) ** 0.5))
    return imagehash.ImageHash(bits.reshape(lado, lado).astype(bool))


def _hamming(a, b) -> int:
    return (a ^ b).bit_count()


class _BKNode:
    __slots__ = ("h", "gid", "children")

    def __init__(self, h, gid):
        self.h = h
        self.gid = gid
        self.children: dict[int, "_BKNode"] = {}


def _bk_add(root, h, gid):
    if root is None:
        return _BKNode(h, gid)
    node = root
    while True:
        d = _hamming(node.h, h)
        if d == 0 and node.gid == gid:
            return root
        child = node.children.get(d)
        if child is None:
            node.children[d] = _BKNode(h, gid)
            return root
        node = child


def _bk_find(root, h, t):
    """gid del primer vecino con Hamming <= t (consulta exacta por desigualdad triangular)."""
    if root is None:
        return None
    stack = [root]
    while stack:
        node = stack.pop()
        d = _hamming(node.h, h)
        if d <= t:
            return node.gid
        lo, hi = d - t, d + t
        for cd, child in node.children.items():
            if lo <= cd <= hi:
                stack.append(child)
    return None


def group_by_phash(paths, threshold: int = 6, *, on_progress=None, cancelar=None,
                   hashes: dict | None = None) -> list[list]:
    """Agrupa rutas cuyo phash dista <= `threshold` bits. Solo grupos con >=2 miembros.

    `hashes`: {str(ruta): ImageHash | bytes} precalculados (caché del catálogo) —
    los que falten se calculan aquí. Para conjuntos grandes (>=64 rutas) usa
    `rust_bridge.find_phash_pairs` (Rust o bandas por principio del palomar) +
    Union-Find, hasta 100× más rápido que el BK-tree en Python puro.
    """
    total = len(paths)
    if total < 2:
        if on_progress is not None:
            on_progress(total, total)
        return []

    # Camino rápido: pares exactos por bandas disjuntas / Rust + Union-Find
    if total >= 64:
        pares_hash: list[tuple[int, int]] = []
        validas: list = []
        for i, p in enumerate(paths):
            if cancelar is not None and cancelar():
                raise Cancelada()
            if on_progress is not None and i % 128 == 0:
                on_progress(i // 2, total)
            clave = str(p)
            if hashes is not None and clave in hashes:
                h = hashes[clave]
                if h is None:
                    continue
            else:
                try:
                    h = phash(p)
                except Exception:
                    continue
            hi = int.from_bytes(h if isinstance(h, bytes) else phash_a_blob(h), "big")
            idx = len(validas)
            validas.append(p)
            pares_hash.append((idx, hi))
        if len(validas) < 2:
            if on_progress is not None:
                on_progress(total, total)
            return []
        from . import rust_bridge
        aristas = rust_bridge.find_phash_pairs(pares_hash, int(threshold))
        if cancelar is not None and cancelar():
            raise Cancelada()
        padre = list(range(len(validas)))

        def _find(x: int) -> int:
            while padre[x] != x:
                padre[x] = padre[padre[x]]
                x = padre[x]
            return x

        for ia, ib, _d in aristas:
            ra, rb = _find(ia), _find(ib)
            if ra != rb:
                if ra < rb:
                    padre[rb] = ra
                else:
                    padre[ra] = rb

        grupos_uf: dict[int, list] = {}
        for idx, p in enumerate(validas):
            grupos_uf.setdefault(_find(idx), []).append(p)
        if on_progress is not None:
            on_progress(total, total)
        return [g for g in grupos_uf.values() if len(g) >= 2]

    root = None
    grupos: dict[int, list] = {}
    siguiente_gid = 0
    for i, p in enumerate(paths):
        if cancelar is not None and cancelar():
            raise Cancelada()
        if on_progress is not None and i % 32 == 0:
            on_progress(i, total)
        clave = str(p)
        if hashes is not None and clave in hashes:
            h = hashes[clave]
            if h is None:
                continue  # se intentó leer; no repetir fallos de decodificación
        else:
            try:
                h = phash(p)
            except Exception:
                continue
        h = int.from_bytes(h if isinstance(h, bytes) else phash_a_blob(h), "big")
        gid = _bk_find(root, h, threshold)
        if gid is None:
            gid = siguiente_gid
            siguiente_gid += 1
        grupos.setdefault(gid, []).append(p)
        root = _bk_add(root, h, gid)
    if on_progress is not None:
        on_progress(total, total)
    return [g for g in grupos.values() if len(g) >= 2]


def _cargar_gris_32(ruta: Path) -> np.ndarray:
    """Carga una foto en escala de grises 32x32 (EXIF + draft DCT en JPEG)."""
    from PIL import Image, ImageOps
    ext = ruta.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        with Image.open(ruta) as im:
            im.draft("RGB", (128, 128))
            im = ImageOps.exif_transpose(im).convert("L")
            im = im.resize((32, 32), Image.Resampling.LANCZOS)
            return np.asarray(im, dtype=np.float32)
    im = load_image_oriented(ruta).convert("L").resize((32, 32), Image.Resampling.LANCZOS)
    return np.asarray(im, dtype=np.float32)


_CUDA_DCT_MAT = None


def _phash_batch_cuda(lote_arr: list[np.ndarray], compactos: bool) -> list:
    """2D-DCT pHash por lotes en GPU CUDA (bit a bit equivalente a imagehash.phash)."""
    global _CUDA_DCT_MAT
    import torch
    if _CUDA_DCT_MAT is None:
        N = 32
        k = np.arange(N, dtype=np.float32)[:, None]
        n = np.arange(N, dtype=np.float32)[None, :]
        c_np = np.cos(np.pi * (2.0 * n + 1.0) * k / (2.0 * N)) * 2.0
        _CUDA_DCT_MAT = torch.from_numpy(c_np).to("cuda")
    C = _CUDA_DCT_MAT
    x = torch.from_numpy(np.stack(lote_arr, axis=0)).to("cuda", non_blocking=True)
    # DCT-2D separable: (B, 32, 32) -> (B, 8, 8)
    dct = torch.matmul(torch.matmul(C, x), C.T)
    low = dct[:, :8, :8].reshape(len(lote_arr), 64)
    # Mediana exacta (promedio de los dos centrales para 64 elementos, igual que np.median)
    orden, _ = torch.sort(low, dim=1)
    med = (orden[:, 31:32] + orden[:, 32:33]) * 0.5
    bits = (low > med).cpu().numpy()  # (B, 64) bool
    out = []
    for row_bits in bits:
        if compactos:
            out.append(np.packbits(row_bits.astype(np.uint8)).tobytes())
        else:
            out.append(imagehash.ImageHash(row_bits.reshape(8, 8)))
    return out


def _cuda_disponible() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def calcular_hashes(paths, *, workers: int = 1, on_progress=None, cancelar=None,
                    cache: dict | None = None, compactos=False) -> dict:
    """Reutiliza la caché; nunca deja decodificadores vivos al cancelar.

    En equipos con GPU CUDA disponible procesa las fotos por lotes en GPU
    (2D-DCT pHash acelerado por CUDA) con un pool moderado de lectura para
    evitar saturar al 100% la CPU; los vídeos usan decodificación hardware.
    """
    out = dict(cache or {})
    faltan = [Path(p) for p in paths if str(p) not in out]
    total = len(faltan)
    comprobar(cancelar)
    if not total:
        return out

    n_workers = workers_duplicados(workers)
    fotos = [p for p in faltan if p.suffix.lower() not in VIDEO_EXTS]
    videos = [p for p in faltan if p.suffix.lower() in VIDEO_EXTS]
    hechos = 0

    # 1) Fotos en GPU CUDA por lotes (128 imágenes por pase) si hay GPU y lote útil
    if len(fotos) >= 16 and _cuda_disponible():
        io_workers = max(4, min(8, n_workers))
        batch_sz = 128

        def _leer(p):
            comprobar(cancelar)
            try:
                return _cargar_gris_32(p)
            except Cancelada:
                raise
            except Exception:
                return None

        lote_p: list[Path] = []
        lote_a: list[np.ndarray] = []

        def _volcar_gpu():
            nonlocal hechos
            if not lote_p:
                return
            try:
                res = _phash_batch_cuda(lote_a, compactos)
                for pp, hv in zip(lote_p, res):
                    out[str(pp)] = hv
            except Exception:
                # Fallback limpio a CPU si CUDA falla puntualmente
                for pp in lote_p:
                    try:
                        h = phash(pp)
                        out[str(pp)] = phash_a_blob(h) if compactos else h
                    except Exception:
                        if compactos:
                            out[str(pp)] = None
            hechos += len(lote_p)
            lote_p.clear()
            lote_a.clear()
            if on_progress:
                on_progress(hechos, total)

        try:
            with closing(completar(_leer, fotos, workers=io_workers,
                                   cancelar=cancelar, nombre="visionai-phash-io")) as done:
                for p, future in done:
                    arr = future.result()
                    if arr is None:
                        if compactos:
                            out[str(p)] = None
                        hechos += 1
                        if on_progress and (hechos % 32 == 0 or hechos == total):
                            on_progress(hechos, total)
                        continue
                    lote_p.append(p)
                    lote_a.append(arr)
                    if len(lote_p) >= batch_sz:
                        comprobar(cancelar)
                        _volcar_gpu()
            comprobar(cancelar)
            _volcar_gpu()
        finally:
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
        restantes = videos
    else:
        restantes = faltan

    # 2) Vídeos (decodificación HW) o lotes pequeños / sin GPU
    if restantes:
        def run(p):
            comprobar(cancelar)
            try:
                h = phash(p)
                return phash_a_blob(h) if compactos else h
            except Cancelada:
                raise
            except Exception:
                return None

        vid_workers = max(1, min(4, n_workers)) if restantes is videos else n_workers
        with closing(completar(run, restantes, workers=vid_workers,
                               cancelar=cancelar, nombre="visionai-phash")) as done:
            for p, future in done:
                value = future.result()
                if value is not None or compactos:
                    out[str(p)] = value
                hechos += 1
                if on_progress and (hechos % 32 == 0 or hechos == total):
                    on_progress(hechos, total)
    comprobar(cancelar)
    return out


def _a_vec_np(v):
    if v is None:
        return None
    if hasattr(v, "detach") and hasattr(v, "cpu"):
        v = v.detach().cpu().numpy()
    return np.asarray(v, dtype=np.float32).ravel()


def _cos(a, b) -> float:
    """Similitud coseno entre dos embeddings (acepta numpy o tensor CUDA/CPU). Sin embedding -> 0.0."""
    va = _a_vec_np(a)
    vb = _a_vec_np(b)
    if va is None or vb is None or va.size == 0 or va.shape != vb.shape:
        return 0.0
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def _compatible_aspecto(dims_a, dims_b, max_rel: float = 0.10) -> bool:
    """Relación de aspecto compatible (<= 10 % de diferencia) para fotos (Fase 5.4)."""
    if not dims_a or not dims_b:
        return True
    w1, h1 = dims_a
    w2, h2 = dims_b
    if not (w1 and h1 and w2 and h2 and w1 > 0 and h1 > 0 and w2 > 0 and h2 > 0):
        return True
    ar1 = float(w1) / float(h1)
    ar2 = float(w2) / float(h2)
    return abs(ar1 - ar2) / max(ar1, ar2) <= max_rel


def _compatible_duracion(dur_a, dur_b, max_abs_s: float = 2.0, max_rel: float = 0.05) -> bool:
    """Duración compatible (<= 2 s o <= 5 %) para vídeos (Fase 5.4)."""
    if dur_a is None or dur_b is None:
        return True
    d1, d2 = float(dur_a), float(dur_b)
    if d1 <= 0 or d2 <= 0:
        return True
    diff = abs(d1 - d2)
    return diff <= max_abs_s or (diff / max(d1, d2)) <= max_rel


def find_duplicates(paths, embeddings=None, phash_threshold: int = 6,
                    cosine_threshold: float = 0.94, *, on_progress=None, cancelar=None,
                    hashes: dict | None = None, metadata: dict | None = None) -> list[list]:
    """Pipeline de dedup seguro (Fase 5.4):
    - Separa estrictamente fotos de vídeos (nunca se mezclan).
    - Prefiltro pHash (por defecto <= 6 bits).
    - Exige relación de aspecto compatible (<= 10 %) en fotos y duración
      compatible (<= 2 s o <= 5 %) en vídeos cuando hay metadatos.
    - Confirmación por coseno (`_cos(None, ...) -> 0.0`): >= 0.95 (DINOv2) o
      >= 0.94 (CLIP).
    """
    fotos = []
    videos = []
    for p in paths:
        meta = (metadata or {}).get(str(p)) or {}
        es_vid = bool(meta.get("is_video")) or Path(p).suffix.lower() in VIDEO_EXTS
        (videos if es_vid else fotos).append(p)

    grupos: list[list] = []
    for sub, es_vid in ((fotos, False), (videos, True)):
        if len(sub) < 2:
            continue
        grupos_sub = group_by_phash(sub, phash_threshold, on_progress=on_progress,
                                    cancelar=cancelar, hashes=hashes)
        # Filtrado geométrico/temporal respecto al representante del grupo
        if metadata:
            filtrados = []
            for g in grupos_sub:
                m0 = metadata.get(str(g[0])) or {}
                if es_vid:
                    d0 = m0.get("duration")
                    keep_m = [p for p in g
                              if _compatible_duracion((metadata.get(str(p)) or {}).get("duration"), d0)]
                else:
                    dim0 = (m0.get("width"), m0.get("height"))
                    keep_m = [p for p in g
                              if _compatible_aspecto(
                                  ((metadata.get(str(p)) or {}).get("width"),
                                   (metadata.get(str(p)) or {}).get("height")),
                                  dim0)]
                if len(keep_m) >= 2:
                    filtrados.append(keep_m)
            grupos_sub = filtrados
        grupos.extend(grupos_sub)

    if embeddings is not None:
        out = []
        for g in grupos:
            comprobar(cancelar)
            if callable(embeddings):
                base = embeddings(g[:1]).get(str(g[0]))
                if base is None:
                    continue
                keep = []
                for i in range(0, len(g), 256):
                    comprobar(cancelar)
                    batch = g[i:i+256]
                    vectors = embeddings(batch)
                    keep.extend(p for p in batch if _cos(vectors.get(str(p)), base) >= cosine_threshold)
            else:
                base = embeddings.get(str(g[0]))
                if base is None:
                    continue
                keep = [p for p in g if _cos(embeddings.get(str(p)), base) >= cosine_threshold]
            if len(keep) >= 2:
                out.append(keep)
        grupos = out
    return grupos