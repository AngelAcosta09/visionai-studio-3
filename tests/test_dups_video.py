"""Tests de duplicados de VÍDEO (punto 4): el phash de vídeo es una «hoja de
contactos» de fotogramas muestreados (OpenCV), los vídeos entran al dedup del
pipeline junto con las fotos, la duración viaja por el catálogo (migración
`files.duration`) y la API enriquece los grupos del manifest con los metadatos
de vídeo (video/duración/resolución) que consume la UI."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2", reason="OpenCV no disponible")

from PIL import Image  # noqa: E402  (tras el importorskip de cv2)

from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline
from visionai.engines import dedup
from visionai.engines.classify import ResultadoImagen


# --- motores falsos (mismo patrón que test_pipeline/test_dup_keeps) ----------
class FakeClassifier:
    def zero_shot(self, paths, labels, top_k=3, vocabulary=None, on_progress=None):
        return [ResultadoImagen(Path(p), []) for p in paths]

    def embed_media(self, path, on_progress=None):
        return np.array([[0.5, 0.5, 0.0, 0.0]], dtype=np.float32)


class FakeFaceEngine:
    def rostros(self, path):
        return []


def _escribe_video(ruta, frames, w=64, h=48, fps=10):
    """Escribe un vídeo mp4 (fourcc mp4v, mismo que test_classify)."""
    writer = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    assert writer.isOpened(), "VideoWriter no disponible en este entorno"
    for f in frames:
        writer.write(f)
    writer.release()


def _frames(n=12, semilla=0):
    rng = np.random.default_rng(semilla)
    return [rng.integers(0, 255, (48, 64, 3), dtype=np.uint8) for _ in range(n)]


def _gradiente_frames(n=12):
    """Fotogramas deterministas y muy distintos de ruido: para el vídeo «ajeno»."""
    out = []
    for i in range(n):
        x = np.linspace(0, 255, 64)[None, :]
        y = np.linspace(0, 255, 48)[:, None]
        arr = (x * y).astype(np.uint8)
        arr = np.dstack([arr, arr, arr])
        arr[i % 48, :, 0] = 255  # línea que se desplaza: contenido único
        out.append(arr)
    return out


# --- phash de vídeo -----------------------------------------------------------
def test_phash_video_copia_identica_distinta(tmp_path):
    v1 = tmp_path / "v1.mp4"
    v2 = tmp_path / "v2.mp4"
    v3 = tmp_path / "v3.mp4"
    _escribe_video(v1, _frames(semilla=1))
    _escribe_video(v2, _frames(semilla=1))   # copia idéntica (mismos bytes de frames)
    _escribe_video(v3, _gradiente_frames())  # contenido muy distinto

    h1, h2, h3 = dedup.phash(v1), dedup.phash(v2), dedup.phash(v3)
    assert h1 == h2                      # la copia da el mismo phash
    assert (h1 - h3) > 10                # vídeos distintos: fuera del umbral
    # blob reversible (caché del catálogo kind='phash')
    assert dedup.phash_desde_blob(dedup.phash_a_blob(h1)) == h1


def test_phash_video_ilegible_falla_claro(tmp_path):
    falso = tmp_path / "roto.mp4"
    falso.write_bytes(b"esto no es un video")
    with pytest.raises(Exception):
        dedup.phash(falso)


def test_phash_dispara_rama_video_por_extension(tmp_path):
    # un .mp4 legible NO debe intentar abrirse con PIL (load_image_oriented)
    v = tmp_path / "v.mp4"
    _escribe_video(v, _frames(n=3, semilla=2))
    h = dedup.phash(v)
    assert h.hash.shape == (8, 8)


# --- migración + persistencia de duration -------------------------------------
def test_duration_migra_y_persiste(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    fid = cat.add_file(str(tmp_path / "v.mp4"), is_video=True, width=64, height=48,
                       duration=12.5)
    assert cat.get_file(fid)["duration"] == pytest.approx(12.5)
    cat.close()
    cat2 = Catalog(db)  # re-apertura: la migración es idempotente
    assert cat2.get_file(fid)["duration"] == pytest.approx(12.5)
    cat2.close()


# --- integración: pipeline con fotos + vídeos --------------------------------
def test_pipeline_dedup_mixto_fotos_y_videos(tmp_path):
    carp = tmp_path / "lote"
    carp.mkdir()
    # par de fotos casi idénticas (mismo patrón que test_dup_keeps)
    x = np.linspace(0, 1, 64)[None, :]
    y = np.linspace(0, 1, 64)[:, None]
    base = (x * y * 255).astype(np.uint8)
    base[10:30, 10:30] = 255
    Image.fromarray(base).save(carp / "a.png")
    Image.fromarray(np.clip(base.astype(int) + 3, 0, 255).astype(np.uint8)).save(carp / "b.png")
    # par de vídeos idénticos + uno ajeno
    _escribe_video(carp / "v1.mp4", _frames(semilla=7))
    _escribe_video(carp / "v2.mp4", _frames(semilla=7))
    _escribe_video(carp / "v3.mp4", _gradiente_frames())

    cat = Catalog(tmp_path / "catalog.db")
    pipe = Pipeline(cat, classifier=FakeClassifier(), face_engine=FakeFaceEngine(),
                    labels=["gato", "perro", "coche"], margen_minimo=0.1)
    man = pipe.run(carp, manifest_path=tmp_path / "man.json")

    assert man["duplicate_groups"] == 2  # par de fotos + par de vídeos
    datos = json.loads((tmp_path / "man.json").read_text(encoding="utf-8"))
    grupos = {}
    for f in datos["files"]:
        if f["duplicate_group"] is not None:
            grupos.setdefault(f["duplicate_group"], []).append(Path(f["path"]).name)
    assert sorted(grupos[0] + grupos[1]) == sorted(["a.png", "b.png", "v1.mp4", "v2.mp4"])
    assert "v3.mp4" not in sum(grupos.values(), [])  # el ajeno no se agrupa

    # la duración quedó en el catálogo (la consume la UI de duplicados)
    row = cat.get_file_by_path(str(carp / "v1.mp4"))
    assert row["duration"] and row["duration"] > 0
    assert row["width"] == 64 and row["height"] == 48
    cat.close()


# --- API: el manifest se enriquece con metadatos de vídeo ---------------------
def test_api_enriquece_grupo_video(tmp_path):
    from visionai.gui_web.api import Api, MANIFESTO_NOMBRE
    carp = tmp_path / "lote"
    carp.mkdir()
    _escribe_video(carp / "v1.mp4", _frames(semilla=3))
    _escribe_video(carp / "v2.mp4", _frames(semilla=3))
    # una foto suelta para que el pipeline tenga heterogeneidad
    Image.fromarray(np.zeros((8, 8, 3), dtype=np.uint8)).save(carp / "f.png")

    salida = tmp_path / "salida"
    salida.mkdir()
    cat = Catalog(tmp_path / "catalog.db")
    pipe = Pipeline(cat, classifier=FakeClassifier(), face_engine=FakeFaceEngine(),
                    labels=["gato"], margen_minimo=0.1)
    # la API lee el manifest de salida/MANIFESTO_NOMBRE: escribirlo allí
    pipe.run(carp, manifest_path=str(salida / MANIFESTO_NOMBRE))
    cat.close()

    api = Api(catalogo=str(tmp_path / "catalog.db"), salida=str(salida))
    estado = api.duplicados()
    assert estado["fuente"] == "manifest"
    vids = [g for g in estado["grupos"]
            if all(m["video"] for m in g["miembros"])]
    assert len(vids) == 1 and len(vids[0]["miembros"]) == 2
    m = vids[0]["miembros"][0]
    assert m["duracion"] and m["duracion"] > 0
    assert m["ancho"] == 64 and m["alto"] == 48
    # hay exactamente una «mejor copia» por grupo
    assert sum(1 for g in estado["grupos"] for mm in g["miembros"] if mm["mejor"]) \
        == len(estado["grupos"])