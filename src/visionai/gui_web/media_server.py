"""Servidor HTTP local de medios para el reproductor de vídeo (solo 127.0.0.1).

por qué existe
    La ventana de pywebview sirve la UI desde `http://127.0.0.1:PUERTO/`
    (ruta de pywebview 6.2: cualquier URL local se sirve por HTTP), así que un
    `<video src="file:///...">` queda fuera del origin de la página. Este
    servidor loopback sirve vídeos activos bajo `/media/<token>/<file_id>`
    con soporte de `Range` (seek) — cero salida a Internet: solo 127.0.0.1.
    Se documenta como excepción medida a la const. #5 («cero red en ejecución»)
    porque sin él no hay reproducción integrada.

seguridad
    - Atendido SIEMPRE por file_id del catálogo: no se expone ninguna ruta.
    - Bind estricta a 127.0.0.1; un solo proceso; se apaga con la ventana.
    - Token aleatorio por servidor; solo filas de vídeo fuera de papelera.

Fase 3
    `/thumb/<token>/<fid>?tam=N` sirve miniaturas JPEG en bytes crudos
    (thumbs.obtener_bytes, con su caché en disco) para que la galería pinte
    `<img src=... loading="lazy">` en vez de pedir lotes Base64 por el
    puente. El servidor también responde HEAD (sondear sin cuerpo). Las
    miniaturas de filas en papelera TAMBIÉN se sirven (la vista de papelera
    las pide por HTTP); el filtrado de in_trash es solo para /media.

Fase 4 (HLS progresivo)
    `/media/<token>/<fid>/hls/<nombre>` sirve el playlist `index.m3u8` y los
    segmentos `seg_NNNN.ts` del flujo que genera video_cache (_trabajador_hls).
    El nombre se valida contra un patrón estricto (solo esos dos): ningún
    otro path del caché es accesible por HTTP.
"""
from __future__ import annotations

import os
import re
import secrets
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import thumbs, video_cache, video_engine
from .api_gestor import MEDIA_EXTS, _VIDEO_EXTS, decodificar_b64_ruta


_RANGO = re.compile(r"bytes=(\d*)-(\d*)")


def mime_de(ext: str) -> str:
    ext = (ext or "").lower()
    if ext in {".mp4", ".m4v"}:
        return "video/mp4"
    if ext == ".mov":
        return "video/quicktime"
    if ext == ".webm":
        return "video/webm"
    if ext == ".mkv":
        # Matroska: el visor nunca lo sirve «nativo» (Chromium no lo
        # decodifica), pero /fmmedia y /media del original deben declarar
        # el tipo correcto en vez de caer a application/octet-stream.
        return "video/x-matroska"
    if ext in {".ogv", ".ogg"}:
        return "video/ogg"
    if ext == ".m3u8":
        return "application/vnd.apple.mpegurl"
    if ext == ".ts":
        return "video/mp2t"
    if ext in {".jpg", ".jpeg"}:
        return "image/jpeg"
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    return "application/octet-stream"


#: espera ante locks de SQLite (segundos). El indexado o un vaciado en curso
#: pueden sostener el write lock; el reproductor debe ESPERAR, no reventar.
TIMEOUT_SQLITE = 15.0
_BUSY_TIMEOUT_MS = 15000

#: TTL de la caché de filas del catálogo (segundos): las peticiones
#: consecutivas del mismo archivo (seek de vídeo, miniaturas) no re-abren
#: SQLite. La caché vive en la instancia del servidor, así que se invalida
#: sola al parar o recrear el servidor (cambio de catálogo).
_TTL_FILAS = 180.0
#: Umbral de filas vivas en la caché: al superarlo, guardar() poda las
#: caducadas (cota de RAM para catálogos grandes).
_CACHE_FILAS_MAX = 4096
#: Límite de generaciones simultáneas de miniaturas no cacheadas (evita saturar
#: discos mecánicos/CPU durante scroll rápido sin frenar nunca los aciertos en caché).
_MAX_GEN_THUMBS = 6
#: Caché negativa en memoria para archivos dañados/ilegibles (p. ej. MP4 sin moov):
#: evita reintentar FFmpeg/PIL una y otra vez al bajar por la galería.
_TTL_FALLO_THUMB = 300.0
_MAX_FALLO_THUMB = 2048


class _CacheFallos:
    """Recuerda temporalmente `(fid, mtime, tam)` ilegibles para responder 404 al instante."""

    def __init__(self, ttl: float = _TTL_FALLO_THUMB):
        self._ttl = ttl
        self._lock = threading.Lock()
        self._datos: dict = {}

    def es_fallo(self, clave) -> bool:
        ahora = time.monotonic()
        with self._lock:
            ts = self._datos.get(clave)
            if ts is None:
                return False
            if ahora - ts < self._ttl:
                return True
            self._datos.pop(clave, None)
            return False

    def marcar(self, clave) -> None:
        ahora = time.monotonic()
        with self._lock:
            self._datos[clave] = ahora
            if len(self._datos) > _MAX_FALLO_THUMB:
                self._datos = {k: t for k, t in self._datos.items() if ahora - t < self._ttl}

    def limpiar(self) -> None:
        with self._lock:
            self._datos.clear()


