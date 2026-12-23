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

from . import thumbs, video_cache


_RANGO = re.compile(r"bytes=(\d*)-(\d*)")


def mime_de(ext: str) -> str:
    ext = (ext or "").lower()
    if ext in {".mp4", ".m4v"}:
        return "video/mp4"
    if ext == ".mov":
        return "video/quicktime"
    if ext == ".webm":
        return "video/webm"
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
_TTL_FILAS = 15.0
#: Umbral de filas vivas en la caché: al superarlo, guardar() poda las
#: caducadas (cota de RAM para catálogos grandes).
_CACHE_FILAS_MAX = 4096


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

    def limpiar(self) -> None:
        with self._lock:
            self._datos.clear()


def _conectar(ruta) -> sqlite3.Connection:
    """Conexión al catálogo con espera de lock real: timeout en connect() Y
    PRAGMA busy_timeout explícito (defensa en profundidad: no fiarse de una
    sola capa, y el PRAGMA queda vigente en la conexión abierta)."""
    con = sqlite3.connect(str(ruta), timeout=TIMEOUT_SQLITE)
    con.row_factory = sqlite3.Row
    con.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
    return con


class _Handler(BaseHTTPRequestHandler):
    server_version = "VisionAI-Media/1.0"
    protocol_version = "HTTP/1.1"  # keep-alive: el <video> hace varias peticiones


    # --- utilidades ---------------------------------------------------------
    def log_message(self, format, *args):
        pass  # silencio: la consola es del lanzador, no del servidor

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
        try:
            con = _conectar(self.server.ruta_catalogo)
            try:
                fila = con.execute("SELECT * FROM files WHERE id = ?",
                                   (int(file_id),)).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            return None
        if cache is not None and fila is not None:
            cache.guardar(int(file_id), fila)
        return fila

    # --- GET/HEAD/OPTIONS /media/<id>, /hls/, /thumb/ -------------------------
    def _enviar_cors(self) -> None:
        """Cabeceras CORS para loopback 127.0.0.1: WebView2 sirve la UI en un
        puerto efímero distinto al de MediaServer, así que XMLHttpRequest/fetch
        de hls.js necesita Access-Control-Allow-Origin para leer index.m3u8 y
        los segmentos .ts sin fallar y caer a la transcodificación MP4 lenta."""
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Range, If-None-Match")
        self.send_header("Access-Control-Expose-Headers",
                         "Content-Length, Content-Range, Accept-Ranges")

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
        m = re.fullmatch(r"/media/([A-Za-z0-9_-]+)/(\d+)/hls/(?:s(\d+)/)?([A-Za-z0-9_.-]+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_hls(int(m.group(2)), m.group(4), cuerpo,
                             inicio_ms=int(m.group(3) or 0))
            return
        m = re.fullmatch(r"/thumb/([A-Za-z0-9_-]+)/(\d+)", path)
        if m and secrets.compare_digest(m.group(1), self.server.token):
            self._servir_thumb(int(m.group(2)), cuerpo)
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
        # El 304 se resuelve ANTES de tocar disco: el ETag deriva de
        # (fid, mtime, tam); si el cliente ya tiene esa versión, no hace
        # falta generar ni leer la miniatura.
        etag = f'"{fid}-{row["mtime"]}-{tam}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)  # el cliente ya tiene esta versión
            self._enviar_cors()
            self.end_headers()
            return
        raw = thumbs.obtener_bytes(row["path"], fid, row["mtime"], tam, d,
                                   es_video=bool(row["is_video"]))
        if raw is None:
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
            except (BrokenPipeError, ConnectionResetError):
                pass  # el cliente se fue: la miniatura ya se sirvió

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
                except (BrokenPipeError, ConnectionResetError):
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
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "Range, If-None-Match",
            "Access-Control-Expose-Headers": "Content-Length, Content-Range, Accept-Ranges",
        }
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
                        except (BrokenPipeError, ConnectionResetError):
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
                    except (BrokenPipeError, ConnectionResetError):
                        return


class MediaServer:
    """Servidor HTTP loopback (127.0.0.1, puerto efímero) de archivos del catálogo.

    `catalog` puede ser un objeto `Catalog` (se usa su `.ruta`) o un `Path`.
    """

    def __init__(self, catalog, cache_dir=None, thumbs_dir=None):
        self.ruta_catalogo = Path(getattr(catalog, "ruta", catalog))
        #: directorio del caché de transcodificación (Fase 11): si se pasa,
        #: /media/<token>/<fid>/c sirve el MP4 transcrito de ese archivo.
        self.cache_dir = Path(cache_dir) if cache_dir else None
        #: directorio de la caché de miniaturas (Fase 3): si se pasa,
        #: /thumb/<token>/<fid>?tam=N sirve JPEG en bytes crudos.
        self.thumbs_dir = Path(thumbs_dir) if thumbs_dir else None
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

    def start(self):
        if self._srv is not None:
            return self.url_base
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.ruta_catalogo = self.ruta_catalogo
        srv.cache_dir = self.cache_dir
        srv.thumbs_dir = self.thumbs_dir
        srv.cache_filas = _CacheFilas()  # TTL 15 s; muere con el servidor
        srv.token = secrets.token_urlsafe(32)
        srv.daemon_threads = True
        self._srv = srv
        self._thread = threading.Thread(target=srv.serve_forever, name="media-server", daemon=True)
        self._thread.start()
        return self.url_base

    def stop(self):
        srv, th = self._srv, self._thread
        self._srv = self._thread = None
        if srv is not None:
            cache = getattr(srv, "cache_filas", None)
            if cache is not None:
                cache.limpiar()  # filas de un catálogo que ya no se sirve
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if th is not None:
            th.join(timeout=2)