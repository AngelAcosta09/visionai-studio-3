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


def test_cos_none_devuelve_cero_y_rechaza_sin_embedding(tmp_path):
    assert dedup._cos(None, np.array([1.0, 0.0])) == 0.0
    assert dedup._cos(np.array([1.0, 0.0]), None) == 0.0
    assert dedup._cos(None, None) == 0.0
    arr = _base()
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    Image.fromarray(arr).save(a)
    Image.fromarray(arr).save(b)
    # Sin embedding para b: _cos devuelve 0.0 y no se agrupan falsamente
    assert dedup.find_duplicates([a, b], embeddings={str(a): np.array([1.0, 0.0])}) == []


def test_separacion_foto_video_aspecto_y_duracion(tmp_path):
    arr = _base()
    p1 = tmp_path / "p1.png"
    p2 = tmp_path / "p2.png"
    v1 = tmp_path / "v1.mp4"
    v2 = tmp_path / "v2.mp4"
    Image.fromarray(arr).save(p1)
    Image.fromarray(arr).save(p2)
    h = dedup.phash_a_blob(dedup.phash(p1))
    hashes = {str(p1): h, str(p2): h, str(v1): h, str(v2): h}

    # Foto y vídeo con mismo phash jamás se mezclan
    assert dedup.find_duplicates([p1, v1], hashes=hashes) == []

    # Fotos con aspecto incompatible (> 10 %) se separan
    meta_ar_mal = {
        str(p1): {"is_video": False, "width": 1600, "height": 900},
        str(p2): {"is_video": False, "width": 900, "height": 1600},
    }
    assert dedup.find_duplicates([p1, p2], hashes=hashes, metadata=meta_ar_mal) == []

    # Vídeos con duración incompatible (> 2 s y > 5 %) se separan
    meta_dur_mal = {
        str(v1): {"is_video": True, "duration": 10.0},
        str(v2): {"is_video": True, "duration": 25.0},
    }
    assert dedup.find_duplicates([v1, v2], hashes=hashes, metadata=meta_dur_mal) == []

    # Vídeos con duración compatible (<= 2 s) sí se agrupan
    meta_dur_ok = {
        str(v1): {"is_video": True, "duration": 10.0},
        str(v2): {"is_video": True, "duration": 11.5},
    }
    assert len(dedup.find_duplicates([v1, v2], hashes=hashes, metadata=meta_dur_ok)) == 1
