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
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from .. import config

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

    info["pesos_spandrel"] = [p.name for p in _buscar_pesos(("*.pth", "*.safetensors", "*.ckpt"))
                              if "seedvr" not in p.name.lower()]
    info["pesos_seedvr2"] = [p.name for p in _buscar_pesos(("*seedvr*", "*SeedVR*"))]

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


def _restaurar_pil_gpu(img: Image.Image, *, salida: str = "1080p",
                       fidelidad: int = 75, perfil: str = "rapido_gpu") -> Image.Image:
    """Restaura y escala una imagen PIL usando PyTorch CUDA (o CPU fallback).

    1) Opcionalmente aplica un modelo `spandrel` local si está instalado.
    2) Si no, ejecuta el pipeline GPU nativo: reducción de ruido conservando
       bordes, escalado bicúbico con antialias y realce multi-escala de
       detalle + micro-contraste calibrado según `fidelidad` (20..100).
    """
    import torch
    import torch.nn.functional as F

    rgb = img.convert("RGB")
    w, h = rgb.size
    nw, nh = _tam_objetivo(w, h, salida)
    fid = max(20, min(100, int(fidelidad))) / 100.0
    device = "cuda" if torch.cuda.is_available() else "cpu"

    # Ruta opcional spandrel (SPAN / Real-ESRGAN) si el usuario instaló pesos
    if perfil == "equilibrado_spandrel":
        pesos = [p for p in _buscar_pesos(("*.pth", "*.safetensors")) if "seedvr" not in p.name.lower()]
        if pesos:
            try:
                import spandrel
                model = spandrel.ModelLoader().load_from_file(str(pesos[0]))
                model = model.to(device).eval()
                arr = np.asarray(rgb, dtype=np.float32) / 255.0
                t = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device)
                with torch.no_grad():
                    out_t = model(t).clamp(0.0, 1.0)
                if out_t.shape[-1] != nw or out_t.shape[-2] != nh:
                    out_t = F.interpolate(out_t, size=(nh, nw), mode="bicubic",
                                          align_corners=False, antialias=True).clamp(0.0, 1.0)
                res = (out_t[0].permute(1, 2, 0).cpu().numpy() * 255.0).round().astype(np.uint8)
                del model, t, out_t
                if device == "cuda":
                    torch.cuda.empty_cache()
                return Image.fromarray(res, mode="RGB")
            except Exception as exc:
                _log.warning("Fallback desde spandrel al motor GPU integrado: %s", exc)

    # Limpieza de ruido preservando bordes antes de escalar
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
                           desentrelazar: bool = False, rife60: bool = False) -> str:
    """Construye la cadena `-vf` de restauración local para vídeos."""
    fid = max(20, min(100, int(fidelidad))) / 100.0
    filtros = []
    if desentrelazar:
        filtros.append("bwdif=mode=0:parity=-1:deint=all")
    # Reducción de ruido espacial + temporal (limpia VHS, grano nocturno y compresión)
    luma_sp = round(4.5 - 2.0 * fid, 2)
    luma_tmp = round(5.5 - 2.0 * fid, 2)
    filtros.append(f"hqdn3d={luma_sp}:{round(luma_sp * 0.8, 2)}:{luma_tmp}:{round(luma_tmp * 0.8, 2)}")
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
        filtros.append("minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:vsbmc=1")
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
                    fidelidad: int = 75, perfil: str = "rapido_gpu",
                    desentrelazar: bool = False, scrub_sec: float = 0.0) -> dict:
    """Genera una vista previa real Antes / Después (foto o fotograma en scrub_sec)."""
    origen = Path(origen)
    if not origen.is_file():
        raise FileNotFoundError(f"Archivo no encontrado: {origen}")
    if not es_video:
        with Image.open(origen) as im:
            antes = ImageOps.exif_transpose(im).convert("RGB")
            w0, h0 = antes.size
            despues = _restaurar_pil_gpu(antes, salida=salida, fidelidad=fidelidad, perfil=perfil)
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
    antes = _extraer_frame_video(ff, origen, scrub_sec, vf=None)
    w0, h0 = antes.size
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


def sondar_duracion_video(ruta: Path) -> float:
    """Duración en segundos vía ffprobe (0.0 si falla)."""
    ffp = encontrar_ffprobe(encontrar_ffmpeg())
    if not ffp:
        return 0.0
    try:
        p = subprocess.run(
            [ffp, "-v", "error", "-probesize", "1M", "-analyzeduration", "1000000",
             "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1",
             str(ruta)],
            capture_output=True, text=True, timeout=20, creationflags=_CREATE_NO_WINDOW,
        )
        if p.returncode == 0 and p.stdout.strip():
            return max(0.0, float(p.stdout.strip()))
    except Exception:
        pass
    return 0.0


def restaurar_bloque_video(
    origen: Path,
    destino_bloque: Path,
    *,
    inicio_s: float,
    duracion_s: float,
    salida: str = "1080p",
    fidelidad: int = 75,
    desentrelazar: bool = False,
    rife60: bool = False,
    usar_nvenc: bool = True,
    registrar_proc=None,
) -> bool:
    """Restaura un bloque temporal [inicio_s, inicio_s + duracion_s] sin audio
    (el audio original se muxea intacto al ensamblar todos los bloques)."""
    ff = encontrar_ffmpeg()
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en este equipo.")
    vf = construir_filtro_video(salida=salida, fidelidad=fidelidad,
                                desentrelazar=desentrelazar, rife60=rife60)
    tmp = destino_bloque.with_suffix(".part.mp4")

    def _correr(enc: str, enc_args: list[str], hwdec: bool = False) -> tuple[int, str]:
        pre = ["-hwaccel", "cuda"] if (hwdec and enc == "h264_nvenc") else []
        cmd = [
            ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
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
        rc, err = _correr("h264_nvenc", ["-preset", "p4", "-rc", "vbr", "-cq", "19"], hwdec=True)
        if rc != 0:
            rc, err = _correr("h264_nvenc", ["-preset", "p4", "-rc", "vbr", "-cq", "19"], hwdec=False)
    if rc != 0:
        rc, err = _correr("libx264", ["-preset", "veryfast", "-crf", "19"], hwdec=False)
    if rc != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(err.strip()[-300:] or f"ffmpeg falló en bloque {inicio_s:.1f}s (código {rc})")
    os.replace(tmp, destino_bloque)
    return True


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
