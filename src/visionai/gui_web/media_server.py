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
    - Bind estricto a 127.0.0.1; un solo proceso; se apaga con la ventana.
    - Token aleatorio por servidor; solo filas de vídeo fuera de papelera.
"""
from __future__ import annotations

import os
import re
import secrets
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import video_cache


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
        """Fila del catálogo para file_id.

        Conexión SQLite POR PETICIÓN: las conexiones de sqlite3 no son
        compartibles entre hilos (check_same_thread) y el handler atiende en
        los hilos del servidor; abrir y cerrar por petición es barato y
        seguro (una consulta por arranque de reproducción + seeks). La
        conexión espera hasta 15 s ante locks del indexado (TIMEOUT_SQLITE +
        PRAGMA busy_timeout) en vez de reventar con «database is locked».
        """
        try:
            con = _conectar(self.server.ruta_catalogo)
            try:
                return con.execute("SELECT * FROM files WHERE id = ?",
                                   (int(file_id),)).fetchone()
            finally:
                con.close()
        except sqlite3.Error:
            return None

    # --- GET /media/<id> y /media/<id>/c (caché transcrito) ---------------------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        m = re.fullmatch(r"/media/([A-Za-z0-9_-]+)/(\d+)(/c)?", path)
        if not m or not secrets.compare_digest(m.group(1), self.server.token):
            self.send_error(404, "no encontrado")
            return
        row = self._row(int(m.group(2)))
        if row is None or not row["is_video"] or row["in_trash"]:
            self.send_error(404, "archivo no encontrado en el catálogo")
            return
        if m.group(3):
            # ruta del caché: solo se sirve si la transcodificación terminó
            # Y la entrada corresponde a la versión vigente del original.
            if not os.path.isfile(row["path"]):
                self.send_error(404, "el archivo ya no existe en disco")
                return
            ruta = self._ruta_cache(int(m.group(2)), row)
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
        self._servir(ruta, ctype)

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

    def _servir(self, ruta, ctype):
        try:
            tam = os.path.getsize(ruta)
        except OSError:
            self.send_error(410, "el archivo ya no está disponible")
            return
        cabeceras = {
            "Content-Type": ctype,
            "Accept-Ranges": "bytes",
            "Cache-Control": "no-store",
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

    def __init__(self, catalog, cache_dir=None):
        self.ruta_catalogo = Path(getattr(catalog, "ruta", catalog))
        #: directorio del caché de transcodificación (Fase 11): si se pasa,
        #: /media/<token>/<fid>/c sirve el MP4 transcrito de ese archivo.
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._srv = None
        self._thread = None

    @property
    def url_base(self) -> str | None:
        if self._srv is None:
            return None
        return f"http://127.0.0.1:{self._srv.server_address[1]}/media/{self._srv.token}/"

    def start(self):
        if self._srv is not None:
            return self.url_base
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.ruta_catalogo = self.ruta_catalogo
        srv.cache_dir = self.cache_dir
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
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if th is not None:
            th.join(timeout=2)