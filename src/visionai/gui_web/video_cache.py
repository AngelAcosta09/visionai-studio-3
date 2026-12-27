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


def nombre_hls(fid, clave, inicio_ms: int = 0) -> str:
    """Nombre del directorio del flujo HLS: misma identidad que `nombre_cache`.

    Fase 4.3: el directorio hls_<fid>_<clave> vive junto a los MP4 del
    caché; la clave deriva de la fuente resuelta + stat, así que una
    versión anterior o un fid de otro catálogo nunca sirve un flujo
    equivocado. Con `inicio_ms > 0` (salto libre en barra), añade `_s<ms>`
    para aislar el nuevo tramo sin colisionar con el flujo anterior.
    """
    off = max(0, int(inicio_ms or 0))
    return f"hls_{int(fid)}_{clave}_s{off}" if off > 0 else f"hls_{int(fid)}_{clave}"


def _es_10bit(pix) -> bool:
    """¿Pix_fmt de 10 o más bits? (Fase 4.2)

    WebView2 no decodifica HEVC/H.264 en 10 bits aunque el códec figure
    entre los «nativos»: detectar «10le»/«p010»/… en la sonda evita el
    fallo lento del navegador y decide la conversión desde el principio.
    """
    p = (pix or "").lower()
    return any(t in p for t in ("10le", "10be", "12le", "12be", "p010", "p012"))


def _es_pix_incompatible(pix) -> bool:
    """¿Pix_fmt incompatible con los decodificadores nativos de WebView2?

    Además de 10/12 bits, formatos 4:2:2, 4:4:4 o RGB planar suelen fallar
    o dejar pantalla negra en Chromium/WebView2 en Windows.
    """
    p = (pix or "").lower()
    return _es_10bit(p) or any(t in p for t in ("422p", "444p", "gbrp"))


def _es_hevc_rango_completo(info) -> bool:
    """Grabaciones de pantalla iOS/Android en HEVC con pix_fmt full-range (yuvj*).

    En WebView2 sobre Windows, el decodificador MediaFoundation HEVC suele
    reproducir el audio AAC sin error 3/4 pero sin entregar fotogramas de vídeo
    (pantalla negra). Pasarlo directo a HLS por GPU evita el fallo silencioso.
    """
    if not info or info.get("video") != "hevc":
        return False
    p = (info.get("pix") or "").lower()
    return p.startswith("yuvj") or (info.get("color_range") or "").lower() == "pc"


