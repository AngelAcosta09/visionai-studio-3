"""Motor local SeedVR2 (difusión pesada para restauración profunda de fotos y vídeos).

Integra de forma 100 % local (solo loopback `127.0.0.1`, cero red externa) el
motor **SeedVR2** instalado en el ComfyUI local del equipo (p. ej.
`C:\\Users\\<usuario>\\ComfyUI` con `seedvr2_3b_int8_convrot.safetensors` /
`seedvr2_7b*` y `seedvr2_ema_vae_fp16.safetensors`).

Características:
- Descubrimiento automático de la instalación local de ComfyUI y de los pesos
  SeedVR2 (prefiere 7B si está presente, si no 3B INT8).
- Si el servidor local de ComfyUI ya está activo en `127.0.0.1:8188`, lo
  reutiliza; si no, lo arranca automáticamente en segundo plano sin ventana ni
  navegador (`--listen 127.0.0.1 --port 8188 --disable-auto-launch`) y lo
  apaga limpiamente al cerrar VisionAI si fue lanzado por la propia app.
- Restaura fotos y bloques de vídeo con progreso fotograma a fotograma y
  cancelación/pausa inmediata entre fotogramas (respetando los checkpoints de
  15 s de Mejorar IA).

Regla de arquitectura: `engines/` nunca importa `core/`, `gui/` ni `gui_web/`.
"""
from __future__ import annotations

import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

_log = logging.getLogger("visionai.engines.seedvr2")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PUERTO_DEF = 8188
_SRV_LOCK = threading.Lock()
_SRV_PROC: subprocess.Popen | None = None


def _rutas_comfy_candidatas() -> list[Path]:
    cands: list[Path] = []
    env = os.environ.get("VISIONAI_COMFYUI_DIR", "").strip()
    if env:
        cands.append(Path(env))
    cands.append(Path.home() / "ComfyUI")
    cands.append(Path(r"C:\ComfyUI"))
    cands.append(Path(r"F:\ComfyUI"))
    vistas: list[Path] = []
    vistos: set[str] = set()
    for p in cands:
        k = os.path.normcase(str(p))
        if k not in vistos:
            vistos.add(k)
            vistas.append(p)
    return vistas


def _encontrar_python_comfy(comfy_dir: Path) -> Path | None:
    for rel in (
        Path("venv") / "Scripts" / "python.exe",
        Path(".venv") / "Scripts" / "python.exe",
        Path("python_embeded") / "python.exe",
        Path("venv") / "bin" / "python",
    ):
        cand = comfy_dir / rel
        if cand.is_file():
            return cand
    return None


def _buscar_pesos_seedvr2(comfy_dir: Path) -> tuple[str | None, str | None, list[str]]:
    """Devuelve (unet_name, vae_name, lista_todos_pesos) dentro de comfy_dir/models."""
    modelos = comfy_dir / "models"
    unets: list[Path] = []
    for sub in ("diffusion_models", "unet", "SEEDVR2", "seedvr2"):
        d = modelos / sub
        if d.is_dir():
            for ext in ("*.safetensors", "*.gguf", "*.pth", "*.pt"):
                unets.extend(
                    p for p in sorted(d.glob(ext))
                    if "seedvr" in p.name.lower() and "vae" not in p.name.lower()
                )
    vaes: list[Path] = []
    for sub in ("vae", "SEEDVR2", "seedvr2"):
        d = modelos / sub
        if d.is_dir():
            for ext in ("*.safetensors", "*.pth", "*.pt"):
                vaes.extend(
                    p for p in sorted(d.glob(ext))
                    if "seedvr" in p.name.lower() and "vae" in p.name.lower()
                )
    # Preferir 7B si está instalado, si no 3B
    unets.sort(key=lambda p: (0 if "7b" in p.name.lower() else 1, p.name.lower()))
    unet = unets[0].name if unets else None
    vae = vaes[0].name if vaes else None
    todos = [p.name for p in unets] + [p.name for p in vaes]
    return unet, vae, todos


