"""E2E (T20, A5/A8): lote sintético -> pipeline -> manifest -> informe -> revisión.

Motores falsos para que sea reproducible y rápido; la integración real de los
modelos se cubre en test_classify (SigLIP 2) y test_faces (buffalo_l)."""
from __future__ import annotations

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline
from visionai.core.report import build, render_text
from visionai.engines.classify import ResultadoImagen


class FakeClassifier:
    def __init__(self, mapping):
        self.mapping = mapping

    def zero_shot(self, paths, labels, top_k=3, vocabulary=None, on_progress=None):
        return [self.mapping.get(str(p), ResultadoImagen(p, [])) for p in paths]

    def embed_media(self, path, on_progress=None):
        return np.array([[0.5, 0.5, 0.0, 0.0]], dtype=np.float32)


class FakeFaceEngine:
    def rostros(self, path):
        return []


def _estructurado(path):
    """Patrón con aristas (nitido) y estructura estable para el phash."""
    base = np.full((512, 512), 128, np.uint8)
    base[::32, :] = 255
    base[:, ::32] = 255
    base[64:192, 64:192] = 60
    img = np.stack([base, np.roll(base, 40, axis=1), base], axis=2)
    Image.fromarray(img).save(path)
    return path


def _ruido(path, seed):
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(60, 200, (512, 512, 3), dtype=np.uint8)).save(path)
    return path


def _solido(path):
    Image.fromarray(np.full((512, 512, 3), 128, np.uint8)).save(path)
    return path


def test_e2e_lote_manifest_informe_revision(tmp_path):
    carp = tmp_path / "lote"
    carp.mkdir()
    a = _estructurado(carp / "a.jpg")
    b = _ruido(carp / "b.jpg", 2)
    c = _solido(carp / "c.jpg")  # borrosa -> revisión
    arr = np.asarray(Image.open(a))
    a2 = carp / "a2.jpg"  # casi-duplicado de a
    Image.fromarray(np.clip(arr.astype(int) + 3, 0, 255).astype(np.uint8)).save(a2)

    cat = Catalog(tmp_path / "cat.db")
    fake = FakeClassifier({
        str(a): ResultadoImagen(a, [("gato", 0.5, 0.3)]),
        str(b): ResultadoImagen(b, [("perro", 0.5, 0.3)]),
        str(a2): ResultadoImagen(a2, [("gato", 0.5, 0.3)]),
        str(c): ResultadoImagen(c, [("gato", 0.5, 0.3)]),
    })
    pipe = Pipeline(cat, classifier=fake, face_engine=FakeFaceEngine(),
                    labels=["gato", "perro"], margen_minimo=0.1)
    manifiesto = pipe.run(carp, manifest_path=tmp_path / "man.json")

    # manifest
    assert manifiesto["total"] == 4
    assert manifiesto["organized"] == 3
    assert manifiesto["revision"] == 1
    assert manifiesto["duplicate_groups"] == 1
    assert (tmp_path / "man.json").exists()

    # informe
    rep = build(manifiesto)
    assert rep.por_categoria == {"gato": 2, "perro": 1}
    assert len(rep.cola_revision) == 1
    assert rep.cola_revision[0]["reasons"]  # motivo (borrosa)
    assert len(rep.duplicados) == 1
    assert rep.duplicados[0]["conservar"]  # señala cuál conservar

    texto = render_text(rep)
    assert "gato: 2" in texto
    assert "Duplicados" in texto
    cat.close()