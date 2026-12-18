"""Miniaturas con caché en disco (salida/thumbs) para la GUI web.

Imágenes vía PIL con orientación EXIF aplicada (NFR-2); vídeos con el primer
fotograma relevante vía OpenCV. Las miniaturas se devuelven como data-URI
JPEG para no depender de orígenes file:// en WebView2. Cero red (const. #5).

La clave de caché combina file_id + mtime + tamaño: si el archivo cambia,
se regenera sola. Un archivo ilegible o desaparecido devuelve None y la UI
muestra un placeholder honesto (nunca se inventa una imagen).
"""
from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # solo para el chequeador de tipos
    from PIL.Image import Image


def ruta_cache(cache_dir: Path, file_id: int, mtime: float | None, tam: int) -> Path:
    key = hashlib.sha1(f"{file_id}|{mtime}|{tam}".encode("utf-8")).hexdigest()[:20]
    return Path(cache_dir) / f"{key}.jpg"


def _frame_video(ruta: Path) -> "Image | None":
    """Fotograma de un vídeo (~10% de la duración, fallback al primero)."""
    try:
        import cv2  # import diferido: solo se usa con vídeos
    except Exception:
        return None
    cap = None
    try:
        cap = cv2.VideoCapture(str(ruta))
        if not cap.isOpened():
            return None
        total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
        objetivo = int(total * 0.1) if total > 10 else 0
        if objetivo:
            cap.set(cv2.CAP_PROP_POS_FRAMES, objetivo)
        ok, frame = cap.read()
        if not ok and objetivo:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = cap.read()
        if not ok or frame is None:
            return None
        from PIL import Image
        import numpy as np
        return Image.fromarray(np.asarray(frame[:, :, ::-1]))  # BGR -> RGB
    except Exception:
        return None
    finally:
        if cap is not None:
            cap.release()


def generar_bytes(ruta, tam: int = 320, *, es_video: bool = False) -> bytes | None:
    """JPEG de la miniatura; None si el archivo no se puede leer."""
    ruta = Path(ruta)
    if not ruta.exists():
        return None
    try:
        img = None
        if es_video or ruta.suffix.lower() in {".mp4", ".avi", ".mov", ".mkv", ".webm"}:
            img = _frame_video(ruta)
            if img is None:
                return None
        else:
            from PIL import Image, ImageOps
            img = Image.open(ruta)
            img = ImageOps.exif_transpose(img)  # NFR-2: orientación EXIF
        img = img.convert("RGB")
        img.thumbnail((tam, tam))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=78, optimize=True)
        return buf.getvalue()
    except Exception:
        return None


def data_uri(ruta, file_id: int, mtime: float | None, tam: int, cache_dir,
             es_video: bool = False) -> str | None:
    """Data-URI JPEG con caché en disco; None si no se puede generar."""
    cache_dir = Path(cache_dir)
    p = ruta_cache(cache_dir, file_id, mtime, tam)
    try:
        if p.exists() and p.stat().st_size > 0:
            raw = p.read_bytes()
        else:
            raw = generar_bytes(ruta, tam, es_video=es_video)
            if raw is None:
                return None
            cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".part")
            tmp.write_bytes(raw)
            tmp.replace(p)  # escritura atómica: sin cachés a medias
    except Exception:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
