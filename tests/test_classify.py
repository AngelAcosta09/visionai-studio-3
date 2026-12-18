"""Tests del motor de clasificación (T07): checksum/descarga (E1), confianza
por margen (DD-9), etiquetas automáticas (ETQ-1), rutas con acentos/ñ, EXIF y
corruptos (NFR-2/ORG-6). Los tests que requieren pesos se saltan si aún no
existen (`requires_pesos`); corrida completa tras la descarga E1 (T05).
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import pytest
from PIL import Image

from visionai import config
from visionai.engines import classify

PESOS_DIR = classify.weights_dir()
PESOS_LISTOS = PESOS_DIR.exists() and any(PESOS_DIR.glob("*.safetensors"))
requires_pesos = pytest.mark.skipif(
    not PESOS_LISTOS, reason="pesos SigLIP2 no descargados (E1/T05)")


@pytest.fixture(scope="module")
def clf():
    return classify.Classifier.load()


# --- checksum / descarga (E1) ---


def test_sha256_file(tmp_path):
    p = tmp_path / "datos.bin"
    p.write_bytes(b"hola")
    assert classify.sha256_file(p) == hashlib.sha256(b"hola").hexdigest()


def test_find_weights_file_prefiere_safetensors(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x")
    (tmp_path / "b.safetensors").write_bytes(b"y")
    assert classify._find_weights_file(tmp_path).name == "b.safetensors"


def test_find_weights_file_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        classify._find_weights_file(tmp_path)


# --- confianza (DD-9) y etiquetas automáticas (ETQ-1) ---


def test_softmax_temperatura():
    vals = [2.0, 1.0, 0.0]
    probs = classify.softmax_temperatura(vals, 1.0)
    assert math.isclose(sum(probs), 1.0, rel_tol=1e-6)
    assert probs[0] > probs[1] > probs[2]
    plano = classify.softmax_temperatura(vals, 10.0)
    assert plano[0] < probs[0]  # T mayor => menos confianza en el top-1


def test_auto_tags_filtro_margen():
    res = classify.ResultadoImagen(Path("x.jpg"), [
        ("gato", 0.32, 0.10),
        ("perro", 0.30, 0.05),
        ("coche", 0.20, 0.02),
    ])
    assert classify.auto_tags(res, k=2, min_margen=0.04) == ["gato", "perro"]
    assert classify.auto_tags(res, k=3, min_margen=0.11) == []


# --- NFR-2: rutas con acentos/ñ, EXIF, corruptos ---


def test_load_image_ruta_con_acentos_y_enie(tmp_path):
    p = tmp_path / "café ñ.gif"  # .gif evita decodificar; solo prueba la ruta
    Image.new("RGB", (8, 8), (1, 2, 3)).save(p, format="PNG")
    assert classify.load_image(p).size == (8, 8)


def test_load_image_aplica_orientacion_exif(tmp_path):
    p = tmp_path / "girada.png"
    img = Image.new("RGB", (64, 48), (10, 200, 30))
    exif = Image.Exif()
    exif[0x0112] = 6  # orientación 6: rotación 90°
    img.save(p, exif=exif)
    assert classify.load_image(p).size == (48, 64)


def test_load_image_corrupta_lanza_media_error(tmp_path):
    p = tmp_path / "rota.png"
    p.write_bytes(b"esto no es una imagen")
    with pytest.raises(classify.MediaError):
        classify.load_image(p)


def test_sample_video_frames_sin_video(tmp_path):
    with pytest.raises(classify.MediaError):
        classify.sample_video_frames(tmp_path / "no_existe.mp4")


# --- con pesos reales (E1): carga, embeddings, cero-shot, progreso ---


@requires_pesos
def test_classifier_load_y_embeddings_normalizados(clf, tmp_path):
    import torch

    a = tmp_path / "roja.png"
    b = tmp_path / "azul.png"
    Image.new("RGB", (64, 64), (200, 30, 30)).save(a)
    Image.new("RGB", (64, 64), (30, 30, 200)).save(b)
    emb = clf.embed_images([a, b])
    assert emb.shape[0] == 2
    assert torch.allclose(emb.norm(dim=-1), torch.ones(2, device=emb.device), atol=1e-4)


@requires_pesos
def test_zero_shot_top_k_y_margenes(clf, tmp_path):
    p = tmp_path / "foto.png"
    Image.new("RGB", (64, 64), (90, 120, 200)).save(p)
    res = clf.zero_shot([p], ["gato", "perro", "coche"], top_k=3)[0]
    assert len(res.top) == 3
    sims = [sim for _, sim, _ in res.top]
    assert sims == sorted(sims, reverse=True)
    assert all(margen >= 0 for _, _, margen in res.top)


@requires_pesos
def test_zero_shot_vocabulary(clf, tmp_path):
    p = tmp_path / "foto.png"
    Image.new("RGB", (64, 64), (90, 120, 200)).save(p)
    res = clf.zero_shot(
        [p], ["gato", "perro", "coche"], top_k=2, vocabulary=["coche", "gato"])[0]
    assert len(res.top) == 2
    assert {label for label, _, _ in res.top} <= {"coche", "gato"}


@requires_pesos
def test_embed_images_on_progress_aborta(clf, tmp_path):
    paths = []
    for i in range(4):
        p = tmp_path / f"img_{i}.png"
        Image.new("RGB", (32, 32), (i * 60 % 255, 0, 0)).save(p)
        paths.append(p)
    vistos = []

    def on_progress(done, total):
        vistos.append(done)
        return done < 2  # aborta tras el segundo

    emb = clf.embed_images(paths, batch_size=1, on_progress=on_progress)
    assert emb.shape[0] == 2
    assert vistos == [1, 2]


@requires_pesos
def test_embed_media_video(tmp_path):
    import cv2

    p = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(p), cv2.VideoWriter_fourcc(*"mp4v"), 10, (64, 48))
    if not writer.isOpened():
        pytest.skip("codec mp4v no disponible")
    for i in range(30):
        writer.write(__import__("numpy").full((48, 64, 3), (i * 8) % 256, dtype="uint8"))
    writer.release()
    emb = classify.Classifier.load().embed_media(p)
    assert emb.shape[0] == 1