def _servidor_responde(puerto: int = _PUERTO_DEF, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/system_stats", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def detectar_seedvr2(puerto: int = _PUERTO_DEF) -> dict:
    """Detecta instalación local de ComfyUI + pesos SeedVR2 (rápido, sin arrancar procesos)."""
    for comfy in _rutas_comfy_candidatas():
        main_py = comfy / "main.py"
        py_exe = _encontrar_python_comfy(comfy)
        if not (main_py.is_file() and py_exe is not None):
            continue
        unet, vae, todos = _buscar_pesos_seedvr2(comfy)
        if unet and vae:
            return {
                "disponible": True,
                "comfy_dir": str(comfy),
                "python": str(py_exe),
                "unet": unet,
                "vae": vae,
                "pesos": todos,
                "puerto": int(puerto),
                "etiqueta": "SeedVR2 7B" if "7b" in unet.lower() else "SeedVR2 3B INT8",
            }
    return {
        "disponible": False,
        "comfy_dir": None,
        "python": None,
        "unet": None,
        "vae": None,
        "pesos": [],
        "puerto": int(puerto),
        "etiqueta": "SeedVR2 (no instalado)",
    }


def asegurar_servidor(info: dict | None = None, *, timeout_s: float = 75.0) -> tuple[str, dict]:
    """Asegura que el servidor local loopback `127.0.0.1:8188` de SeedVR2 esté listo."""
    global _SRV_PROC
    info = info or detectar_seedvr2()
    if not info.get("disponible"):
        raise RuntimeError(
            "No se encontró la instalación local de SeedVR2 (ComfyUI + pesos seedvr2_* y VAE)."
        )
    puerto = int(info.get("puerto") or _PUERTO_DEF)
    base_url = f"http://127.0.0.1:{puerto}"
    if _servidor_responde(puerto):
        return base_url, info

    with _SRV_LOCK:
        if _servidor_responde(puerto):
            return base_url, info
        if _SRV_PROC is None or _SRV_PROC.poll() is not None:
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            cmd = [
                str(info["python"]),
                "main.py",
                "--listen", "127.0.0.1",
                "--port", str(puerto),
                "--disable-auto-launch",
                "--windows-standalone-build",
            ]
            _log.info("Arrancando servidor local SeedVR2 en %s…", base_url)
            _SRV_PROC = subprocess.Popen(
                cmd,
                cwd=str(info["comfy_dir"]),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
            )

    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        if _servidor_responde(puerto, timeout=2.0):
            return base_url, info
        if _SRV_PROC is not None and _SRV_PROC.poll() is not None:
            raise RuntimeError(f"El servidor local de SeedVR2 se detuvo al iniciar (código {_SRV_PROC.returncode}).")
        time.sleep(0.8)
    raise RuntimeError("El servidor local de SeedVR2 tardó demasiado en responder en 127.0.0.1.")


def detener_servidor_propio() -> None:
    """Detiene el proceso ComfyUI local solo si fue lanzado por VisionAI."""
    global _SRV_PROC
    with _SRV_LOCK:
        proc, _SRV_PROC = _SRV_PROC, None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _grafo_seedvr2_imagen(
    nombre_entrada: str,
    prefijo_salida: str,
    *,
    unet: str,
    vae: str,
    multiplicador: float = 2.0,
    seed: int = 1,
    correccion_color: str = "wavelet",
) -> dict:
    """Grafo oficial SeedVR2 (difusión de 1 paso) compatible con ComfyUI core."""
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": nombre_entrada}},
        "2": {
            "class_type": "ResizeImageMaskNode",
            "inputs": {
                "input": ["1", 0],
                "resize_type": "scale by multiplier",
                "resize_type.multiplier": float(multiplicador),
                "scale_method": "lanczos",
            },
        },
        "3": {"class_type": "SeedVR2Preprocess", "inputs": {"resized_images": ["2", 0]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": str(vae)}},
        "5": {"class_type": "VAEEncode", "inputs": {"pixels": ["3", 0], "vae": ["4", 0]}},
        "6": {"class_type": "UNETLoader", "inputs": {"unet_name": str(unet), "weight_dtype": "default"}},
        "7": {"class_type": "SeedVR2Conditioning", "inputs": {"model": ["6", 0], "vae_conditioning": ["5", 0]}},
        "8": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["6", 0],
                "positive": ["7", 0],
                "negative": ["7", 1],
                "latent_image": ["5", 0],
                "seed": int(seed),
                "steps": 1,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
            },
        },
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["4", 0]}},
        "10": {
            "class_type": "SeedVR2PostProcessing",
            "inputs": {
                "images": ["9", 0],
                "original_resized_images": ["2", 0],
                "color_correction_method": str(correccion_color),
            },
        },
        "11": {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": prefijo_salida}},
    }


