"""Tests del motor facial (T08/T09). El clustering, la EXIF y las rutas unicode se
prueban sin modelo; la carga de buffalo_l se prueba solo si hay pesos locales."""
from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from visionai import config
from visionai.engines import faces


def _img(path, size=(64, 64), color=(120, 120, 120)):
    Image.new("RGB", size, color).save(path)


def test_cluster_faces_agrupa_por_similitud():
    a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    b = np.array([0.99, 0.14, 0.0], dtype=np.float32)
    b = b / np.linalg.norm(b)
    c = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    d = np.array([0.1, 0.99, 0.0], dtype=np.float32)
    d = d / np.linalg.norm(d)
    labels = faces.cluster_faces([a, b, c, d], umbral=0.6)
    assert labels[0] == labels[1]
    assert labels[2] == labels[3]
    assert labels[0] != labels[2]


def test_cluster_faces_umbral_alto_separa_todo():
    a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    b = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    assert faces.cluster_faces([a, b], umbral=0.99) == [0, 1]


def test_cluster_faces_vacio():
    assert faces.cluster_faces([], umbral=0.4) == []


def test_normalizar_norma_uno():
    e = np.array([3.0, 4.0], dtype=np.float32)
    assert abs(float(np.linalg.norm(faces.normalizar(e))) - 1.0) < 1e-6


def test_load_image_oriented_exif(tmp_path):
    # Orientation=6 (rotar 90°): exif_transpose debe intercambio ancho/alto
    img = Image.new("RGB", (40, 20), (200, 30, 30))
    exif = img.getexif()
    exif[274] = 6
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    p = tmp_path / "exif.jpg"
    p.write_bytes(buf.getvalue())
    out = faces.load_image_oriented(p)
    assert out.size == (20, 40)


def test_load_image_unicode(tmp_path):
    p = tmp_path / "caña_ñí_áé ✓.jpg"
    _img(p)
    assert faces.load_image_oriented(p).size == (64, 64)


def test_face_engine_sin_pesos_lanza(monkeypatch):
    monkeypatch.setattr(config, "find_model", lambda name: None)
    with pytest.raises(FileNotFoundError):
        faces.FaceEngine()


@pytest.mark.skipif(config.find_model(config.BUFFALO_L) is None, reason="sin pesos buffalo_l")
def test_face_engine_carga_y_ruido_sin_rostros(tmp_path):
    eng = faces.FaceEngine()
    p = tmp_path / "ruido.png"
    _img(p, size=(320, 320))
    assert eng.rostros(p) == []  # ruido sin rostros: debe devolver lista vacía