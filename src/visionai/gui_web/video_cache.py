"""Transcodificación bajo demanda a H.264/AAC con el ffmpeg ya instalado.

por qué existe
    WebView2 reproduce H.264/AAC/VP9 de forma nativa, pero parte del
    catálogo (vídeos de iPhone) es HEVC: si el navegador SÍ lo decodifica
    (códec del sistema / extensión HEVC de Edge — depende de la máquina),
    se reproduce el ORIGINAL tal cual; si no, se transcodifica SOLO lo
    necesario a un caché local (MP4 H.264/AAC, con audio real y seek
    temporal) y se reproduce con el <video> nativo. La decisión no se
    toma por canPlayType (no es prueba fiable: puede devolver "" aunque
    el decodificador exista) sino intentando el original y dejando que el
    navegador vote con sus eventos: si falla decodificando (error 3/4), el
    visor pasa automáticamente a la transcodificación. Medido en este
    equipo (dic 2026): WebView2 decodifica HEVC nativamente pese a
    canPlayType vacío; en otra máquina puede fallar → respaldo intacto.

reglas
    - Los originales NUNCA se tocan: la salida vive en <salida>/video_cache/.
    - Cero dependencias nuevas: se usa el ffmpeg/ffprobe ya instalados
      (PATH o enlaces de WinGet). Sin ffmpeg el intento nativo también se
      hace y, si falla, el error es visible en la UI (honesto, no falso).
    - Un proceso ffmpeg por archivo (deduplicado), asíncrono; el caché se
      publica de forma atómica (.part → rename) solo cuando la conversión
      termina bien; el directorio está acotado (LRU) y se puede limpiar.
      Un ffmpeg que deja de producir salida durante _STALL_S segundos se
      considera colgado y se mata: ninguna conversión queda trabajando
      indefinidamente en segundo plano.
"""
from __future__ import annotations

import hashlib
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
# Códecs con decodificador POSIBLE según la máquina (no garantía): HEVC en
# Windows se decodifica con el códec del sistema o la extensión HEVC de
# Edge. canPlayType NO es prueba (devuelve "" aunque el decodificador
# exista), así que se INTENTA el original y el navegador vota: si dispara
# error 3/4 al decodificar, el visor transcodifica (respaldo existente).
INTENTABLES_NATIVO = {"hevc"}
# Contenedores que el <video> de Chromium acepta. La extensión NO garantiza
# el códec: esto es solo la primera barrera; el códec real (ffprobe) manda.
CONTENEDOR_WEB = {".mp4", ".m4v", ".mov", ".webm", ".ogv", ".ogg"}

_PRESUPUESTO_BYTES = 3 * 1024 * 1024 * 1024  # LRU del caché: 3 GB
# Segundos sin salida de ffmpeg antes de considerar el proceso colgado. Con
# -progress pipe:1 ffmpeg emite líneas con regularidad mientras avanza; un
# silencio así de largo es un bloqueo (E/S, códec roto), no lentitud.
_STALL_S = 120

# Registro de archivos parciales propiedad de trabajadores vivos. Una
# instancia nueva de CacheVideos (p. ej. tras un cambio de catálogo, D-1)
# no debe borrarlos como huérfanos: la conversión sigue en vuelo. En
# Windows el proceso de ffmpeg mantiene el archivo abierto y lo protege,
# pero el registro hace la protección explícita y no depende del bloqueo
# de archivos de la plataforma.
_PARTS_VIVOS: set = set()
_PARTS_LOCK = threading.Lock()

# Registro de conversiones en vuelo por (directorio de caché, fid, clave
# canónica de fuente+versión). Permite reutilizar el trabajo en curso tras
# un cambio de catálogo (D-1): volver al catálogo original antes de que
# termine la conversión NO debe arrancar un segundo ffmpeg sobre el MISMO
# archivo parcial. El valor es el dict de estado del trabajador dueño
# (compartido por referencia: la instancia que reutiliza lee el estado en
# vivo). El alta es atómica con la comprobación (bajo _TRABAJOS_LOCK), así
# dos instancias nunca arrancan la misma versión a la vez.
_TRABAJOS_VIVOS: dict = {}
_TRABAJOS_LOCK = threading.Lock()

# Centinela de auto-detección: distingue «no se pasó argumento» (buscar en el
# sistema) de «None explícito» (no disponible), que es el contrato documentado.
class _Auto:
    __slots__ = ()


_AUTO = _Auto()