def _ejecutar_grafo_imagen(
    base_url: str,
    comfy_dir: Path,
    img_pil: Image.Image,
    *,
    unet: str,
    vae: str,
    multiplicador: float,
    seed: int = 1,
    debe_parar=None,
    timeout_s: float = 240.0,
) -> Image.Image:
    """Envía una imagen PIL al servidor local SeedVR2 y recupera la imagen restaurada."""
    in_dir = comfy_dir / "input" / "visionai_svr2"
    in_dir.mkdir(parents=True, exist_ok=True)
    tag = f"v_{int(time.time() * 1000)}_{os.getpid()}_{threading.get_ident()}"
    in_path = in_dir / f"{tag}.png"
    img_pil.convert("RGB").save(in_path, format="PNG")
    try:
        grafo = _grafo_seedvr2_imagen(
            f"visionai_svr2/{tag}.png",
            f"visionai_svr2/{tag}",
            unet=unet,
            vae=vae,
            multiplicador=multiplicador,
            seed=seed,
            correccion_color="none",
        )
        req = urllib.request.Request(
            f"{base_url}/prompt",
            data=json.dumps({"prompt": grafo}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            pid = json.loads(resp.read().decode("utf-8"))["prompt_id"]

        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout_s:
            if debe_parar and debe_parar():
                try:
                    urllib.request.urlopen(
                        urllib.request.Request(f"{base_url}/interrupt", data=b"", method="POST"),
                        timeout=5,
                    )
                except Exception:
                    pass
                raise RuntimeError("Restauración SeedVR2 pausada o cancelada por el usuario.")
            time.sleep(0.35)
            with urllib.request.urlopen(f"{base_url}/history/{pid}", timeout=20) as hr:
                hist = json.loads(hr.read().decode("utf-8"))
            if pid not in hist:
                continue
            item = hist[pid]
            st = item.get("status") or {}
            if st.get("status_str") != "success":
                raise RuntimeError(f"SeedVR2 falló: {json.dumps(st.get('messages', []))[:260]}")
            salidas = (item.get("outputs") or {}).get("11", {}).get("images") or []
            if not salidas:
                raise RuntimeError("SeedVR2 terminó sin devolver imagen de salida.")
            img_meta = salidas[0]
            qs = urllib.parse.urlencode({
                "filename": img_meta["filename"],
                "subfolder": img_meta.get("subfolder", ""),
                "type": img_meta.get("type", "output"),
            })
            with urllib.request.urlopen(f"{base_url}/view?{qs}", timeout=30) as vr:
                raw_out = vr.read()
            # Limpiar archivo temporal de output de ComfyUI si existe
            try:
                out_p = comfy_dir / "output" / (img_meta.get("subfolder") or "") / img_meta["filename"]
                if out_p.is_file():
                    out_p.unlink(missing_ok=True)
            except OSError:
                pass
            return Image.open(io.BytesIO(raw_out)).convert("RGB")
        raise RuntimeError("SeedVR2 superó el tiempo límite para este fotograma.")
    finally:
        in_path.unlink(missing_ok=True)


def _calc_multiplicador_y_entrada(
    w0: int, h0: int, tw: int, th: int, *, es_preview: bool = False
) -> tuple[int, int, float]:
    """Calcula dimensiones de entrada seguras para SeedVR2 (evita OOM en 16 GB VRAM)."""
    max_in = 640 if es_preview else 960
    if max(w0, h0) > max_in:
        esc = max_in / float(max(w0, h0))
        in_w = max(64, int(round(w0 * esc)) // 8 * 8)
        in_h = max(64, int(round(h0 * esc)) // 8 * 8)
    else:
        in_w = max(64, w0 // 8 * 8)
        in_h = max(64, h0 // 8 * 8)
    mult = max(1.5, min(4.0, max(tw / float(in_w), th / float(in_h))))
    # En 16 GB VRAM, acotar el lado de salida de difusión a <= 2160/2560 px (y luego
    # escalar limpiamente a 4K) evita OOM del VAE mientras preserva todo el detalle.
    max_diff = 1536 if es_preview else 2560
    if max(in_w, in_h) * mult > max_diff:
        mult = max(1.25, max_diff / float(max(in_w, in_h)))
    return in_w, in_h, round(mult, 2)


def restaurar_imagen_seedvr2(
    img_pil: Image.Image,
    *,
    target_w: int,
    target_h: int,
    fidelidad: int = 80,
    es_preview: bool = False,
    debe_parar=None,
) -> Image.Image:
    """Restaura una foto/fotograma usando SeedVR2 difusión local en GPU."""
    base_url, info = asegurar_servidor()
    rgb = img_pil.convert("RGB")
    w0, h0 = rgb.size
    in_w, in_h, mult = _calc_multiplicador_y_entrada(w0, h0, target_w, target_h, es_preview=es_preview)
    img_in = rgb.resize((in_w, in_h), Image.Resampling.LANCZOS) if (in_w, in_h) != (w0, h0) else rgb

    out = _ejecutar_grafo_imagen(
        base_url,
        Path(info["comfy_dir"]),
        img_in,
        unet=info["unet"],
        vae=info["vae"],
        multiplicador=mult,
        seed=1,
        debe_parar=debe_parar,
    )
    if out.size != (target_w, target_h):
        out = out.resize((target_w, target_h), Image.Resampling.LANCZOS)

    fid = max(20, min(100, int(fidelidad)))
    peso_ia = 0.50 + 0.50 * ((fid - 20) / 80.0)
    if peso_ia < 0.995:
        ref = rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)
        out = Image.blend(ref, out, peso_ia)
    return out


def restaurar_tramo_video_seedvr2(
    origen: Path,
    destino: Path,
    *,
    ffmpeg: str,
    info_vid: dict,
    inicio_s: float,
    duracion_s: float,
    target_w: int,
    target_h: int,
    fidelidad: int = 80,
    desentrelazar: bool = False,
    rife60: bool = False,
    usar_nvenc: bool = True,
    es_preview: bool = False,
    con_audio: bool = False,
    debe_parar=None,
    on_frame=None,
) -> bool:
    """Restaura un bloque de vídeo usando SeedVR2 (difusión pesada) fotograma a fotograma."""
    base_url, info = asegurar_servidor()
    comfy_dir = Path(info["comfy_dir"])
    etq = info.get("etiqueta") or "SeedVR2"
    w0, h0, fps0 = info_vid["w"], info_vid["h"], info_vid["fps"]
    fps_out = 60.0 if rife60 else fps0
    in_w, in_h, mult = _calc_multiplicador_y_entrada(w0, h0, target_w, target_h, es_preview=es_preview)

    tmp_dir = Path(tempfile.mkdtemp(prefix="visionai_svr2_blk_"))
    tmp_mp4 = destino.with_suffix(".part.mp4")
    try:
        src_dir = tmp_dir / "src"
        out_dir = tmp_dir / "out"
        src_dir.mkdir()
        out_dir.mkdir()

        pre = []
        if desentrelazar:
            pre.append("bwdif=mode=0:parity=-1:deint=all")
        if rife60:
            pre.append("framerate=fps=60:interp_start=0:interp_end=255:scene=8.2")
        ext_cmd = [
            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-probesize", "500000", "-analyzeduration", "1000000",
            "-ss", f"{inicio_s:.3f}", "-t", f"{duracion_s:.3f}",
            "-i", str(origen),
            "-map", "0:v:0", "-an",
        ]
        if pre:
            ext_cmd.extend(["-vf", ",".join(pre)])
        ext_cmd.append(str(src_dir / "f%06d.png"))
        p_ext = subprocess.run(ext_cmd, capture_output=True, text=True, timeout=180,
                               creationflags=_CREATE_NO_WINDOW)
        if p_ext.returncode != 0:
            raise RuntimeError((p_ext.stderr or "").strip()[-300:] or "No se pudieron extraer fotogramas.")

        frames = sorted(src_dir.glob("f*.png"))
        if not frames:
            raise RuntimeError("No se extrajo ningún fotograma del bloque de vídeo.")

        total = len(frames)
        t_ini = time.monotonic()
        fid = max(20, min(100, int(fidelidad)))
        peso_ia = 0.50 + 0.50 * ((fid - 20) / 80.0)

        for idx, fp in enumerate(frames, start=1):
            if debe_parar and debe_parar():
                raise RuntimeError("Restauración SeedVR2 pausada o cancelada por el usuario.")
            with Image.open(fp) as im_raw:
                rgb = im_raw.convert("RGB")
                img_in = rgb.resize((in_w, in_h), Image.Resampling.LANCZOS) if rgb.size != (in_w, in_h) else rgb
                rest = _ejecutar_grafo_imagen(
                    base_url,
                    comfy_dir,
                    img_in,
                    unet=info["unet"],
                    vae=info["vae"],
                    multiplicador=mult,
                    seed=1,
                    debe_parar=debe_parar,
                )
                if rest.size != (target_w, target_h):
                    rest = rest.resize((target_w, target_h), Image.Resampling.LANCZOS)
                if peso_ia < 0.995:
                    ref = rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)
                    rest = Image.blend(ref, rest, peso_ia)
                rest.save(out_dir / f"u{idx:06d}.png", format="PNG")
            if on_frame:
                dt = max(0.01, time.monotonic() - t_ini)
                on_frame(idx, total, idx / dt, etq)

        # Codificar fotogramas restaurados en alta calidad (NVENC cq 16 o libx264 crf 16)
        def _cod(hw: bool) -> tuple[int, str]:
            cmd = [
                ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-framerate", f"{fps_out:.4f}",
                "-i", str(out_dir / "u%06d.png"),
            ]
            if con_audio:
                cmd.extend([
                    "-ss", f"{inicio_s:.3f}", "-t", f"{duracion_s:.3f}",
                    "-i", str(origen),
                    "-map", "0:v:0", "-map", "1:a:0?",
                    "-c:a", "aac", "-b:a", "128k", "-shortest",
                ])
            else:
                cmd.extend(["-map", "0:v:0", "-an"])
            if hw:
                cmd.extend(["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "16"])
            else:
                cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "16"])
            cmd.extend(["-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(tmp_mp4)])
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                               creationflags=_CREATE_NO_WINDOW)
            return p.returncode, p.stderr or ""

        rc, err = (-1, "")
        if usar_nvenc:
            rc, err = _cod(True)
        if rc != 0:
            rc, err = _cod(False)
        if rc != 0 or not tmp_mp4.is_file() or tmp_mp4.stat().st_size == 0:
            tmp_mp4.unlink(missing_ok=True)
            raise RuntimeError(err.strip()[-300:] or f"Error al codificar bloque SeedVR2 (código {rc})")
        os.replace(tmp_mp4, destino)
        return True
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        tmp_mp4.unlink(missing_ok=True)
