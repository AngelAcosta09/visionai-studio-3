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
import os
import re
import stat
import tempfile
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # solo para el chequeador de tipos
    from PIL.Image import Image


CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
CACHE_MAX_BYTES = 1024 * 1024 * 1024
_RESCAN_SECONDS = 600
_CACHE_LOCK = threading.Lock()
_CACHE_VERSION = "visionai-v1"
_CACHE_NAME = re.compile(r"[0-9a-f]{20}\.jpg")
_TEMP_NAME = re.compile(r"\.thumb-[a-z0-9_]+\.part")
_JPEG_START = b"\xff\xd8"
_OWNER = b"VisionAI thumbnail cache v1"
_OWNED_START = _JPEG_START + b"\xff\xfe" + (len(_OWNER) + 2).to_bytes(2, "big") + _OWNER


@dataclass
class _CacheIndex:
    entries: dict[Path, os.stat_result] = field(default_factory=dict)
    bytes: int = 0
    last_scan: float = float("-inf")

    def update(self, path: Path, entry: os.stat_result | None) -> None:
        previous = self.entries.pop(path, None)
        if previous is not None:
            self.bytes -= previous.st_size
        if entry is not None:
            self.entries[path] = entry
            self.bytes += entry.st_size


@lru_cache(maxsize=8)
def _index(directory: Path) -> _CacheIndex:
    return _CacheIndex()


def _is_redirect(entry: os.stat_result) -> bool:
    return stat.S_ISLNK(entry.st_mode) or bool(
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _safe_directory(directory: Path, *, create: bool = False) -> bool:
    # lstat de cada componente, antes de usarlo: no atravesar enlaces ni junctions
    # ni resolverlos hacia discos/carpetas de originales. No se recorre el árbol.
    for path in (*reversed(directory.parents), directory):
        try:
            entry = path.lstat()
        except FileNotFoundError:
            if not create:
                return False
            path.mkdir(exist_ok=True)
            entry = path.lstat()
        if _is_redirect(entry) or not stat.S_ISDIR(entry.st_mode):
            return False
    return True


def _regular(path: Path) -> os.stat_result | None:
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return None
    if _is_redirect(entry) or not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        return None
    return entry


def _fingerprint(entry: os.stat_result | None) -> tuple | None:
    if entry is None:
        return None
    # Leer para comprobar la firma puede cambiar atime. No es identidad.
    return (entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns)


def _owns(f, expected: os.stat_result) -> bool:
    return (_fingerprint(os.fstat(f.fileno())) == _fingerprint(expected)
            and f.read(len(_OWNED_START)) == _OWNED_START)


def _remove_owned(path: Path, expected: os.stat_result) -> bool:
    # Nunca se borra por nombre solamente; también se comprueba la firma propia
    # y que no se haya sustituido el fichero observado antes del borrado.
    try:
        if not _safe_directory(path.parent) or _fingerprint(_regular(path)) != _fingerprint(expected):
            return False
        with path.open("rb") as f:
            if not _owns(f, expected):
                return False
        if not _safe_directory(path.parent) or _fingerprint(_regular(path)) != _fingerprint(expected):
            return False
        path.unlink()
        return True
    except OSError:
        return False


def _scan(directory: Path, state: _CacheIndex, now: float) -> None:
    tick = time.monotonic()
    if tick - state.last_scan < _RESCAN_SECONDS:
        return
    entries = _CacheIndex()
    for path in directory.iterdir():
        final = _CACHE_NAME.fullmatch(path.name)
        if not final and not _TEMP_NAME.fullmatch(path.name):
            continue
        entry = _regular(path)
        if entry is None:
            continue
        if now - entry.st_mtime >= CACHE_TTL_SECONDS:
            if _remove_owned(path, entry):
                continue
        if final:
            # La firma se lee al acceder o al decidir una expulsión. No abrir
            # miles de JPEG en cada arranque solo para calcular su tamaño.
            entries.update(path, entry)
    state.entries, state.bytes, state.last_scan = entries.entries, entries.bytes, tick


def _trim(state: _CacheIndex) -> None:
    if state.bytes <= CACHE_MAX_BYTES:
        return
    # Al superar el tope, dejar margen para no ordenar en cada inserción.
    target = CACHE_MAX_BYTES * 9 // 10
    for path, entry in sorted(state.entries.items(), key=lambda pair: pair[1].st_mtime_ns):
        if _remove_owned(path, entry) or _fingerprint(_regular(path)) != _fingerprint(entry):
            state.update(path, None)
        elif _safe_directory(path.parent):
            # Un JPEG ajeno puede coincidir con el nombre; no cuenta para el tope.
            with path.open("rb") as f:
                if not _owns(f, entry):
                    state.update(path, None)
        if state.bytes <= target:
            break


def ruta_cache(cache_dir: Path, file_id: int, mtime: float | None, tam: int, *, origen: str = "") -> Path:
    identidad = f"{file_id}|{mtime}|{tam}" + (f"|{origen}" if origen else "")
    key = hashlib.sha1(identidad.encode("utf-8")).hexdigest()[:20]
    return Path(cache_dir) / f"{key}.jpg"


def _read_cache(path: Path, now: float) -> bytes | None:
    entry = _regular(path)
    if entry is None:
        return None
    if now - entry.st_mtime >= CACHE_TTL_SECONDS:
        if _remove_owned(path, entry):
            with _CACHE_LOCK:
                _index(path.parent).update(path, None)
        return None
    with path.open("rb") as f:
        if not _owns(f, entry):
            return None
        body = f.read()
    if body.endswith(b"\xff\xd9"):
        return _JPEG_START + body
    if _remove_owned(path, entry):
        with _CACHE_LOCK:
            _index(path.parent).update(path, None)
    return None


def _write_cache(path: Path, raw: bytes) -> None:
    if not raw.startswith(_JPEG_START) or len(raw) + len(_OWNED_START) > CACHE_MAX_BYTES:
        return
    if not _safe_directory(path.parent, create=True):
        return
    state = _index(path.parent)
    now = time.time()
    _scan(path.parent, state, now)
    try:
        path.lstat()
    except FileNotFoundError:
        pass
    else:
        # Ni siquiera sobrescribir un fichero ajeno que coincida con la clave.
        # Otra petición concurrente ya pudo publicar la misma miniatura.
        return
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".thumb-", suffix=".part", delete=False) as f:
            tmp = Path(f.name)
            f.write(_OWNED_START)
            f.write(raw[len(_JPEG_START):])
        if not _safe_directory(path.parent):
            return
        # Publicación atómica SIN sustituir un destino ajeno concurrente.
        # rename en Windows ya ofrece esa garantía; en POSIX se usa hard link.
        if os.name == "nt":
            tmp.rename(path)
        else:
            os.link(tmp, path)
    finally:
        if tmp is not None and _safe_directory(path.parent):
            tmp.unlink(missing_ok=True)
    state.update(path, _regular(path))
    _trim(state)


