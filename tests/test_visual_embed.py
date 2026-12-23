"""Tests del motor visual DINOv2-small (Fase 5.2).

Verifica:
- límites de capas AST (visual_embed.py no importa core/gui/gui_web);
- detección local de pesos sin red (available() / FileNotFoundError);
- batching real, normalización L2 fp32 y embed_img / embed_media;
- integración transparente en Pipeline (guarda embeddings(kind='dino') y hace
  fallback silencioso cuando faltan pesos locales).
"""
from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch
from PIL import Image

from visionai import config
from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline
from visionai.engines import visual_embed


class _FakeProcessor:
    def __init__(self):
        self.batch_sizes = []

    def __call__(self, images, return_tensors="pt"):
        self.batch_sizes.append(len(images))
        # Genera un tensor determinista a partir del brillo medio de cada imagen
        arr = [torch.full((3, 16, 16), float(np.asarray(im).mean()) / 255.0) for im in images]
        return {"pixel_values": torch.stack(arr)}


class _FakeDinoModel(torch.nn.Module):
    def __init__(self, dim: int = 384):
        super().__init__()
        self.dim = dim
        self.calls = 0

    def forward(self, pixel_values):
        self.calls += 1
        b = pixel_values.shape[0]
        means = pixel_values.mean(dim=(1, 2, 3))  # (B,)
        cls = torch.zeros((b, 1, self.dim), dtype=torch.float32)
        cls[:, 0, 0] = means + 0.1
        cls[:, 0, 1] = 1.0 - means + 0.1
        return SimpleNamespace(last_hidden_state=cls)


def test_visual_embed_respeta_limites_ast():
    src = Path(visual_embed.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    prohibidos = ("visionai.core", "visionai.gui", "visionai.gui_web")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(prohibidos)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.startswith(prohibidos)
            assert node.level <= 1 or mod not in ("core", "gui", "gui_web")


def test_available_y_load_fallan_sin_red_si_faltan_pesos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    assert visual_embed.available() is False
    with pytest.raises(FileNotFoundError):
        visual_embed.VisualEmbedder.load(device="cpu")


def test_embed_images_batching_y_normalizacion_l2(tmp_path):
    rutas = []
    for i in range(5):
        p = tmp_path / f"img_{i}.png"
        Image.new("RGB", (64, 64), (i * 50, 20, 200 - i * 30)).save(p)
        rutas.append(p)
    proc = _FakeProcessor()
    model = _FakeDinoModel(384)
    ve = visual_embed.VisualEmbedder(model=model, processor=proc, device="cpu")

    embs = ve.embed_images(rutas, batch_size=2)
    assert embs.shape == (5, 384)
    assert embs.dtype == torch.float32
    assert proc.batch_sizes == [2, 2, 1]
    assert model.calls == 3
    norms = torch.linalg.norm(embs, dim=-1)
    assert torch.allclose(norms, torch.ones(5), atol=1e-5)

    # embed_img coincide con embed_images de un elemento
    one = ve.embed_img(Image.open(rutas[0]).convert("RGB"))
    assert one.shape == (384,)
    assert torch.allclose(one, embs[0], atol=1e-5)


def test_pipeline_guarda_embedding_dino_y_soporta_fallback(tmp_path, monkeypatch):
    carp = tmp_path / "fotos"
    carp.mkdir()
    p = carp / "a.png"
    Image.new("RGB", (320, 320), (120, 80, 40)).save(p)

    class _FakeCls:
        def embed_img(self, img):
            return torch.tensor([1.0, 0.0, 0.0, 0.0], dtype=torch.float32)

        def embed_media(self, path):
            return torch.tensor([[1.0, 0.0, 0.0, 0.0]], dtype=torch.float32)

    class _FakeFace:
        def rostros_img(self, img):
            return []

    # 1) Con DINOv2 inyectado: guarda tanto clip como dino
    ve = visual_embed.VisualEmbedder(model=_FakeDinoModel(384), processor=_FakeProcessor(), device="cpu")
    with Catalog(tmp_path / "cat1.db") as cat:
        pipe = Pipeline(cat, classifier=_FakeCls(), face_engine=_FakeFace(), visual_embedder=ve)
        pipe.run(carp)
        fid = cat.get_file_by_path(p)["id"]
        assert cat.get_embedding(fid, "clip") is not None
        dino = cat.get_embedding(fid, "dino")
        assert dino is not None and dino.shape == (384,)

    # 2) Sin pesos locales de DINOv2: fallback transparente sin error
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "vacio")
    with Catalog(tmp_path / "cat2.db") as cat:
        pipe = Pipeline(cat, classifier=_FakeCls(), face_engine=_FakeFace())
        pipe.run(carp)
        fid = cat.get_file_by_path(p)["id"]
        assert cat.get_embedding(fid, "clip") is not None
        assert cat.get_embedding(fid, "dino") is None
