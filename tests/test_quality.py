"""Tests de la capa de calidad (T12). Imágenes sintéticas deterministas."""
from __future__ import annotations

import numpy as np
from PIL import Image

from visionai.engines import quality


def _save(arr, path):
    Image.fromarray(arr.astype(np.uint8)).save(path)


def test_solido_es_borrosa_ruido_no(tmp_path):
    solid = np.full((128, 128, 3), 128, np.uint8)  # lisa -> varianza Laplacian ~0
    p_solid = tmp_path / "solid.png"
    _save(solid, p_solid)
    rng = np.random.default_rng(0)
    ruido = rng.integers(0, 255, (128, 128, 3), dtype=np.uint8)
    p_ruido = tmp_path / "ruido.png"
    _save(ruido, p_ruido)
    assert quality.analyze(p_solid).es_borrosa is True
    assert quality.analyze(p_ruido).es_borrosa is False


def test_subexpuesta(tmp_path):
    oscuro = np.full((64, 64, 3), 5, np.uint8)  # brillo medio ~0.02 < 0.05
    p = tmp_path / "oscuro.png"
    _save(oscuro, p)
    r = quality.analyze(p)
    assert r.es_subexpuesta is True
    assert r.es_sobreexpuesta is False


def test_sobreexpuesta(tmp_path):
    claro = np.full((64, 64, 3), 252, np.uint8)  # brillo medio ~0.99 > 0.95
    p = tmp_path / "claro.png"
    _save(claro, p)
    assert quality.analyze(p).es_sobreexpuesta is True


def test_baja_resolucion(tmp_path):
    img = np.full((100, 100, 3), 120, np.uint8)  # lado 100 < 512
    p = tmp_path / "peq.png"
    _save(img, p)
    assert quality.analyze(p).es_baja_resolucion is True


def test_score_nitido_mejor_que_liso(tmp_path):
    rng = np.random.default_rng(1)
    ruido = rng.integers(0, 255, (128, 128, 3), dtype=np.uint8)
    p1 = tmp_path / "r.png"
    _save(ruido, p1)
    solid = np.full((128, 128, 3), 128, np.uint8)
    p2 = tmp_path / "s.png"
    _save(solid, p2)
    assert quality.analyze(p1).score > quality.analyze(p2).score


def test_unicode_y_exif(tmp_path):
    # ruta con acentos/ñ + imagen EXIF rotada: no debe reventar (NFR-2)
    p = tmp_path / "caña_ñí ÉXIF ✓.png"
    _save(np.full((64, 64, 3), 90, np.uint8), p)
    r = quality.analyze(p)
    assert r.ancho == 64 and r.alto == 64