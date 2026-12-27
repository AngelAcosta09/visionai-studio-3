"""Motor interno de reproducción de vídeo de VisionAI (100% autocontenido).

Reproduce y permite saltos instantáneos (<50 ms) a cualquier minuto/segundo en
cualquier formato soportado por FFmpeg/PyAV (4K HEVC 10-bit Dolby Vision .MOV,
HEVC full-range, H.264 4:4:4, MKV, AVI, WMV, ProRes, AV1, VP9, PCM/AC3/DTS…)
sin depender de reproductores externos (sin VLC), sin subprocesos por salto y
sin escribir caché temporal en disco.

Cómo consigue latencia de salto similar o superior a VLC:
1. Mantiene abierto en memoria el `AVFormatContext` del vídeo activo (0 ms de
   re-apertura/parseo del átomo moov de archivos de 2+ GB).
2. Mantiene «caliente» el codificador H.264 por hardware (`h264_nvenc` / QSV /
   AMF, con respaldo `libx264 ultrafast zerolatency`) con `GLOBAL_HEADER`,
   evitando los ~200 ms de reinicialización de CUDA/NVENC en cada salto.
3. En cada salto `stream_fmp4(t_ms)` hace `seek` nativo en el demuxer (~5 ms),
   decodifica con aceleración GPU (NVDEC/D3D11VA o CPU multihilo), aplica la
   rotación `display_matrix` si existe, y multiplexa fragmentos fMP4 directo a
   la respuesta HTTP chunked consumida por MediaSource (MSE) en `<video>`.

Reglas inviolables:
- Los originales NUNCA se modifican (lectura estricta).
- 100 % local, cero red externa.
"""
from __future__ import annotations

import importlib.util
import io
import logging
import math
import os
import struct
import threading
import time
from fractions import Fraction
from pathlib import Path

_log = logging.getLogger("visionai.gui_web.video_engine")

av = None  # type: ignore
HWAccel = None  # type: ignore
_AV_CARGADO = False
_AV_SPEC: bool | None = None
_ENC_PREFERIDO: str | None = None
_DEC_PREFERIDO: str | None = None
_DEC_PROBE_DONE = False


def disponible() -> bool:
    """¿Está disponible PyAV (bibliotecas FFmpeg internas) en el entorno?
    Usa `find_spec` para no cargar DLLs de FFmpeg durante el arranque de la app."""
    global _AV_SPEC
    if _AV_CARGADO:
        return av is not None
    if _AV_SPEC is None:
        try:
            _AV_SPEC = importlib.util.find_spec("av") is not None
        except Exception:
            _AV_SPEC = False
    return bool(_AV_SPEC)


def _cargar_av() -> None:
    """Carga perezosa de `av` y `HWAccel` al abrir el primer flujo de vídeo."""
    global av, HWAccel, _AV_CARGADO, _AV_SPEC
    if _AV_CARGADO:
        return
    try:
        import av as _av  # type: ignore
        from av.codec.hwaccel import HWAccel as _HWAccel  # type: ignore
        av = _av
        HWAccel = _HWAccel
        _AV_SPEC = True
    except Exception:
        av = None  # type: ignore
        HWAccel = None  # type: ignore
        _AV_SPEC = False
    _AV_CARGADO = True


def _rotacion_stream(vs) -> int:
    """Devuelve la rotación horaria (0, 90, 180, 270) necesaria para mostrar
    el vídeo derecho, leída de `display_matrix` o de la etiqueta `rotate`."""
    try:
        sd = getattr(vs.codec_context, "coded_side_data", None) or {}
        dm = sd.get("display_matrix")
        if dm is not None:
            raw = bytes(dm)
            if len(raw) >= 36:
                m = struct.unpack("<9i", raw[:36])
                deg = round(math.degrees(math.atan2(m[1], m[0])))
                deg_norm = ((int(round(deg / 90.0)) * 90) % 360)
                return deg_norm
    except Exception:
        pass
    try:
        rot = vs.metadata.get("rotate")
        if rot is not None:
            return (int(round(float(rot) / 90.0)) * 90) % 360
    except Exception:
        pass
    return 0


