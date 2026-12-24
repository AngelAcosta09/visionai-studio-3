"""Modelos neuronales reales de super-resolución en PyTorch (100 % local, CUDA FP16).

Soporta de forma nativa y sin dependencias externas:
- **Real-ESRGAN** (RRDBNet formato nuevo: `RealESRGAN_x4plus.pth`, etc.).
- **ESRGAN clásico** (RRDBNet formato antiguo: `4x-UltraSharp.pth`, etc., con
  mapeo automático 1:1 de las 702 claves del state_dict).
- Cualquier otra arquitectura compatible con `spandrel` si está instalado
  (SPAN, SwinIR, HAT, Real-CUGAN, SCUNet, NAFNet, etc.).

Características clave para producción en GPU (p. ej. RTX 5070 Ti 16 GB):
- Inferencia en **FP16** (`torch.float16`) para duplicar velocidad y reducir VRAM.
- **Tiling con solape y mezcla suave (feathered blending)** para evitar costuras
  entre bloques y garantizar cero errores OOM incluso en 4K/8K.
- Caché de instancia en GPU reutilizable fotograma a fotograma en vídeos y lotes,
  con liberación explícita de VRAM (`liberar_cache_sr()`).

Regla de arquitectura: `engines/` nunca importa `core/`, `gui/` ni `gui_web/`.
"""
from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

import numpy as np

_log = logging.getLogger("visionai.engines.sr_models")


def _crear_rrdbnet(num_in_ch: int = 3, num_out_ch: int = 3, num_feat: int = 64,
                   num_block: int = 23, num_grow_ch: int = 32, scale: int = 4):
    """Construye RRDBNet (Real-ESRGAN / ESRGAN) bajo demanda (import perezoso de torch)."""
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    class ResidualDenseBlock(nn.Module):
        def __init__(self, nf: int, gc: int):
            super().__init__()
            self.conv1 = nn.Conv2d(nf, gc, 3, 1, 1)
            self.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
            self.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1)
            self.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
            self.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(negative_slope=0.2, inplace=True)

        def forward(self, x):
            x1 = self.lrelu(self.conv1(x))
            x2 = self.lrelu(self.conv2(torch.cat((x, x1), 1)))
            x3 = self.lrelu(self.conv3(torch.cat((x, x1, x2), 1)))
            x4 = self.lrelu(self.conv4(torch.cat((x, x1, x2, x3), 1)))
            x5 = self.conv5(torch.cat((x, x1, x2, x3, x4), 1))
            return x5 * 0.2 + x

    class RRDB(nn.Module):
        def __init__(self, nf: int, gc: int):
            super().__init__()
            self.rdb1 = ResidualDenseBlock(nf, gc)
            self.rdb2 = ResidualDenseBlock(nf, gc)
            self.rdb3 = ResidualDenseBlock(nf, gc)

        def forward(self, x):
            out = self.rdb1(x)
            out = self.rdb2(out)
            out = self.rdb3(out)
            return out * 0.2 + x

    class RRDBNet(nn.Module):
        def __init__(self):
            super().__init__()
            self.scale = scale
            in_ch = num_in_ch * (4 if scale == 2 else (16 if scale == 1 else 1))
            self.conv_first = nn.Conv2d(in_ch, num_feat, 3, 1, 1)
            self.body = nn.Sequential(*[RRDB(num_feat, num_grow_ch) for _ in range(num_block)])
            self.conv_body = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_up1 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_up2 = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_hr = nn.Conv2d(num_feat, num_feat, 3, 1, 1)
            self.conv_last = nn.Conv2d(num_feat, num_out_ch, 3, 1, 1)
            self.lrelu = nn.LeakyReLU(negative_slope=0.2, inplace=True)

        def forward(self, x):
            if self.scale == 2:
                x = F.pixel_unshuffle(x, 2)
            elif self.scale == 1:
                x = F.pixel_unshuffle(x, 4)
            feat = self.conv_first(x)
            body_feat = self.conv_body(self.body(feat))
            feat = feat + body_feat
            feat = self.lrelu(self.conv_up1(F.interpolate(feat, scale_factor=2, mode="nearest")))
            feat = self.lrelu(self.conv_up2(F.interpolate(feat, scale_factor=2, mode="nearest")))
            out = self.conv_last(self.lrelu(self.conv_hr(feat)))
            return out

    return RRDBNet()


