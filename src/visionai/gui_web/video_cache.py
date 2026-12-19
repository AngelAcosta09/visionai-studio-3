"""Transcodificación bajo demanda a H.264/AAC con el ffmpeg ya instalado.

por qué existe
    WebView2 reproduce H.264/AAC/VP9 de forma nativa, pero parte del
    catálogo (vídeos de iPhone) es HEVC: el navegador no lo decodifica sin
    un códec del sistema que en este equipo no está disponible. En vez de
    exigir códecs al usuario o delegar en un reproductor externo, se
    transcodifica SOLO lo necesario a un caché local (MP4 H.264/AAC, con
    audio real y seek temporal) y se reproduce con el <video> nativo.

reglas
    - Los originales NUNCA se tocan: la salida vive en <salida>/video_cache/.
    - Cero dependencias nuevas: se usa el ffmpeg/ffprobe ya instalados
      (PATH o enlaces de WinGet). Sin ffmpeg el error es visible en la UI.
    - Un proceso ffmpeg por archivo (deduplicado), asíncrono; el caché se
      publica de forma atómica (.part → rename) solo cuando la conversión
      termina bien; el directorio está acotado (LRU) y se puede limpiar.
      Un ffmpeg que deja de producir salida durante _STALL_S segundos se
      considera colgado y se mata: ninguna conversión queda trabajando
      indefinidamente en segundo plano.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import threading
from pathlib import Path

_log = logging.getLogger("visionai.gui_web.video_cache")

# Códecs que Chromium/WebView2 decodifica sin códecs adicionales del sistema.
VIDEO_NATIVO = {"h264", "vp8", "vp9", "av1", "theora"}
AUDIO_NATIVO = {"aac", "mp3", "opus", "vorbis", "flac", None}
# Contenedores que el <video> de Chromium acepta. La extensión NO garantiza
# el códec: esto es solo la primera barrera; el códec real (ffprobe) manda.
CONTENEDOR_WEB = {".mp4", ".m4v", ".mov", ".webm", ".ogv", ".ogg"}

_PRESUPUESTO_BYTES = 3 * 1024 * 1024 * 1024  # LRU del caché: 3 GB
# Segundos sin salida de ffmpeg antes de considerar el proceso colgado. Con
# -progress pipe:1 ffmpeg emite líneas con regularidad mientras avanza; un
# silencio así de largo es un bloqueo (E/S, códec roto), no lentitud.
_STALL_S = 120

# Centinela de auto-detección: distingue «no se pasó argumento» (buscar en el
# sistema) de «None explícito» (no disponible), que es el contrato documentado.
class _Auto:
    __slots__ = ()


_AUTO = _Auto()

# CREATE_NO_WINDOW solo existe en Windows: se pasa con getattr(..., 0), que en
# POSIX da 0 (Popen/run lo aceptan e ignoran) sin ramificar ni ensuciar el
# chequeo de tipos con spreads.


def encontrar_ffmpeg() -> str | None:
    """Ruta del ffmpeg ya instalado (PATH o enlaces de WinGet); nada que instalar."""
    ruta = shutil.which("ffmpeg")
    if ruta:
        return ruta
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        cand = Path(local) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
        if cand.is_file():
            return str(cand)
    return None


def encontrar_ffprobe(junto: str | None = None) -> str | None:
    """ffprobe de la misma instalación que ffmpeg (o el del PATH)."""
    if junto:
        cand = Path(junto).parent / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if cand.is_file():
            return str(cand)
    return shutil.which("ffprobe")


def _parse_out_time(texto: str) -> float | None:
    """«out_time=H:MM:SS.uuuuuu» → milisegundos (formato estable entre versiones)."""
    try:
        h, m, resto = texto.split(":")
        seg, frac = resto.split(".")
        return (int(h) * 3600 + int(m) * 60 + int(seg)) * 1000.0 + int(frac) / 1000.0
    except (ValueError, TypeError):
        return None


class CacheVideos:
    """Sondas de códec con memoria + caché LRU de transcodificaciones.

    `salida` es el directorio del caché (se crea al publicar). `ffmpeg` y
    `ffprobe` se auto-detectan por defecto y son inyectables para pruebas;
    pasar None explícito los deja «no disponibles» (los errores se comunican,
    nunca se finge compatibilidad).
    """

    def __init__(self, salida, ffmpeg: "str | None | _Auto" = _AUTO,
                 ffprobe: "str | None | _Auto" = _AUTO,
                 presupuesto_bytes: int = _PRESUPUESTO_BYTES,
                 sondear: bool = True):
        self.dir = Path(salida)
        # None explícito = «no disponible» (contrato del docstring); sin
        # argumento = auto-detectar. Con default None no habría forma de
        # probar la rama «sin ffmpeg» sin tocar el PATH del host.
        if ffmpeg is _AUTO:
            ffmpeg = encontrar_ffmpeg()
        if ffprobe is _AUTO:
            # base = el ffmpeg resuelto (str) o None → ffprobe del PATH
            ffprobe = encontrar_ffprobe(ffmpeg if isinstance(ffmpeg, str) else None)
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.presupuesto = int(presupuesto_bytes)
        self.sondear_activo = bool(sondear)
        self._lock = threading.Lock()
        self._hijos = {}      # fid -> {"estado","progreso","mensaje","thread"}
        self._sondas = {}     # (ruta, mtime_ns, tamaño) -> dict | None
        # Parciales de sesiones muertas: se limpian al arrancar (nunca hay
        # transcodificaciones vivas en el constructor).
        try:
            for p in self.dir.glob("v*.part"):
                try:
                    p.unlink()
                except OSError:
                    pass
        except OSError:
            pass

    # --- sondas de códec (la extensión no garantiza nada) ----------------------
    def sondar(self, ruta):
        """{video, audio, w, h, pix, duracion_ms} vía ffprobe; None si falla.

        Cached por (ruta, mtime, tamaño): el archivo puede cambiar sin
        renombre y la clave lo detecta.
        """
        if not self.sondear_activo or not self.ffprobe:
            return None
        try:
            st = os.stat(ruta)
        except OSError:
            return None
        clave = (str(ruta), st.st_mtime_ns, st.st_size)
        with self._lock:
            if clave in self._sondas:
                return self._sondas[clave]
        info = None
        try:
            p = subprocess.run(
                [self.ffprobe, "-v", "error", "-show_streams", "-show_format",
                 "-of", "json", str(ruta)],
                capture_output=True, text=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if p.returncode == 0:
                data = json.loads(p.stdout or "{}")
                streams = data.get("streams", [])
                v = next((s for s in streams if s.get("codec_type") == "video"), {})
                a = next((s for s in streams if s.get("codec_type") == "audio"), {})
                dur = (data.get("format") or {}).get("duration")
                info = {"video": v.get("codec_name"), "audio": a.get("codec_name"),
                        "w": v.get("width"), "h": v.get("height"),
                        "pix": v.get("pix_fmt"),
                        "duracion_ms": int(float(dur) * 1000) if dur else None}
        except Exception:
            _log.exception("ffprobe falló para %s", ruta)
        with self._lock:
            self._sondas[clave] = info
        return info

    def es_nativo_web(self, info) -> bool:
        """¿El navegador lo decodifica tal cual? (códec real, no extensión)."""
        return bool(info) and info.get("video") in VIDEO_NATIVO \
            and info.get("audio") in AUDIO_NATIVO

    def puede_reproducir(self, ruta) -> bool:
        """¿Hay camino a reproducción? nativo, transcodificable o cacheado."""
        ext = Path(ruta).suffix.lower()
        info = self.sondar(ruta)
        if info and self.es_nativo_web(info) and ext in CONTENEDOR_WEB:
            return True
        return bool(self.ffmpeg)  # con ffmpeg siempre hay transcodificación posible

    # --- caché ------------------------------------------------------------------
    def _nombre(self, fid, mtime, tam) -> str:
        return f"v{int(fid)}_{int(mtime):x}_{int(tam):x}.mp4"

    def existente(self, fid, mtime, tam):
        """MP4 transcodificado vigente para (fid, mtime, tamaño), o None."""
        p = self.dir / self._nombre(fid, mtime, tam)
        return p if p.is_file() else None

    def _limpiar_viejos(self, fid, excepto: Path):
        try:
            for p in self.dir.glob(f"v{int(fid)}_*"):
                if p != excepto and p.is_file():
                    try:
                        p.unlink()
                    except OSError:
                        pass
        except OSError:
            pass

    def _evict_lru(self):
        """Borra los más antiguos (atime) hasta caber en el presupuesto."""
        try:
            infos = []
            total = 0
            for p in self.dir.glob("v*_*.mp4"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                infos.append((st.st_atime, p))
                total += st.st_size
        except OSError:
            return
        if total <= self.presupuesto:
            return
        for _, p in sorted(infos):
            if total <= self.presupuesto:
                break
            try:
                total -= p.stat().st_size
                p.unlink()
            except OSError:
                pass

    def tamaño_total(self) -> int:
        try:
            return sum(p.stat().st_size for p in self.dir.glob("v*_*.mp4")
                       if p.is_file())
        except OSError:
            return 0

    def limpiar(self) -> tuple:
        """Borra todo el caché; devuelve (bytes_liberados, borrados)."""
        liberados = borrados = 0
        try:
            archivos = list(self.dir.glob("v*_*.mp4")) + list(self.dir.glob("v*.part"))
        except OSError:
            return 0, 0
        for p in archivos:
            try:
                liberados += p.stat().st_size
                p.unlink()
                borrados += 1
            except OSError:
                pass
        return liberados, borrados

    # --- transcodificación asíncrona --------------------------------------------
    def estado(self, fid) -> dict:
        with self._lock:
            h = self._hijos.get(int(fid))
            if not h:
                return {"estado": "desconocido", "progreso": 0, "mensaje": ""}
            return {"estado": h["estado"], "progreso": int(h["progreso"]),
                    "mensaje": h["mensaje"]}

    def iniciar(self, fid, ruta, mtime, tam) -> dict:
        """Arranca (o consulta) la transcodificación de `ruta` para fid.

        Deduplicado: un solo proceso ffmpeg por (archivo, versión); llamadas
        repetidas solo leen el estado. El estado se consulta con `estado()`.
        """
        fid = int(fid)
        ruta = Path(ruta)
        with self._lock:
            # 1) ¿ya está en caché la versión vigente del archivo?
            p = self.existente(fid, mtime, tam)
            if p:
                h = self._nuevo(fid)
                h["estado"], h["progreso"], h["mensaje"] = "listo", 100, ""
                return self._estado_locked(h)
            # 2) ¿ya se está trabajando (misma o distinta versión)?
            h = self._hijos.get(fid)
            if h and h["estado"] == "trabajando":
                return self._estado_locked(h)
            # 3) ¿hay ffmpeg? sin él no hay conversión posible: error visible.
            if not self.ffmpeg:
                return {"estado": "error", "progreso": 0,
                        "mensaje": ("No se encontró ffmpeg en este equipo: no se "
                                    "puede convertir el vídeo a un formato que el "
                                    "navegador reproduzca. Abre el archivo con un "
                                    "reproductor externo («Abrir archivo»).")}
            if not ruta.is_file():
                return {"estado": "error", "progreso": 0,
                        "mensaje": "El archivo ya no existe en disco."}
            # 4) arranca el trabajador (uno por fid; la entrada anterior, si
            #    la hay, se sustituye: el archivo cambió o falló antes).
            h = self._nuevo(fid)
            h["thread"] = threading.Thread(
                target=self._trabajador,
                args=(fid, str(ruta), int(mtime), int(tam)),
                daemon=True, name=f"video-cache-{fid}")
            h["thread"].start()
            return self._estado_locked(h)

    def _nuevo(self, fid) -> dict:
        h = {"estado": "trabajando", "progreso": 0, "mensaje": "", "thread": None}
        self._hijos[int(fid)] = h
        return h

    def _estado_locked(self, h) -> dict:
        return {"estado": h["estado"], "progreso": int(h["progreso"]),
                "mensaje": h["mensaje"]}

    def _trabajador(self, fid, ruta, mtime, tam):
        nombre = self._nombre(fid, mtime, tam)
        final = self.dir / nombre
        part = self.dir / (nombre + ".part")
        info = self.sondar(ruta)
        dur = (info or {}).get("duracion_ms")
        cmd = [self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
               "-progress", "pipe:1", "-y", "-i", ruta,
               "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
               "-f", "mp4",  # el .part del parcial no delata el muxer: forzarlo
               str(part)]
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    h["estado"], h["mensaje"] = "error", f"No se pudo iniciar ffmpeg: {exc}"
            return
        # Hilo lector: la stdout de ffmpeg va a una cola y este hilo solo la
        # consume CON TIMEOUT. Un ffmpeg colgado (sin salida) se detecta y se
        # mata aquí: ninguna conversión queda trabajando en segundo plano
        # indefinidamente. El sentinel None marca el fin real de la salida.
        salida = proc.stdout
        if salida is None:
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    h["estado"] = "error"
                    h["mensaje"] = "ffmpeg no abrió la salida de progreso."
            return
        cola: "queue.Queue" = queue.Queue()

        def _leer():
            try:
                for linea in salida:
                    cola.put(linea)
            except Exception:
                pass
            finally:
                cola.put(None)

        threading.Thread(target=_leer, daemon=True,
                         name=f"video-cache-lec-{fid}").start()
        lineas_err = []
        stall = False
        try:
            while True:
                try:
                    linea = cola.get(timeout=_STALL_S)
                except queue.Empty:
                    if proc.poll() is not None:
                        break  # salió sin enviar sentinel (carrera): fin normal
                    stall = True
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    break
                if linea is None:
                    break
                s = linea.strip()
                if not s:
                    continue
                if s.startswith("out_time="):
                    if dur:
                        ms = _parse_out_time(s.split("=", 1)[1])
                        if ms is not None:
                            pct = max(0, min(99, int(ms * 100 / dur)))
                            with self._lock:
                                h = self._hijos.get(fid)
                                if h:
                                    h["progreso"] = pct
                    continue
                if s.startswith(("progress=", "total_size=", "bitrate=",
                                 "speed=", "eta=", "dup_frames=", "drop_frames=",
                                 "frame=", "video:", "stream_")):
                    continue  # resto del protocolo -progress: no es un error
                lineas_err.append(s)  # -loglevel error: lo demás es un error real
            code = proc.wait()
        except Exception:
            code = -1
            _log.exception("ffmpeg falló para el fid %s", fid)
        if stall:
            try:
                part.unlink()
            except OSError:
                pass
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    h["estado"] = "error"
                    h["mensaje"] = ("La conversión se detuvo: el proceso de "
                                    "ffmpeg dejó de producir progreso.")
            return
        if code == 0 and part.is_file() and part.stat().st_size > 0:
            os.replace(part, final)          # publicación atómica del caché
            self._limpiar_viejos(fid, final)
            self._evict_lru()
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    h["estado"], h["progreso"], h["mensaje"] = "listo", 100, ""
        else:
            try:
                part.unlink()
            except OSError:
                pass
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    texto = " ".join(lineas_err)[-400:].strip()
                    h["estado"] = "error"
                    h["mensaje"] = (f"No se pudo transcodificar. {texto}" if texto
                                    else f"No se pudo transcodificar (código {code}).")