"""Mixin de medios, reproductor HLS/MP4, miniaturas, similares y chrome de ventana (Fase 7)."""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

import numpy as np

from ..core.catalog import Catalog
from . import chrome, thumbs, video_cache, video_engine
from .media_server import MediaServer

_log = logging.getLogger("visionai.gui_web")


class ApiMediaMixin:
    """Servidor loopback, vídeo HLS/MP4, miniaturas, similares y controles de ventana."""

    def _servidor_media(self):
        """Servidor local (127.0.0.1) de medios/miniaturas; se arranca al usarse."""
        with self._media_lock:
            if self._media is None:
                self._media = MediaServer(
                    self.ruta_catalogo,
                    cache_dir=self._vcache.dir,
                    thumbs_dir=self._dir_thumbs(),
                    mejpreview_dir=self.salida / "mejoradas" / ".previews",
                )
                self._media.start()
            return self._media

    def _url_media(self, fid: int, cache: bool = False):
        """URL loopback del archivo (o de su transcodificación); arranca el servidor."""
        url_base = self._servidor_media().url_base
        if not url_base:
            return None
        return url_base + (f"{int(fid)}/c" if cache else str(int(fid)))

    def thumbs_base(self) -> str:
        """Prefijo de miniaturas (Fase 3.2): la UI añade `<id>?tam=N`."""
        try:
            return self._servidor_media().url_thumbs or ""
        except Exception:
            return ""

    def video_src(self, file_id: int, forzar_cache: bool = False) -> dict:
        """URL del archivo para el <video> del visor (servidor loopback 127.0.0.1)."""
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        st = ruta.stat()
        info = None if forzar_cache else self._vcache.sondar(ruta)
        ext = ruta.suffix.lower()
        dur_ms = (info or {}).get("duracion_ms") or (int(row["duration"] * 1000) if row["duration"] else None)
        if info and self._vcache.es_nativo_web(info) and ext in video_cache.CONTENEDOR_WEB:
            src = self._url_media(fid)
            if src:
                return {"ok": True, "src": src, "modo": "nativo", "reproducible": True,
                        "duracion_ms": dur_ms}
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        if self._vcache.existente(fid, st.st_mtime, st.st_size, ruta=ruta):
            src = self._url_media(fid, cache=True)
            if src:
                return {"ok": True, "src": src, "modo": "transcodificado",
                        "reproducible": True, "duracion_ms": dur_ms}
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        if not forzar_cache and self._vcache.intentable_nativo(info, ext):
            src = self._url_media(fid)
            if src:
                return {"ok": True, "src": src, "modo": "probar_nativo",
                        "reproducible": True, "duracion_ms": dur_ms}
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        stream_url = None
        if not forzar_cache and video_engine.disponible():
            srv_media = self._servidor_media()
            url_base = srv_media.url_base
            if url_base:
                stream_url = f"{url_base}{fid}/stream"
                # Precalentar demuxer + CUDA NVDEC + NVENC en segundo plano
                # mientras el visor termina de abrirse (ahorra ~400 ms al inicio).
                motor = getattr(getattr(srv_media, "_srv", None), "video_engine", None)
                if motor is not None:
                    motor.precalentar_async(fid, ruta)
        if not self._vcache.ffmpeg and not stream_url:
            return {"ok": False, "reproducible": False,
                    "mensaje": ("El navegador no decodifica este vídeo y no se "
                                "encontró motor para convertirlo. Ábrelo con "
                                "«Abrir archivo» o instala ffmpeg.")}
        out_tc = {"ok": False, "transcodificar": True, "reproducible": bool(stream_url),
                  "duracion_ms": dur_ms,
                  "mensaje": ("Este vídeo usa un códec que el navegador no "
                              "decodifica; se reproducirá con el motor interno.")}
        if stream_url:
            out_tc["stream_url"] = stream_url
        return out_tc

    def video_stream_url(self, file_id: int) -> dict:
        """URL del flujo fMP4 directo del motor interno de vídeo (sin caché en disco)."""
        if not video_engine.disponible():
            return {"ok": False, "mensaje": "Motor interno de vídeo no disponible."}
        fid = int(file_id)
        url_base = self._servidor_media().url_base
        if not url_base:
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        return {"ok": True, "url": f"{url_base}{fid}/stream"}

    def video_preparar(self, file_id: int) -> dict:
        """Arranca (o consulta) la transcodificación a H.264/AAC del vídeo."""
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        st = ruta.stat()
        return {"ok": True, **self._vcache.iniciar(fid, ruta, st.st_mtime, st.st_size)}

    def video_estado_transcod(self, file_id: int) -> dict:
        """Progreso de la transcodificación para el visor (polling del <video>)."""
        return {"ok": True, **self._vcache.estado(int(file_id))}

    def video_hls_preparar(self, file_id: int, inicio_s: float = 0.0) -> dict:
        """Arranca (o reutiliza) el flujo HLS progresivo del vídeo desde `inicio_s`."""
        fid = int(file_id)
        with self._cat() as cat:
            row = cat.get_file(fid)
        if row is None or not row["is_video"] or row["in_trash"]:
            return {"ok": False, "mensaje": "Ese archivo ya no está en el catálogo."}
        ruta = Path(row["path"])
        if not ruta.is_file():
            return {"ok": False, "mensaje": "El archivo ya no existe en disco."}
        st = ruta.stat()
        inicio = float(inicio_s or 0.0)
        if inicio > 0.0:
            res = self._vcache.iniciar_hls(fid, ruta, st.st_mtime, st.st_size, inicio_s=inicio)
        else:
            res = self._vcache.iniciar_hls(fid, ruta, st.st_mtime, st.st_size)
        return {"ok": True, **res}

    def video_hls_estado(self, file_id: int) -> dict:
        """Estado del flujo HLS (trabajando/streaming/listo) para el visor."""
        return {"ok": True, **self._vcache.estado_hls(int(file_id))}

    def video_hls_url(self, file_id: int, inicio_ms=None) -> dict:
        """URL del playlist HLS para el visor (arranca el servidor si hace falta)."""
        fid = int(file_id)
        url_base = self._servidor_media().url_base
        if not url_base:
            return {"ok": False, "mensaje": "No se pudo iniciar el servidor de medios."}
        est = self._vcache.estado_hls(fid)
        off_ms = int(inicio_ms) if inicio_ms is not None else int(est.get("inicio_ms") or 0)
        dur_ms = est.get("duracion_ms")
        if not dur_ms:
            try:
                with self._cat() as cat:
                    row = cat.get_file(fid)
                if row and row["duration"]:
                    dur_ms = int(float(row["duration"]) * 1000)
                elif row and row["path"]:
                    info = self._vcache.sondar(Path(row["path"]))
                    dur_ms = (info or {}).get("duracion_ms")
            except Exception:
                dur_ms = None
        pref = f"s{off_ms}/" if off_ms > 0 else ""
        out = {"ok": True, "src": f"{url_base}{fid}/hls/{pref}index.m3u8", "inicio_ms": off_ms}
        if dur_ms:
            out["duracion_ms"] = int(dur_ms)
        return out

    def video_cancelar(self, file_id: int) -> dict:
        """Cancela el trabajo de vídeo en curso (stream interno, MP4 o HLS) de `fid`."""
        fid = int(file_id)
        cancelado = self._vcache.cancelar(fid)
        with self._media_lock:
            srv = getattr(self._media, "_srv", None) if self._media is not None else None
            motor = getattr(srv, "video_engine", None) if srv is not None else None
        if motor is not None:
            cancelado = bool(motor.cancelar(fid)) or cancelado
        return {"ok": True, "cancelado": cancelado}

    def video_tamano_cache(self) -> dict:
        """Bytes del caché de vídeos (transcodificados + HLS) para Ajustes."""
        return {"ok": True, "bytes": self._vcache.tamaño_total()}

    def video_limpiar_cache(self) -> dict:
        """Borra el caché de vídeos (MP4 transcodificados + HLS); los originales no se tocan."""
        liberados, borrados = self._vcache.limpiar()
        return {"ok": True, "liberado_bytes": liberados, "borrados": borrados}

    def cerrar(self) -> dict:
        """Solicita cancelar tareas y apaga servidor y pool de miniaturas."""
        with self._lock:
            if self._tarea["activa"]:
                self._tarea["cancelar"] = True
        with self._media_lock:
            if self._media is not None:
                self._media.stop()
                self._media = None
        with self._thumbs_ex_lock:
            ex, self._thumbs_ex = self._thumbs_ex, None
        if ex is not None:
            ex.shutdown(wait=False, cancel_futures=True)
        if hasattr(self, "_cerrar_pool_cat"):
            self._cerrar_pool_cat()
        try:
            from ..engines import enhance
            enhance.liberar_cache_mejora(detener_seedvr2=True)
        except Exception:
            pass
        return {"ok": True}

    def _hwnd(self) -> int:
        """Handle nativo de la ventana (0 si aún no hay ventana inyectada)."""
        win = getattr(self, "_window", None)
        if win is None:
            return 0
        try:
            handle = getattr(getattr(win, "native", None), "Handle", None)
            if handle is None:
                return 0
            return handle.ToInt64() if hasattr(handle, "ToInt64") else int(handle)
        except Exception:
            _log.exception("No se pudo consultar el identificador de ventana")
            return 0

    def ventana_redimensionar(self, borde, ancho, alto) -> dict:
        """Mantiene fijo el lado opuesto y respeta el mínimo de la ventana."""
        from webview.window import FixPoint
        win = self._window
        hwnd = self._hwnd()
        if win is None or not hwnd or borde not in ("n", "s", "e", "w", "nw", "ne", "sw", "se"):
            return {"ok": False, "mensaje": "Ventana o borde no disponible."}
        if chrome.maximizada(hwnd):
            return {"ok": True}
        fijo = FixPoint.EAST if "w" in borde else FixPoint.WEST
        fijo |= FixPoint.SOUTH if "n" in borde else FixPoint.NORTH
        mw, mh = win.min_size
        win.resize(max(mw, int(ancho)), max(mh, int(alto)), fijo)
        return {"ok": True}

    def ventana_minimizar(self) -> dict:
        win = getattr(self, "_window", None)
        if win is None:
            return {"ok": False, "mensaje": "Sin ventana."}
        try:
            win.minimize()
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo minimizar: {exc}"}

    def ventana_alternar_maximizar(self) -> dict:
        """Maximiza/restaura: doble clic en la barra de título o botón □."""
        win = getattr(self, "_window", None)
        if win is None:
            return {"ok": False, "mensaje": "Sin ventana."}
        try:
            form = getattr(win, "native", None)
            maximizado = form is not None and int(getattr(form, "WindowState", 0)) == 2
            if maximizado:
                win.restore()
            else:
                win.maximize()
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "mensaje": f"No se pudo maximizar: {exc}"}

    def ventana_cerrar(self) -> dict:
        """Cierra la ventana con su pipeline normal (eventos.closed -> cerrar())."""
        hwnd = self._hwnd()
        if not hwnd:
            return {"ok": False, "mensaje": "Sin ventana nativa."}

        def cerrar_despues():
            if self._hwnd() == hwnd and not chrome.enviar_wm_close(hwnd):
                _log.error("Windows rechazó WM_CLOSE")

        threading.Timer(0.12, cerrar_despues).start()
        return {"ok": True}

    def _matriz_clip(self, cat: Catalog):
        """Matriz CLIP (ids × dim, float16) del catálogo activo, cacheada."""
        n_act = cat.con.execute("SELECT COUNT(*) n FROM files WHERE in_trash=0").fetchone()["n"]
        st = cat.con.execute(
            "SELECT COUNT(*) n, COALESCE(MAX(file_id),0) mx FROM embeddings WHERE kind='clip'"
        ).fetchone()
        clave = (self._gen_emb, n_act, st["n"], st["mx"])
        cache = self._sim_cache
        if cache is not None and cache[0] == clave:
            return cache[1], cache[2]
        filas = cat.con.execute(
            "SELECT e.file_id, e.blob FROM embeddings e JOIN files f ON f.id=e.file_id "
            "WHERE e.kind='clip' AND f.in_trash=0").fetchall()
        pares = [(int(f_["file_id"]), np.frombuffer(f_["blob"], dtype=np.float32))
                 for f_ in filas]
        if pares:
            dim = pares[0][1].shape[0]
            pares = [(i, m) for i, m in pares if m.shape == (dim,)]
            ids = np.array([i for i, _ in pares], dtype=np.int64)
            mat = np.vstack([m for _, m in pares]).astype(np.float16) if pares \
                else np.zeros((0, dim), np.float16)
        else:
            ids = np.zeros(0, np.int64)
            mat = np.zeros((0, 0), np.float16)
        self._sim_cache = (clave, ids, mat)
        return ids, mat

    def _calentar_sim_async(self) -> None:
        if getattr(self, "_sim_warming", False):
            return
        self._sim_warming = True

        def _run():
            try:
                with self._cat() as cat:
                    self._matriz_clip(cat)
            except Exception:
                pass
            finally:
                self._sim_warming = False

        threading.Thread(target=_run, daemon=True, name="sim-cache-warm").start()

    def _similares(self, cat: Catalog, fid: int, k: int = 6) -> list:
        emb = cat.get_embedding(fid, "clip")
        if emb is None:
            return []
        # En catálogos grandes (>2.500 embeddings), no congelar la apertura del
        # primer vídeo/foto esperando a leer toda la matriz CLIP de SQLite:
        # devolver [] al instante y precargar la matriz en segundo plano.
        if self._sim_cache is None:
            n_emb = int(cat.con.execute(
                "SELECT COUNT(*) n FROM embeddings WHERE kind='clip'"
            ).fetchone()["n"])
            if n_emb > 2500:
                self._calentar_sim_async()
                return []
        ids, mat = self._matriz_clip(cat)
        if len(ids) <= 1 or mat.shape[1] != emb.shape[0]:
            return []
        # Producto directo sin copiar la matriz completa (ahorra ~100 MB por apertura
        # del visor en bibliotecas de 100k fotos); excluimos `fid` en el vector 1D.
        puntuados = (mat @ emb.astype(np.float16)).astype(np.float32, copy=False)
        propio = (ids == fid)
        n_disp = int(len(ids) - np.count_nonzero(propio))
        if n_disp <= 0:
            return []
        if np.any(propio):
            puntuados = puntuados.copy()
            puntuados[propio] = -np.inf
        k = min(k, n_disp)
        top = np.argpartition(puntuados, -k)[-k:]
        top = top[np.argsort(puntuados[top])[::-1]]
        top_ids = [int(ids[j]) for j in top if np.isfinite(puntuados[j])]
        if not top_ids:
            return []
        ph = ",".join("?" * len(top_ids))
        rutas = {
            int(r["id"]): r["path"]
            for r in cat.con.execute(f"SELECT id, path FROM files WHERE id IN ({ph})", top_ids)
        }
        return [{"id": tid, "nombre": Path(rutas[tid]).name} for tid in top_ids if tid in rutas]

    def miniaturas(self, ids, tam=320) -> dict:
        out: dict = {}
        ids = [int(i) for i in (ids or [])][:200]
        if not ids:
            return out
        ph = ",".join("?" * len(ids))
        with self._cat() as cat:
            filas = {int(r["id"]): r for r in cat.con.execute(
                f"SELECT * FROM files WHERE id IN ({ph})", ids)}

        def _una(i):
            r = filas.get(i)
            if r is None:
                return str(i), None
            return str(i), thumbs.data_uri(r["path"], i, r["mtime"], int(tam),
                                           self._dir_thumbs(), es_video=bool(r["is_video"]))

        if len(ids) > 2:
            pares = list(self._executor_thumbs().map(_una, ids))
        else:
            pares = [_una(i) for i in ids]
        return dict(pares)

    def _executor_thumbs(self):
        """Executor de miniaturas (creado perezosamente; cerrarlo en cerrar())."""
        from concurrent.futures import ThreadPoolExecutor
        with self._thumbs_ex_lock:
            if self._thumbs_ex is None:
                self._thumbs_ex = ThreadPoolExecutor(max_workers=8,
                                                     thread_name_prefix="thumbs")
            return self._thumbs_ex

    def caches_tamano(self) -> dict:
        """Devuelve el tamaño en disco de las cachés locales (vídeo, miniaturas y copias IA)."""
        def _medir(d: Path) -> tuple[int, int]:
            if not d.is_dir():
                return 0, 0
            tot, n = 0, 0
            for root, _, files in os.walk(d):
                for nom in files:
                    n += 1
                    try:
                        tot += os.path.getsize(os.path.join(root, nom))
                    except OSError:
                        pass
            return tot, n

        vid_b = 0
        try:
            vc = getattr(self, "_vcache", None)
            if vc is not None:
                vid_b = int(vc.tamano_bytes())
        except Exception:
            vid_b, _ = _medir(self.salida / "video_cache")
        th_b, th_n = _medir(self._dir_thumbs())
        mej_b, mej_n = _medir(self.salida / "mejoradas")
        return {
            "ok": True,
            "video_bytes": vid_b,
            "thumbs_bytes": th_b,
            "thumbs_archivos": th_n,
            "mejoradas_bytes": mej_b,
            "mejoradas_archivos": mej_n,
        }

    def thumbs_limpiar(self) -> dict:
        """Limpia la caché de miniaturas (se regeneran bajo demanda; nunca toca originales)."""
        d = self._dir_thumbs()
        borrados = 0
        liberado = 0
        if d.is_dir():
            for root, _, files in os.walk(d):
                for nom in files:
                    p = os.path.join(root, nom)
                    try:
                        sz = os.path.getsize(p)
                        os.remove(p)
                        borrados += 1
                        liberado += sz
                    except OSError:
                        pass
        return {
            "ok": True,
            "borrados": borrados,
            "liberado_bytes": liberado,
        }
