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
    # Limitar también los hilos INTERNOS del códec: dos workers no bastan
    # si FFmpeg crea automáticamente tantos hilos como núcleos lógicos.
    opts = [cv2.CAP_PROP_N_THREADS, 1] if hasattr(cv2, "CAP_PROP_N_THREADS") else []
    cap = cv2.VideoCapture(str(ruta), cv2.CAP_FFMPEG, opts)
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
    if p.suffix.lower() in VIDEO_EXTS:
        return _phash_video(p)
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


def group_by_phash(paths, threshold: int = 10, *, on_progress=None, cancelar=None,
                   hashes: dict | None = None) -> list[list]:
    """Agrupa rutas cuyo phash dista <= `threshold` bits. Solo grupos con >=2 miembros.

    `hashes`: {str(ruta): ImageHash} precalculados (caché del catálogo) — los
    que falten se calculan aquí. Un archivo ilegible se salta en vez de abortar
    la corrida (no puede duplicar). `on_progress`/`cancelar`: progreso y
    cancelación reales; cancelar lanza `Cancelada`.
    """
    root = None
    grupos: dict[int, list] = {}
    siguiente_gid = 0
    total = len(paths)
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


def calcular_hashes(paths, *, workers: int = 1, on_progress=None, cancelar=None,
                    cache: dict | None = None, compactos=False) -> dict:
    """Reutiliza la caché; nunca deja decodificadores vivos al cancelar.

    Por defecto devuelve ImageHash como antes. El catálogo puede optar por
    blobs de 8 bytes y un marcador None para archivos ya intentados.
    """
    out = dict(cache or {})
    faltan = [p for p in paths if str(p) not in out]
    total = len(faltan)
    comprobar(cancelar)
    if not total:
        return out

    def run(p):
        comprobar(cancelar)
        try:
            h = phash(p)
            return phash_a_blob(h) if compactos else h
        except Cancelada:
            raise
        except Exception:
            return None

    with closing(completar(run, faltan, workers=workers_duplicados(workers),
                           cancelar=cancelar, nombre="visionai-phash")) as done:
        for count, (p, future) in enumerate(done, 1):
            value = future.result()
            if value is not None or compactos:
                out[str(p)] = value
            if on_progress and (count % 32 == 0 or count == total):
                on_progress(count, total)
    comprobar(cancelar)
    return out


def _cos(a, b) -> float:
    if a is None or b is None:
        return 1.0
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def find_duplicates(paths, embeddings=None, phash_threshold: int = 10,
                    cosine_threshold: float = 0.9, *, on_progress=None, cancelar=None,
                    hashes: dict | None = None) -> list[list]:
    """Pipeline de dedup: phash (prefiltro) + coseno (confirmación opcional).
    `embeddings`: dict {str(ruta): vector} para la segunda etapa.
    `hashes`: phash precalculados (caché). `on_progress`/`cancelar`: ORG-3."""
    grupos = group_by_phash(paths, phash_threshold, on_progress=on_progress,
                            cancelar=cancelar, hashes=hashes)
    if embeddings:
        out = []
        for g in grupos:
            comprobar(cancelar)
            if callable(embeddings):
                # El catálogo consulta en lotes sólo rutas candidatas. Incluso
                # un grupo enorme mantiene un único lote de vectores en RAM.
                base = embeddings(g[:1]).get(str(g[0]))
                keep = []
                for i in range(0, len(g), 256):
                    comprobar(cancelar)
                    batch = g[i:i+256]
                    vectors = embeddings(batch) if base is not None else {}
                    keep.extend(p for p in batch if _cos(vectors.get(str(p)), base) >= cosine_threshold)
            else:
                base = embeddings.get(str(g[0]))
                keep = [p for p in g if _cos(embeddings.get(str(p)), base) >= cosine_threshold]
            if len(keep) >= 2:
                out.append(keep)
        grupos = out
    return grupos