def _dimensiones_salida(cod_w: int, cod_h: int, rot_deg: int) -> tuple[int, int, int, int]:
    """Calcula `(pre_w, pre_h, out_w, out_h)` (siempre pares, tope 1080p en el
    lado corto y 1920 en el largo) escalando ANTES de rotar para máxima velocidad."""
    cw = max(2, int(cod_w or 0))
    ch = max(2, int(cod_h or 0))
    # Dimensiones de visualización tras rotación
    disp_w, disp_h = (ch, cw) if rot_deg in (90, 270) else (cw, ch)
    largo = max(disp_w, disp_h)
    corto = min(disp_w, disp_h)
    escala = 1.0
    if largo > 1920:
        escala = min(escala, 1920.0 / largo)
    if corto * escala > 1080:
        escala = min(escala, 1080.0 / corto)
    pre_w = max(2, int(round(cw * escala)) & ~1)
    pre_h = max(2, int(round(ch * escala)) & ~1)
    out_w, out_h = (pre_h, pre_w) if rot_deg in (90, 270) else (pre_w, pre_h)
    return pre_w, pre_h, out_w, out_h


def _avc1_desde_extradata(extradata: bytes | None) -> str:
    """Extrae el perfil/nivel `avc1.PPCCLL` del registro avcC o Annex-B SPS."""
    if not extradata or len(extradata) < 4:
        return "avc1.640028"
    b = bytes(extradata)
    # Formato avcC (configurationVersion == 1)
    if b[0] == 1 and len(b) >= 4:
        return f"avc1.{b[1]:02X}{b[2]:02X}{b[3]:02X}"
    # Formato Annex-B: buscar NAL SPS (tipo 7) tras 00 00 01 o 00 00 00 01
    for pref in (b"\x00\x00\x00\x01", b"\x00\x00\x01"):
        pos = 0
        while True:
            idx = b.find(pref, pos)
            if idx < 0:
                break
            start = idx + len(pref)
            if start + 4 <= len(b) and (b[start] & 0x1F) == 7:
                return f"avc1.{b[start + 1]:02X}{b[start + 2]:02X}{b[start + 3]:02X}"
            pos = start
    return "avc1.640028"


def _crear_encoder_video(out_w: int, out_h: int, fps: int):
    """Abre el codificador H.264 más rápido disponible (GPU primero, CPU fallback)
    dentro de un contenedor plantilla MP4 con `start_encoding()` para que
    `add_stream_from_template` copie el `avcC` (SPS/PPS) exacto sin reabrir el encoder."""
    global _ENC_PREFERIDO
    _cargar_av()
    if av is None:
        raise RuntimeError("PyAV no disponible en este entorno.")
    candidatos = [
        ("h264_nvenc", {
            "preset": "p1", "tune": "ll", "rc": "vbr", "cq": "23",
            "zerolatency": "1", "rc-lookahead": "0", "delay": "0", "forced-idr": "1",
        }),
        ("h264_qsv", {"preset": "veryfast", "global_quality": "23"}),
        ("h264_amf", {"quality": "speed"}),
        ("libx264", {
            "preset": "ultrafast", "tune": "zerolatency", "crf": "23",
        }),
    ]
    if _ENC_PREFERIDO:
        candidatos.sort(key=lambda c: 0 if c[0] == _ENC_PREFERIDO else 1)
    # NVENC rechaza resoluciones muy pequeñas (<160×128); saltar directo a libx264 ahorra ~300 ms
    if out_w < 160 or out_h < 128:
        candidatos = [c for c in candidatos if c[0] != "h264_nvenc"]
    disponibles = getattr(av, "codecs_available", set())
    ultimo_err = None
    for nombre, opts in candidatos:
        if disponibles and nombre not in disponibles:
            continue
        t_oc = None
        try:
            t_buf = io.BytesIO()
            t_oc = av.open(
                t_buf, mode="w", format="mp4",
                options={"movflags": "frag_keyframe+empty_moov+default_base_moof"},
            )
            t_ov = t_oc.add_stream(nombre, rate=fps)
            cctx = t_ov.codec_context
            cctx.width = out_w
            cctx.height = out_h
            cctx.pix_fmt = "yuv420p"
            cctx.time_base = Fraction(1, 90000)
            cctx.max_b_frames = 0
            cctx.gop_size = max(15, fps)
            cctx.flags |= av.codec.context.Flags.global_header
            cctx.options = dict(opts)
            t_oc.start_encoding()
            _ENC_PREFERIDO = nombre
            return t_oc, t_ov, cctx, nombre
        except Exception as exc:
            ultimo_err = exc
            if t_oc is not None:
                try:
                    t_oc.close()
                except Exception:
                    pass
            continue
    raise RuntimeError(f"No se pudo inicializar ningún codificador H.264 interno: {ultimo_err}")