_OLD_RDB_RE = re.compile(r"^model\.1\.sub\.(\d+)\.RDB([123])\.conv([1-5])\.0\.(weight|bias)$")
_OLD_BODY_RE = re.compile(r"^model\.1\.sub\.(\d+)\.(weight|bias)$")


def _extraer_state_dict(raw) -> dict:
    if isinstance(raw, dict):
        for clave in ("params_ema", "params", "state_dict", "model"):
            if clave in raw and isinstance(raw[clave], dict):
                return raw[clave]
        return raw
    raise ValueError("Formato de checkpoint no reconocido")


def _convertir_esrgan_antiguo(sd: dict) -> dict | None:
    """Convierte claves ESRGAN clásico (`model.0.*`, `4x-UltraSharp.pth`) a RRDBNet nuevo."""
    if "model.0.weight" not in sd or "model.10.weight" not in sd:
        return None
    max_blk = -1
    for k in sd:
        m = _OLD_RDB_RE.match(k)
        if m:
            max_blk = max(max_blk, int(m.group(1)))
    if max_blk < 0:
        return None
    idx_conv_body = max_blk + 1
    nuevo: dict = {}
    for k, v in sd.items():
        if k.startswith("model.0."):
            nuevo["conv_first." + k[len("model.0."):]] = v
        elif k.startswith("model.3."):
            nuevo["conv_up1." + k[len("model.3."):]] = v
        elif k.startswith("model.6."):
            nuevo["conv_up2." + k[len("model.6."):]] = v
        elif k.startswith("model.8."):
            nuevo["conv_hr." + k[len("model.8."):]] = v
        elif k.startswith("model.10."):
            nuevo["conv_last." + k[len("model.10."):]] = v
        else:
            m = _OLD_RDB_RE.match(k)
            if m:
                bi, rdb, ci, wb = m.groups()
                nuevo[f"body.{bi}.rdb{rdb}.conv{ci}.{wb}"] = v
                continue
            mb = _OLD_BODY_RE.match(k)
            if mb and int(mb.group(1)) == idx_conv_body:
                nuevo[f"conv_body.{mb.group(2)}"] = v
                continue
            return None
    return nuevo


def _cargar_rrdbnet_nativo(ruta: Path):
    """Carga un peso RRDBNet (Real-ESRGAN o ESRGAN clásico) sin spandrel."""
    import torch
    if ruta.suffix.lower() == ".safetensors":
        from safetensors.torch import load_file
        sd = load_file(str(ruta), device="cpu")
    else:
        raw = torch.load(str(ruta), map_location="cpu", weights_only=False)
        sd = _extraer_state_dict(raw)

    if "conv_first.weight" not in sd:
        conv = _convertir_esrgan_antiguo(sd)
        if conv is None:
            return None, 4
        sd = conv

    if "conv_first.weight" not in sd or "conv_last.weight" not in sd:
        return None, 4

    w_first = sd["conv_first.weight"]
    w_last = sd["conv_last.weight"]
    num_feat = int(w_first.shape[0])
    in_ch_raw = int(w_first.shape[1])
    num_out_ch = int(w_last.shape[0])
    scale = 4 if in_ch_raw == 3 else (2 if in_ch_raw == 12 else (1 if in_ch_raw == 48 else 4))
    num_in_ch = 3
    num_grow_ch = int(sd["body.0.rdb1.conv1.weight"].shape[0]) if "body.0.rdb1.conv1.weight" in sd else 32
    bloques = {
        int(k.split(".")[1])
        for k in sd
        if k.startswith("body.") and len(k.split(".")) > 2 and k.split(".")[1].isdigit()
    }
    num_block = (max(bloques) + 1) if bloques else 23
    net = _crear_rrdbnet(
        num_in_ch=num_in_ch, num_out_ch=num_out_ch,
        num_feat=num_feat, num_block=num_block,
        num_grow_ch=num_grow_ch, scale=scale,
    )
    net.load_state_dict(sd, strict=True)
    return net, scale


