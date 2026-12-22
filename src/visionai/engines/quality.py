"""Capa de calidad (DEC-3, T12).

Marcas por archivo: borrosidad (varianza de Laplaciano), sub/sobreexposición
(brillo medio), resolución mínima y una heurística de captura de pantalla.
Expone una puntuación combinada (`score`) para elegir el mejor de un grupo de
duplicados (DEC-2 / GAL-5).

`engines/` no depende de `core/` ni `gui/`; los umbrales vienen de `config`
(pasables para testear sin efectos). E/S unicode-safe + EXIF (NFR-2).
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .. import config
from .faces import load_image_oriented


@dataclass
class QualityReport:
    path: str
    ancho: int
    alto: int
    blur_varianza: float
    brillo_medio: float
    es_borrosa: bool
    es_subexpuesta: bool
    es_sobreexpuesta: bool
    es_baja_resolucion: bool
    es_screenshot: bool
    score: float


def analyze(ruta, *, blur_min: float | None = None, exp_baja: float | None = None,
            exp_alta: float | None = None, res_min: int | None = None,
            img=None, cfg=None) -> QualityReport:
    # Fase 2: `cfg` y `img` opcionales — el pipeline pasa la config ya leída y la
    # imagen ya decodificada (evita re-leer config y re-decodificar por archivo).
    if cfg is None:
        cfg = config.load_config()
    blur_min = cfg.blur_varianza_min if blur_min is None else blur_min
    exp_baja = cfg.exposicion_baja if exp_baja is None else exp_baja
    exp_alta = cfg.exposicion_alta if exp_alta is None else exp_alta
    res_min = cfg.resolucion_min_px if res_min is None else res_min

    if img is None:
        img = load_image_oriented(ruta)
    arr = np.asarray(img)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brillo = float(arr.mean()) / 255.0
    ancho, alto = img.size

    near_black = np.all(arr < 10, axis=2)
    near_white = np.all(arr > 245, axis=2)
    frac_extremo = float(np.mean(near_black | near_white))

    es_borrosa = blur_var < blur_min
    es_sub = brillo < exp_baja
    es_sobre = brillo > exp_alta
    es_baja_res = min(ancho, alto) < res_min
    # Heurística de captura de pantalla (DEC-3): tonos muy extremos + mucha nitidez.
    es_screenshot = frac_extremo > 0.6 and blur_var > 200

    score = blur_var
    if es_baja_res:
        score *= 0.5
    if es_sub or es_sobre:
        score *= 0.7

    return QualityReport(
        path=str(ruta), ancho=ancho, alto=alto, blur_varianza=blur_var, brillo_medio=brillo,
        es_borrosa=es_borrosa, es_subexpuesta=es_sub, es_sobreexpuesta=es_sobre,
        es_baja_resolucion=es_baja_res, es_screenshot=es_screenshot, score=score,
    )


def quality_score(ruta) -> float:
    """Atajo: puntuación de calidad (para elegir el mejor de un grupo)."""
    return analyze(ruta).score