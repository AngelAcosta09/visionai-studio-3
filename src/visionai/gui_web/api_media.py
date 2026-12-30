"""Mixin de medios, reproductor HLS/MP4, miniaturas, similares y chrome de ventana (Fase 7)."""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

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
        self._caches_tamano_cache = None
        return {"ok": True, "liberado_bytes": liberados, "borrados": borrados}

    def cerrar(self) -> dict:
        """Solicita cancelar tareas y apaga servidor, mejora IA, pool de miniaturas e iconos."""
        self._cerrado = True
        with self._lock:
            if self._tarea["activa"]:
                self._tarea["cancelar"] = True
        if hasattr(self, "_hg") and self._hg is not None:
            try:
                self._hg.cerrar()
            except Exception:
                pass
        if hasattr(self, "_mejora_cerrar"):
            try:
                self._mejora_cerrar()
            except Exception:
                pass
        srv_lock = getattr(self, "_servidor_lock", None)
        if srv_lock is not None:
            with srv_lock:
                srv_net = getattr(self, "_saturn_server", None)
                self._saturn_server = None
                if srv_net is not None:
                    try:
                        srv_net.stop()
                    except Exception:
                        pass
        with self._media_lock:
            if self._media is not None:
                self._media.stop()
                self._media = None
        clip_lock = getattr(self, "_clip_text_lock", None)
        if clip_lock is not None:
            with clip_lock:
                self._clip_text_clf = None
        else:
            self._clip_text_clf = None
        with self._thumbs_ex_lock:
            ex, self._thumbs_ex = self._thumbs_ex, None
        if ex is not None:
            ex.shutdown(wait=False, cancel_futures=True)
        if hasattr(self, "_cerrar_pool_cat"):
            self._cerrar_pool_cat()
        hicons = getattr(self, "_hicons", ())
        if hicons:
            self._hicons = ()
            try:
                import ctypes
                user32 = ctypes.windll.user32
                for h in hicons:
                    if h:
                        user32.DestroyIcon(ctypes.c_void_p(h))
            except Exception:
                pass
        if "visionai.engines.enhance" in sys.modules:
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

    def _iniciar_nc_win32(self, modo: str = "move") -> dict:
        """Arrastre o redimensionado nativo por sondeo físico del botón izquierdo.

        En WebView2, el botón izquierdo se pulsa sobre el proceso hijo de Edge
        (`Chrome_WidgetWin_1`), por lo que enviar `WM_NCLBUTTONDOWN` al HWND padre
        puede perder el `WM_LBUTTONUP` y dejar la ventana pegada al cursor hasta
        hacer clic derecho. Sondear `GetAsyncKeyState(VK_LBUTTON)` a ~240 Hz y
        mover con `SetWindowPos` sale garantizadamente en el milisegundo exacto
        en que se suelta el botón físico.
        """
        if sys.platform != "win32":
            return {"ok": False}
        hwnd = self._hwnd()
        if not hwnd:
            return {"ok": False}
        if getattr(self, "_win_drag_activo", False):
            return {"ok": True}
        try:
            import ctypes
            from ctypes import wintypes

            class _MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            u32 = ctypes.WinDLL("user32")
            u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            u32.GetAsyncKeyState.restype = ctypes.c_short
            u32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            u32.GetCursorPos.restype = wintypes.BOOL
            u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
            u32.GetWindowRect.restype = wintypes.BOOL
            u32.IsZoomed.argtypes = [ctypes.c_void_p]
            u32.IsZoomed.restype = wintypes.BOOL
            u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
            u32.ShowWindow.restype = wintypes.BOOL
            u32.SetWindowPos.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_uint,
            ]
            u32.SetWindowPos.restype = wintypes.BOOL
            u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            u32.MonitorFromPoint.restype = ctypes.c_void_p
            u32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONITORINFO)]
            u32.GetMonitorInfoW.restype = wintypes.BOOL

            # Solo iniciar si el botón izquierdo físico sigue pulsado ahora mismo
            if not (u32.GetAsyncKeyState(0x01) & 0x8000):
                return {"ok": False, "cancelado": True}

            hw = ctypes.c_void_p(hwnd)
            pt0 = wintypes.POINT()
            rc0 = wintypes.RECT()
            if not u32.GetCursorPos(ctypes.byref(pt0)) or not u32.GetWindowRect(hw, ctypes.byref(rc0)):
                return {"ok": False}

            win = getattr(self, "_window", None)
            min_w, min_h = (1100, 700)
            if win is not None and getattr(win, "min_size", None):
                try:
                    min_w, min_h = int(win.min_size[0]), int(win.min_size[1])
                except Exception:
                    pass

            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            SWP_NOSIZE = 0x0001
            SWP_ASYNCWINDOWPOS = 0x4000
            SW_MAXIMIZE = 3
            SW_RESTORE = 9

            self._win_drag_activo = True

            def _loop():
                try:
                    x0, y0 = int(pt0.x), int(pt0.y)
                    l0, t0, r0, b0 = int(rc0.left), int(rc0.top), int(rc0.right), int(rc0.bottom)
                    w0, h0 = max(1, r0 - l0), max(1, b0 - t0)
                    era_max = bool(u32.IsZoomed(hw))
                    restaurada = False
                    ultimo = (l0, t0, w0, h0)
                    pt = wintypes.POINT()
                    hubo_mov = False

                    while u32.GetAsyncKeyState(0x01) & 0x8000:
                        if not u32.GetCursorPos(ctypes.byref(pt)):
                            break
                        dx = int(pt.x) - x0
                        dy = int(pt.y) - y0
                        if modo == "move":
                            if era_max and not restaurada:
                                if abs(dx) + abs(dy) < 6:
                                    time.sleep(0.004)
                                    continue
                                ratio_x = max(0.1, min(0.9, (x0 - l0) / float(max(1, w0))))
                                u32.ShowWindow(hw, SW_RESTORE)
                                rc_r = wintypes.RECT()
                                if u32.GetWindowRect(hw, ctypes.byref(rc_r)):
                                    w0 = max(min_w, int(rc_r.right - rc_r.left))
                                    h0 = max(min_h, int(rc_r.bottom - rc_r.top))
                                l0 = int(pt.x) - int(w0 * ratio_x)
                                t0 = int(pt.y) - 16
                                x0, y0 = int(pt.x), int(pt.y)
                                dx = dy = 0
                                restaurada = True
                            nx, ny = l0 + dx, t0 + dy
                            if (nx, ny) != (ultimo[0], ultimo[1]):
                                hubo_mov = True
                                ultimo = (nx, ny, w0, h0)
                                u32.SetWindowPos(
                                    hw, None, nx, ny, 0, 0,
                                    SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
                                )
                        else:
                            nl, nt, nr, nb = l0, t0, r0, b0
                            if "w" in modo:
                                nl = min(r0 - min_w, l0 + dx)
                            if "e" in modo:
                                nr = max(l0 + min_w, r0 + dx)
                            if "n" in modo:
                                nt = min(b0 - min_h, t0 + dy)
                            if "s" in modo:
                                nb = max(t0 + min_h, b0 + dy)
                            nw, nh = max(min_w, nr - nl), max(min_h, nb - nt)
                            if (nl, nt, nw, nh) != ultimo:
                                ultimo = (nl, nt, nw, nh)
                                u32.SetWindowPos(
                                    hw, None, nl, nt, nw, nh,
                                    SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
                                )
                        time.sleep(0.004)

                    # Snap suave al soltar en el borde superior/lateral del monitor
                    if modo == "move" and hubo_mov and u32.GetCursorPos(ctypes.byref(pt)):
                        hmon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
                        mi = _MONITORINFO()
                        mi.cbSize = ctypes.sizeof(_MONITORINFO)
                        if hmon and u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                            wk = mi.rcWork
                            ww = int(wk.right - wk.left)
                            wh = int(wk.bottom - wk.top)
                            if int(pt.y) <= int(wk.top) + 6:
                                u32.ShowWindow(hw, SW_MAXIMIZE)
                            elif int(pt.x) <= int(wk.left) + 6 and ww >= min_w * 2:
                                u32.SetWindowPos(hw, None, int(wk.left), int(wk.top), ww // 2, wh, SWP_NOZORDER | SWP_NOACTIVATE)
                            elif int(pt.x) >= int(wk.right) - 6 and ww >= min_w * 2:
                                u32.SetWindowPos(hw, None, int(wk.left) + ww // 2, int(wk.top), ww - ww // 2, wh, SWP_NOZORDER | SWP_NOACTIVATE)
                except Exception as exc:
                    _log.debug("_iniciar_nc_win32 falló: %s", exc)
                finally:
                    self._win_drag_activo = False

            threading.Thread(target=_loop, daemon=True, name="saturn-win-drag").start()
            return {"ok": True}
        except Exception:
            self._win_drag_activo = False
            return {"ok": False}

    def ventana_arrastrar(self) -> dict:
        """Inicia arrastre nativo con seguimiento físico de VK_LBUTTON (nunca se queda pegado)."""
        return self._iniciar_nc_win32("move")

    def ventana_redimensionar_nativo(self, borde: str) -> dict:
        """Inicia redimensionado nativo desde bordes en barra de cristal sin bloqueo modal."""
        hwnd = self._hwnd()
        b = str(borde or "").lower()
        if not hwnd or b not in ("n", "s", "e", "w", "nw", "ne", "sw", "se") or chrome.maximizada(hwnd):
            return {"ok": False}
        return self._iniciar_nc_win32(b)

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
        import numpy as np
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
        import numpy as np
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
        ocultar_b18 = hasattr(self, "_blur18_ocultar_activo") and self._blur18_ocultar_activo()
        extra_b18 = " AND COALESCE(blur18, 0) = 0" if ocultar_b18 else ""
        rutas = {
            int(r["id"]): r["path"]
            for r in cat.con.execute(f"SELECT id, path FROM files WHERE id IN ({ph}) AND in_trash=0{extra_b18}", top_ids)
        }
        return [{"id": tid, "nombre": Path(rutas[tid]).name} for tid in top_ids if tid in rutas]

    def _cargar_clasificador_texto(self):
        """Carga perezosamente el codificador de texto SigLIP 2 local (100 % offline)."""
        lock = getattr(self, "_clip_text_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._clip_text_lock = lock
        with lock:
            clf = getattr(self, "_clip_text_clf", None)
            if clf is not None:
                return clf
            from ..engines.classify import Classifier
            clf = Classifier.load()
            self._clip_text_clf = clf
            return clf

    def buscar_semantica(self, consulta: str, filtros: dict | None = None, limite: int = 120) -> dict:
        """Búsqueda semántica 100 % local usando el codificador de texto SigLIP 2
        sobre la matriz de embeddings CLIP ya indexados en SQLite."""
        texto = str(consulta or "").strip()
        if not texto:
            return {"ok": True, "items": [], "total": 0, "modo": "semantica"}
        lim = max(1, min(int(limite or 120), 400))
        with self._cat() as cat:
            hay_clip = cat.con.execute(
                "SELECT 1 FROM embeddings WHERE kind='clip' LIMIT 1"
            ).fetchone()
        if hay_clip is None:
            return {
                "ok": False,
                "sin_embeddings": True,
                "items": [],
                "total": 0,
                "mensaje": "Todavía no hay embeddings CLIP en el catálogo. Ejecuta «Analizar biblioteca» en Ajustes.",
            }
        try:
            clf = self._cargar_clasificador_texto()
        except FileNotFoundError:
            return {
                "ok": False,
                "sin_modelo": True,
                "items": [],
                "total": 0,
                "mensaje": "Descarga los pesos locales de SigLIP 2 en Ajustes → Motores de IA para usar búsqueda semántica.",
            }
        except Exception as exc:
            return {
                "ok": False,
                "items": [],
                "total": 0,
                "mensaje": f"No se pudo cargar SigLIP 2 local: {exc}",
            }

        import numpy as np
        prompts = [texto, f"a photo of {texto}"]
        emb_t = clf.text_embeddings(prompts)
        if hasattr(emb_t, "detach"):
            emb_arr = emb_t.detach().cpu().numpy().astype(np.float32, copy=False)
        else:
            emb_arr = np.asarray(emb_t, dtype=np.float32)
        vec = emb_arr.mean(axis=0)
        norm = float(np.linalg.norm(vec))
        if norm > 1e-8:
            vec = vec / norm
        q_np = vec.astype(np.float16)

        f = dict(filtros or {})
        f["q"] = ""  # el texto se evalúa semánticamente, no por LIKE
        where, args = self._construir_filtros_listar(f)
        with self._cat() as cat:
            ids, mat = self._matriz_clip(cat)
            if len(ids) == 0 or mat.shape[1] != q_np.shape[0]:
                return {
                    "ok": False,
                    "sin_embeddings": True,
                    "items": [],
                    "total": 0,
                    "mensaje": "Aún no hay embeddings CLIP calculados. Ejecuta «Analizar biblioteca con IA» primero.",
                }
            # Si hay filtros adicionales (o modo Ocultar +18 activo), restringir candidatos
            ocultar_b18 = hasattr(self, "_blur18_ocultar_activo") and self._blur18_ocultar_activo()
            tiene_filtro_extra = ocultar_b18 or any(
                f.get(k) for k in ("categoria", "etiqueta", "album_id", "persona_id", "favorito", "video", "imagen", "carpeta", "solo_sin_revisar")
            )
            if tiene_filtro_extra:
                permitidos = {
                    int(r[0]) for r in cat.con.execute(
                        f"SELECT f.id FROM files f WHERE {' AND '.join(where)}", args
                    ).fetchall()
                }
                if not permitidos:
                    return {"ok": True, "items": [], "total": 0, "modo": "semantica"}
                mask = np.fromiter((int(x) in permitidos for x in ids), dtype=bool, count=len(ids))
                ids_sub = ids[mask]
                mat_sub = mat[mask]
            else:
                ids_sub, mat_sub = ids, mat

            if len(ids_sub) == 0:
                return {"ok": True, "items": [], "total": 0, "modo": "semantica"}

            scores = (mat_sub @ q_np).astype(np.float32, copy=False)
            k = min(lim, len(scores))
            top_idx = np.argpartition(scores, -k)[-k:]
            top_idx = top_idx[np.argsort(scores[top_idx])[::-1]]
            pares = [
                (int(ids_sub[j]), float(scores[j]))
                for j in top_idx
                if np.isfinite(scores[j]) and float(scores[j]) > 0.04
            ]
            if not pares:
                return {"ok": True, "items": [], "total": 0, "modo": "semantica"}

            top_ids = [pid for pid, _ in pares]
            score_map = dict(pares)
            ph = ",".join("?" * len(top_ids))
            from .api import _TEMATICA_EXPR
            rows_page = cat.con.execute(
                f"SELECT f.*, a.category, {_TEMATICA_EXPR} AS tematica, "
                "a.decision, a.reasons, a.top3, a.auto_tags, a.quality, a.n_faces, a.analyzed_at "
                "FROM files f "
                "LEFT JOIN analyses a ON a.file_id=f.id "
                "LEFT JOIN file_tematica_override o ON o.file_id=f.id "
                f"WHERE f.id IN ({ph}) AND f.in_trash=0",
                top_ids,
            ).fetchall()
            por_id = {int(r["id"]): r for r in rows_page}
            pagina = [por_id[fid] for fid in top_ids if fid in por_id]
            if self._media is not None:
                self._media.precalentar_filas(pagina)
            items = [self._item(cat, r) for r in pagina]
            self._anotar_lote(cat, items)
            for it in items:
                it["similitud"] = round(score_map.get(int(it["id"]), 0.0), 4)
        return {"ok": True, "items": items, "total": len(items), "modo": "semantica"}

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
            es_vid = bool(r["is_video"])
            ext = (not es_vid) and thumbs.es_proporcion_extrema(r["width"], r["height"], 3.0)
            return str(i), thumbs.data_uri(r["path"], i, r["mtime"], int(tam),
                                           self._dir_thumbs(), es_video=es_vid,
                                           recortar_extremo=ext)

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

    def caches_tamano(self, forzar: bool = False) -> dict:
        """Devuelve el tamaño en disco de las cachés locales (vídeo, miniaturas y copias IA).

        Usa `os.scandir` iterativo (en Windows lee el tamaño directo de FindFirstFileW
        sin syscalls `stat` extra: ~20x más rápido) y cachea 60 s en memoria."""
        ahora = time.monotonic()
        cached = getattr(self, "_caches_tamano_cache", None)
        if not forzar and cached is not None and (ahora - cached[0]) < 60.0:
            return dict(cached[1])

        def _medir(d: Path) -> tuple[int, int]:
            if not d.is_dir():
                return 0, 0
            tot, n = 0, 0
            pila = [str(d)]
            while pila:
                cur = pila.pop()
                try:
                    with os.scandir(cur) as it:
                        for ent in it:
                            try:
                                if ent.is_dir(follow_symlinks=False):
                                    pila.append(ent.path)
                                elif ent.is_file(follow_symlinks=False):
                                    n += 1
                                    tot += ent.stat(follow_symlinks=False).st_size
                            except OSError:
                                pass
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
        res = {
            "ok": True,
            "video_bytes": vid_b,
            "thumbs_bytes": th_b,
            "thumbs_archivos": th_n,
            "mejoradas_bytes": mej_b,
            "mejoradas_archivos": mej_n,
        }
        self._caches_tamano_cache = (ahora, res)
        return dict(res)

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
        self._caches_tamano_cache = None
        return {
            "ok": True,
            "borrados": borrados,
            "liberado_bytes": liberado,
        }
