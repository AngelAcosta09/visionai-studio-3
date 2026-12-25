"""Generador reproducible del icono oficial de VisionAI Studio 3 (orbe con anillo).

Genera:
  - src/visionai/gui_web/web/assets/visionai.png (512×512 RGBA)
  - src/visionai/gui_web/web/assets/visionai.ico (16, 24, 32, 48, 64, 128, 256 px)
  - src/visionai/gui_web/web/favicon.ico

Sin dependencias externas: usa NumPy + Pillow (ya presentes en el venv).
"""
from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

RAIZ = Path(__file__).resolve().parents[1]
WEB_DIR = RAIZ / "src" / "visionai" / "gui_web" / "web"
ASSETS_DIR = WEB_DIR / "assets"
ICO_PATH = ASSETS_DIR / "visionai.ico"
PNG_PATH = ASSETS_DIR / "visionai.png"
FAVICON_PATH = WEB_DIR / "favicon.ico"


def _interpolar_gradiente(t: np.ndarray, paradas: list[tuple[float, tuple[int, int, int]]]) -> np.ndarray:
    """Evalúa un gradiente RGB suave (t en [0, 1]) sobre una matriz 2D."""
    t_c = np.clip(t, 0.0, 1.0)
    rgb = np.zeros((*t_c.shape, 3), dtype=np.float32)
    for idx in range(len(paradas) - 1):
        p0, c0 = paradas[idx]
        p1, c1 = paradas[idx + 1]
        m = (t_c >= p0) & (t_c <= p1 if idx == len(paradas) - 2 else t_c < p1)
        if not np.any(m):
            continue
        f = (t_c[m] - p0) / max(1e-6, (p1 - p0))
        # Curva suave (smoothstep) para evitar bandas
        f = f * f * (3.0 - 2.0 * f)
        c0_a = np.array(c0, dtype=np.float32)
        c1_a = np.array(c1, dtype=np.float32)
        rgb[m] = c0_a + (c1_a - c0_a) * f[:, None]
    return rgb


def _componer_sobre(base: np.ndarray, capa: np.ndarray) -> np.ndarray:
    """Alpha-compositing Porter-Duff (source-over) en float32 [0..1]."""
    sa = capa[..., 3:4]
    da = base[..., 3:4]
    out_a = sa + da * (1.0 - sa)
    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    out_rgb = (capa[..., :3] * sa + base[..., :3] * da * (1.0 - sa)) / safe_a
    out = np.zeros_like(base)
    out[..., :3] = np.where(out_a > 1e-6, out_rgb, 0.0)
    out[..., 3:4] = out_a
    return out