class _PipeCallback(io.RawIOBase):
    """Archivo escribible en memoria que reenvía bytes fMP4 al callback HTTP."""

    def __init__(self, on_write, abort_ev: threading.Event):
        self._on_write = on_write
        self._abort = abort_ev
        self.cerrado = False

    def writable(self) -> bool:
        return True

    def write(self, b) -> int:
        if self._abort.is_set() or self.cerrado:
            raise BrokenPipeError("Flujo cancelado")
        raw = bytes(b)
        if raw:
            self._on_write(raw)
        return len(raw)


class SesionVideoInterna:
    """Sesión persistente para un vídeo abierto en el visor.

    Conserva el demuxer + decodificador HW + codificador H.264 cálidos en RAM
    para que los saltos bruscos de minuto tarden ~15-50 ms en vez de relanzar
    procesos ffmpeg.
    """

    def __init__(self, fid: int, ruta: Path):
        self.fid = int(fid)
        self.ruta = Path(ruta)
        self._stream_lock = threading.Lock()
        self._cancel_lock = threading.Lock()
        self._abort_actual: threading.Event | None = None
        self._cerrada = False
        self.ultimo_uso = time.monotonic()

        self._ic = None
        self._vs = None
        self._aus = None
        self._usa_hw_dec = False
        self._rot_deg = 0
        self._pre_w = 0
        self._pre_h = 0
        self._out_w = 0
        self._out_h = 0
        self._fps = 30
        self._duracion_ms = 0
        self._t_oc = None
        self._t_ov = None
        self._enc = None
        self._enc_nombre = ""
        self._enc_pts = 0
        self._codec_mime = 'video/mp4; codecs="avc1.640028"'
        self._audio_sr = 48000
        self._tiene_audio = False
        self._audio_copia_aac = False
        self._abrir()

    def _abrir(self) -> None:
        global _DEC_PREFERIDO, _DEC_PROBE_DONE
        _cargar_av()
        if av is None:
            raise RuntimeError("PyAV no disponible en este entorno.")
        opts = {"probesize": "2000000", "analyzeduration": "1000000"}
        ic = None
        usa_hw = False
        # Intentar primero el decodificador HW que ya funcionó en este equipo
        orden_dev = ("cuda", "d3d11va", None)
        if _DEC_PROBE_DONE:
            orden_dev = (_DEC_PREFERIDO,) if _DEC_PREFERIDO is None else (_DEC_PREFERIDO, None)
        for dev in orden_dev:
            try:
                if dev is not None and HWAccel is not None:
                    hw = HWAccel(device_type=dev, allow_software_fallback=True)
                    ic = av.open(str(self.ruta), hwaccel=hw, options=opts)
                    usa_hw = True
                else:
                    ic = av.open(str(self.ruta), options=opts)
                    usa_hw = False
                if ic.streams.video:
                    if not _DEC_PROBE_DONE:
                        _DEC_PREFERIDO = dev
                        _DEC_PROBE_DONE = True
                    break
            except Exception:
                if ic is not None:
                    try:
                        ic.close()
                    except Exception:
                        pass
                    ic = None
                    usa_hw = False
        if ic is None or not ic.streams.video:
            raise RuntimeError("No se encontró pista de vídeo legible.")
        # Si 2 MB no bastaron para leer dimensiones (metadatos muy largos o 4K/HDR),
        # reabrir con sonda por defecto de FFmpeg para evitar caer en 2×2 px.
        vs0 = ic.streams.video[0]
        if int(vs0.codec_context.width or 0) <= 0 or int(vs0.codec_context.height or 0) <= 0:
            try:
                ic2 = av.open(str(self.ruta))
                if ic2.streams.video and int(ic2.streams.video[0].codec_context.width or 0) > 0:
                    try:
                        ic.close()
                    except Exception:
                        pass
                    ic = ic2
                    usa_hw = False
                else:
                    ic2.close()
            except Exception:
                pass
        self._ic = ic
        self._usa_hw_dec = usa_hw
        vs = ic.streams.video[0]
        try:
            vs.codec_context.thread_type = "AUTO"
            vs.codec_context.thread_count = min(4, max(1, (os.cpu_count() or 4) // 2))
        except Exception:
            pass
        self._vs = vs
        self._aus = ic.streams.audio[0] if ic.streams.audio else None
        self._tiene_audio = self._aus is not None
        if self._aus is not None:
            sr_orig = int(getattr(self._aus.codec_context, "sample_rate", 48000) or 48000)
            ch_orig = int(getattr(self._aus.codec_context, "channels", 0) or 0)
            prof_a = str(getattr(self._aus.codec_context, "profile", "") or "").lower()
            self._audio_sr = sr_orig if sr_orig in (44100, 48000) else 48000
            # Solo copiar AAC directo cuando es AAC-LC mono/estéreo a 44.1/48 kHz;
            # HE-AAC, 5.1 o tasas atípicas se recodifican a AAC-LC estéreo para que MSE nunca falle.
            self._audio_copia_aac = (
                getattr(self._aus.codec_context, "name", "") == "aac"
                and bool(getattr(self._aus.codec_context, "extradata", None))
                and sr_orig in (44100, 48000)
                and ch_orig in (1, 2)
                and "he" not in prof_a
                and "eld" not in prof_a
            )

        self._rot_deg = _rotacion_stream(vs)
        cw = int(vs.codec_context.width or 0)
        ch = int(vs.codec_context.height or 0)
        self._pre_w, self._pre_h, self._out_w, self._out_h = _dimensiones_salida(cw, ch, self._rot_deg)

        rate = vs.average_rate or vs.guessed_rate
        try:
            fps_f = float(rate) if rate else 30.0
        except Exception:
            fps_f = 30.0
        self._fps = max(15, min(60, int(round(fps_f)) if 5.0 <= fps_f <= 120.0 else 30))

        if ic.duration and ic.duration > 0:
            self._duracion_ms = int(round(ic.duration / 1000.0))
        elif vs.duration and vs.time_base:
            self._duracion_ms = int(round(float(vs.duration * vs.time_base) * 1000.0))

        self._t_oc, self._t_ov, self._enc, self._enc_nombre = _crear_encoder_video(
            self._out_w, self._out_h, self._fps
        )
        avc1 = _avc1_desde_extradata(self._enc.extradata)
        if self._tiene_audio:
            self._codec_mime = f'video/mp4; codecs="{avc1}, mp4a.40.2"'
        else:
            self._codec_mime = f'video/mp4; codecs="{avc1}"'

    @property
    def duracion_ms(self) -> int:
        return self._duracion_ms

    @property
    def codec_mime(self) -> str:
        return self._codec_mime

    def cancelar_flujo_actual(self) -> None:
        with self._cancel_lock:
            if self._abort_actual is not None:
                self._abort_actual.set()

    def _reabrir_cpu(self) -> bool:
        """Reabre el demuxer en CPU multihilo cuando NVDEC/D3D11VA rechaza el códec."""
        if av is None or self._cerrada:
            return False
        viejo = self._ic
        try:
            ic_cpu = av.open(str(self.ruta), options={"probesize": "2000000", "analyzeduration": "1000000"})
            if not ic_cpu.streams.video:
                ic_cpu.close()
                return False
            vs = ic_cpu.streams.video[0]
            try:
                vs.codec_context.thread_type = "AUTO"
                vs.codec_context.thread_count = min(4, max(1, (os.cpu_count() or 4) // 2))
            except Exception:
                pass
            self._ic = ic_cpu
            self._vs = vs
            self._aus = ic_cpu.streams.audio[0] if ic_cpu.streams.audio else None
            self._usa_hw_dec = False
            if viejo is not None:
                try:
                    viejo.close()
                except Exception:
                    pass
            return True
        except Exception:
            return False

    def _crear_grafo_rotacion(self, template_frame):
        if self._rot_deg == 0:
            return None, None, None
        g = av.filter.Graph()
        src = g.add_buffer(template=template_frame)
        snk = g.add("buffersink")
        if self._rot_deg == 90:
            tr = g.add("transpose", "clock")
            src.link_to(tr)
            tr.link_to(snk)
        elif self._rot_deg == 270:
            tr = g.add("transpose", "cclock")
            src.link_to(tr)
            tr.link_to(snk)
        elif self._rot_deg == 180:
            hf = g.add("hflip")
            vf = g.add("vflip")
            src.link_to(hf)
            hf.link_to(vf)
            vf.link_to(snk)
        else:
            return None, None, None
        g.configure()
        return g, src, snk

    def stream_fmp4(self, inicio_ms: int, on_headers, on_chunk, abort_externo: threading.Event | None = None) -> None:
        """Hace seek instantáneo a `inicio_ms` y emite fragmentos fMP4 al callback `on_chunk`.

        `on_headers(codec_mime, start_ms, dur_ms)` se invoca justo antes de enviar
        el primer byte (con el `start_ms` real del keyframe alcanzado).
        """
        abort = threading.Event()
        with self._cancel_lock:
            if self._abort_actual is not None:
                self._abort_actual.set()
            self._abort_actual = abort

        def cancelado() -> bool:
            return self._cerrada or abort.is_set() or (abort_externo is not None and abort_externo.is_set())

        with self._stream_lock:
            if cancelado() or self._ic is None or self._enc is None:
                return
            self.ultimo_uso = time.monotonic()
            t_obj_s = max(0.0, float(inicio_ms or 0) / 1000.0)
            target_us = int(round(t_obj_s * 1_000_000))
            try:
                self._ic.seek(target_us, any_frame=False, backward=True)
            except Exception:
                try:
                    self._ic.seek(0)
                except Exception:
                    return

            # Preparar contenedor fMP4 ligero en memoria reutilizando el extradata del encoder cálido
            headers_enviados = False
            buffer_previo: list[bytes] = []
            start_ms_real = int(inicio_ms or 0)

            def _emitir_bytes(raw: bytes):
                nonlocal headers_enviados
                if not headers_enviados:
                    buffer_previo.append(raw)
                    return
                on_chunk(raw)

            pipe = _PipeCallback(_emitir_bytes, abort)
            oc = av.open(
                pipe, mode="w", format="mp4",
                options={
                    "movflags": "frag_keyframe+empty_moov+default_base_moof",
                    "frag_duration": "60000",
                },
            )
            # Copiar codecpar exacto del encoder cálido (avcC SPS/PPS idénticos -> 0 errores MSE)
            ov = oc.add_stream_from_template(self._t_ov)

            oa = None
            ar = None
            a_enc = None
            a_copia = False
            if self._tiene_audio and self._aus is not None:
                if self._audio_copia_aac:
                    try:
                        oa = oc.add_stream_from_template(self._aus)
                        a_copia = True
                    except Exception:
                        oa = None
                        a_copia = False
                if oa is None:
                    try:
                        oa = oc.add_stream("aac", rate=self._audio_sr)
                        oa.codec_context.layout = "stereo"
                        oa.codec_context.bit_rate = 128000
                        a_enc = oa
                        ar = av.AudioResampler(format="fltp", layout="stereo", rate=self._audio_sr)
                    except Exception:
                        oa = None
                        ar = None
                        a_enc = None

            streams_demux = [self._vs] + ([self._aus] if oa is not None and self._aus is not None else [])
            grafo = None
            g_src = None
            g_snk = None
            t_base = None
            ultimo_rel_v_pts = -1
            ultimo_a_copy_pts = -1
            a_pts = 0
            a_iniciado = False
            n_frames_v = 0
            step_v_pts = max(1, int(round(90000 / self._fps)))

            try:
                for intento_dec in (0, 1):
                    errores_dec_v = 0
                    pkts_v_sin_frame = 0
                    reintentar_cpu = False
                    for pkt in self._ic.demux(*streams_demux):
                        if cancelado():
                            break
                        # No descartar paquetes con dts=None: en MKV/WebM hay paquetes válidos
                        # sin dts, y al final del flujo el paquete vacío (dts=None, size=0)
                        # es el que vacía los fotogramas retenidos en el decodificador multihilo.
                        if pkt.stream.type == "video":
                            try:
                                frames = pkt.decode()
                            except Exception:
                                errores_dec_v += 1
                                if n_frames_v == 0 and self._usa_hw_dec and errores_dec_v >= 6:
                                    reintentar_cpu = True
                                    break
                                continue
                            if not frames and n_frames_v == 0 and self._usa_hw_dec:
                                pkts_v_sin_frame += 1
                                if pkts_v_sin_frame >= 60:
                                    reintentar_cpu = True
                                    break
                            for fr in frames:
                                if cancelado():
                                    break
                                ft = fr.time
                                if ft is None:
                                    ft = t_base + (n_frames_v / self._fps) if t_base is not None else t_obj_s
                                # Arrancar inmediatamente en el primer keyframe tras el seek
                                # (evita decodificar decenas de fotogramas 4K en GOPs largos: <90 ms siempre).
                                if t_base is None:
                                    t_base = ft
                                    start_ms_real = max(0, int(round(t_base * 1000.0)))
                                    if not headers_enviados:
                                        headers_enviados = True
                                        on_headers(self._codec_mime, start_ms_real, self._duracion_ms)
                                        if buffer_previo:
                                            on_chunk(b"".join(buffer_previo))
                                            buffer_previo.clear()

                                # Escalar a resolución óptima y convertir a yuv420p (8-bit SDR)
                                fr_s = fr.reformat(width=self._pre_w, height=self._pre_h, format="yuv420p")
                                if self._rot_deg != 0:
                                    if grafo is None:
                                        grafo, g_src, g_snk = self._crear_grafo_rotacion(fr_s)
                                    if g_src is not None and g_snk is not None:
                                        g_src.push(fr_s)
                                        fr_u = g_snk.pull()
                                    else:
                                        fr_u = fr_s
                                else:
                                    fr_u = fr_s

                                rel_pts = max(0, int(round((ft - t_base) * 90000)))
                                if rel_pts <= ultimo_rel_v_pts:
                                    rel_pts = ultimo_rel_v_pts + step_v_pts
                                ultimo_rel_v_pts = rel_pts

                                # PTS estrictamente monótono dentro del encoder cálido (NVENC no tolera saltos atrás)
                                self._enc_pts += step_v_pts
                                fr_u.pts = self._enc_pts
                                fr_u.time_base = Fraction(1, 90000)
                                if n_frames_v == 0:
                                    fr_u.pict_type = av.video.frame.PictureType.I
                                else:
                                    fr_u.pict_type = av.video.frame.PictureType.NONE

                                enc_pkts = self._enc.encode(fr_u)
                                for ep in enc_pkts:
                                    ep.stream = ov
                                    ep.time_base = Fraction(1, 90000)
                                    ep.pts = rel_pts
                                    ep.dts = rel_pts
                                    ep.duration = step_v_pts
                                    oc.mux(ep)
                                n_frames_v += 1
                        elif pkt.stream.type == "audio" and oa is not None and t_base is not None:
                            if a_copia:
                                if not pkt.size or pkt.dts is None:
                                    continue
                                at = float(pkt.pts * pkt.time_base) if (pkt.pts is not None and pkt.time_base) else None
                                if at is None or at < (t_base - 0.03):
                                    continue
                                tb_a = oa.time_base or pkt.time_base
                                if tb_a is None:
                                    continue
                                rel_a = max(0, int(round((at - t_base) / float(tb_a))))
                                if rel_a <= ultimo_a_copy_pts:
                                    rel_a = ultimo_a_copy_pts + max(1, int(pkt.duration or 1024))
                                ultimo_a_copy_pts = rel_a
                                pkt.stream = oa
                                pkt.pts = rel_a
                                pkt.dts = rel_a
                                pkt.time_base = tb_a
                                try:
                                    oc.mux(pkt)
                                except Exception:
                                    pass
                            elif ar is not None and a_enc is not None:
                                try:
                                    a_frames = pkt.decode()
                                except Exception:
                                    continue
                                for afr in a_frames:
                                    if cancelado():
                                        break
                                    at = afr.time
                                    if at is not None and at < (t_base - 0.03):
                                        continue
                                    if not a_iniciado:
                                        a_iniciado = True
                                        a_pts = max(0, int(round(((at if at is not None else t_base) - t_base) * self._audio_sr)))
                                    for rfr in ar.resample(afr):
                                        rfr.pts = a_pts
                                        rfr.time_base = Fraction(1, self._audio_sr)
                                        a_pts += rfr.samples
                                        for ep in a_enc.encode(rfr):
                                            oc.mux(ep)

                    if (reintentar_cpu or (n_frames_v == 0 and self._usa_hw_dec)) and not cancelado() and intento_dec == 0:
                        if self._reabrir_cpu():
                            try:
                                self._ic.seek(target_us, any_frame=False, backward=True)
                            except Exception:
                                try:
                                    self._ic.seek(0)
                                except Exception:
                                    break
                            streams_demux = [self._vs] + ([self._aus] if oa is not None and self._aus is not None else [])
                            continue
                    break

                if not cancelado() and n_frames_v > 0:
                    if not headers_enviados:
                        headers_enviados = True
                        on_headers(self._codec_mime, start_ms_real, self._duracion_ms)
                        if buffer_previo:
                            on_chunk(b"".join(buffer_previo))
                            buffer_previo.clear()
                    if a_enc is not None:
                        try:
                            for ep in a_enc.encode(None):
                                oc.mux(ep)
                        except Exception:
                            pass
            except BrokenPipeError:
                pass
            except Exception:
                if not cancelado():
                    _log.exception("Error durante stream_fmp4 fid=%s t=%s", self.fid, inicio_ms)
            finally:
                pipe.cerrado = True
                try:
                    oc.close()
                except Exception:
                    pass
                self.ultimo_uso = time.monotonic()

    def cerrar(self) -> None:
        self._cerrada = True
        self.cancelar_flujo_actual()
        with self._stream_lock:
            self._enc = None
            self._t_ov = None
            if self._t_oc is not None:
                try:
                    self._t_oc.close()
                except Exception:
                    pass
                self._t_oc = None
            if self._ic is not None:
                try:
                    self._ic.close()
                except Exception:
                    pass
                self._ic = None


class MotorVideoInterno:
    """Gestor de la sesión de vídeo activa (1 sesión cálida en RAM, liberación
    automática de VRAM/NVENC tras inactividad y cierre limpio)."""

    IDLE_TIMEOUT_S = 45.0
    CANCEL_TIMEOUT_S = 15.0

    def __init__(self):
        self._lock = threading.Lock()
        self._sesion: SesionVideoInterna | None = None
        self._en_curso: dict[tuple[int, Path], dict] = {}
        self._idle_timer: threading.Timer | None = None

    def _programar_cierre_inactivo_locked(self, espera_s: float) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        if self._sesion is None:
            return
        t = threading.Timer(espera_s, self._cerrar_si_inactivo, args=(espera_s,))
        t.daemon = True
        t.name = "video-idle-gc"
        self._idle_timer = t
        t.start()

    def _cerrar_si_inactivo(self, espera_s: float) -> None:
        a_cerrar = None
        with self._lock:
            s = self._sesion
            if s is None:
                self._idle_timer = None
                return
            inactivo = time.monotonic() - s.ultimo_uso
            if inactivo >= (espera_s - 0.5):
                a_cerrar, self._sesion = s, None
                self._idle_timer = None
            else:
                self._programar_cierre_inactivo_locked(max(5.0, espera_s - inactivo))
        if a_cerrar is not None:
            a_cerrar.cerrar()

    @staticmethod
    def _cerrar_async(sesion: SesionVideoInterna | None) -> None:
        if sesion is None:
            return
        try:
            sesion.cancelar_flujo_actual()
        except Exception:
            pass
        threading.Thread(target=sesion.cerrar, daemon=True, name="video-close").start()

    def precalentar_async(self, fid: int, ruta: str | Path) -> None:
        """Abre demuxer + CUDA NVDEC + NVENC en segundo plano (single-flight)
        mientras el visor termina de montar el DOM, evitando doble inicialización."""
        fid_i = int(fid)
        p = Path(ruta)
        clave = (fid_i, p)
        with self._lock:
            if self._sesion is not None and self._sesion.fid == fid_i and self._sesion.ruta == p and not self._sesion._cerrada:
                return
            if clave in self._en_curso:
                return

        def _warm():
            try:
                self.obtener(fid_i, p)
            except Exception:
                pass

        threading.Thread(target=_warm, daemon=True, name=f"video-warm-{fid_i}").start()

    def obtener(self, fid: int, ruta: str | Path) -> SesionVideoInterna:
        fid_i = int(fid)
        p = Path(ruta)
        clave = (fid_i, p)
        esperar: dict | None = None
        anterior: SesionVideoInterna | None = None
        entrada: dict | None = None

        with self._lock:
            if self._sesion is not None and self._sesion.fid == fid_i and self._sesion.ruta == p and not self._sesion._cerrada:
                self._sesion.ultimo_uso = time.monotonic()
                self._programar_cierre_inactivo_locked(self.IDLE_TIMEOUT_S)
                return self._sesion
            if clave in self._en_curso:
                esperar = self._en_curso[clave]
            else:
                anterior = self._sesion
                self._sesion = None
                entrada = {"ev": threading.Event(), "sesion": None, "err": None}
                self._en_curso[clave] = entrada

        if esperar is not None:
            # Otra petición (p. ej. precalentar_async) ya está abriendo este mismo vídeo:
            # esperar su resultado en vez de duplicar CUDA/NVENC en paralelo.
            esperar["ev"].wait(timeout=20.0)
            if esperar["sesion"] is not None and not esperar["sesion"]._cerrada:
                with self._lock:
                    esperar["sesion"].ultimo_uso = time.monotonic()
                    self._programar_cierre_inactivo_locked(self.IDLE_TIMEOUT_S)
                return esperar["sesion"]
            if esperar["err"] is not None:
                raise esperar["err"]
            # Si cerró entretanto, intentar una apertura limpia
            return self.obtener(fid_i, p)

        # Cerrar la sesión previa en segundo plano para no bloquear la apertura del vídeo nuevo
        self._cerrar_async(anterior)

        assert entrada is not None
        try:
            nueva = SesionVideoInterna(fid_i, p)
        except Exception as exc:
            entrada["err"] = exc
            with self._lock:
                self._en_curso.pop(clave, None)
            entrada["ev"].set()
            raise

        descartar: SesionVideoInterna | None = None
        resultado: SesionVideoInterna = nueva
        with self._lock:
            self._en_curso.pop(clave, None)
            if self._sesion is not None and not self._sesion._cerrada:
                # Carrera con un vídeo distinto que llegó después: descartar esta
                descartar = nueva
                resultado = self._sesion
            else:
                self._sesion = nueva
                self._programar_cierre_inactivo_locked(self.IDLE_TIMEOUT_S)
                resultado = nueva
            entrada["sesion"] = resultado
        entrada["ev"].set()
        if descartar is not None:
            self._cerrar_async(descartar)
        return resultado

    def cancelar(self, fid: int | None = None) -> bool:
        with self._lock:
            s = self._sesion
            if s is None:
                return False
            if fid is not None and s.fid != int(fid):
                return False
            s.ultimo_uso = time.monotonic()
            self._programar_cierre_inactivo_locked(self.CANCEL_TIMEOUT_S)
        s.cancelar_flujo_actual()
        return True

    def cerrar(self) -> None:
        with self._lock:
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None
            s, self._sesion = self._sesion, None
        if s is not None:
            s.cerrar()
