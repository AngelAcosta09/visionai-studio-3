"""Smoke tests F0 (T03): import del paquete + carga/validación de config.

Corren sin torch instalado (config solo usa stdlib); contribuyen a A5.
"""

import pytest

import visionai
from visionai import config


def test_import_package():
    assert visionai.__version__


def test_default_config_valid():
    cfg = config.load_config()
    cfg.validate()
    assert cfg.similitud_facal == 0.40   # FAC-4 default documentado
    assert cfg.papelera_dias == 30       # D-2


@pytest.mark.parametrize("attr,val", [
    ("confianza_ambiguedad", -0.1),
    ("confianza_ambiguedad", 1.5),
    ("similitud_facal", -0.1),
    ("blur_varianza_min", -5.0),
    ("exposicion_baja", 0.98),           # >= exposicion_alta
    ("resolucion_min_px", -1),
    ("papelera_dias", -1),
    ("temperatura_confianza", -1.0),
])
def test_invalid_values_rejected(attr, val):
    cfg = config.load_config()
    setattr(cfg, attr, val)
    with pytest.raises(ValueError):
        cfg.validate()


def test_model_search_order_buffalo_l():
    # T02: 1) models/ del proyecto, 2) archivo v2 (doble `models`)
    paths = config.model_search_paths(config.BUFFALO_L)
    assert paths[0] == config.MODELS_DIR / "buffalo_l"
    assert paths[1] == config.V2_BUFFALO_L
    assert paths[1].as_posix().endswith("models/models/buffalo_l")


def test_model_search_single_candidate_for_others():
    paths = config.model_search_paths("otro_modelo")
    assert paths == [config.MODELS_DIR / "otro_modelo"]


def test_find_model_none_when_missing():
    assert config.find_model("modelo_inexistente_xyz") is None


def test_project_paths():
    cfg = config.load_config()
    assert cfg.salida == config.SALIDA_DIR
    assert cfg.models == config.MODELS_DIR