# CREATE_NO_WINDOW solo existe en Windows: se pasa con getattr(..., 0), que en
# POSIX da 0 (Popen/run lo aceptan e ignoran) sin ramificar ni ensuciar el
# chequeo de tipos con spreads.


def clave_original(ruta, stat) -> str:
    """Identidad canónica de un original: fuente + versión de alta resolución.

    La clave del caché debe distinguir dos archivos con el mismo
    (fid, mtime, tamaño) en catálogos distintos y detectar reescrituras
    dentro del mismo segundo, por eso combina la ruta resuelta con
    `mtime_ns` y el tamaño. La ruta entra CON SU CAJA ORIGINAL: en un
    filesystem sensible a mayúsculas «A.mov» y «a.mov» son archivos
    DISTINTOS y convertirla a minúsculas les daría la misma clave
    (compartirían entrada aunque tuvieran el mismo tamaño y mtime, y el
    re-stat de publicación no podría distinguirlos). Coste acotado del
    lado opuesto: el mismo archivo referenciado con otra caja se
    transcodifica de nuevo y la entrada vieja se purga al publicar la
    nueva (_limpiar_viejos, por fid). Determinista y sin fuga: el digest
    no revela la ruta, que tampoco entra en el nombre del fichero de
    caché.
    """
    r = Path(ruta)
    try:
        r = r.resolve()
    except OSError:
        pass
    materia = f"{str(r)}|{int(stat.st_mtime_ns)}|{int(stat.st_size)}"
    return hashlib.sha256(materia.encode("utf-8")).hexdigest()