def es_peso_compatible(ruta: Path) -> bool:
    """Comprueba rápido si un archivo `.pth`/`.safetensors` es cargable por este motor."""
    if not ruta.is_file():
        return False
    nom = ruta.name.lower()
    if "seedvr" in nom:
        return False
    if ruta.suffix.lower() not in (".pth", ".safetensors", ".pt", ".ckpt"):
        return False
    # Si es RRDBNet conocido por nombre o si spandrel está instalado, es compatible
    if any(t in nom for t in ("esrgan", "ultrasharp", "rrdb", "remacri", "nmkd", "4x-", "4x_")):
        return True
    try:
        import importlib
        if importlib.util.find_spec("spandrel") is not None:
            return True
    except Exception:
        pass
    try:
        net, _ = _cargar_rrdbnet_nativo(ruta)
        return net is not None
    except Exception:
        return False


class MotorSR:
    """Envoltorio de inferencia neuronal en GPU FP16 con tiling sin costuras."""

    def __init__(self, ruta: Path, device: str | None = None):
        import torch
        self.ruta = Path(ruta)
        self.nombre = self.ruta.stem
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.half = (self.device == "cuda")
        if self.device == "cuda":
            torch.backends.cudnn.benchmark = True
            try:
                _, total_b = torch.cuda.mem_get_info(0)
                self.tile_def = 768 if total_b >= 11 * (1024 ** 3) else 512
            except Exception:
                self.tile_def = 512
        else:
            self.tile_def = 384

        net, scale = _cargar_rrdbnet_nativo(self.ruta)
        if net is None:
            import spandrel
            desc = spandrel.ModelLoader().load_from_file(str(self.ruta))
            net = desc.model
            scale = int(getattr(desc, "scale", 4) or 4)
        self.scale = int(scale)
        self.model = net.to(self.device).eval()
        if self.half:
            self.model = self.model.half()
        self._lock = threading.Lock()
        _log.info("MotorSR cargado: %s (scale=%dx, device=%s, fp16=%s)",
                  self.ruta.name, self.scale, self.device, self.half)

    def infer_tensor(self, t, *, tile_size: int = 512, overlap: int = 32):
        """Ejecuta super-resolución sobre un tensor BCHW [0..1] con tiling suave."""
        import torch
        b, c, h, w = t.shape
        dtype = torch.float16 if self.half else torch.float32
        t = t.to(device=self.device, dtype=dtype, non_blocking=True)
        with self._lock, torch.no_grad():
            if max(h, w) <= tile_size:
                return self.model(t).float().clamp_(0.0, 1.0)

            s = self.scale
            out = torch.zeros((b, c, h * s, w * s), device=self.device, dtype=torch.float32)
            peso = torch.zeros((1, 1, h * s, w * s), device=self.device, dtype=torch.float32)
            paso = max(64, tile_size - overlap * 2)

            ys = list(range(0, max(1, h - tile_size + 1), paso))
            if ys[-1] + tile_size < h:
                ys.append(max(0, h - tile_size))
            xs = list(range(0, max(1, w - tile_size + 1), paso))
            if xs[-1] + tile_size < w:
                xs.append(max(0, w - tile_size))

            for y0 in ys:
                y1 = min(h, y0 + tile_size)
                for x0 in xs:
                    x1 = min(w, x0 + tile_size)
                    tile = t[:, :, y0:y1, x0:x1]
                    pred = self.model(tile).float().clamp_(0.0, 1.0)
                    th, tw = pred.shape[-2], pred.shape[-1]
                    # Máscara trapezoidal suave en bordes interiores (cero costuras)
                    wy = torch.ones(th, device=self.device, dtype=torch.float32)
                    wx = torch.ones(tw, device=self.device, dtype=torch.float32)
                    ov_s = min(overlap * s, th // 3, tw // 3)
                    if ov_s > 1:
                        rampa = torch.linspace(0.05, 1.0, ov_s, device=self.device)
                        if y0 > 0:
                            wy[:ov_s] = rampa
                        if y1 < h:
                            wy[-ov_s:] = torch.flip(rampa, [0])
                        if x0 > 0:
                            wx[:ov_s] = rampa
                        if x1 < w:
                            wx[-ov_s:] = torch.flip(rampa, [0])
                    mask = (wy[:, None] * wx[None, :]).view(1, 1, th, tw)
                    out[:, :, y0 * s:y1 * s, x0 * s:x1 * s] += pred * mask
                    peso[:, :, y0 * s:y1 * s, x0 * s:x1 * s] += mask
            return (out / peso.clamp_(min=1e-6)).clamp_(0.0, 1.0)

    def restaurar_rgb(
        self,
        rgb_u8: np.ndarray,
        *,
        target_w: int,
        target_h: int,
        fidelidad: int = 75,
        max_input_lado: int | None = None,
        tile_size: int | None = None,
    ) -> np.ndarray:
        """Restaura un fotograma/imagen RGB uint8 (H×W×3) a `(target_h, target_w)`."""
        import torch
        import torch.nn.functional as F

        if tile_size is None:
            tile_size = getattr(self, "tile_def", 512)

        h0, w0 = rgb_u8.shape[:2]
        buf = np.array(rgb_u8, dtype=np.uint8, copy=True) if not rgb_u8.flags.writeable else np.ascontiguousarray(rgb_u8)
        t_orig = torch.from_numpy(buf).permute(2, 0, 1).unsqueeze(0).float().div_(255.0)
        t_orig = t_orig.to(self.device, non_blocking=True)

        t_in = t_orig
        if max_input_lado and max(h0, w0) > max_input_lado:
            esc = max_input_lado / float(max(h0, w0))
            nh_in = max(16, int(round(h0 * esc)) // 2 * 2)
            nw_in = max(16, int(round(w0 * esc)) // 2 * 2)
            t_in = F.interpolate(t_orig, size=(nh_in, nw_in), mode="area")

        with torch.no_grad():
            pred = self.infer_tensor(t_in, tile_size=tile_size)
            if pred.shape[-2] != target_h or pred.shape[-1] != target_w:
                pred = F.interpolate(
                    pred, size=(target_h, target_w),
                    mode="bicubic", align_corners=False, antialias=True,
                ).clamp_(0.0, 1.0)

            # Calibración de fidelidad: 100 % = 100 % detalle neuronal; menor = mezcla
            # progresiva con la referencia bicúbica limpia para conservar grano natural.
            fid = max(20, min(100, int(fidelidad)))
            peso_ia = 0.45 + 0.55 * ((fid - 20) / 80.0)
            if peso_ia < 0.995:
                ref = F.interpolate(
                    t_orig, size=(target_h, target_w),
                    mode="bicubic", align_corners=False, antialias=True,
                ).clamp_(0.0, 1.0)
                out = (pred * peso_ia + ref * (1.0 - peso_ia)).clamp_(0.0, 1.0)
            else:
                out = pred
            arr = (out[0].permute(1, 2, 0).mul_(255.0).round_().clamp_(0, 255)
                   .to(torch.uint8).cpu().numpy())
        return arr


_CACHE_LOCK = threading.Lock()
_CACHE_MOTOR: MotorSR | None = None


def obtener_motor_sr(ruta: Path) -> MotorSR:
    """Devuelve el MotorSR cacheado en GPU para `ruta` (reemplaza si cambia el peso)."""
    global _CACHE_MOTOR
    ruta_res = Path(ruta).resolve()
    with _CACHE_LOCK:
        if _CACHE_MOTOR is not None and _CACHE_MOTOR.ruta.resolve() == ruta_res:
            return _CACHE_MOTOR
        if _CACHE_MOTOR is not None:
            _CACHE_MOTOR = None
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
        _CACHE_MOTOR = MotorSR(ruta_res)
        return _CACHE_MOTOR


def liberar_cache_sr() -> None:
    """Descarga el modelo SR de VRAM al terminar la cola de restauración."""
    global _CACHE_MOTOR
    with _CACHE_LOCK:
        habia = _CACHE_MOTOR is not None
        _CACHE_MOTOR = None
    if not habia:
        return
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