#: Encoders H.264 de hardware candidatos, en orden de preferencia (Fase 4.2).
#: El sondeo de `ffmpeg -encoders` ocurre UNA vez por instancia; el primero
#: que figure en el listado gana. Si un encoder sondeado resulta
#: inoperante (sin GPU/driver activo), la transcodificación se reintenta
#: automáticamente con libx264: el fallback es automático.
_ENCODERS_HW = [
    ("h264_nvenc", ["-preset", "p4", "-cq", "23"]),
    ("h264_qsv", ["-preset", "veryfast", "-global_quality", "23"]),
    ("h264_amf", ["-quality", "balanced"]),
    ("h264_videotoolbox", ["-allow_sw", "1"]),
]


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
        self._ffprobe_custom = ffprobe is not _AUTO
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
        self._sondas_en_curso: dict[tuple, threading.Event] = {}
        self._hls = {}        # fid -> estado del flujo HLS progresivo (Fase 4.3)
        self._hw_probed = False   # el sondeo de encoders ocurre una vez (Fase 4.2)
        self._hw_encoder = None   # (nombre, args) del encoder HW sondeado, o None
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
        # Directorios HLS de sesiones muertas (Fase 4.3): los que no
        # pertenecen a trabajadores vivos se borran al arrancar (mismo
        # criterio que los parciales de arriba).
        try:
            for d in self.dir.glob("hls_*"):
                if not d.is_dir():
                    continue
                with _PARTS_LOCK:
                    if d in _PARTS_VIVOS:
                        continue
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
        # Instancia separada del catálogo activo (D-1): ver desconectar().
        self._desconectado = False

    @staticmethod
    def _sondar_pyav(ruta) -> dict | None:
        """Sonda ultrarrápida en proceso (~3–15 ms) con PyAV, sin lanzar subproceso ffprobe."""
        try:
            from . import video_engine
            if not video_engine.disponible():
                return None
            video_engine._cargar_av()
            av_mod = video_engine.av
            if av_mod is None:
                return None
            # 2 MB / 1 s: suficiente para vídeos 4K/HDR o con átomos de metadatos grandes
            # sin encarecer archivos pequeños; si aún así no lee dimensiones, reintentar sin tope.
            for probe_opts in ({"probesize": "2000000", "analyzeduration": "1000000"}, {}):
                with av_mod.open(str(ruta), options=probe_opts) as ic:
                    vs = ic.streams.video[0] if ic.streams.video else None
                    aus = ic.streams.audio[0] if ic.streams.audio else None
                    v_codec = getattr(vs.codec_context, "name", None) if vs is not None else None
                    a_codec = getattr(aus.codec_context, "name", None) if aus is not None else None
                    w = int(vs.codec_context.width or 0) if vs is not None else 0
                    h = int(vs.codec_context.height or 0) if vs is not None else 0
                    pix = getattr(vs.codec_context, "pix_fmt", None) if vs is not None else None
                    cr_raw = getattr(vs.codec_context, "color_range", None) if vs is not None else None
                    # AVColorRange: 2 = JPEG / full-range ("pc"), 1 = MPEG / limited ("tv")
                    color_range = "pc" if cr_raw == 2 else ("tv" if cr_raw == 1 else None)
                    dur_ms = None
                    if ic.duration and ic.duration > 0:
                        dur_ms = int(round(ic.duration / 1000.0))
                    elif vs is not None and vs.duration and vs.time_base:
                        dur_ms = int(round(float(vs.duration * vs.time_base) * 1000.0))
                    if vs is not None and (w <= 0 or h <= 0) and probe_opts:
                        continue
                    if v_codec is None and a_codec is None:
                        if probe_opts:
                            continue
                        return None
                    return {
                        "video": v_codec,
                        "audio": a_codec,
                        "w": w or None,
                        "h": h or None,
                        "pix": pix,
                        "color_range": color_range,
                        "duracion_ms": dur_ms,
                    }
            return None
        except Exception:
            return None

    # --- sondas de códec (la extensión no garantiza nada) ----------------------
    def sondar(self, ruta):
        """{video, audio, w, h, pix, duracion_ms} en proceso vía PyAV (o ffprobe); None si falla.

        Cached por (ruta, mtime, tamaño) con single-flight para que `detalle()`
        y `video_src()` en paralelo jamás abran dos veces el mismo vídeo en disco.
        """
        if not self.sondear_activo:
            return None
        if self._ffprobe_custom and not self.ffprobe:
            return None
        try:
            st = os.stat(ruta)
        except OSError:
            return None
        clave = (str(ruta), st.st_mtime_ns, st.st_size)
        esperar: threading.Event | None = None
        mi_ev: threading.Event | None = None
        with self._lock:
            if clave in self._sondas:
                return self._sondas[clave]
            esperar = self._sondas_en_curso.get(clave)
            if esperar is None:
                mi_ev = threading.Event()
                self._sondas_en_curso[clave] = mi_ev
        if esperar is not None:
            esperar.wait(timeout=10.0)
            with self._lock:
                if clave in self._sondas:
                    return self._sondas[clave]
        info = None
        try:
            if not self._ffprobe_custom:
                info = self._sondar_pyav(ruta)
            if info is None and self.ffprobe:
                try:
                    p = subprocess.run(
                        [self.ffprobe, "-v", "error",
                         "-probesize", "2000000", "-analyzeduration", "1000000",
                         "-show_streams", "-show_format",
                         "-of", "json", str(ruta)],
                        capture_output=True, text=True, timeout=8,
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
                                "color_range": v.get("color_range"),
                                "duracion_ms": int(float(dur) * 1000) if dur else None}
                except Exception:
                    _log.exception("ffprobe falló para %s", ruta)
            with self._lock:
                self._sondas[clave] = info
        finally:
            if mi_ev is not None:
                with self._lock:
                    self._sondas_en_curso.pop(clave, None)
                mi_ev.set()
        return info

    def es_nativo_web(self, info) -> bool:
        """¿El navegador lo decodifica tal cual? (códec real, no extensión).

        Fase 4.2: los pix_fmt de 10+ bits y 4:2:2/4:4:4 quedan excluidos —
        WebView2 no los decodifica aunque el códec figure entre los nativos —;
        la decisión se toma desde la sonda, sin esperar al fallo lento del
        navegador.
        """
        if not info:
            return False
        return info.get("video") in VIDEO_NATIVO \
            and info.get("audio") in AUDIO_NATIVO \
            and not _es_pix_incompatible(info.get("pix"))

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
        if _es_pix_incompatible(info.get("pix")) or _es_hevc_rango_completo(info):
            # 10+ bits, 4:2:2/4:4:4 o HEVC full-range (grabaciones de pantalla
            # iOS): evitar el intento nativo que deja pantalla negra en WebView2.
            return False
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

    # --- codificación elegida (Fase 4.2) -----------------------------------------

    def encoder_video(self):
        """(nombre, args) del encoder H.264: hardware sondeado o libx264.

        El sondeo de `ffmpeg -encoders` ocurre UNA vez por instancia (el
        listado no cambia en runtime). Sin ffmpeg, sin sondeo exitoso o sin
        encoder hardware en el listado → libx264 -preset veryfast -crf 20
        (el comportamiento de siempre). Un encoder sondeado pero
        inoperante (sin GPU/driver activo) hace fallar la transcodificación
        y el worker la reintenta automáticamente con libx264.
        """
        if not self.ffmpeg:
            return "libx264", ["-preset", "veryfast", "-crf", "20"]
        if not self._hw_probed:
            self._hw_probed = True
            try:
                p = subprocess.run([self.ffmpeg, "-hide_banner", "-encoders"],
                                   capture_output=True, text=True, timeout=20,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if p.returncode == 0:
                    listado = p.stdout or ""
                    for nombre, args in _ENCODERS_HW:
                        if nombre in listado:
                            self._hw_encoder = (nombre, list(args))
                            break
            except Exception:
                self._hw_encoder = None  # sondeo fallido: libx264, honesto
        if self._hw_encoder:
            return self._hw_encoder
        return "libx264", ["-preset", "veryfast", "-crf", "20"]

    def _remux_ok(self, info) -> bool:
        """¿Basta remuxar: copiar vídeo + recodificar solo el audio?

        El códec de vídeo ya lo decodifica el navegador (h264/vp9/…) y lo
        que rompe la reproducción es el contenedor o el audio (p. ej. pcm
        dentro de .mov). Copiar el vídeo y recodificar el audio son
        segundos; transcodificar el vídeo completo, minutos.
        """
        if not info or info.get("video") not in VIDEO_NATIVO:
            return False
        return not _es_pix_incompatible(info.get("pix"))

    def _cmd_codificacion(self, ruta, part, enc, enc_args, info):
        """Comando de transcodificación a MP4 (H.264 + AAC), tope 1080p.

        Respeta la orientación: horizontal >1080p -> `scale=-2:1080`; vertical
        (p. ej. 1180x2556 de móvil) -> `scale=1080:-2` (o `scale=-2:1920` si el
        ancho ya cabe en 1080) para no reducir innecesariamente el ancho a 498px.
        """
        ancho = (info or {}).get("w") or 0
        alto = (info or {}).get("h") or 0
        if ancho and alto and alto > ancho:
            if ancho > 1080:
                vf = ["-vf", "scale=1080:-2"]
            elif alto > 1920:
                vf = ["-vf", "scale=-2:1920"]
            else:
                vf = []
        else:
            vf = ["-vf", "scale=-2:1080"] if alto > 1080 else []
        return [self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                "-progress", "pipe:1", "-y", "-i", str(ruta),
                "-map", "0:v:0", "-map", "0:a:0?",
                "-c:v", enc, *enc_args, "-pix_fmt", "yuv420p", *vf,
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                "-f", "mp4", str(part)]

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
        """Borra los más antiguos hasta caber en el presupuesto.

        Fase 4.3: los directorios HLS también cuentan. Los MP4 se ordenan
        por atime (cuándo se sirvieron) y los directorios por mtime (cuándo
        se terminaron de generar).
        """
        try:
            infos = []
            total = 0
            for p in self.dir.glob("v*_*.mp4"):
                try:
                    st = p.stat()
                except OSError:
                    continue
                infos.append((st.st_atime, p, st.st_size))
                total += st.st_size
            for d in self.dir.glob("hls_*"):
                try:
                    if not d.is_dir():
                        continue
                    tam = sum(f.stat().st_size for f in d.glob("*") if f.is_file())
                    infos.append((d.stat().st_mtime, d, tam))
                    total += tam
                except OSError:
                    continue
        except OSError:
            return
        if total <= self.presupuesto:
            return
        for _, p, tam in sorted(infos):
            if total <= self.presupuesto:
                break
            try:
                total -= tam
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink()
            except OSError:
                pass

    def tamaño_total(self) -> int:
        """Bytes del caché: MP4 transcodificados + directorios HLS (Fase 4.3)."""
        try:
            total = sum(p.stat().st_size for p in self.dir.glob("v*_*.mp4")
                        if p.is_file())
            for d in self.dir.glob("hls_*"):
                if d.is_dir():
                    total += sum(f.stat().st_size for f in d.glob("*")
                                 if f.is_file())
            return total
        except OSError:
            return 0

    def limpiar(self) -> tuple:
        """Borra todo el caché (MP4, parciales y directorios HLS).

        Los originales nunca se tocan: el caché es regenerable. Fase 4.3:
        los directorios hls_* también se borran.
        """
        liberados = borrados = 0
        try:
            archivos = list(self.dir.glob("v*_*.mp4")) + list(self.dir.glob("v*.part"))
        except OSError:
            archivos = []
        for p in archivos:
            try:
                liberados += p.stat().st_size
                p.unlink()
                borrados += 1
            except OSError:
                pass
        try:
            dirs = list(self.dir.glob("hls_*"))
        except OSError:
            dirs = []
        for d in dirs:
            try:
                if not d.is_dir():
                    continue
                liberados += sum(f.stat().st_size for f in d.glob("*") if f.is_file())
                shutil.rmtree(d, ignore_errors=True)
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
        out = {"estado": h["estado"], "progreso": int(h["progreso"]),
               "mensaje": h["mensaje"]}
        if h.get("duracion_ms"):
            out["duracion_ms"] = int(h["duracion_ms"])
        if "inicio_ms" in h:
            out["inicio_ms"] = int(h.get("inicio_ms") or 0)
        return out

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
        # Codificación elegida (Fase 4.2): si el códec de vídeo ya es
        # nativo y lo que rompe la reproducción es el contenedor o el
        # audio, remux (copiar vídeo + recodificar audio); si no,
        # transcodificar con el encoder hardware sondeado (o libx264),
        # con tope de 1080p.
        hw = False
        if self._remux_ok(info):
            cmd = [self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                   "-progress", "pipe:1", "-y", "-i", str(ruta),
                   "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "copy",
                   "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                   "-f", "mp4", str(part)]
        else:
            enc, enc_args = self.encoder_video()
            hw = enc != "libx264"
            cmd = self._cmd_codificacion(ruta, part, enc, enc_args, info)
        code, lineas_err, stall = self._ejecutar_ffmpeg(cmd, fid, dur, self._hijos)
        if code != 0 and not stall and hw and not self._cancelado(self._hijos, fid):
            # Encoder hardware sondeado pero inoperante (sin GPU/driver
            # activo): el fallback automático es libx264 (Fase 4.2).
            cmd = self._cmd_codificacion(ruta, part, "libx264",
                                         ["-preset", "veryfast", "-crf", "20"], info)
            code, lineas_err, stall = self._ejecutar_ffmpeg(cmd, fid, dur, self._hijos)
        if self._cancelado(self._hijos, fid):
            # cancelar(): el visor se cerró o se navegó; el trabajo se
            # descarta y el estado queda «cancelado», no «error».
            try:
                part.unlink()
            except OSError:
                pass
            with self._lock:
                h = self._hijos.get(fid)
                if h:
                    h["estado"], h["progreso"], h["mensaje"] = "cancelado", 0, ""
            return
        # (el consumo de la salida de ffmpeg —cola con timeout, detección
        # de colgado y parseo de progreso— vive en _ejecutar_ffmpeg,
        # compartido con el worker HLS)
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
                                    else f"No se pudo transcodificar (código {code})")

    # --- ejecución de ffmpeg (compartida MP4/HLS, Fase 4.2) ----------------------
    def _ejecutar_ffmpeg(self, cmd, fid, dur, registro, hls_dir=None, target_h=None):
        """Lanza `cmd` y devuelve (code, lineas_err, stall); anota en `registro`.

        La stdout se consume con un hilo y timeout: un ffmpeg colgado (sin
        salida durante _STALL_S segundos) se detecta y se mata aquí, así
        ningún trabajo queda bloqueado para siempre. `registro` es el dict
        de estados (self._hijos o self._hls) donde se anota el progreso y
        se deja el proceso registrado para que cancelar() pueda matarlo.

        `hls_dir` (Fase 4.3): directorio de salida del muxer HLS; en cuanto
        aparece su index.m3u8 (primer segmento codificado) el estado pasa a
        «streaming» — el visor puede conectar hls.js sin esperar al final.
        """
        def _entry():
            return target_h if target_h is not None else registro.get(fid)

        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            with self._lock:
                h = _entry()
                if h:
                    h["estado"], h["mensaje"] = "error", f"No se pudo iniciar ffmpeg: {exc}"
            return -1, [f"No se pudo iniciar ffmpeg: {exc}"], False
        with self._lock:
            h = _entry()
            if h:
                if h.get("cancelar"):
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return -1, [], False
                h["proc"] = proc  # cancelar() lo mata desde fuera
        # Hilo lector: la stdout va a una cola y este hilo solo la consume
        # CON TIMEOUT. El sentinel None marca el fin real de la salida.
        salida = proc.stdout
        if salida is None:
            with self._lock:
                h = _entry()
                if h:
                    h["estado"] = "error"
                    h["mensaje"] = "ffmpeg no abrió la salida de progreso."
            return -1, ["ffmpeg no abrió la salida de progreso."], False
        cola = queue.Queue()

        def _leer():
            try:
                for linea in salida:
                    cola.put(linea)
            except Exception:
                pass
            finally:
                cola.put(None)

        threading.Thread(target=_leer, daemon=True,
                         name=f"video-ffmpeg-lec-{fid}").start()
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
                                h = _entry()
                                if h:
                                    h["progreso"] = pct
                    if hls_dir is not None:
                        with self._lock:
                            h = _entry()
                            if (h and h.get("estado") == "trabajando"
                                    and not h.get("cancelar")
                                    and (hls_dir / "index.m3u8").is_file()):
                                h["estado"] = "streaming"  # primer segmento listo
                    continue
                if s.startswith(("progress=", "total_size=", "bitrate=",
                                 "speed=", "eta=", "dup_frames=", "drop_frames=",
                                 "frame=", "video:", "stream_")):
                    if hls_dir is not None:
                        with self._lock:
                            h = _entry()
                            if (h and h.get("estado") == "trabajando"
                                    and not h.get("cancelar")
                                    and (hls_dir / "index.m3u8").is_file()):
                                h["estado"] = "streaming"
                    continue  # resto del protocolo -progress: no es un error
                lineas_err.append(s)  # -loglevel error: lo demás es un error real
            code = proc.wait()
        except Exception:
            code = -1
            _log.exception("ffmpeg falló para el fid %s", fid)
        finally:
            with self._lock:
                h = _entry()
                if h and h.get("proc") is proc:
                    h.pop("proc", None)
        return code, lineas_err, stall

    def _cancelado(self, registro, fid, target_h=None) -> bool:
        """¿cancelar() marcó el trabajo de `fid` en `registro`?"""
        with self._lock:
            h = target_h if target_h is not None else registro.get(fid)
            return bool(h and h.get("cancelar"))

    # --- flujo HLS progresivo (Fase 4.3 + seek libre por -ss) -------------------
    def iniciar_hls(self, fid, ruta, mtime, tam, inicio_s: float = 0.0):
        """Arranca (o consulta) el flujo HLS progresivo de `ruta` desde `inicio_s`.

        Con `inicio_s > 0` hace seek instantáneo (-ss antes de -i) para saltar a
        cualquier minuto/segundo exacto del vídeo sin esperar a transcodificar
        todo el archivo desde el principio. Si había un flujo previo en otro
        punto temporal, lo cancela limpiamente y arranca el nuevo al instante.
        """
        fid = int(fid)
        ruta = Path(ruta)
        inicio_ms = max(0, int(round(float(inicio_s or 0.0) * 1000)))
        with self._lock:
            h = self._hls.get(fid)
            mismo_punto = h is not None and int(h.get("inicio_ms") or 0) == inicio_ms
            if h and mismo_punto and h.get("estado") in ("trabajando", "streaming"):
                return self._estado_locked(h)
            if h and mismo_punto and h.get("estado") == "listo":
                try:
                    nombre = nombre_hls(fid, clave_original(ruta, os.stat(ruta)), inicio_ms)
                except OSError:
                    nombre = None
                if nombre and (self.dir / nombre / "index.m3u8").is_file():
                    return self._estado_locked(h)
            # Si cambia el punto de inicio (salto libre en barra), cancelar el
            # flujo anterior de este fid antes de lanzar el nuevo.
            if h and not mismo_punto and h.get("estado") in ("trabajando", "streaming"):
                h["cancelar"] = True
                proc_ant = h.get("proc")
                if proc_ant is not None:
                    try:
                        proc_ant.kill()
                    except Exception:
                        pass
            if not self.ffmpeg:
                return {"estado": "error", "progreso": 0,
                        "mensaje": ("No se encontró ffmpeg en este equipo: no se "
                                    "puede generar el flujo progresivo.")}
            if not ruta.is_file():
                return {"estado": "error", "progreso": 0,
                        "mensaje": "El archivo ya no existe en disco."}
            try:
                clave = clave_original(ruta, os.stat(ruta))
            except OSError:
                clave = None
            # Si ya existe en disco un flujo terminado para este mismo punto, reutilizarlo
            if clave is not None:
                dir_ex = self.dir / nombre_hls(fid, clave, inicio_ms)
                if (dir_ex / "index.m3u8").is_file() and h is None:
                    pass  # se regenera si pudo quedar incompleto; si ya hay vivo, abajo
            reg = (str(self.dir), fid, clave, "hls", inicio_ms) if clave is not None else None
            h = {"estado": "trabajando", "progreso": 0, "mensaje": "",
                 "inicio_ms": inicio_ms, "thread": None}
            if reg is not None:
                with _TRABAJOS_LOCK:
                    vivo = _TRABAJOS_VIVOS.get(reg)
                    if (vivo is not None and not vivo.get("cancelar")
                            and vivo.get("estado") in ("trabajando", "streaming")):
                        self._hls[fid] = vivo  # misma fuente y mismo punto: se reutiliza
                        return self._estado_locked(vivo)
                    _TRABAJOS_VIVOS[reg] = h
            self._hls[fid] = h
            h["thread"] = threading.Thread(
                target=self._trabajador_hls, args=(fid, str(ruta), reg, h, inicio_ms),
                daemon=True, name=f"video-hls-{fid}")
            h["thread"].start()
            return self._estado_locked(h)

    def estado_hls(self, fid) -> dict:
        """Estado del flujo HLS de `fid`: trabajando/streaming/listo/error."""
        with self._lock:
            h = self._hls.get(int(fid))
            if not h:
                return {"estado": "desconocido", "progreso": 0, "mensaje": ""}
            return self._estado_locked(h)

    def cancelar(self, fid) -> bool:
        """Cancela el trabajo en curso de `fid` (MP4 o HLS), si lo hay.

        El visor lo llama al cerrarse o navegar: se marca el trabajo y se
        mata el proceso ffmpeg; el worker limpia sus parciales/directorios
        al verse cancelado y el estado queda «cancelado» (reintentable).
        """
        fid = int(fid)
        with self._lock:
            for registro in (self._hijos, self._hls):
                h = registro.get(fid)
                if h and h.get("estado") in ("trabajando", "streaming"):
                    h["cancelar"] = True
                    proc = h.get("proc")
                    if proc is not None:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                    return True
        return False

    def _trabajador_hls(self, fid, ruta, reg=None, reg_h=None, inicio_ms: int = 0):
        """Genera el flujo HLS de `ruta` desde `inicio_ms` en hls_<fid>_<clave>[_s<ms>].

        Mismo encoder que la transcodificación MP4 (hardware o libx264) y
        el mismo tope de 1080p; los segmentos se publican conforme se
        codifican (-hls_time 2), así el visor reproduce en ~1-2 s tanto al
        abrir como al saltar a cualquier minuto/segundo exacto (-ss antes de -i).
        """
        directorio = None
        inicio_ms = max(0, int(inicio_ms or 0))
        ss_args = ["-ss", f"{inicio_ms / 1000.0:.3f}"] if inicio_ms > 0 else []
        try:
            try:
                st0 = os.stat(ruta)
                nombre = nombre_hls(fid, clave_original(ruta, st0), inicio_ms)
            except OSError:
                with self._lock:
                    h = reg_h if reg_h is not None else self._hls.get(fid)
                    if h:
                        h["estado"], h["mensaje"] = "error", "El archivo ya no existe en disco."
                return
            directorio = self.dir / nombre
            with _PARTS_LOCK:
                _PARTS_VIVOS.add(directorio)
            if directorio.is_dir():
                shutil.rmtree(directorio, ignore_errors=True)
            directorio.mkdir(parents=True, exist_ok=True)
            info = self.sondar(ruta)
            dur = (info or {}).get("duracion_ms")
            if dur:
                with self._lock:
                    h = reg_h if reg_h is not None else self._hls.get(fid)
                    if h:
                        h["duracion_ms"] = int(dur)
            dur_tramo = max(1000, int(dur) - inicio_ms) if dur else None
            ancho = (info or {}).get("w") or 0
            alto = (info or {}).get("h") or 0
            # Tope 1080p respetando orientación: 4K horizontal -> 1920x1080,
            # 4K vertical (p. ej. 2160x3840 de iPhone) -> 1080x1920.
            max_lado = max(ancho, alto)
            vf = (
                ["-vf", "scale=w='if(gt(iw,ih),-2,min(1080,iw))':h='if(gt(iw,ih),min(1080,ih),-2)'"]
                if max_lado > 1920 or (min(ancho, alto) > 1080 if ancho and alto else alto > 1080)
                else []
            )

            def _cmd_hls_remux():
                return [self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-probesize", "500000", "-analyzeduration", "1000000",
                        *ss_args, "-progress", "pipe:1", "-y", "-i", ruta,
                        "-map", "0:v:0", "-map", "0:a:0?",
                        "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k",
                        "-f", "hls", "-hls_playlist_type", "event",
                        "-hls_time", "1", "-hls_list_size", "0",
                        "-hls_flags", "append_list+temp_file",
                        "-hls_segment_filename", str(directorio / "seg_%04d.ts"),
                        str(directorio / "index.m3u8")]

            def _hls_enc_args(enc, base_args):
                # Arranque ultrarrápido para HLS: sin B-frames (-bf 0), GOP corto (~1 s)
                # y preset de baja latencia para publicar el primer segmento en <1 s.
                if enc == "h264_nvenc":
                    return ["-preset", "p1", "-tune", "ll", "-rc", "vbr", "-cq", "23", "-bf", "0", "-g", "30"]
                if enc == "libx264":
                    return ["-preset", "ultrafast", "-tune", "zerolatency", "-crf", "22", "-bf", "0", "-g", "30"]
                return [*base_args, "-g", "30"]

            def _cmd_hls(enc, enc_args, hwdec=False):
                pre = ["-hwaccel", "cuda"] if (hwdec and enc == "h264_nvenc") else []
                return [self.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-probesize", "500000", "-analyzeduration", "1000000",
                        *ss_args, *pre, "-progress", "pipe:1", "-y", "-i", ruta,
                        "-map", "0:v:0", "-map", "0:a:0?",
                        "-c:v", enc, *_hls_enc_args(enc, enc_args), "-pix_fmt", "yuv420p", *vf,
                        "-c:a", "aac", "-b:a", "192k",
                        "-f", "hls", "-hls_playlist_type", "event",
                        "-hls_time", "1", "-hls_list_size", "0",
                        "-hls_flags", "append_list+temp_file",
                        "-hls_segment_filename", str(directorio / "seg_%04d.ts"),
                        str(directorio / "index.m3u8")]

            code, lineas_err, stall = -1, [], False
            if self._remux_ok(info):
                # Vídeo ya nativo (H.264/8-bit): remux sin recodificar vídeo (~10-30x más rápido)
                code, lineas_err, stall = self._ejecutar_ffmpeg(
                    _cmd_hls_remux(), fid, dur_tramo, self._hls, hls_dir=directorio, target_h=reg_h)
                if code != 0 and not stall and not self._cancelado(self._hls, fid, target_h=reg_h):
                    shutil.rmtree(directorio, ignore_errors=True)
                    directorio.mkdir(parents=True, exist_ok=True)
            if code != 0 and not stall and not self._cancelado(self._hls, fid, target_h=reg_h):
                enc, enc_args = self.encoder_video()
                hw = enc != "libx264"
                # 1) Intento con decodificación HW (NVDEC) + codificación HW (NVENC)
                if enc == "h264_nvenc":
                    code, lineas_err, stall = self._ejecutar_ffmpeg(
                        _cmd_hls(enc, enc_args, hwdec=True), fid, dur_tramo, self._hls,
                        hls_dir=directorio, target_h=reg_h)
                    if code != 0 and not stall and not self._cancelado(self._hls, fid, target_h=reg_h):
                        shutil.rmtree(directorio, ignore_errors=True)
                        directorio.mkdir(parents=True, exist_ok=True)
                        code, lineas_err, stall = self._ejecutar_ffmpeg(
                            _cmd_hls(enc, enc_args, hwdec=False), fid, dur_tramo, self._hls,
                            hls_dir=directorio, target_h=reg_h)
                else:
                    code, lineas_err, stall = self._ejecutar_ffmpeg(
                        _cmd_hls(enc, enc_args, hwdec=False), fid, dur_tramo, self._hls,
                        hls_dir=directorio, target_h=reg_h)
                if code != 0 and not stall and hw and not self._cancelado(self._hls, fid, target_h=reg_h):
                    shutil.rmtree(directorio, ignore_errors=True)
                    directorio.mkdir(parents=True, exist_ok=True)
                    code, lineas_err, stall = self._ejecutar_ffmpeg(
                        _cmd_hls("libx264", ["-preset", "veryfast", "-crf", "20"], hwdec=False),
                        fid, dur_tramo, self._hls, hls_dir=directorio, target_h=reg_h)
            with self._lock:
                h = reg_h if reg_h is not None else self._hls.get(fid)
                if h:
                    if h.get("cancelar"):
                        h["estado"], h["progreso"], h["mensaje"] = "cancelado", 0, ""
                    elif code == 0 and (directorio / "index.m3u8").is_file():
                        h["estado"], h["progreso"], h["mensaje"] = "listo", 100, ""
                    elif stall:
                        h["estado"], h["mensaje"] = "error", ("El flujo HLS está tardando "
                                                              "demasiado; se ha detenido.")
                    else:
                        texto = " ".join(lineas_err)[-400:].strip()
                        h["estado"] = "error"
                        h["mensaje"] = (f"No se pudo generar el flujo HLS. {texto}" if texto
                                        else f"No se pudo generar el flujo HLS (código {code})")
        except Exception:
            _log.exception("el worker HLS falló para el fid %s", fid)
            with self._lock:
                h = reg_h if reg_h is not None else self._hls.get(fid)
                if h:
                    h["estado"] = "error"
                    h["mensaje"] = "No se pudo generar el flujo HLS."
        finally:
            if directorio is not None:
                with self._lock:
                    h = reg_h if reg_h is not None else self._hls.get(fid)
                    if h and h.get("estado") in ("cancelado", "error"):
                        shutil.rmtree(directorio, ignore_errors=True)
                with _PARTS_LOCK:
                    _PARTS_VIVOS.discard(directorio)
            if reg is not None:
                with _TRABAJOS_LOCK:
                    if _TRABAJOS_VIVOS.get(reg) is reg_h:
                        del _TRABAJOS_VIVOS[reg]