def _frame_video(ruta: Path) -> "Image | None":
    """Fotograma de un vídeo (~10% de la duración, fallback al primero)."""
    try:
        import cv2  # import diferido: solo se usa con vídeos
    except Exception:
        return None
    cap = None
    try:
        opts = [cv2.CAP_PROP_N_THREADS, 2] if hasattr(cv2, "CAP_PROP_N_THREADS") else []
        cap = cv2.VideoCapture(str(ruta), cv2.CAP_FFMPEG, opts) if opts else cv2.VideoCapture(str(ruta))
        if not cap.isOpened():
            cap.release()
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


def _recortar_rostro(img, face_bbox: tuple[int, int, int, int]):
    """Recorte cuadrado centrado en el rostro con margen generoso (+65 % por lado)."""
    iw, ih = img.size
    if iw <= 0 or ih <= 0:
        return img
    x1, y1, x2, y2 = face_bbox
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0 - bh * 0.08  # subir ligeramente para incluir pelo/frente
    lado = max(bw, bh) * 2.15
    lado = min(lado, float(max(iw, ih)))
    rx1 = int(round(cx - lado / 2.0))
    ry1 = int(round(cy - lado / 2.0))
    rx2 = int(round(cx + lado / 2.0))
    ry2 = int(round(cy + lado / 2.0))
    # Mantener el encuadre dentro de los bordes desplazándolo antes de recortar
    if rx1 < 0:
        rx2 = min(iw, rx2 - rx1)
        rx1 = 0
    if ry1 < 0:
        ry2 = min(ih, ry2 - ry1)
        ry1 = 0
    if rx2 > iw:
        rx1 = max(0, rx1 - (rx2 - iw))
        rx2 = iw
    if ry2 > ih:
        ry1 = max(0, ry1 - (ry2 - ih))
        ry2 = ih
    if rx2 <= rx1 + 4 or ry2 <= ry1 + 4:
        return img
    return img.crop((rx1, ry1, rx2, ry2))


