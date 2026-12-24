"""Motor local de mejora y restauración de fotos y vídeos con aceleración GPU.

Implementa la especificación de `plan-mejora-ia-v4.md` respetando los límites
de capas AST (`engines/` nunca importa `core/`, `gui/` ni `gui_web/`) y la
constitución: 100 % local (cero red en ejecución) y originales de solo lectura
(toda salida se escribe en un archivo nuevo bajo `<salida>/mejoradas/`).

Capacidades reales listas de inmediato:
- Fotos: super-resolución bicúbica + eliminación de ruido conservando bordes +
  realce adaptativo de micro-contraste y nitidez en GPU CUDA (PyTorch), más
  soporte automático de modelos `spandrel` (SPAN / Real-ESRGAN / HAT / SCUNet /
  NAFNet) si el usuario instala pesos en `models/enhance/`.
- Vídeos: pipeline FFmpeg acelerado con NVENC (`h264_nvenc`) + desentrelazado
  `bwdif` (VHS/MiniDV) + reducción de ruido temporal (`hqdn3d`) + escalado
  Lanczos 1080p/4K + nitidez adaptativa (`unsharp`) + audio sin pérdida
  (`-c:a copy`) + interpolación opcional 60 fps, con procesamiento por bloques
  para pausa y reanudación con checkpointing en disco.
"""
from __future__ import annotations

import base64
import io
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .. import config
from . import seedvr2, sr_models

_log = logging.getLogger("visionai.engines.enhance")

VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def encontrar_ffmpeg() -> str | None:
    ruta = shutil.which("ffmpeg")
    if ruta:
        return ruta
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        cand = Path(local) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"
        if cand.is_file():
            return str(cand)
    return None