class _MediaHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer con cola TCP amplia para ráfagas de miniaturas al bajar rápido."""

    request_queue_size = 128
    allow_reuse_address = True


class _CacheFilas:
    """Filas del catálogo por file_id con caducidad TTL (thread-safe).

    Las filas ausentes NO se cachean: un archivo que aparece después de un
    primer 404 debe servirse al reintentar.
    """

    def __init__(self, ttl: float = _TTL_FILAS):
        self._ttl = ttl
        self._lock = threading.Lock()
        self._datos: dict = {}

    def obtener(self, fid: int):
        ahora = time.monotonic()
        with self._lock:
            entrada = self._datos.get(fid)
            if entrada is not None and ahora - entrada[0] < self._ttl:
                return entrada[1]
            return None

    def guardar(self, fid: int, fila) -> None:
        with self._lock:
            self._datos[fid] = (time.monotonic(), fila)
            if len(self._datos) > _CACHE_FILAS_MAX:
                # Poda acotada: expurga solo las caducadas; las vigentes
                # siguen sirviendo seek/miniaturas sin re-abrir SQLite.
                ahora = time.monotonic()
                self._datos = {k: v for k, v in self._datos.items()
                               if ahora - v[0] < self._ttl}

    def guardar_lote(self, filas) -> None:
        """Inserta varias filas ya leídas (p. ej. tras Api.listar) en un solo lock."""
        ahora = time.monotonic()
        with self._lock:
            for fid, fila in filas:
                self._datos[int(fid)] = (ahora, fila)
            if len(self._datos) > _CACHE_FILAS_MAX:
                self._datos = {k: v for k, v in self._datos.items()
                               if ahora - v[0] < self._ttl}

    def limpiar(self) -> None:
        with self._lock:
            self._datos.clear()


def _conectar(ruta) -> sqlite3.Connection:
    """Conexión de solo lectura al catálogo con espera de lock real."""
    try:
        con = sqlite3.connect(
            f"file:{Path(ruta).as_posix()}?mode=ro",
            uri=True,
            timeout=TIMEOUT_SQLITE,
            check_same_thread=False,
        )
    except sqlite3.Error:
        con = sqlite3.connect(str(ruta), timeout=TIMEOUT_SQLITE, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
    return con


class _PoolConexionesRO:
    """Reutiliza una conexión SQLite read-only por hilo de MediaServer para evitar
    abrir y cerrar archivos en disco en cada acierto fallido de `_CacheFilas`."""

    def __init__(self, ruta) -> None:
        self._ruta = Path(ruta)
        self._local = threading.local()
        self._lock = threading.Lock()
        self._todas: list[sqlite3.Connection] = []

    def obtener(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is not None:
            return con
        con = _conectar(self._ruta)
        self._local.con = con
        with self._lock:
            self._todas.append(con)
        return con

    def reiniciar_hilo(self) -> None:
        con = getattr(self._local, "con", None)
        if con is not None:
            self._local.con = None
            try:
                con.close()
            except Exception:
                pass

    def cerrar_todas(self) -> None:
        with self._lock:
            conns = list(self._todas)
            self._todas.clear()
        for con in conns:
            try:
                con.close()
            except Exception:
                pass


class _Handler(BaseHTTPRequestHandler):
    server_version = "Saturn-Media/1.0"
    protocol_version = "HTTP/1.1"  # keep-alive: el <video> hace varias peticiones

    def setup(self):
        super().setup()
        try:
            import socket
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass


    # --- utilidades ---------------------------------------------------------
    def log_message(self, format, *args):
        pass  # silencio: la consola es del lanzador, no del servidor

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _row(self, file_id: int):
        """Fila del catálogo para file_id (caché TTL; None si no existe).

        Conexión SQLite POR PETICIÓN: las conexiones de sqlite3 no son
        compartibles entre hilos (check_same_thread) y el handler atiende en
        los hilos del servidor; abrir y cerrar por petición es barato y
        seguro. La caché TTL (15 s) evita re-consultar el mismo archivo en
        peticiones consecutivas (seek de vídeo, miniaturas de la galería).
        La conexión espera hasta 15 s ante locks del indexado (TIMEOUT_SQLITE
        + PRAGMA busy_timeout) en vez de reventar con «database is locked».
        """
        cache = getattr(self.server, "cache_filas", None)
        if cache is not None:
            fila = cache.obtener(int(file_id))
            if fila is not None:
                return fila
        pool = getattr(self.server, "pool_ro", None)
        try:
            if pool is not None:
                con = pool.obtener()
                fila = con.execute(
                    "SELECT id, path, is_video, mtime, in_trash, width, height FROM files WHERE id = ?",
                    (int(file_id),),
                ).fetchone()
            else:
                con = _conectar(self.server.ruta_catalogo)
                try:
                    fila = con.execute(
                        "SELECT id, path, is_video, mtime, in_trash, width, height FROM files WHERE id = ?",
                        (int(file_id),),
                    ).fetchone()
                finally:
                    con.close()
        except sqlite3.Error:
            if pool is not None:
                pool.reiniciar_hilo()
            return None
        if cache is not None and fila is not None:
            cache.guardar(int(file_id), fila)
        return fila

    # --- GET/HEAD/OPTIONS /media/<id>, /hls/, /thumb/ -------------------------
    _ORIG_LOOPBACK = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::\d+)?$", re.IGNORECASE)

    def _origen_cors_permitido(self) -> str | None:
        """Permite CORS a orígenes loopback (WebView2 local), «null» (páginas
        opacas) y esquema ``file:`` (la UI de escritorio se carga por file://);
        bloquea páginas web externas que intentaran leer recursos locales.

        Sin el ``file:`` el fetch del stream interno y el m3u8 de HLS quedan
        barridos por CORS en la app de escritorio y el reproductor se queda en
        «Preparando el vídeo…» (el móvil va por SaturnServer, mismo origen).
        El servidor solo escucha en 127.0.0.1 y las rutas llevan token de
        instancia, así que permitir file:// no abre acceso remoto."""
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return "*"
        if (origin == "null" or origin.startswith("file:")
                or self._ORIG_LOOPBACK.fullmatch(origin)):
            return origin
        return None

    def _enviar_cors(self) -> None:
        """Cabeceras CORS para loopback 127.0.0.1 (hls.js y WebView2)."""
        allow = self._origen_cors_permitido()
        if allow is None:
            return
        self.send_header("Access-Control-Allow-Origin", allow)
        if allow != "*":
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range, If-None-Match")
        self.send_header("Access-Control-Expose-Headers",
                         "Content-Length, Content-Range, Accept-Ranges, "
                         "X-VisionAI-Codec, X-VisionAI-Start-Ms, X-VisionAI-Duration-Ms")

    def do_OPTIONS(self):
        self.send_response(204)
        self._enviar_cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._responder(cuerpo=True)

    def do_HEAD(self):
        """Mismas cabeceras que GET pero sin cuerpo (sondear sin transferir)."""
        self._responder(cuerpo=False)

    def _responder(self, cuerpo: bool):
        path = self.path.split("?", 1)[0]
        m = re.fullmatch(r"/media/([A-Za-z0-9_-]+)/(\d+)(/c)?", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_media(int(m.group(2)), bool(m.group(3)), cuerpo)
            return
        m = re.fullmatch(r"/media/([A-Za-z0-9_-]+)/(\d+)/stream", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_stream_interno(int(m.group(2)), cuerpo)
            return
        m = re.fullmatch(r"/media/([A-Za-z0-9_-]+)/(\d+)/hls/(?:s(\d+)/)?([A-Za-z0-9_.-]+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_hls(int(m.group(2)), m.group(4), cuerpo,
                             inicio_ms=int(m.group(3) or 0))
            return
        m = re.fullmatch(r"/media/([A-Za-z0-9_-]+)/mejpreview/([a-z0-9_]+\.mp4)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_mejpreview(m.group(2), cuerpo)
            return
        m = re.fullmatch(r"/thumb/([A-Za-z0-9_-]+)/(\d+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_thumb(int(m.group(2)), cuerpo)
            return
        m = re.fullmatch(r"/img/([A-Za-z0-9_-]+)/(\d+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_imagen(int(m.group(2)), cuerpo)
            return
        m = re.fullmatch(r"/fmthumb/([A-Za-z0-9_-]+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_fmthumb(cuerpo)
            return
        m = re.fullmatch(r"/fmmedia/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)/stream", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_fmstream(m.group(2), cuerpo)
            return
        m = re.fullmatch(r"/fmmedia/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_fmmedia(m.group(2), cuerpo)
            return
        self.send_error(404, "no encontrado")

    def _servir_media(self, fid: int, es_cache: bool, cuerpo: bool):
        row = self._row(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            self.send_error(404, "archivo no encontrado en el catálogo")
            return
        if es_cache:
            # ruta del caché: solo se sirve si la transcodificación terminó
            # y la entrada corresponde a la versión vigente del original.
            if not os.path.isfile(row["path"]):
                self.send_error(404, "el archivo ya no existe en disco")
                return
            ruta = self._ruta_cache(fid, row)
            if ruta is None:
                self.send_error(404, "el vídeo aún no está transcrito")
                return
            ctype = "video/mp4"
        else:
            ruta = row["path"]
            if not os.path.isfile(ruta):
                self.send_error(404, "el archivo ya no existe en disco")
                return
            ctype = mime_de(os.path.splitext(ruta)[1])
        self._servir(ruta, ctype, cuerpo=cuerpo)

    def _param_int(self, nombre: str, defecto: int = 0) -> int:
        _, _, qs = self.path.partition("?")
        for parte in qs.split("&"):
            clave, _, valor = parte.partition("=")
            if clave == nombre:
                try:
                    return int(float(valor))
                except ValueError:
                    pass
        return defecto

    def _servir_stream_interno(self, fid: int, cuerpo: bool):
        """Flujo fMP4 directo en memoria (HTTP chunked) desde el motor interno PyAV.

        Arranque y seek instantáneos (~15-60 ms en caliente) sin caché en disco,
        sin subprocesos ffmpeg y sin reproductores externos.
        """
        if not video_engine.disponible():
            self.send_error(503, "motor interno de vídeo no disponible")
            return
        row = self._row(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            self.send_error(404, "archivo no encontrado en el catálogo")
            return
        ruta = row["path"]
        if not os.path.isfile(ruta):
            self.send_error(404, "el archivo ya no existe en disco")
            return
        motor = getattr(self.server, "video_engine", None)
        if motor is None:
            self.send_error(503, "motor interno no inicializado")
            return
        t_ms = max(0, self._param_int("t", 0))
        try:
            sesion = motor.obtener(fid, ruta)
        except Exception:
            self.send_error(500, "no se pudo abrir el vídeo en el motor interno")
            return
        if not cuerpo:
            self.send_response(200)
            self._enviar_cors()
            self.send_header("Content-Type", "video/mp4")
            self.send_header("X-VisionAI-Codec", sesion.codec_mime)
            self.send_header("X-VisionAI-Start-Ms", str(t_ms))
            if sesion.duracion_ms > 0:
                self.send_header("X-VisionAI-Duration-Ms", str(sesion.duracion_ms))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        abort_http = threading.Event()
        enviadas_cabeceras = False

        def on_headers(codec_mime: str, start_ms: int, dur_ms: int):
            nonlocal enviadas_cabeceras
            if enviadas_cabeceras or abort_http.is_set():
                return
            enviadas_cabeceras = True
            self.send_response(200)
            self._enviar_cors()
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-VisionAI-Codec", codec_mime)
            self.send_header("X-VisionAI-Start-Ms", str(int(start_ms)))
            if dur_ms > 0:
                self.send_header("X-VisionAI-Duration-Ms", str(int(dur_ms)))
            self.end_headers()

        def on_chunk(raw: bytes):
            if abort_http.is_set() or not raw:
                return
            try:
                self.wfile.write(f"{len(raw):x}\r\n".encode("ascii"))
                self.wfile.write(raw)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                abort_http.set()
                self.close_connection = True
                raise BrokenPipeError()

        try:
            sesion.stream_fmp4(t_ms, on_headers, on_chunk, abort_externo=abort_http)
            if enviadas_cabeceras and not abort_http.is_set():
                try:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except OSError:
                    self.close_connection = True
            elif not enviadas_cabeceras and not abort_http.is_set():
                self.send_error(500, "no se pudieron decodificar fotogramas")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.close_connection = True

    # --- GET/HEAD /thumb/<id>?tam=N (Fase 3: miniaturas de la galería) --------
    #: límites del parámetro ?tam=: no permitir pedir miniaturas descomunales.
    _TAM_MIN, _TAM_DEF, _TAM_MAX = 32, 320, 1280

    def _tam_pedido(self) -> int:
        """El ?tam= de la query (defecto 320, acotado a 32..1280)."""
        _, _, qs = self.path.partition("?")
        for parte in qs.split("&"):
            clave, _, valor = parte.partition("=")
            if clave == "tam":
                try:
                    return max(self._TAM_MIN, min(self._TAM_MAX, int(valor)))
                except ValueError:
                    pass
        return self._TAM_DEF

    def _face_pedido(self) -> tuple[int, int, int, int] | None:
        """Parámetro opcional ?face=x1,y1,x2,y2 para recorte facial en tarjetas de Personas."""
        _, _, qs = self.path.partition("?")
        for parte in qs.split("&"):
            clave, _, valor = parte.partition("=")
            if clave == "face":
                trozos = valor.split(",")
                if len(trozos) != 4:
                    return None
                try:
                    x1, y1, x2, y2 = (int(t) for t in trozos)
                except ValueError:
                    return None
                if x1 >= 0 and y1 >= 0 and x2 > x1 and y2 > y1 and x2 <= 50000 and y2 <= 50000:
                    return (x1, y1, x2, y2)
                return None
        return None

    def _servir_thumb(self, fid: int, cuerpo: bool):
        row = self._row(fid)
        # in_trash NO filtra aquí: la vista de papelera pide sus miniaturas
        # por HTTP (renderPapelera -> attrsThumb) y un 404 las dejaría en
        # placeholder. El filtrado de in_trash es solo para /media.
        if row is None:
            self.send_error(404, "archivo no encontrado en el catálogo")
            return
        d = getattr(self.server, "thumbs_dir", None)
        if not d:
            self.send_error(404, "servicio de miniaturas no configurado")
            return
        tam = self._tam_pedido()
        face_bbox = self._face_pedido()
        es_vid = bool(row["is_video"])
        rw = row["width"] if "width" in row.keys() else row.get("ancho") if isinstance(row, dict) else None
        rh = row["height"] if "height" in row.keys() else row.get("alto") if isinstance(row, dict) else None
        extrema = (not es_vid and face_bbox is None and thumbs.es_proporcion_extrema(rw, rh, 3.0))
        suf_f = f"-f{face_bbox[0]}_{face_bbox[1]}_{face_bbox[2]}_{face_bbox[3]}" if face_bbox else ""
        suf_e = "-ext" if extrema else ""
        # El 304 se resuelve ANTES de tocar disco: el ETag deriva de
        # (fid, mtime, tam[, face][, ext]); si el cliente ya tiene esa versión, no hace
        # falta generar ni leer la miniatura.
        etag = f'"{fid}-{row["mtime"]}-{tam}{suf_f}{suf_e}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)  # el cliente ya tiene esta versión
            self._enviar_cors()
            self.end_headers()
            return
        # Aciertos en caché sin pasar por el semáforo de decodificación:
        # las miniaturas ya generadas se sirven al instante aunque haya vídeos
        # pesados extrayendo fotogramas en paralelo.
        fallos = getattr(self.server, "cache_fallos", None)
        clave_fallo = (fid, row["mtime"], tam, face_bbox, extrema)
        if fallos is not None and fallos.es_fallo(clave_fallo):
            self.send_error(404, "miniatura no disponible")
            return
        raw = thumbs.obtener_bytes_cache(row["path"], fid, row["mtime"], tam, d,
                                         es_video=es_vid, face_bbox=face_bbox,
                                         recortar_extremo=extrema)
        if raw is None:
            sem = getattr(self.server, "thumb_gen_sem", None)
            if sem is not None:
                with sem:
                    raw = thumbs.obtener_bytes(row["path"], fid, row["mtime"], tam, d,
                                               es_video=es_vid, face_bbox=face_bbox,
                                               recortar_extremo=extrema)
            else:
                raw = thumbs.obtener_bytes(row["path"], fid, row["mtime"], tam, d,
                                           es_video=es_vid, face_bbox=face_bbox,
                                           recortar_extremo=extrema)
        if raw is None:
            if fallos is not None:
                fallos.marcar(clave_fallo)
            self.send_error(404, "miniatura no disponible")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("ETag", etag)
        self._enviar_cors()
        self.end_headers()
        # HEAD nunca escribe cuerpo: los bytes extra corromperían una
        # conexión keep-alive posterior en el mismo socket.
        if cuerpo and self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _servir_imagen(self, fid: int, cuerpo: bool):
        """Sirve una imagen del catálogo a resolución completa (para fotos largas/panorámicas en el visor)."""
        row = self._row(fid)
        if row is None or bool(row["is_video"]):
            self.send_error(404, "imagen no encontrada en el catálogo")
            return
        ruta = str(row["path"] or "")
        if not ruta or not os.path.isfile(ruta):
            self.send_error(404, "archivo no disponible en disco")
            return
        ext = os.path.splitext(ruta)[1].lower()
        nativas = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jpe": "image/jpeg", ".jfif": "image/jpeg",
            ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
            ".avif": "image/avif",
        }
        if ext in nativas:
            self._servir(ruta, nativas[ext], cuerpo=cuerpo, cache="public, max-age=3600")
            return
        d = getattr(self.server, "thumbs_dir", None)
        if d:
            raw = thumbs.obtener_bytes(ruta, fid, row["mtime"], 1280, d,
                                       es_video=False, preservar_ancho=True)
        else:
            raw = thumbs.generar_bytes(ruta, 1280, es_video=False, preservar_ancho=True)
        if not raw:
            self.send_error(415, "formato de imagen no decodificable")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self._enviar_cors()
        self.end_headers()
        if cuerpo and self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _ruta_permitida_fm(self, ruta: str) -> bool:
        """Comprueba (con caché TTL de 5 s) que `ruta` pertenezca a una carpeta
        vinculada activa y no excluida cuando el catálogo tiene raíces configuradas."""
        ahora = time.monotonic()
        cache = getattr(self.server, "_fm_raices_cache", None)
        if cache is None or (ahora - cache[0]) > 5.0:
            vinc: list[str] = []
            excl: list[str] = []
            try:
                pool = getattr(self.server, "pool_ro", None)
                con = pool.obtener() if pool is not None else None
                if con is not None:
                    for r in con.execute("SELECT path FROM linked_folders").fetchall():
                        if r[0]:
                            p = os.path.normcase(os.path.abspath(str(r[0])))
                            vinc.append(p)
                    for r in con.execute("SELECT path FROM excluded_folders").fetchall():
                        if r[0]:
                            p = os.path.normcase(os.path.abspath(str(r[0])))
                            excl.append(p)
            except sqlite3.Error:
                pass
            cache = (ahora, vinc, excl)
            self.server._fm_raices_cache = cache
        _, vinc, excl = cache
        if not vinc:
            return True
        rn = os.path.normcase(os.path.abspath(ruta))

        def _dentro(path_n: str, raiz_n: str) -> bool:
            if path_n == raiz_n:
                return True
            if raiz_n.endswith(os.sep):
                return path_n.startswith(raiz_n)
            return path_n.startswith(raiz_n + os.sep)

        if not any(_dentro(rn, v) for v in vinc):
            return False
        if any(_dentro(rn, e) for e in excl):
            return False
        return True

    def _servir_fmthumb(self, cuerpo: bool):
        """Miniatura de solo lectura para imágenes/vídeos explorados en el Gestor de archivos."""
        _, _, qs = self.path.partition("?")
        p_b64 = ""
        for parte in qs.split("&"):
            clave, _, valor = parte.partition("=")
            if clave == "p":
                p_b64 = valor
                break
        ruta = decodificar_b64_ruta(p_b64)
        if not ruta or not os.path.isfile(ruta):
            self.send_error(404, "archivo no encontrado")
            return
        ext = os.path.splitext(ruta)[1].lower()
        if ext not in MEDIA_EXTS:
            self.send_error(403, "solo imágenes y vídeos")
            return
        if not self._ruta_permitida_fm(ruta):
            self.send_error(403, "fuera de carpetas vinculadas")
            return
        tam = self._tam_pedido()
        try:
            st = os.stat(ruta)
        except OSError:
            self.send_error(404, "inaccesible")
            return
        import zlib
        crc_ruta = zlib.crc32(os.path.normcase(ruta).encode("utf-8")) & 0xFFFFFFFF
        etag = f'"fm-{crc_ruta:x}-{st.st_mtime_ns}-{tam}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self._enviar_cors()
            self.end_headers()
            return
        es_vid = ext in _VIDEO_EXTS
        raw = None
        if not es_vid:
            try:
                import visionai_rust  # type: ignore
                if hasattr(visionai_rust, "thumb_bytes_fast"):
                    raw = visionai_rust.thumb_bytes_fast(ruta, int(tam), 82)
            except Exception:
                raw = None
        if not raw:
            d = getattr(self.server, "thumbs_dir", None)
            fid_hash = (crc_ruta & 0x3FFFFFFF) + 900_000_000
            if d:
                raw = thumbs.obtener_bytes_cache(ruta, fid_hash, st.st_mtime, tam, d, es_video=es_vid)
            if not raw:
                sem = getattr(self.server, "thumb_gen_sem", None)
                if sem is not None:
                    sem.acquire()
                try:
                    if d:
                        raw = thumbs.obtener_bytes(ruta, fid_hash, st.st_mtime, tam, d, es_video=es_vid)
                    else:
                        raw = thumbs.generar_bytes(ruta, tam, es_video=es_vid)
                finally:
                    if sem is not None:
                        sem.release()
        if not raw:
            self.send_error(404, "sin miniatura")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("ETag", etag)
        self._enviar_cors()
        self.end_headers()
        if cuerpo and self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _servir_fmmedia(self, p_b64: str, cuerpo: bool):
        """Sirve una imagen o vídeo en resolución completa para el visor interno de VisionAI."""
        ruta = decodificar_b64_ruta(p_b64)
        if not ruta or not os.path.isfile(ruta):
            self.send_error(404, "archivo no encontrado")
            return
        ext = os.path.splitext(ruta)[1].lower()
        if ext not in MEDIA_EXTS:
            self.send_error(403, "solo imágenes y vídeos")
            return
        if not self._ruta_permitida_fm(ruta):
            self.send_error(403, "fuera de carpetas vinculadas")
            return
        if ext in _VIDEO_EXTS:
            ctype = mime_de(ext)
            self._servir(ruta, ctype, cuerpo=cuerpo)
            return
        # Imágenes: servir directo si el navegador las soporta nativamente; si es HEIC/RAW/TIF, convertir a JPEG en vuelo
        nativas = {
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jpe": "image/jpeg", ".jfif": "image/jpeg",
            ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
            ".avif": "image/avif",
        }
        if ext in nativas:
            self._servir(ruta, nativas[ext], cuerpo=cuerpo, cache="public, max-age=3600")
            return
        raw = None
        try:
            import visionai_rust  # type: ignore
            if hasattr(visionai_rust, "thumb_bytes_fast"):
                raw = visionai_rust.thumb_bytes_fast(ruta, 2400, 90)
        except Exception:
            raw = None
        if not raw:
            d = getattr(self.server, "thumbs_dir", None)
            if d:
                import zlib
                fid_hash = (zlib.crc32(os.path.normcase(ruta).encode("utf-8")) & 0x3FFFFFFF) + 950_000_000
                raw = thumbs.obtener_bytes(ruta, fid_hash, os.path.getmtime(ruta), 2048, d, es_video=False)
            else:
                raw = thumbs.generar_bytes(ruta, 2048, es_video=False)
        if not raw:
            self.send_error(415, "formato de imagen no decodificable")
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self._enviar_cors()
        self.end_headers()
        if cuerpo and self.command != "HEAD":
            try:
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def _servir_fmstream(self, p_b64: str, cuerpo: bool):
        """Flujo fMP4 interno por GPU (video_engine) para cualquier vídeo explorado en Carpetas."""
        if not video_engine.disponible():
            self.send_error(503, "motor interno de vídeo no disponible")
            return
        ruta = decodificar_b64_ruta(p_b64)
        if not ruta or not os.path.isfile(ruta):
            self.send_error(404, "vídeo no encontrado")
            return
        ext = os.path.splitext(ruta)[1].lower()
        if ext not in _VIDEO_EXTS:
            self.send_error(403, "solo vídeos")
            return
        if not self._ruta_permitida_fm(ruta):
            self.send_error(403, "fuera de carpetas vinculadas")
            return
        motor = getattr(self.server, "video_engine", None)
        if motor is None:
            self.send_error(503, "motor interno no inicializado")
            return
        import zlib
        clave_neg = -int(zlib.crc32(os.path.normcase(ruta).encode("utf-8")) or 1)
        t_ms = max(0, self._param_int("t", 0))
        try:
            sesion = motor.obtener(clave_neg, ruta)
        except Exception:
            self.send_error(500, "no se pudo abrir el vídeo en el motor interno")
            return
        if not cuerpo:
            self.send_response(200)
            self._enviar_cors()
            self.send_header("Content-Type", "video/mp4")
            self.send_header("X-VisionAI-Codec", sesion.codec_mime)
            self.send_header("X-VisionAI-Start-Ms", str(t_ms))
            if sesion.duracion_ms > 0:
                self.send_header("X-VisionAI-Duration-Ms", str(sesion.duracion_ms))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        abort_http = threading.Event()
        enviadas_cabeceras = False

        def on_headers(codec_mime: str, start_ms: int, dur_ms: int):
            nonlocal enviadas_cabeceras
            if enviadas_cabeceras or abort_http.is_set():
                return
            enviadas_cabeceras = True
            self.send_response(200)
            self._enviar_cors()
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-VisionAI-Codec", codec_mime)
            self.send_header("X-VisionAI-Start-Ms", str(start_ms))
            if dur_ms > 0:
                self.send_header("X-VisionAI-Duration-Ms", str(dur_ms))
            self.end_headers()

        def on_chunk(datos: bytes) -> None:
            if not datos or abort_http.is_set():
                return
            try:
                self.wfile.write(f"{len(datos):x}\r\n".encode("ascii"))
                self.wfile.write(datos)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                abort_http.set()
                self.close_connection = True
                raise BrokenPipeError()

        try:
            sesion.stream_fmp4(t_ms, on_headers, on_chunk, abort_externo=abort_http)
            if enviadas_cabeceras and not abort_http.is_set():
                try:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    self.close_connection = True
            elif not enviadas_cabeceras and not abort_http.is_set():
                self.send_error(500, "no se pudieron decodificar fotogramas")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            self.close_connection = True
        except Exception:
            if not enviadas_cabeceras:
                self.send_error(500, "error en la transmisión interna")

    def _ruta_cache(self, fid, row):
        """MP4 transcodificado de la versión VIGENTE del archivo (o None).

        La entrada se resuelve con la clave canónica del original
        (`video_cache.clave_original`: fuente resuelta + stat de alta
        resolución) — la misma fórmula con la que se publica —, así que una
        entrada de otro catálogo (mismo fid, otra fuente) o de una versión
        anterior no resuelve: el visor pide transcodificar de nuevo. Antes
        se servía «el más reciente por mtime en disco» de un glob
        `v{fid}_*`, que reproducía cualquiera de los dos casos.
        """
        d = getattr(self.server, "cache_dir", None)
        if not d:
            return None
        try:
            st = os.stat(row["path"])
        except OSError:
            return None
        p = Path(d) / video_cache.nombre_cache(
            fid, video_cache.clave_original(row["path"], st))
        return p if p.is_file() else None

    #: nombres estrictos del flujo HLS (Fase 4): solo el playlist y los
    #: segmentos generados por video_cache; cualquier otro nombre → 404.
    #: La clase de caracteres de la ruta ya excluye «/», y este patrón
    #: excluye «..»: no hay recorrido de paths posible.
    _HLS_RE = re.compile(r"(?:index\.m3u8|seg_\d{4,6}\.ts)")

    def _servir_mejpreview(self, nombre: str, cuerpo: bool):
        """Sirve clips temporales de vista previa Antes/Después de Mejorar IA (loopback)."""
        d = getattr(self.server, "mejpreview_dir", None)
        if not d:
            self.send_error(404, "servicio de vista previa no configurado")
            return
        ruta = Path(d) / nombre
        if not ruta.is_file():
            self.send_error(404, "vista previa no disponible")
            return
        self._servir(ruta, "video/mp4", cuerpo=cuerpo, cache="public, max-age=300")

    def _servir_hls(self, fid: int, nombre: str, cuerpo: bool, inicio_ms: int = 0):
        """Sirve index.m3u8 / seg_NNNN.ts del flujo HLS vigente (Fase 4).

        El directorio se resuelve con la clave canónica del original (la
        misma fórmula de video_cache.nombre_hls): una versión anterior o un
        fid de otro catálogo nunca resuelve. El playlist crece durante la
        transcodificación → no-store; los segmentos son inmutables una vez
        escritos (temp_file+rename de ffmpeg) → cacheables.
        """
        row = self._row(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            self.send_error(404, "archivo no encontrado en el catálogo")
            return
        if not self._HLS_RE.fullmatch(nombre or ""):
            self.send_error(404, "recurso HLS no disponible")
            return
        d = getattr(self.server, "cache_dir", None)
        if not d:
            self.send_error(404, "servicio de vídeo progresivo no configurado")
            return
        try:
            st = os.stat(row["path"])
            dir_hls = Path(d) / video_cache.nombre_hls(
                fid, video_cache.clave_original(row["path"], st), inicio_ms)
        except OSError:
            self.send_error(404, "el archivo ya no existe en disco")
            return
        ruta = dir_hls / nombre
        if not ruta.is_file():
            self.send_error(404, "flujo HLS no disponible")
            return
        if nombre == "index.m3u8":
            # En Windows ffmpeg reemplaza index.m3u8 atómicamente (.tmp -> rename);
            # leer el playlist pequeño a RAM con reintentos breves evita
            # PermissionError [Errno 13] si coincide con el rename.
            raw = None
            for _ in range(8):
                try:
                    raw = ruta.read_bytes()
                    break
                except PermissionError:
                    time.sleep(0.025)
                except OSError:
                    break
            if raw is None:
                self.send_error(503, "playlist HLS actualizándose; reintenta")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "no-store")
            self._enviar_cors()
            self.end_headers()
            if cuerpo and self.command != "HEAD":
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
        else:
            self._servir(ruta, "video/mp2t", cuerpo=cuerpo,
                         cache="public, max-age=300")

    def _servir(self, ruta, ctype, cuerpo=True, cache="no-store"):
        try:
            tam = os.path.getsize(ruta)
        except OSError:
            self.send_error(410, "el archivo ya no está disponible")
            return
        cabeceras = {
            "Content-Type": ctype,
            "Accept-Ranges": "bytes",
            "Cache-Control": cache,
        }
        allow = self._origen_cors_permitido()
        if allow is not None:
            cabeceras["Access-Control-Allow-Origin"] = allow
            if allow != "*":
                cabeceras["Vary"] = "Origin"
            cabeceras["Access-Control-Allow-Methods"] = "GET, HEAD, OPTIONS"
            cabeceras["Access-Control-Allow-Headers"] = "Range, If-None-Match"
            cabeceras["Access-Control-Expose-Headers"] = "Content-Length, Content-Range, Accept-Ranges"
        rng = self.headers.get("Range")
        if rng:
            mm = _RANGO.fullmatch(rng.strip())
            if not mm:
                self.send_error(416, "range inválido")
                return
            ini_txt, fin_txt = mm.group(1), mm.group(2)
            if ini_txt == "" and fin_txt == "":
                self.send_error(416, "range inválido")
                return
            if ini_txt == "":  # sufijo: bytes=-N (los últimos N bytes)
                n = int(fin_txt)
                ini, fin = max(0, tam - n), tam - 1
            else:
                ini = int(ini_txt)
                fin = int(fin_txt) if fin_txt else tam - 1
            if ini > fin or ini >= tam:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{tam}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            fin = min(fin, tam - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {ini}-{fin}/{tam}")
            self.send_header("Content-Length", str(fin - ini + 1))
            for k, v in cabeceras.items():
                self.send_header(k, v)
            self.end_headers()
            if cuerpo and self.command != "HEAD":
                with open(ruta, "rb") as fh:
                    fh.seek(ini)
                    restante = fin - ini + 1
                    while restante > 0:
                        trozo = fh.read(min(1 << 20, restante))
                        if not trozo:
                            break
                        try:
                            self.wfile.write(trozo)
                        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                            return  # el usuario cerró el reproductor: normal
                        restante -= len(trozo)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(tam))
        for k, v in cabeceras.items():
            self.send_header(k, v)
        self.end_headers()
        if cuerpo and self.command != "HEAD":
            with open(ruta, "rb") as fh:
                while True:
                    trozo = fh.read(1 << 20)
                    if not trozo:
                        break
                    try:
                        self.wfile.write(trozo)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        return


class MediaServer:
    """Servidor HTTP loopback (127.0.0.1, puerto efímero) de archivos del catálogo.

    `catalog` puede ser un objeto `Catalog` (se usa su `.ruta`) o un `Path`.
    """

    def __init__(self, catalog, cache_dir=None, thumbs_dir=None, mejpreview_dir=None):
        self.ruta_catalogo = Path(getattr(catalog, "ruta", catalog))
        #: directorio del caché de transcodificación (Fase 11): si se pasa,
        #: /media/<token>/<fid>/c sirve el MP4 transcrito de ese archivo.
        self.cache_dir = Path(cache_dir) if cache_dir else None
        #: directorio de la caché de miniaturas (Fase 3): si se pasa,
        #: /thumb/<token>/<fid>?tam=N sirve JPEG en bytes crudos.
        self.thumbs_dir = Path(thumbs_dir) if thumbs_dir else None
        #: directorio de clips temporales de vista previa Antes/Después (Mejorar IA).
        self.mejpreview_dir = Path(mejpreview_dir) if mejpreview_dir else None
        self._srv = None
        self._thread = None

    @property
    def url_base(self) -> str | None:
        if self._srv is None:
            return None
        return f"http://127.0.0.1:{self._srv.server_address[1]}/media/{self._srv.token}/"

    @property
    def url_thumbs(self) -> str | None:
        """Prefijo de miniaturas (sin ?tam=): la UI añade el parámetro."""
        if self._srv is None:
            return None
        return f"http://127.0.0.1:{self._srv.server_address[1]}/thumb/{self._srv.token}/"

    @property
    def url_imagenes(self) -> str | None:
        """Prefijo de imágenes a resolución completa del catálogo (`/img/<token>/<id>`)."""
        if self._srv is None:
            return None
        return f"http://127.0.0.1:{self._srv.server_address[1]}/img/{self._srv.token}/"

    @property
    def url_fmthumbs(self) -> str | None:
        """Endpoint de miniaturas de solo lectura del Gestor de archivos."""
        if self._srv is None:
            return None
        return f"http://127.0.0.1:{self._srv.server_address[1]}/fmthumb/{self._srv.token}"

    @property
    def url_fmmedia(self) -> str | None:
        """Prefijo de medios completos y streaming interno GPU del Gestor de archivos."""
        if self._srv is None:
            return None
        return f"http://127.0.0.1:{self._srv.server_address[1]}/fmmedia/{self._srv.token}/"

    def start(self):
        if self._srv is not None:
            return self.url_base
        srv = _MediaHTTPServer(("127.0.0.1", 0), _Handler)
        srv.ruta_catalogo = self.ruta_catalogo
        srv.cache_dir = self.cache_dir
        srv.thumbs_dir = self.thumbs_dir
        srv.mejpreview_dir = self.mejpreview_dir
        srv.cache_filas = _CacheFilas()  # TTL 180 s; muere con el servidor
        srv.cache_fallos = _CacheFallos()
        srv.pool_ro = _PoolConexionesRO(self.ruta_catalogo)
        srv.video_engine = video_engine.MotorVideoInterno() if video_engine.disponible() else None
        srv.thumb_gen_sem = threading.Semaphore(_MAX_GEN_THUMBS)
        srv.token = secrets.token_urlsafe(32)
        srv.daemon_threads = True
        self._srv = srv
        self._thread = threading.Thread(
            target=srv.serve_forever, kwargs={"poll_interval": 0.1}, name="media-server", daemon=True
        )
        self._thread.start()
        return self.url_base

    def precalentar_filas(self, rows) -> None:
        """Precarga filas ya consultadas (p. ej. tras Api.listar) en la caché TTL
        del servidor para que las peticiones /thumb/ de la página no abran SQLite."""
        srv = self._srv
        if srv is None or not rows:
            return
        cache = getattr(srv, "cache_filas", None)
        if cache is None:
            return
        pares = []
        for r in rows:
            try:
                d = dict(r)
                pares.append((int(d["id"]), d))
            except Exception:
                continue
        if pares:
            cache.guardar_lote(pares)

    def stop(self):
        srv, th = self._srv, self._thread
        self._srv = self._thread = None
        if srv is not None:
            cache = getattr(srv, "cache_filas", None)
            if cache is not None:
                cache.limpiar()  # filas de un catálogo que ya no se sirve
            fallos = getattr(srv, "cache_fallos", None)
            if fallos is not None:
                fallos.limpiar()
            if hasattr(srv, "_fm_raices_cache"):
                srv._fm_raices_cache = None
            pool = getattr(srv, "pool_ro", None)
            if pool is not None:
                pool.cerrar_todas()
            motor = getattr(srv, "video_engine", None)
            if motor is not None:
                motor.cerrar()
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if th is not None:
            th.join(timeout=2)