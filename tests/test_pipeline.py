"""Tests del pipeline (T14-T17): escaneo, enrutado, resume, corrupto, dedup,
manifest y exportación (solo copia). Usa motores falsos (sin modelos pesados)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline
from visionai.engines.classify import ResultadoImagen


# --- motores falsos ----------------------------------------------------------
class FakeClassifier:
    def __init__(self, mapping=None):
        self.mapping = mapping or {}
        self.calls = 0

    def zero_shot(self, paths, labels, top_k=3, vocabulary=None, on_progress=None):
        self.calls += 1
        return [self.mapping.get(str(Path(p)), ResultadoImagen(Path(p), [])) for p in paths]

    def embed_media(self, path, on_progress=None):
        return np.array([[0.5, 0.5, 0.0, 0.0]], dtype=np.float32)


class FakeFaceEngine:
    def __init__(self, mapping=None):
        self.mapping = mapping or {}

    def rostros(self, path):
        return self.mapping.get(str(Path(path)), [])


# --- fixtures ----------------------------------------------------------------
def _base(w=64, h=64):
    x = np.linspace(0, 1, w)[None, :]
    y = np.linspace(0, 1, h)[:, None]
    arr = (x * y * 255).astype(np.uint8)
    arr[10:30, 10:30] = 255
    return arr


def _ruido(path, size=512, seed=0):
    rng = np.random.default_rng(seed)
    arr = rng.integers(60, 200, (size, size, 3), dtype=np.uint8)  # nítido + brillo medio
    Image.fromarray(arr).save(path)
    return path


def _solido(path, size=512, valor=128):
    Image.fromarray(np.full((size, size, 3), valor, np.uint8)).save(path)
    return path


def _catalogo(tmp_path):
    return Catalog(tmp_path / "catalog.db")


def _pipeline(tmp_path, classifier=None, face_engine=None, labels=None, margen=0.1):
    cat = _catalogo(tmp_path)
    pipe = Pipeline(cat, classifier=classifier or FakeClassifier(),
                    face_engine=face_engine or FakeFaceEngine(),
                    labels=["gato", "perro", "coche"] if labels is None else labels,
                    margen_minimo=margen)
    return pipe, cat


# --- escaneo -----------------------------------------------------------------
def test_scan_solo_media(tmp_path):
    carp = tmp_path / "fotos"
    carp.mkdir()
    _ruido(carp / "a.jpg")
    _solido(carp / "b.png")
    (carp / "notas.txt").write_text("hola")
    (carp / "clip.mp4").write_bytes(b"\x00")
    pipe, _ = _pipeline(tmp_path)
    assert {p.name for p in pipe.scan(carp)} == {"a.jpg", "b.png", "clip.mp4"}


def test_scan_recursivo_y_nombres_acentuados(tmp_path):
    sub = tmp_path / "fotos" / "sub" / "ñí"
    sub.mkdir(parents=True)
    _ruido(sub / "caña ñí.jpg")
    pipe, _ = _pipeline(tmp_path)
    assert len(pipe.scan(tmp_path / "fotos")) == 1
    assert len(pipe.scan(tmp_path / "fotos", recursive=False)) == 0


# --- enrutado ----------------------------------------------------------------
def test_organize_margen_alto(tmp_path):
    img = _ruido(tmp_path / "nitido.jpg")
    cls = FakeClassifier({str(img): ResultadoImagen(img, [("gato", 0.5, 0.3)])})
    pipe, cat = _pipeline(tmp_path, classifier=cls)
    r = pipe.process_file(img)
    assert r.decision == "organize"
    assert r.category == "gato"
    assert r.top3[0][0] == "gato"
    cat.close()


def test_revision_margen_bajo(tmp_path):
    img = _ruido(tmp_path / "ambiguo.jpg")
    cls = FakeClassifier({str(img): ResultadoImagen(img, [("gato", 0.3, 0.02)])})
    pipe, cat = _pipeline(tmp_path, classifier=cls, margen=0.1)
    r = pipe.process_file(img)
    assert r.decision == "revision"
    assert any("margen" in reason for reason in r.reasons)
    cat.close()


def test_enrutado_usa_umbral_config_por_defecto(tmp_path):
    """Sin `margen_minimo`, el pipeline usa `config.confianza_ambiguedad`
    (calibrado con el benchmark A2). Verifica el enrutado respecto de ese umbral."""
    from visionai import config
    thr = config.load_config().confianza_ambiguedad
    img_alto = _ruido(tmp_path / "alto.jpg")
    img_bajo = _ruido(tmp_path / "bajo.jpg", seed=1)
    cls = FakeClassifier({
        str(img_alto): ResultadoImagen(img_alto, [("gato", 0.5, thr + 0.05)]),
        str(img_bajo): ResultadoImagen(img_bajo, [("gato", 0.5, thr / 2)]),
    })
    cat = _catalogo(tmp_path)
    pipe = Pipeline(cat, classifier=cls, face_engine=FakeFaceEngine(),
                    labels=["gato"], margen_minimo=None)  # <- umbral de la config
    assert pipe.process_file(img_alto).decision == "organize"
    r_bajo = pipe.process_file(img_bajo)
    assert r_bajo.decision == "revision"
    assert any("margen" in reason for reason in r_bajo.reasons)
    cat.close()


def test_revision_borrosa_aunque_margen_alto(tmp_path):
    img = _solido(tmp_path / "liso.jpg")  # borrosa (varianza ~0)
    cls = FakeClassifier({str(img): ResultadoImagen(img, [("gato", 0.5, 0.3)])})
    pipe, cat = _pipeline(tmp_path, classifier=cls)
    r = pipe.process_file(img)
    assert r.decision == "revision"
    assert "imagen borrosa" in r.reasons
    cat.close()


def test_corrupto_revision_sin_abortar(tmp_path):
    img = tmp_path / "roto.jpg"
    img.write_bytes(b"esto no es un jpeg")
    pipe, cat = _pipeline(tmp_path)
    r = pipe.process_file(img)
    assert r.decision == "revision"
    assert r.error is not None
    assert any("corrupto" in reason or "ilegible" in reason for reason in r.reasons)
    cat.close()


# --- resume ------------------------------------------------------------------
def test_resume_reutiliza_analisis(tmp_path):
    img = _ruido(tmp_path / "f.jpg")
    pipe, cat = _pipeline(tmp_path, classifier=FakeClassifier(
        {str(img): ResultadoImagen(img, [("gato", 0.5, 0.3)])}))
    r1 = pipe.process_file(img)
    assert r1.category == "gato"
    cat.close()
    # mismo archivo, ahora el classifier devolvería otra cosa; el resume debe ganar
    pipe2 = Pipeline(_catalogo(tmp_path), classifier=FakeClassifier(
        {str(img): ResultadoImagen(img, [("perro", 0.5, 0.3)])}),
        face_engine=FakeFaceEngine(), labels=["gato", "perro"], margen_minimo=0.1)
    r2 = pipe2.process_file(img)
    assert r2.category == "gato"  # reutilizado del análisis guardado, no "perro"
    assert pipe2.catalog.get_analysis(r2.file_id)["hash"] == r2.hash
    pipe2.catalog.close()


# --- run: manifest + dedup ---------------------------------------------------
def test_run_manifest_y_dedup(tmp_path):
    carp = tmp_path / "lote"
    carp.mkdir()
    a = carp / "a.png"
    Image.fromarray(_base()).save(a)
    b = carp / "b.png"
    Image.fromarray(np.clip(_base().astype(int) + 3, 0, 255).astype(np.uint8)).save(b)
    rng = np.random.default_rng(9)
    c = carp / "c.png"
    Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)).save(c)
    pipe, cat = _pipeline(tmp_path)
    man = pipe.run(carp, manifest_path=tmp_path / "man.json")
    assert man["total"] == 3
    assert (tmp_path / "man.json").exists()
    datos = json.loads((tmp_path / "man.json").read_text(encoding="utf-8"))
    ga = next(f["duplicate_group"] for f in datos["files"] if f["path"].endswith("a.png"))
    gb = next(f["duplicate_group"] for f in datos["files"] if f["path"].endswith("b.png"))
    assert ga is not None and ga == gb
    assert man["duplicate_groups"] == 1
    members = [f for f in datos["files"] if f["duplicate_group"] == ga]
    assert sum(1 for f in members if f["is_best_of_group"]) == 1
    cat.close()


# --- exportación (solo copia) ------------------------------------------------
def test_export_solo_copia_originales_intactos(tmp_path):
    carp = tmp_path / "lote"
    carp.mkdir()
    img = _ruido(carp / "a.jpg")
    antes = img.read_bytes()
    cls = FakeClassifier({str(img): ResultadoImagen(img, [("gato", 0.5, 0.3)])})
    pipe, cat = _pipeline(tmp_path, classifier=cls)
    salida = tmp_path / "salida"
    pipe.run(carp, export=True, output_dir=salida)
    assert img.read_bytes() == antes  # el original nunca se toca (const. #3)
    assert (salida / "gato" / "a.jpg").exists()
    cat.close()


# --- catálogo: análisis ------------------------------------------------------
def test_catalog_store_get_analysis(tmp_path):
    cat = _catalogo(tmp_path)
    fid = cat.add_file("x.jpg", hash="h1")
    cat.store_analysis(fid, hash="h1", category="gato", top3=[("gato", 0.5, 0.3)],
                       auto_tags=["gato"], decision="organize", reasons=[], quality={"score": 1},
                       n_faces=0, face_labels=[])
    an = cat.get_analysis(fid)
    assert an["category"] == "gato"
    assert json.loads(an["top3"])[0][0] == "gato"
    cat.close()


# --- cancelación (T19b: contrato de eventos core->GUI) ----------------------
def test_run_cancela_via_on_progress(tmp_path):
    carp = tmp_path / "lote"
    carp.mkdir()
    for i in range(3):
        _ruido(carp / f"f{i}.jpg", seed=i)
    pipe, cat = _pipeline(tmp_path)
    vistos = []

    def progreso(hecho, total):
        vistos.append(hecho)
        return hecho < 2  # cancelar tras el segundo archivo

    man = pipe.run(carp, on_progress=progreso)
    assert len(vistos) < 3  # se detuvo antes de procesar todos
    assert man["total"] == len(vistos)
    cat.close()


# --- T19: originales inmutables por hash (rutas con acentos) -----------------
def test_t19_originales_inmutables_por_hash(tmp_path):
    import hashlib
    carp = tmp_path / "lote"
    sub = carp / "caña ñí"
    sub.mkdir(parents=True)
    img = _ruido(sub / "foto ó.jpg")
    antes = hashlib.sha256(img.read_bytes()).hexdigest()
    pipe, cat = _pipeline(tmp_path)
    pipe.run(carp, export=True, output_dir=tmp_path / "salida")
    despues = hashlib.sha256(img.read_bytes()).hexdigest()
    assert antes == despues  # el original nunca se mueve/renueva/borra (const. #3)
    cat.close()



# --- Fix 2.3: tensor GPU -> numpy en _persist ---------------------------------
class TensorFalsoCUDA:
    """Tensor estilo torch posiblemente en CUDA: `np.asarray` directo falla.

    Si `_persist` no llamase a `detach().cpu().numpy()` antes de `asarray`,
    estos tests fallan con el TypeError que simula el dispositivo CUDA.
    """

    def __init__(self, valores):
        self._valores = np.asarray(valores, dtype=np.float32)

    def detach(self):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return self._valores

    def reshape(self, *forma):
        return TensorFalsoCUDA(self._valores.reshape(*forma))

    def __array__(self, dtype=None, copy=None):
        raise TypeError("tensor en CUDA: no convertible directamente")


class ClassifierTensorGpu(FakeClassifier):
    """embed_media devuelve un tensor (como con GPU), no una lista numpy."""

    def embed_media(self, path, on_progress=None):
        return TensorFalsoCUDA([0.5, -0.25, 0.125])


def test_persist_convierte_emb_tensor_gpu_a_numpy(tmp_path):
    pipe, cat = _pipeline(tmp_path)
    img = _solido(tmp_path / "foto.png", size=8)
    try:
        _, datos = pipe._persist(str(img), "hash", False, decision="organize",
                                 reasons=[], cat=cat, stat=img.stat(),
                                 preparar=True, emb=TensorFalsoCUDA([0.1, 0.2, 0.3]))
    finally:
        cat.close()
    emb = datos["embedding"]
    assert isinstance(emb, np.ndarray)
    assert emb.dtype == np.float32
    np.testing.assert_allclose(emb, [0.1, 0.2, 0.3])


def test_persist_convierte_embed_media_tensor_gpu_a_numpy(tmp_path):
    pipe, cat = _pipeline(tmp_path, classifier=ClassifierTensorGpu())
    img = _solido(tmp_path / "foto.png", size=8)
    try:
        _, datos = pipe._persist(str(img), "hash", False, decision="organize",
                                 reasons=[], cat=cat, stat=img.stat(),
                                 preparar=True)
    finally:
        cat.close()
    emb = datos["embedding"]
    assert isinstance(emb, np.ndarray)
    np.testing.assert_allclose(emb, [0.5, -0.25, 0.125])
