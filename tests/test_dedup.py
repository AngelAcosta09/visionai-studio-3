"""Tests de dedup (T13): phash agrupa exactos/cercanos y separa distintos;
el coseno confirma (o separa) en la segunda etapa."""
from __future__ import annotations

import numpy as np
from PIL import Image

from visionai.engines import dedup


def _base(w=64, h=64):
    x = np.linspace(0, 1, w)[None, :]
    y = np.linspace(0, 1, h)[:, None]
    arr = (x * y * 255).astype(np.uint8)
    arr[10:30, 10:30] = 255  # rectángulo para dar estructura al phash
    return arr


def test_exactos_grupados(tmp_path):
    arr = _base()
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    Image.fromarray(arr).save(a)
    Image.fromarray(arr.copy()).save(b)
    grupos = dedup.group_by_phash([a, b])
    assert len(grupos) == 1 and len(grupos[0]) == 2


def test_cercanos_grupados(tmp_path):
    arr = _base()
    a = tmp_path / "a.png"
    Image.fromarray(arr).save(a)
    variante = np.clip(arr.astype(int) + 3, 0, 255).astype(np.uint8)  # cambio leve
    b = tmp_path / "b.png"
    Image.fromarray(variante).save(b)
    grupos = dedup.group_by_phash([a, b], threshold=10)
    assert any(len(g) == 2 for g in grupos)  # phash robusto a cambios leves


def test_distintos_sin_grupo(tmp_path):
    a = tmp_path / "a.png"
    Image.fromarray(_base()).save(a)
    rng = np.random.default_rng(2)
    ruido = rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)
    b = tmp_path / "b.png"
    Image.fromarray(ruido).save(b)
    assert dedup.group_by_phash([a, b], threshold=10) == []


def test_solo_una_imagen_sin_grupo(tmp_path):
    a = tmp_path / "a.png"
    Image.fromarray(_base()).save(a)
    assert dedup.group_by_phash([a]) == []


def test_coseno_sepcola_falsos_positivos(tmp_path):
    # phash los agrupa, pero embeddings disimiles -> el coseno los separa
    arr = _base()
    a = tmp_path / "a.png"
    Image.fromarray(arr).save(a)
    variante = np.clip(arr.astype(int) + 3, 0, 255).astype(np.uint8)
    b = tmp_path / "b.png"
    Image.fromarray(variante).save(b)
    embs = {str(a): np.array([1.0, 0.0]), str(b): np.array([0.0, 1.0])}
    assert dedup.find_duplicates([a, b], embeddings=embs, cosine_threshold=0.9) == []
    # sin coseno, phash sí los agrupa
    assert len(dedup.find_duplicates([a, b], embeddings=None)) == 1