_MAX_PIXELS_SEGURO = 300_000_000
_MAX_LADO_VISOR = 16384


def es_proporcion_extrema(ancho, alto, umbral: float = 3.0) -> bool:
    """True si la relación largo/corto supera `umbral` (capturas largas o panorámicas)."""
    try:
        w = int(ancho or 0)
        h = int(alto or 0)
    except (TypeError, ValueError):
        return False
    if w <= 0 or h <= 0:
        return False
    return max(h / w, w / h) >= float(umbral)


def generar_bytes(ruta, tam: int = 320, *, es_video: bool = False,
                  face_bbox: tuple[int, int, int, int] | None = None,
                  recortar_extremo: bool = False,
                  preservar_ancho: bool = False) -> bytes | None:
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
            # Camino rápido nativo en Rust solo para miniaturas estándar (sin recorte facial ni relación extrema)
            if face_bbox is None and not recortar_extremo and not preservar_ancho:
                from ..engines import rust_bridge
                if rust_bridge.rust_disponible():
                    raw_rs = rust_bridge.thumb_bytes_fast(ruta, int(tam), 78)
                    if raw_rs and raw_rs.startswith(_JPEG_START):
                        return raw_rs
            from PIL import Image, ImageOps
            # Permitir capturas muy largas/panorámicas sin disparar DecompressionBombError
            if Image.MAX_IMAGE_PIXELS is not None and Image.MAX_IMAGE_PIXELS < _MAX_PIXELS_SEGURO:
                Image.MAX_IMAGE_PIXELS = _MAX_PIXELS_SEGURO
            img = Image.open(ruta)
            # JPEG de cámara: decodificación «draft» solo cuando no hay recorte facial ni relación extrema
            if face_bbox is None and not recortar_extremo and not preservar_ancho and hasattr(img, "draft"):
                try:
                    img.draft("YCbCr", (tam * 4, tam * 4))
                except Exception:
                    pass
            img = ImageOps.exif_transpose(img)  # NFR-2: orientación EXIF
        if face_bbox is not None:
            img = _recortar_rostro(img, face_bbox)
        img = img.convert("RGB")
        iw, ih = img.size
        if face_bbox is None and recortar_extremo and iw > 0 and ih > 0:
            # En miniaturas de galería para fotos muy largas, recortar el inicio superior
            # (o centro en panorámicas) para evitar tiras borrosas de 12 px de ancho.
            if ih > iw * 2.8:
                alto_rec = min(ih, max(iw, int(round(iw * 2.6))))
                img = img.crop((0, 0, iw, alto_rec))
            elif iw > ih * 2.8:
                ancho_rec = min(iw, max(ih, int(round(ih * 2.8))))
                x0 = max(0, (iw - ancho_rec) // 2)
                img = img.crop((x0, 0, x0 + ancho_rec, ih))
            img.thumbnail((tam, tam))
        elif face_bbox is None and preservar_ancho and iw > 0 and ih > 0 and max(ih / iw, iw / ih) >= 2.2:
            # En el visor de fotos muy largas/panorámicas, conservar legible el lado corto
            # (en vez de aplastar el lado largo a 1280 px y dejar el ancho en 46 px).
            from PIL import Image
            lado_corto = min(iw, ih)
            lado_largo = max(iw, ih)
            escala = min(1.0, float(tam) / float(lado_corto), float(_MAX_LADO_VISOR) / float(lado_largo))
            if escala < 1.0:
                nw = max(1, int(round(iw * escala)))
                nh = max(1, int(round(ih * escala)))
                img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        else:
            img.thumbnail((tam, tam))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85 if preservar_ancho else 78)
        return buf.getvalue()
    except Exception:
        return None


def _sufijo_face(face_bbox: tuple[int, int, int, int] | None,
                 recortar_extremo: bool = False,
                 preservar_ancho: bool = False) -> str:
    suf = ""
    if face_bbox and len(face_bbox) == 4:
        suf += f"|face={int(face_bbox[0])},{int(face_bbox[1])},{int(face_bbox[2])},{int(face_bbox[3])}"
    if recortar_extremo:
        suf += "|ext"
    if preservar_ancho:
        suf += "|pa"
    return suf