def encontrar_ffprobe(ffmpeg_path: str | None = None) -> str | None:
    if ffmpeg_path:
        cand = Path(ffmpeg_path).parent / ("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if cand.is_file():
            return str(cand)
    return shutil.which("ffprobe")


def _modelos_mejora_dir() -> Path:
    return config.MODELS_DIR / "enhance"


def _buscar_pesos(patrones: tuple[str, ...]) -> list[Path]:
    d = _modelos_mejora_dir()
    if not d.is_dir():
        return []
    hallados: list[Path] = []
    for pat in patrones:
        hallados.extend(sorted(d.glob(pat)))
    return [p for p in hallados if p.is_file()]


_NVENC_CACHE: bool | None = None
_ORT_CACHE: str | None = None
_SPANDREL_CACHE: bool | None = None


def estado_hardware() -> dict:
    """Telemetría real de GPU, VRAM, NVENC y motores opcionales locales."""
    global _NVENC_CACHE, _ORT_CACHE, _SPANDREL_CACHE
    info = {
        "cuda": False,
        "gpu": None,
        "vram_total_gb": 0.0,
        "vram_libre_gb": 0.0,
        "nvenc": False,
        "ffmpeg": bool(encontrar_ffmpeg()),
        "spandrel": False,
        "pesos_spandrel": [],
        "pesos_seedvr2": [],
        "ort_provider": "CPUExecutionProvider",
    }
    try:
        import torch
        if torch.cuda.is_available():
            info["cuda"] = True
            info["gpu"] = torch.cuda.get_device_name(0)
            libre, total = torch.cuda.mem_get_info(0)
            info["vram_total_gb"] = round(total / (1024 ** 3), 1)
            info["vram_libre_gb"] = round(libre / (1024 ** 3), 1)
    except Exception:
        pass

    if _NVENC_CACHE is None:
        ff = encontrar_ffmpeg()
        nv = False
        if ff:
            try:
                p = subprocess.run(
                    [ff, "-hide_banner", "-encoders"],
                    capture_output=True, text=True, timeout=10,
                    creationflags=_CREATE_NO_WINDOW,
                )
                nv = (p.returncode == 0 and "h264_nvenc" in (p.stdout or ""))
            except Exception:
                nv = False
        _NVENC_CACHE = nv
    info["nvenc"] = bool(_NVENC_CACHE)

    if _SPANDREL_CACHE is None:
        try:
            import importlib
            importlib.import_module("spandrel")
            _SPANDREL_CACHE = True
        except Exception:
            _SPANDREL_CACHE = False
    info["spandrel"] = bool(_SPANDREL_CACHE)

    pesos_todos = [p for p in _buscar_pesos(("*.pth", "*.safetensors", "*.ckpt"))
                   if "seedvr" not in p.name.lower()]
    info["pesos_spandrel"] = [p.name for p in pesos_todos]
    info["modelos_sr"] = [p.name for p in pesos_todos if sr_models.es_peso_compatible(p)]
    info["sr_nativo"] = bool(info["modelos_sr"])
    svr2 = seedvr2.detectar_seedvr2()
    pesos_local_svr2 = [p.name for p in _buscar_pesos(("*seedvr*", "*SeedVR*"))]
    info["seedvr2"] = bool(svr2["disponible"])
    info["seedvr2_etiqueta"] = svr2.get("etiqueta") or "SeedVR2"
    info["pesos_seedvr2"] = list(dict.fromkeys(list(svr2.get("pesos") or []) + pesos_local_svr2))

    if _ORT_CACHE is None:
        prov = "CPUExecutionProvider"
        try:
            import onnxruntime as ort
            provs = ort.get_available_providers()
            for pref in ("CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"):
                if pref in provs:
                    prov = pref
                    break
        except Exception:
            pass
        _ORT_CACHE = prov
    info["ort_provider"] = _ORT_CACHE
    return info


def _tam_objetivo(w: int, h: int, salida: str) -> tuple[int, int]:
    """Dimensiones destino respetando orientación (nunca reduce tamaño)."""
    max_obj = 3840 if salida in ("4k_hibrido", "4k_nativo") else 1920
    lado_mayor = max(w, h)
    if lado_mayor >= max_obj or lado_mayor <= 0:
        return (w if w % 2 == 0 else w - 1, h if h % 2 == 0 else h - 1)
    escala = min(4.0, max_obj / float(lado_mayor))
    nw = max(2, int(round(w * escala)) // 2 * 2)
    nh = max(2, int(round(h * escala)) // 2 * 2)
    return nw, nh


def _gaussian_kernel_1d(sigma: float, device) -> "object":
    import torch
    radio = max(1, int(round(3.0 * sigma)))
    x = torch.arange(-radio, radio + 1, dtype=torch.float32, device=device)
    k = torch.exp(-(x ** 2) / (2.0 * sigma * sigma))
    return k / k.sum()


def _blur_gpu(t, sigma: float):
    import torch.nn.functional as F
    k = _gaussian_kernel_1d(sigma, t.device)
    pad = k.numel() // 2
    kh = k.view(1, 1, 1, -1).expand(3, 1, 1, -1)
    kv = k.view(1, 1, -1, 1).expand(3, 1, -1, 1)
    out = F.pad(t, (pad, pad, 0, 0), mode="reflect")
    out = F.conv2d(out, kh, groups=3)
    out = F.pad(out, (0, 0, pad, pad), mode="reflect")
    out = F.conv2d(out, kv, groups=3)
    return out


def resolver_peso_sr(perfil: str) -> Path | None:
    """Elige el peso neuronal óptimo disponible en `models/enhance/` para `perfil`."""
    compatibles = [
        p for p in _buscar_pesos(("*.pth", "*.safetensors", "*.ckpt"))
        if sr_models.es_peso_compatible(p)
    ]
    if not compatibles:
        return None
    por_nom = [(p.name.lower(), p) for p in compatibles]
    if perfil == "viejos_7b":
        # Máxima nitidez / reconstrucción agresiva para vídeos viejos o borrosos
        for clave in ("ultrasharp", "remacri", "realesrgan", "esrgan"):
            for nom, p in por_nom:
                if clave in nom:
                    return p
    else:
        # Calidad fotográfica equilibrada (RealESRGAN_x4plus primero)
        for clave in ("realesrgan_x4plus", "realesrgan", "esrgan", "ultrasharp"):
            for nom, p in por_nom:
                if clave in nom:
                    return p
    return compatibles[0]


def liberar_cache_mejora(*, detener_seedvr2: bool = False) -> None:
    """Libera el modelo neuronal cargado en VRAM (y detiene ComfyUI propio si se solicita)."""
    sr_models.liberar_cache_sr()
    if detener_seedvr2:
        seedvr2.detener_servidor_propio()


def _max_lado_entrada_sr(salida: str, *, es_preview: bool = False, es_foto: bool = False) -> int:
    """Límite inteligente del lado mayor de entrada a la red 4x (equilibra calidad real y VRAM)."""
    if es_preview:
        return 768 if not es_foto else 1280
    if salida == "4k_nativo":
        return 1920
    if salida == "4k_hibrido":
        return 1280 if es_foto else 1080
    return 1080 if es_foto else 960


def _restaurar_pil_gpu(img: Image.Image, *, salida: str = "1080p",
                       fidelidad: int = 75, perfil: str = "equilibrado_spandrel",
                       es_preview: bool = False) -> Image.Image:
    """Restaura y escala una imagen PIL usando IA neuronal real en CUDA FP16.

    1) Para perfiles neuronales (`equilibrado_spandrel` = Real-ESRGAN x4plus,
       `viejos_7b` = 4x-UltraSharp) y también para fotos en `rapido_gpu` si hay
       pesos locales en `models/enhance/`, ejecuta inferencia neuronal real
       con tiling sin costuras y calibración de fidelidad.
    2) Respaldo GPU nativo solo cuando no hay pesos SR disponibles.
    """
    import torch
    import torch.nn.functional as F

    rgb = img.convert("RGB")
    w, h = rgb.size
    nw, nh = _tam_objetivo(w, h, salida)
    fid = max(20, min(100, int(fidelidad))) / 100.0
    device = "cuda" if torch.cuda.is_available() else "cpu"

    if perfil == "seedvr2":
        return seedvr2.restaurar_imagen_seedvr2(
            rgb, target_w=nw, target_h=nh,
            fidelidad=int(fidelidad), es_preview=es_preview,
        )

    peso_sr = resolver_peso_sr(perfil)
    if peso_sr is not None:
        try:
            arr = np.asarray(rgb, dtype=np.uint8)
            if perfil == "viejos_7b" and fid < 0.85:
                try:
                    import cv2
                    arr = cv2.bilateralFilter(arr, d=5, sigmaColor=18, sigmaSpace=15)
                except Exception:
                    pass
            motor = sr_models.obtener_motor_sr(peso_sr)
            max_in = _max_lado_entrada_sr(
                salida, es_preview=es_preview, es_foto=True,
            )
            if perfil == "rapido_gpu":
                max_in = min(max_in, 960)
            res = motor.restaurar_rgb(
                arr, target_w=nw, target_h=nh,
                fidelidad=int(fidelidad), max_input_lado=max_in,
                tile_size=512,
            )
            return Image.fromarray(res, mode="RGB")
        except Exception as exc:
            _log.warning("Fallback desde MotorSR (%s) al motor GPU base: %s", peso_sr.name, exc)

    # Respaldo clásico si no hay pesos SR en models/enhance/
    arr = np.asarray(rgb, dtype=np.uint8)
    try:
        import cv2
        d_sig = 25 + int((1.0 - fid) * 35)
        arr = cv2.bilateralFilter(arr, d=5, sigmaColor=d_sig, sigmaSpace=25)
    except Exception:
        pass

    t = torch.from_numpy(arr.astype(np.float32) / 255.0).permute(2, 0, 1).unsqueeze(0).to(device)
    try:
        with torch.no_grad():
            if (nw, nh) != (w, h):
                t = F.interpolate(t, size=(nh, nw), mode="bicubic",
                                  align_corners=False, antialias=True).clamp(0.0, 1.0)
            # Realce multi-escala en GPU (detalle fino + micro-contraste local)
            blur_fino = _blur_gpu(t, sigma=1.1)
            blur_medio = _blur_gpu(t, sigma=3.0)
            fuerza_fino = 0.35 + 0.75 * fid
            fuerza_medio = 0.08 + 0.14 * fid
            detalle = t + fuerza_fino * (t - blur_fino) + fuerza_medio * (t - blur_medio)
            # Pequeño ajuste de saturación y contraste sin quemar altas luces
            luma = 0.299 * detalle[:, 0:1] + 0.587 * detalle[:, 1:2] + 0.114 * detalle[:, 2:3]
            sat = 1.0 + 0.08 * fid
            detalle = luma + sat * (detalle - luma)
            out_t = detalle.clamp(0.0, 1.0)
            res = (out_t[0].permute(1, 2, 0).cpu().numpy() * 255.0).round().astype(np.uint8)
    finally:
        del t
        if device == "cuda":
            torch.cuda.empty_cache()
    return Image.fromarray(res, mode="RGB")


def _pil_a_data_uri(img: Image.Image, max_lado: int = 1280) -> str:
    copia = img.copy()
    copia.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    copia.save(buf, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def restaurar_foto(origen: Path, destino: Path, *, salida: str = "1080p",
                   fidelidad: int = 75, perfil: str = "rapido_gpu") -> dict:
    """Restaura una foto a un archivo NUEVO (nunca toca `origen`)."""
    origen = Path(origen)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(origen) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w0, h0 = im.size
        mejorada = _restaurar_pil_gpu(im, salida=salida, fidelidad=fidelidad, perfil=perfil)
    w1, h1 = mejorada.size
    tmp = destino.with_suffix(destino.suffix + ".part")
    if destino.suffix.lower() in (".jpg", ".jpeg"):
        mejorada.save(tmp, format="JPEG", quality=95)
    else:
        mejorada.save(tmp, format="PNG", compress_level=3)
    os.replace(tmp, destino)
    return {"ancho_antes": w0, "alto_antes": h0, "ancho": w1, "alto": h1, "salida": str(destino)}


def construir_filtro_video(*, salida: str = "1080p", fidelidad: int = 75,
                           desentrelazar: bool = False, rife60: bool = False,
                           es_preview: bool = False) -> str:
    """Construye la cadena `-vf` de restauración local para vídeos."""
    fid = max(20, min(100, int(fidelidad))) / 100.0
    filtros = []
    if desentrelazar:
        filtros.append("bwdif=mode=0:parity=-1:deint=all")
    # Reducción de ruido espacial + temporal (limpia VHS, grano nocturno y compresión)
    luma_sp = round(4.5 - 2.0 * fid, 2)
    luma_tmp = round(5.5 - 2.0 * fid, 2)
    filtros.append(f"hqdn3d={luma_sp}:{round(luma_sp * 0.8, 2)}:{luma_tmp}:{round(luma_tmp * 0.8, 2)}")
    if es_preview:
        # En el clip de vista previa (4 s) acotar a 1080p máximo para responder en 1-2 s
        # incluso cuando el vídeo fuente es 4K y están activos bwdif + 60 fps.
        filtros.append(
            "scale=w='if(gt(iw,ih),min(1920,iw),-2)':"
            "h='if(gt(iw,ih),-2,min(1920,ih))':flags=lanczos"
        )
    else:
        # Escalado Lanczos respetando orientación (1080p o 4K) sin reducir originales más grandes
        max_lado = 3840 if salida in ("4k_hibrido", "4k_nativo") else 1920
        filtros.append(
            f"scale=w='if(gt(iw,ih),max(iw,{max_lado}),-2)':"
            f"h='if(gt(iw,ih),-2,max(ih,{max_lado}))':flags=lanczos"
        )
    # Recuperación de nitidez calibrada por fidelidad
    sharp = round(0.45 + 0.80 * fid, 2)
    filtros.append(f"unsharp=5:5:{sharp}:5:5:0.0")
    filtros.append(f"eq=contrast={round(1.0 + 0.05 * fid, 3)}:saturation={round(1.0 + 0.06 * fid, 3)}")
    if rife60:
        # framerate es multihilo (~100x más rápido que minterpolate=mci en CPU,
        # que hacía timeout de >90 s en vídeos 4K) y protege cortes de escena.
        filtros.append("framerate=fps=60:interp_start=0:interp_end=255:scene=8.2")
    return ",".join(filtros)


def _extraer_frame_video(ffmpeg: str, ruta: Path, seg: float, vf: str | None = None) -> Image.Image:
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
           "-ss", f"{max(0.0, float(seg)):.2f}", "-i", str(ruta),
           "-frames:v", "1"]
    if vf:
        cmd.extend(["-vf", vf])
    cmd.extend(["-f", "image2pipe", "-vcodec", "png", "pipe:1"])
    p = subprocess.run(cmd, capture_output=True, timeout=45, creationflags=_CREATE_NO_WINDOW)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError(p.stderr.decode("utf-8", errors="replace").strip() or "No se pudo extraer fotograma")
    return Image.open(io.BytesIO(p.stdout)).convert("RGB")


def generar_preview(origen: Path, *, es_video: bool, salida: str = "1080p",
                    fidelidad: int = 75, perfil: str = "equilibrado_spandrel",
                    desentrelazar: bool = False, scrub_sec: float = 0.0) -> dict:
    """Genera una vista previa real Antes / Después con el mismo motor IA del perfil."""
    origen = Path(origen)
    if not origen.is_file():
        raise FileNotFoundError(f"Archivo no encontrado: {origen}")
    if not es_video:
        with Image.open(origen) as im:
            antes = ImageOps.exif_transpose(im).convert("RGB")
            w0, h0 = antes.size
            despues = _restaurar_pil_gpu(
                antes, salida=salida, fidelidad=fidelidad, perfil=perfil, es_preview=True,
            )
            w1, h1 = despues.size
        return {
            "antes": _pil_a_data_uri(antes, 1280),
            "despues": _pil_a_data_uri(despues, 1280),
            "antes_dim": f"{w0}×{h0}",
            "despues_dim": f"{w1}×{h1}",
        }
    ff = encontrar_ffmpeg()
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en este equipo para generar la vista previa de vídeo.")
    vf_pre = "bwdif=mode=0:parity=-1:deint=all" if desentrelazar else None
    antes = _extraer_frame_video(ff, origen, scrub_sec, vf=None)
    w0, h0 = antes.size
    if perfil == "seedvr2" or (perfil != "rapido_gpu" and resolver_peso_sr(perfil) is not None):
        base_sr = _extraer_frame_video(ff, origen, scrub_sec, vf=vf_pre) if vf_pre else antes
        despues = _restaurar_pil_gpu(
            base_sr, salida=salida, fidelidad=fidelidad, perfil=perfil, es_preview=True,
        )
    else:
        vf = construir_filtro_video(salida=salida, fidelidad=fidelidad,
                                    desentrelazar=desentrelazar, rife60=False)
        despues = _extraer_frame_video(ff, origen, scrub_sec, vf=vf)
    w1, h1 = despues.size
    return {
        "antes": _pil_a_data_uri(antes, 1280),
        "despues": _pil_a_data_uri(despues, 1280),
        "antes_dim": f"{w0}×{h0}",
        "despues_dim": f"{w1}×{h1}",
    }


def sondar_info_video(ruta: Path) -> dict:
    """Devuelve {w, h, fps, duracion} vía ffprobe."""
    import json
    ffp = encontrar_ffprobe(encontrar_ffmpeg())
    out = {"w": 0, "h": 0, "fps": 30.0, "duracion": 0.0}
    if not ffp:
        return out
    try:
        p = subprocess.run(
            [ffp, "-v", "error", "-probesize", "500000", "-analyzeduration", "1000000",
             "-select_streams", "v:0",
             "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,side_data_list:stream_tags=rotate:format=duration",
             "-of", "json", str(ruta)],
            capture_output=True, text=True, timeout=20, creationflags=_CREATE_NO_WINDOW,
        )
        if p.returncode != 0 or not p.stdout:
            return out
        data = json.loads(p.stdout)
        streams = data.get("streams") or []
        st = streams[0] if streams else {}
        w = int(st.get("width") or 0)
        h = int(st.get("height") or 0)
        # Respetar rotación en metadatos (p. ej. vídeos verticales de móvil 90°/270°)
        rot = 0
        try:
            rot = int((st.get("tags") or {}).get("rotate") or 0)
        except (TypeError, ValueError):
            rot = 0
        if not rot:
            for sd in (st.get("side_data_list") or []):
                if "rotation" in sd:
                    try:
                        rot = int(round(float(sd["rotation"])))
                        break
                    except (TypeError, ValueError):
                        pass
        if abs(rot) % 180 == 90 and w > 0 and h > 0:
            w, h = h, w
        fps = 30.0
        for fk in ("avg_frame_rate", "r_frame_rate"):
            raw = str(st.get(fk) or "")
            if "/" in raw:
                num, den = raw.split("/", 1)
                if float(den) > 0 and float(num) > 0:
                    cand = float(num) / float(den)
                    if 5.0 <= cand <= 120.0:
                        fps = cand
                        break
        dur = float((data.get("format") or {}).get("duration") or 0.0)
        out.update(w=w, h=h, fps=fps, duracion=max(0.0, dur))
    except Exception:
        pass
    return out


def sondar_duracion_video(ruta: Path) -> float:
    """Duración en segundos vía ffprobe (0.0 si falla)."""
    return sondar_info_video(ruta)["duracion"]


def _restaurar_tramo_video_sr(
    origen: Path,
    destino: Path,
    *,
    peso_sr: Path,
    inicio_s: float,
    duracion_s: float,
    salida: str = "1080p",
    fidelidad: int = 75,
    perfil: str = "equilibrado_spandrel",
    desentrelazar: bool = False,
    rife60: bool = False,
    usar_nvenc: bool = True,
    es_preview: bool = False,
    con_audio: bool = False,
    registrar_proc=None,
    debe_parar=None,
    on_frame=None,
) -> bool:
    """Pipeline neuronal REAL fotograma a fotograma en GPU CUDA FP16 + NVENC.

    Decodifica por pipe `rawvideo rgb24` (cero archivos temporales en disco),
    restaura cada fotograma con `MotorSR` (Real-ESRGAN / 4x-UltraSharp / spandrel)
    en FP16 con tiling sin costuras y codifica por pipe directo a `h264_nvenc`.
    """
    import time

    ff = encontrar_ffmpeg()
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en este equipo.")
    info = sondar_info_video(origen)
    w0, h0, fps0 = info["w"], info["h"], info["fps"]
    if w0 <= 0 or h0 <= 0:
        raise RuntimeError("No se pudieron leer las dimensiones del vídeo.")

    fps_out = 60.0 if rife60 else fps0
    if es_preview:
        # En comparativa de vista previa (3-4 s): tope 1080p para fluidez en WebView2
        tw, th = _tam_objetivo(w0, h0, "1080p")
        if max(tw, th) > 1920:
            esc_t = 1920.0 / float(max(tw, th))
            tw = max(2, int(round(tw * esc_t)) // 2 * 2)
            th = max(2, int(round(th * esc_t)) // 2 * 2)
    else:
        tw, th = _tam_objetivo(w0, h0, salida)

    max_in = _max_lado_entrada_sr(salida, es_preview=es_preview, es_foto=False)
    if max(w0, h0) > max_in:
        esc = max_in / float(max(w0, h0))
        in_w = max(16, int(round(w0 * esc)) // 2 * 2)
        in_h = max(16, int(round(h0 * esc)) // 2 * 2)
    else:
        in_w = w0 if w0 % 2 == 0 else w0 - 1
        in_h = h0 if h0 % 2 == 0 else h0 - 1

    pre_filtros = []
    if desentrelazar:
        pre_filtros.append("bwdif=mode=0:parity=-1:deint=all")
    if perfil == "viejos_7b":
        # Limpieza temporal suave antes de 4x-UltraSharp para eliminar ruido VHS/ISO
        pre_filtros.append("hqdn3d=1.8:1.4:2.5:2.0")
    if in_w != w0 or in_h != h0:
        pre_filtros.append(f"scale={in_w}:{in_h}:flags=area")
    if rife60:
        pre_filtros.append("framerate=fps=60:interp_start=0:interp_end=255:scene=8.2")

    dec_cmd = [
        ff, "-nostdin", "-hide_banner", "-loglevel", "error",
        "-probesize", "500000", "-analyzeduration", "1000000",
        "-ss", f"{inicio_s:.3f}", "-t", f"{duracion_s:.3f}",
        "-i", str(origen),
        "-map", "0:v:0", "-an",
    ]
    if pre_filtros:
        dec_cmd.extend(["-vf", ",".join(pre_filtros)])
    dec_cmd.extend(["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])

    tmp = destino.with_suffix(".part.mp4")

    def _arrancar_enc(usar_hw: bool):
        enc_cmd = [
            ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{tw}x{th}", "-r", f"{fps_out:.4f}", "-i", "pipe:0",
        ]
        if con_audio:
            enc_cmd.extend([
                "-ss", f"{inicio_s:.3f}", "-t", f"{duracion_s:.3f}",
                "-i", str(origen),
                "-map", "0:v:0", "-map", "1:a:0?",
                "-c:a", "aac", "-b:a", "128k", "-shortest",
            ])
        else:
            enc_cmd.extend(["-map", "0:v:0", "-an"])
        if usar_hw:
            enc_cmd.extend([
                "-c:v", "h264_nvenc",
                "-preset", "p2" if es_preview else "p4",
                "-rc", "vbr", "-cq", "19" if es_preview else "17",
            ])
        else:
            enc_cmd.extend([
                "-c:v", "libx264",
                "-preset", "veryfast" if es_preview else "medium",
                "-crf", "19" if es_preview else "17",
            ])
        enc_cmd.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(tmp)])
        return subprocess.Popen(
            enc_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=_CREATE_NO_WINDOW,
        )

    motor = sr_models.obtener_motor_sr(peso_sr)
    frame_bytes = in_w * in_h * 3
    total_est = max(1, int(round(duracion_s * fps_out)))
    dec_proc = subprocess.Popen(
        dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )
    enc_proc = _arrancar_enc(usar_nvenc)
    if registrar_proc:
        registrar_proc(dec_proc)

    n_frames = 0
    t_ini = time.monotonic()
    interrumpido = False
    try:
        while True:
            if debe_parar and debe_parar():
                interrumpido = True
                break
            raw = dec_proc.stdout.read(frame_bytes)
            if not raw or len(raw) < frame_bytes:
                break
            frame = np.frombuffer(raw, dtype=np.uint8).reshape((in_h, in_w, 3))
            rest = motor.restaurar_rgb(
                frame, target_w=tw, target_h=th,
                fidelidad=int(fidelidad), tile_size=512,
            )
            try:
                enc_proc.stdin.write(rest.tobytes())
            except BrokenPipeError:
                if usar_nvenc and n_frames == 0:
                    # Fallback automático a libx264 si h264_nvenc falla al arrancar
                    enc_proc.wait()
                    usar_nvenc = False
                    enc_proc = _arrancar_enc(False)
                    enc_proc.stdin.write(rest.tobytes())
                else:
                    raise
            n_frames += 1
            if on_frame and (n_frames == 1 or n_frames % 4 == 0):
                dt = max(0.01, time.monotonic() - t_ini)
                on_frame(n_frames, total_est, n_frames / dt, motor.nombre)
    finally:
        if registrar_proc:
            registrar_proc(None)
        if interrumpido:
            for p in (dec_proc, enc_proc):
                try:
                    p.kill()
                except Exception:
                    pass
        try:
            if dec_proc.stdout:
                dec_proc.stdout.close()
        except Exception:
            pass
        try:
            if enc_proc.stdin:
                enc_proc.stdin.close()
        except Exception:
            pass
        dec_err = dec_proc.stderr.read().decode("utf-8", errors="replace") if dec_proc.stderr else ""
        enc_err = enc_proc.stderr.read().decode("utf-8", errors="replace") if enc_proc.stderr else ""
        dec_rc = dec_proc.wait()
        enc_rc = enc_proc.wait()

    if interrumpido:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Restauración pausada o cancelada por el usuario.")
    if n_frames == 0 or enc_rc != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        err_msg = (enc_err or dec_err).strip()[-300:]
        raise RuntimeError(err_msg or f"Error en restauración neuronal (dec={dec_rc}, enc={enc_rc})")
    os.replace(tmp, destino)
    return True


def restaurar_bloque_video(
    origen: Path,
    destino_bloque: Path,
    *,
    inicio_s: float,
    duracion_s: float,
    salida: str = "1080p",
    fidelidad: int = 75,
    perfil: str = "equilibrado_spandrel",
    desentrelazar: bool = False,
    rife60: bool = False,
    usar_nvenc: bool = True,
    registrar_proc=None,
    debe_parar=None,
    on_frame=None,
) -> bool:
    """Restaura un bloque temporal [inicio_s, inicio_s + duracion_s] sin audio.

    - En `equilibrado_spandrel` (Real-ESRGAN x4plus) y `viejos_7b` (4x-UltraSharp)
      ejecuta inferencia neuronal REAL fotograma a fotograma en GPU CUDA FP16.
    - En `rapido_gpu` (o si no existen pesos SR) usa el pipeline rápido NVENC.
    """
    if perfil == "seedvr2":
        ff = encontrar_ffmpeg()
        if not ff:
            raise RuntimeError("No se encontró ffmpeg en este equipo.")
        info_vid = sondar_info_video(origen)
        if info_vid["w"] <= 0 or info_vid["h"] <= 0:
            raise RuntimeError("No se pudieron leer las dimensiones del vídeo.")
        tw, th = _tam_objetivo(info_vid["w"], info_vid["h"], salida)
        return seedvr2.restaurar_tramo_video_seedvr2(
            origen, destino_bloque,
            ffmpeg=ff, info_vid=info_vid,
            inicio_s=inicio_s, duracion_s=duracion_s,
            target_w=tw, target_h=th, fidelidad=int(fidelidad),
            desentrelazar=desentrelazar, rife60=rife60,
            usar_nvenc=usar_nvenc, es_preview=False, con_audio=False,
            debe_parar=debe_parar, on_frame=on_frame,
        )
    if perfil != "rapido_gpu":
        peso_sr = resolver_peso_sr(perfil)
        if peso_sr is not None:
            return _restaurar_tramo_video_sr(
                origen, destino_bloque,
                peso_sr=peso_sr, inicio_s=inicio_s, duracion_s=duracion_s,
                salida=salida, fidelidad=fidelidad, perfil=perfil,
                desentrelazar=desentrelazar, rife60=rife60,
                usar_nvenc=usar_nvenc, es_preview=False, con_audio=False,
                registrar_proc=registrar_proc, debe_parar=debe_parar, on_frame=on_frame,
            )

    ff = encontrar_ffmpeg()
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en este equipo.")
    vf = construir_filtro_video(salida=salida, fidelidad=fidelidad,
                                desentrelazar=desentrelazar, rife60=rife60)
    tmp = destino_bloque.with_suffix(".part.mp4")
    nv_preset = "p2" if perfil == "rapido_gpu" else "p4"

    def _correr(enc: str, enc_args: list[str], hwdec: bool = False) -> tuple[int, str]:
        pre = ["-hwaccel", "cuda"] if (hwdec and enc == "h264_nvenc") else []
        cmd = [
            ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-probesize", "500000", "-analyzeduration", "1000000",
            "-ss", f"{inicio_s:.3f}", "-t", f"{duracion_s:.3f}",
            *pre, "-i", str(origen),
            "-map", "0:v:0", "-an",
            "-vf", vf,
            "-c:v", enc, *enc_args, "-pix_fmt", "yuv420p",
            "-f", "mp4", str(tmp),
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace",
                                creationflags=_CREATE_NO_WINDOW)
        if registrar_proc:
            registrar_proc(proc)
        try:
            _, err = proc.communicate()
            return proc.returncode, err or ""
        finally:
            if registrar_proc:
                registrar_proc(None)

    rc, err = -1, ""
    if usar_nvenc:
        rc, err = _correr("h264_nvenc", ["-preset", nv_preset, "-rc", "vbr", "-cq", "18"], hwdec=True)
        if rc != 0:
            rc, err = _correr("h264_nvenc", ["-preset", nv_preset, "-rc", "vbr", "-cq", "18"], hwdec=False)
    if rc != 0:
        rc, err = _correr("libx264", ["-preset", "veryfast", "-crf", "18"], hwdec=False)
    if rc != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(err.strip()[-300:] or f"ffmpeg falló en bloque {inicio_s:.1f}s (código {rc})")
    os.replace(tmp, destino_bloque)
    return True


def generar_preview_video(
    origen: Path,
    destino_antes: Path,
    destino_despues: Path,
    *,
    perfil: str = "equilibrado_spandrel",
    salida: str = "1080p",
    fidelidad: int = 75,
    desentrelazar: bool = False,
    rife60: bool = False,
    scrub_sec: float = 0.0,
    duracion_s: float = 3.0,
    usar_nvenc: bool = True,
    debe_parar=None,
    on_frame=None,
    registrar_proc=None,
) -> dict:
    """Genera dos clips cortos sincronizados (Original y Restaurado, H.264/AAC)
    usando el MISMO motor neuronal real del perfil elegido."""
    origen = Path(origen)
    if not origen.is_file():
        raise FileNotFoundError(f"Archivo no encontrado: {origen}")
    ff = encontrar_ffmpeg()
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en este equipo para generar la comparativa de vídeo.")
    destino_antes = Path(destino_antes)
    destino_despues = Path(destino_despues)
    destino_antes.parent.mkdir(parents=True, exist_ok=True)
    destino_despues.parent.mkdir(parents=True, exist_ok=True)
    inicio = max(0.0, float(scrub_sec or 0.0))
    es_svr2 = (perfil == "seedvr2")
    peso_sr = resolver_peso_sr(perfil) if (not es_svr2 and perfil != "rapido_gpu") else None
    dur_def = 1.5 if es_svr2 else (3.0 if peso_sr is not None else 4.0)
    dur = max(1.0, min(5.0, float(duracion_s or dur_def)))

    def _cancelado() -> bool:
        return bool(debe_parar and debe_parar())

    def _codificar(destino: Path, vf_args: list[str], con_audio: bool) -> None:
        if destino.is_file() and destino.stat().st_size > 0:
            return
        if _cancelado():
            raise RuntimeError("Comparativa cancelada por el usuario.")
        tmp = destino.with_suffix(".part.mp4")

        def _run(enc: str, enc_args: list[str], hwdec: bool) -> tuple[int, str]:
            pre = ["-hwaccel", "cuda"] if (hwdec and enc == "h264_nvenc") else []
            audio = ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k"] if con_audio else ["-an"]
            cmd = [
                ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-probesize", "500000", "-analyzeduration", "1000000",
                "-ss", f"{inicio:.3f}", "-t", f"{dur:.3f}",
                *pre, "-i", str(origen),
                "-map", "0:v:0", *audio,
                *vf_args,
                "-c:v", enc, *enc_args, "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                "-f", "mp4", str(tmp),
            ]
            proc = subprocess.Popen(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                text=True, creationflags=_CREATE_NO_WINDOW,
            )
            if registrar_proc is not None:
                registrar_proc(proc)
            t_ini = time.monotonic()
            while proc.poll() is None:
                if _cancelado():
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    proc.wait(timeout=5)
                    return -9, "Cancelado por el usuario"
                if time.monotonic() - t_ini > 90:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    proc.wait(timeout=5)
                    return -1, "Tiempo agotado (90 s)"
                time.sleep(0.1)
            err_txt = ""
            try:
                err_txt = proc.stderr.read() if proc.stderr else ""
            except Exception:
                pass
            return int(proc.returncode or 0), err_txt

        rc, err = -1, ""
        if usar_nvenc:
            rc, err = _run("h264_nvenc", ["-preset", "p1", "-tune", "ll", "-rc", "vbr", "-cq", "20"], True)
            if rc != 0 and not _cancelado():
                rc, err = _run("h264_nvenc", ["-preset", "p1", "-tune", "ll", "-rc", "vbr", "-cq", "20"], False)
        if rc != 0 and not _cancelado():
            rc, err = _run("libx264", ["-preset", "ultrafast", "-crf", "21"], False)
        if _cancelado():
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Comparativa cancelada por el usuario.")
        if rc != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(err.strip()[-300:] or f"No se pudo generar el clip de vista previa (código {rc})")
        os.replace(tmp, destino)

    # Clip original en H.264 8-bit compatible con WebView2 (tope 1080p para fluidez dual)
    vf_orig = ["-vf", "scale=w='if(gt(iw,ih),min(1920,iw),-2)':h='if(gt(iw,ih),-2,min(1920,ih))':flags=bilinear"]
    _codificar(destino_antes, vf_orig, con_audio=False)
    if _cancelado():
        raise RuntimeError("Comparativa cancelada por el usuario.")

    if not (destino_despues.is_file() and destino_despues.stat().st_size > 0):
        if es_svr2:
            info_vid = sondar_info_video(origen)
            tw, th = _tam_objetivo(info_vid["w"] or 1280, info_vid["h"] or 720, "1080p")
            if max(tw, th) > 1920:
                esc_t = 1920.0 / float(max(tw, th))
                tw = max(2, int(round(tw * esc_t)) // 2 * 2)
                th = max(2, int(round(th * esc_t)) // 2 * 2)
            seedvr2.restaurar_tramo_video_seedvr2(
                origen, destino_despues,
                ffmpeg=ff, info_vid=info_vid,
                inicio_s=inicio, duracion_s=dur,
                target_w=tw, target_h=th, fidelidad=int(fidelidad),
                desentrelazar=desentrelazar, rife60=rife60,
                usar_nvenc=usar_nvenc, es_preview=True, con_audio=True,
                debe_parar=debe_parar, on_frame=on_frame,
            )
        elif peso_sr is not None:
            _restaurar_tramo_video_sr(
                origen, destino_despues,
                peso_sr=peso_sr, inicio_s=inicio, duracion_s=dur,
                salida=salida, fidelidad=fidelidad, perfil=perfil,
                desentrelazar=desentrelazar, rife60=rife60,
                usar_nvenc=usar_nvenc, es_preview=True, con_audio=True,
                debe_parar=debe_parar, on_frame=on_frame,
            )
        else:
            vf_rest = ["-vf", construir_filtro_video(
                salida=salida, fidelidad=fidelidad,
                desentrelazar=desentrelazar, rife60=rife60, es_preview=True,
            )]
            _codificar(destino_despues, vf_rest, con_audio=True)

    return {
        "antes": str(destino_antes),
        "despues": str(destino_despues),
        "inicio_s": inicio,
        "duracion_s": dur,
        "modelo": "SeedVR2" if es_svr2 else (peso_sr.stem if peso_sr is not None else "GPU NVENC"),
    }


def ensamblar_video(
    origen: Path,
    bloques: list[Path],
    destino_final: Path,
    *,
    audio_copy: bool = True,
) -> Path:
    """Concatena los bloques restaurados y añade el audio original (-c:a copy)."""
    ff = encontrar_ffmpeg()
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en este equipo.")
    destino_final.parent.mkdir(parents=True, exist_ok=True)
    lista = destino_final.parent / f".concat_{destino_final.stem}.txt"
    tmp = destino_final.with_suffix(".final.part.mp4")
    try:
        lineas = []
        for b in bloques:
            ruta_esc = str(b.resolve()).replace("'", "'\\''")
            lineas.append(f"file '{ruta_esc}'")
        lista.write_text("\n".join(lineas), encoding="utf-8")

        # 1) Intento con audio original sin pérdida (-c:a copy)
        def _mux(audio_args: list[str]) -> tuple[int, str]:
            cmd = [
                ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "concat", "-safe", "0", "-i", str(lista),
                "-i", str(origen),
                "-map", "0:v:0", "-map", "1:a:0?",
                "-c:v", "copy", *audio_args,
                "-shortest", "-movflags", "+faststart",
                "-f", "mp4", str(tmp),
            ]
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                               creationflags=_CREATE_NO_WINDOW)
            return p.returncode, p.stderr or ""

        rc, err = _mux(["-c:a", "copy"] if audio_copy else ["-c:a", "aac", "-b:a", "192k"])
        if rc != 0 and audio_copy:
            # Contenedor MP4 rechaza algunos códecs de audio antiguos (p. ej. PCM de .MOV)
            rc, err = _mux(["-c:a", "aac", "-b:a", "192k"])
        if rc != 0 or not tmp.is_file():
            raise RuntimeError(err.strip()[-300:] or f"No se pudo ensamblar el vídeo (código {rc})")
        os.replace(tmp, destino_final)
        return destino_final
    finally:
        lista.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