def renderizar_orbe(tam: int = 1024) -> Image.Image:
    """Renderiza el orbe VisionAI (esfera rosa-violeta luminosa + anillo orbital -18°)."""
    yy, xx = np.mgrid[0:tam, 0:tam].astype(np.float32)
    cx = tam * 0.50
    cy = tam * 0.50
    dx = (xx - cx) / (tam * 0.50)
    dy = (yy - cy) / (tam * 0.50)

    r_esfera = 0.56
    dist_c = np.sqrt(dx * dx + dy * dy)

    lienzo = np.zeros((tam, tam, 4), dtype=np.float32)

    # 1) Aura suave rosa-lavanda detrás de la esfera (como el box-shadow del .orb)
    glow_r = np.clip(1.0 - (dist_c / 0.90), 0.0, 1.0)
    glow_a = (glow_r ** 2.4) * 0.42
    capa_glow = np.zeros((tam, tam, 4), dtype=np.float32)
    capa_glow[..., 0] = 1.00
    capa_glow[..., 1] = 0.50
    capa_glow[..., 2] = 0.85
    capa_glow[..., 3] = glow_a
    lienzo = _componer_sobre(lienzo, capa_glow)

    # 2) Coordenadas rotadas -18° para el anillo orbital elíptico
    ang = math.radians(18.0)  # +18° en pantalla = inclinado -18° CSS (arriba-derecha)
    ca, sa_a = math.cos(ang), math.sin(ang)
    rx = dx * ca - dy * sa_a
    ry = dx * sa_a + dy * ca

    a_ring = 0.86  # semieje mayor del anillo
    b_ring = 0.255  # semieje menor del anillo
    # Distancia aproximada normalizada a la elipse (x/a)^2 + (y/b)^2 = 1
    e_val = np.sqrt((rx / a_ring) ** 2 + (ry / b_ring) ** 2)
    # Gradiente real de distancia en píxeles normalizados para grosor uniforme
    grad_e = np.sqrt((rx / (a_ring * a_ring)) ** 2 + (ry / (b_ring * b_ring)) ** 2)
    dist_anillo = np.abs(e_val - 1.0) / np.maximum(grad_e, 1e-4)

    grosor = 0.030
    aa = 2.6 / (tam * 0.50)
    anillo_mask = np.clip((grosor - dist_anillo) / aa + 0.5, 0.0, 1.0)
    # Halo sutil alrededor del anillo
    anillo_glow = np.exp(-((dist_anillo / 0.060) ** 2)) * 0.26

    # Color del anillo: lavanda-violeta luminoso uniforme (#9D86E8 -> #C49CF8 -> #8E98F2)
    t_anillo = np.clip((rx + a_ring) / (2.0 * a_ring), 0.0, 1.0)
    ring_rgb = _interpolar_gradiente(
        t_anillo,
        [
            (0.0, (152, 130, 228)),
            (0.5, (186, 146, 242)),
            (1.0, (136, 144, 238)),
        ],
    ) / 255.0
    ring_alpha_full = np.clip(anillo_mask * 0.86 + anillo_glow * 0.75, 0.0, 1.0)

    # Mitad trasera del anillo (ry < 0): se dibuja ANTES de la esfera sin solapamiento
    es_tras = (ry < 0.0).astype(np.float32)
    capa_anillo_tras = np.zeros((tam, tam, 4), dtype=np.float32)
    capa_anillo_tras[..., :3] = ring_rgb
    capa_anillo_tras[..., 3] = ring_alpha_full * es_tras
    lienzo = _componer_sobre(lienzo, capa_anillo_tras)

    # 3) Esfera principal: gradiente radial descentrado en (32%, 28%) como el .orb
    hx = -0.22 * r_esfera * 2.0 + 0.04  # ~32% desde la izquierda de la esfera
    hy = -0.24 * r_esfera * 2.0 + 0.02  # ~28% desde arriba de la esfera
    dist_hl = np.sqrt((dx - hx) ** 2 + (dy - hy) ** 2) / (r_esfera * 1.65)

    sph_rgb = _interpolar_gradiente(
        dist_hl,
        [
            (0.00, (255, 246, 252)),  # brillo especular perla suave
            (0.22, (255, 192, 234)),  # rosa pastel luminoso
            (0.48, (255, 113, 206)),  # rosa vibrante (#FF71CE)
            (0.75, (185, 103, 255)),  # violeta luminoso (#B967FF)
            (0.93, (124, 134, 255)),  # azul lavanda (#7C86FF)
            (1.00, (106, 150, 255)),  # borde celeste-violeta
        ],
    ) / 255.0

    # Realce suave en el borde inferior-derecho y brillo especular difuso
    borde_suave = np.clip((dist_c / r_esfera - 0.72) / 0.28, 0.0, 1.0) ** 2
    sph_rgb = np.clip(sph_rgb + borde_suave[..., None] * np.array([0.04, 0.05, 0.14], dtype=np.float32), 0.0, 1.0)
    spec = np.exp(-(((dx - hx * 1.05) ** 2 + (dy - hy * 1.05) ** 2) / (0.20 ** 2))) * 0.28
    sph_rgb = np.clip(sph_rgb + spec[..., None], 0.0, 1.0)

    esfera_alpha = np.clip((r_esfera - dist_c) / aa + 0.5, 0.0, 1.0)
    capa_esfera = np.zeros((tam, tam, 4), dtype=np.float32)
    capa_esfera[..., :3] = sph_rgb
    capa_esfera[..., 3] = esfera_alpha
    lienzo = _componer_sobre(lienzo, capa_esfera)

    # 4) Mitad delantera del anillo (ry >= 0) pasa POR DELANTE de la esfera sin costura
    es_frente = 1.0 - es_tras
    capa_anillo_frente = np.zeros((tam, tam, 4), dtype=np.float32)
    capa_anillo_frente[..., :3] = ring_rgb
    capa_anillo_frente[..., 3] = ring_alpha_full * es_frente
    lienzo = _componer_sobre(lienzo, capa_anillo_frente)

    arr_u8 = np.clip(np.round(lienzo * 255.0), 0, 255).astype(np.uint8)
    img = Image.fromarray(arr_u8, mode="RGBA")
    # Micro-suavizado imperceptible para bordes cristalinos al reducir a 16-48 px
    return img.filter(ImageFilter.SMOOTH)


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    master = renderizar_orbe(1024)
    png_512 = master.resize((512, 512), Image.Resampling.LANCZOS)
    png_512.save(PNG_PATH, format="PNG", optimize=True)

    # Multi-resolución real para Windows (barra de tareas, Alt+Tab, escritorio, instalador)
    tamanos = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    master.save(ICO_PATH, format="ICO", sizes=tamanos)
    shutil.copy2(ICO_PATH, FAVICON_PATH)
    print(f"Iconos generados:\n  {PNG_PATH}\n  {ICO_PATH}\n  {FAVICON_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