def nombre_cache(fid, clave) -> str:
    """Nombre canónico del MP4 transcodificado de una versión concreta.

    El nombre deriva de la clave canónica del original (`clave_original`):
    cambia la fuente o la versión, cambia el nombre, así que una entrada
    ajena u obsoleta no puede servirse por accidente. Única fuente de la
    fórmula: `CacheVideos` escribe con ella y el servidor de medios la usa
    para resolver la ruta /c — si divergen, el visor serviría videos de
    otro catálogo o versiones anteriores.
    """
    return f"v{int(fid)}_{clave}.mp4"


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
        # transcodificaciones vivas en el constructor). Los parciales
        # registrados en _PARTS_VIVOS pertenecen a trabajadores vivos (p.
        # ej. en vuelo durante un cambio de catálogo, D-1): no se tocan.
        try:
            for p in self.dir.glob("v*.part"):
                with _PARTS_LOCK:
                    if p in _PARTS_VIVOS:
                        continue
                try:
                    p.unlink()
                except OSError:
                    pass
        except OSError:
            pass
        # Instancia separada del catálogo activo (D-1): ver desconectar().
        self._desconectado = False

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

    def intentable_nativo(self, info, ext) -> bool:
        """¿Merece la pena INTENTAR el original en el <video> del navegador?

        No es una garantía: es un intento. Contenedor web + audio conocido
        apto + (sin veredicto de códec o códec con decodificador posible
        según la máquina, p. ej. HEVC). El oráculo es el navegador — si
        dispara error 3/4 al decodificar, el visor pasa a la
        transcodificación (o a un error honesto si no hay ffmpeg). Sin
        sonda (ffprobe ausente o falló) tampoco hay veredicto: se intenta.
        """
        if ext not in CONTENEDOR_WEB:
            return False
        if info is None:
            return True
        return info.get("video") in INTENTABLES_NATIVO \
            and info.get("audio") in AUDIO_NATIVO

    def puede_reproducir(self, ruta) -> bool:
        """¿Hay camino a reproducción? nativo, intento nativo, transcodificable o cacheado."""
        ext = Path(ruta).suffix.lower()
        info = self.sondar(ruta)
        if info and self.es_nativo_web(info) and ext in CONTENEDOR_WEB:
            return True
        if self.intentable_nativo(info, ext):
            # hay intento posible (el navegador decide); si falla hay
            # transcodificación con ffmpeg o error honesto
            return True
        return bool(self.ffmpeg)  # con ffmpeg siempre hay transcodificación posible

    # --- caché ------------------------------------------------------------------
    def _nombre(self, fid, clave) -> str:
        return nombre_cache(fid, clave)

    def existente(self, fid, mtime, tam, ruta=None):
        """MP4 transcodificado vigente para la versión dada, o None.

        `ruta` es necesaria para probar la identidad: sin la fuente no se
        puede recalcular la clave canónica y una colisión de fid de otro
        catálogo acertaría — sin fuente la respuesta es None (mejor
        transcodificar de nuevo que servir el vídeo equivocado). Si el
        (mtime, tamaño) dados no coinciden con el disco, la vista del
        llamador quedó obsoleta: también None.
        """
        if ruta is None:
            return None
        try:
            st = os.stat(ruta)
        except OSError:
            return None
        if int(st.st_mtime) != int(mtime) or st.st_size != int(tam):
            return None
        p = self.dir / nombre_cache(fid, clave_original(ruta, st))
        return p if p.is_file() else None

    def _limpiar_viejos(self, fid, excepto: Path):
        """Retira otras entradas del mismo fid (versiones viejas).

        En el caché plano compartido también borra entradas de OTRA fuente
        con el fid homónimo (colisión entre catálogos): raro, y la
        corrección se conserva porque la identidad se verifica en cada
        lectura — solo cuesta retranscodificar esa entrada.
        """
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

    def desconectar(self) -> None:
        """Marca la instancia como separada del catálogo activo (D-1).

        Las conversiones que ya estaban en vuelo siguen terminando y
        publican SU entrada bajo la clave canónica (disponible si se vuelve
        a ese catálogo), pero al hacerlo no tocan la caché compartida del
        catálogo activo: ni purgan entradas de fid homónimo
        (``_limpiar_viejos`` es por fid, no por clave, y borraría la entrada
        del fid para el catálogo nuevo), ni expulsan por LRU, ni escriben
        estado más allá de esta instancia separada. Así el trabajo anterior
        a un cambio de catálogo no puede borrar, reemplazar ni alterar la
        entrada del catálogo activo.
        """
        self._desconectado = True

    def iniciar(self, fid, ruta, mtime, tam) -> dict:
        """Arranca (o consulta) la transcodificación de `ruta` para fid.

        Deduplicado: un solo proceso ffmpeg por (archivo, versión); llamadas
        repetidas solo leen el estado. El estado se consulta con `estado()`.
        """
        fid = int(fid)
        ruta = Path(ruta)
        with self._lock:
            # 1) ¿ya está en caché la versión vigente del archivo?
            p = self.existente(fid, mtime, tam, ruta)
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
            #    Deduplicación ENTRE instancias (cambio de catálogo, D-1):
            #    si una conversión con la MISMA clave canónica (fuente +
            #    versión) sigue viva en OTRA instancia — p. ej. la anterior
            #    a un A→B→A —, se reutiliza su trabajo en vez de arrancar
            #    un segundo ffmpeg sobre el mismo archivo parcial.
            try:
                clave = clave_original(ruta, os.stat(ruta))
            except OSError:
                clave = None  # sin fuente verificable no se puede deduplicar
            reg = (str(self.dir), fid, clave) if clave is not None else None
            h = self._nuevo(fid)
            if reg is not None:
                with _TRABAJOS_LOCK:
                    h_vivo = _TRABAJOS_VIVOS.get(reg)
                    if h_vivo is not None and h_vivo.get("estado") == "trabajando":
                        # El trabajo en curso es de otra instancia: se adopta
                        # su dict de estado (mismo proceso, lectura en vivo).
                        self._hijos[fid] = h_vivo
                        return self._estado_locked(h_vivo)
                    _TRABAJOS_VIVOS[reg] = h
            h["thread"] = threading.Thread(
                target=self._trabajador,
                args=(fid, str(ruta), int(mtime), int(tam), reg, h),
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

    def _trabajador(self, fid, ruta, mtime, tam, reg=None, reg_h=None):
        """Envoltura que registra el parcial como vivo mientras la conversión
        dure y lo desregistra al terminar, sea cual sea el resultado: una
        instancia nueva (p. ej. tras un cambio de catálogo, D-1) no debe
        borrarlo como huérfano en su constructor. También desregistra el
        trabajo del registro compartido — solo si la entrada sigue siendo
        suya (otra instancia pudo reemplazarla tras un estado terminal).
        """
        part = None
        try:
            st0 = os.stat(ruta)
            # Mismo nombre que el trabajador calcula de la fuente real; si la
            # fuente cambiara entre medias, la entrada simplemente queda sin
            # proteger (igual que antes del registro, sin empeorar).
            part = self.dir / (nombre_cache(fid, clave_original(ruta, st0)) + ".part")
            with _PARTS_LOCK:
                _PARTS_VIVOS.add(part)
        except OSError:
            part = None
        try:
            self._trabajador_impl(fid, ruta, mtime, tam)
        finally:
            if part is not None:
                with _PARTS_LOCK:
                    _PARTS_VIVOS.discard(part)
            if reg is not None:
                with _TRABAJOS_LOCK:
                    if _TRABAJOS_VIVOS.get(reg) is reg_h:
                        del _TRABAJOS_VIVOS[reg]

    def _trabajador_impl(self, fid, ruta, mtime, tam):
        try:
            st0 = os.stat(ruta)
        except OSError:
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    h["estado"] = "error"
                    h["mensaje"] = "El archivo ya no existe en disco."
            return
        # La identidad se calcula de la fuente real (ruta resuelta + stat de
        # alta resolución), no de los argumentos del llamador: el nombre debe
        # coincidir con el que recalcula el servidor de medios al servir /c.
        nombre = nombre_cache(fid, clave_original(ruta, st0))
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
            # El original no debe haber cambiado durante la conversión: si lo
            # hizo, el contenido no corresponde a ninguna versión vigente y
            # publicarlo sería servir un vídeo equivocado.
            try:
                st1 = os.stat(ruta)
            except OSError:
                st1 = None
            if (st1 is None or st1.st_mtime_ns != st0.st_mtime_ns
                    or st1.st_size != st0.st_size):
                try:
                    part.unlink()
                except OSError:
                    pass
                with self._lock:
                    h = self._hijos.get(fid)
                    if h:
                        h["estado"] = "error"
                        h["mensaje"] = ("El archivo cambió durante la "
                                        "conversión; no se publicó nada. "
                                        "Reintenta la reproducción.")
                return
            if self._desconectado and final.is_file():
                # Trabajo antiguo (D-1): el catálogo activo YA tiene
                # publicada esta MISMA versión (p. ej. el trabajo se
                # reutilizó y la entrada se publicó mientras tanto). El
                # trabajo antiguo no la reemplaza: descarta su parcial y
                # termina «listo» — la entrada vigente es la publicada.
                try:
                    part.unlink()
                except OSError:
                    pass
                with self._lock:
                    h = self._hijos.get(fid)
                    if h:
                        h["estado"], h["progreso"], h["mensaje"] = "listo", 100, ""
                return
            try:
                os.replace(part, final)      # publicación atómica del caché
            except OSError as exc:
                # Windows puede negar el rename (antivirus, destino bloqueado).
                # La excepción NO puede escapar del hilo: dejaría el fid
                # «trabajando» para siempre y bloquearía reintentos. Se
                # conserva la entrada final anterior si existe, se limpia solo
                # el parcial propio y el estado queda reintentable.
                try:
                    part.unlink()
                except OSError:
                    pass
                with self._lock:
                    h = self._hijos.get(fid)
                    if h:
                        h["estado"] = "error"
                        h["mensaje"] = ("La conversión terminó pero no se pudo "
                                        f"publicar en el caché: {exc}")
                return
            if self._desconectado:
                # El catálogo cambió mientras esta conversión estaba en vuelo
                # (D-1): la entrada se publica bajo su clave canónica (queda
                # disponible si se vuelve a ese catálogo), pero la caché
                # compartida del catálogo activo no se toca: ni purga de
                # entradas de fid homónimo (borraría la entrada del fid para
                # el catálogo activo), ni expulsión por LRU, ni estado más
                # allá de esta instancia ya separada.
                with self._lock:
                    h = self._hijos.get(fid)
                    if h:
                        h["estado"], h["progreso"], h["mensaje"] = "listo", 100, ""
                return
            self._limpiar_viejos(fid, final)
            try:
                tam_pub = final.stat().st_size
            except OSError:
                tam_pub = 0
            self._evict_lru()
            # «Listo» solo si la entrada publicada sigue disponible después
            # de aplicar el límite: con un presupuesto menor que el archivo,
            # el LRU acaba de borrarla. Anunciar «listo» igualmente enviaría
            # al visor a pedir /c (404) y a transcodificar en bucle.
            if not final.is_file():
                with self._lock:
                    h = self._hijos.get(fid)
                    if h:
                        h["estado"] = "error"
                        h["mensaje"] = (
                            "La conversión terminó pero no cabe en el caché: "
                            f"el MP4 pesa {tam_pub / 1048576:.1f} MB y el "
                            "presupuesto es "
                            f"{self.presupuesto / 1048576:.0f} MB; se descartó "
                            "para no superarlo. Libera espacio o aumenta el "
                            "presupuesto e inténtalo de nuevo.")
                return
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