def obtener_bytes(ruta, file_id: int, mtime: float | None, tam: int, cache_dir,
                  es_video: bool = False,
                  face_bbox: tuple[int, int, int, int] | None = None,
                  recortar_extremo: bool = False,
                  preservar_ancho: bool = False) -> bytes | None:
    """JPEG con caché en disco (bytes crudos); None si no se puede generar.

    Fase 3.1: el servidor de medios sirve esto por HTTP (`/thumb/…`) sin
    Base64; la GUI web sigue usando data_uri (envoltorio de esta función).
    """
    # Espacio propio y versión nuevos; el caché anterior no tenía firma y no
    # se puede distinguir de un JPEG original, así que nunca se purga.
    directory = Path(os.path.abspath(cache_dir)) / _CACHE_VERSION
    # La ruta entra con su caja original: normcase la pasaría a minúsculas en
    # Windows y dos archivos «A.jpg»/«a.jpg» de un filesystem sensible a
    # mayúsculas compartirían entrada (mismo fid homónimo entre catálogos,
    # mismo mtime y tamaño). abspath sólo normaliza separadores y absolutos.
    source_key = os.path.abspath(ruta)
    p = ruta_cache(directory, file_id, mtime, tam,
                   origen=f"{int(es_video)}|{source_key}{_sufijo_face(face_bbox, recortar_extremo, preservar_ancho)}")
    raw = None
    try:
        now = time.time()
        # Lectura 100% libre de lock global: nunca escanea ni poda en aciertos
        # de caché, evitando bloquear todos los hilos /thumb/ al hacer scroll rápido.
        if _safe_directory(directory):
            raw = _read_cache(p, now)
    except OSError:
        pass  # el caché es prescindible; no perder una miniatura legible
    if raw is None:
        raw = generar_bytes(ruta, tam, es_video=es_video, face_bbox=face_bbox,
                            recortar_extremo=recortar_extremo, preservar_ancho=preservar_ancho)
        if raw is None:
            return None
        try:
            with _CACHE_LOCK:
                _write_cache(p, raw)
        except OSError:
            pass
    return raw


def obtener_bytes_cache(ruta, file_id: int, mtime: float | None, tam: int, cache_dir,
                        es_video: bool = False,
                        face_bbox: tuple[int, int, int, int] | None = None,
                        recortar_extremo: bool = False,
                        preservar_ancho: bool = False) -> bytes | None:
    """JPEG SOLO de la caché en disco; None si no hay entrada vigente.

    Fase 4.1: a diferencia de obtener_bytes(), NUNCA genera. Para un vídeo
    eso importa: generar extrae un fotograma con cv2 y bloquea el hilo que
    llama. El póster del visor usa esta variante; si no hay miniatura
    cacheada, el <video preload="metadata"> pinta su primer fotograma.
    """
    directory = Path(os.path.abspath(cache_dir)) / _CACHE_VERSION
    source_key = os.path.abspath(ruta)
    p = ruta_cache(directory, file_id, mtime, tam,
                   origen=f"{int(es_video)}|{source_key}{_sufijo_face(face_bbox, recortar_extremo, preservar_ancho)}")
    try:
        now = time.time()
        if _safe_directory(directory):
            return _read_cache(p, now)
    except OSError:
        pass  # el caché es prescindible
    return None


def data_uri(ruta, file_id: int, mtime: float | None, tam: int, cache_dir,
             es_video: bool = False,
             recortar_extremo: bool = False,
             preservar_ancho: bool = False) -> str | None:
    """Data-URI JPEG con caché en disco; None si no se puede generar."""
    raw = obtener_bytes(ruta, file_id, mtime, tam, cache_dir, es_video=es_video,
                        recortar_extremo=recortar_extremo, preservar_ancho=preservar_ancho)
    if raw is None:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")


def data_uri_cache(ruta, file_id: int, mtime: float | None, tam: int, cache_dir,
                   es_video: bool = False) -> str | None:
    """Data-URI JPEG sólo de la caché en disco (Fase 4.1); None si no hay."""
    raw = obtener_bytes_cache(ruta, file_id, mtime, tam, cache_dir, es_video=es_video)
    if raw is None:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
