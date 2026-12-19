"""Tests del filtro «Imágenes» de Api.listar (Fase 2, dic 2026).

El chip «Imágenes» de la barra superior pide solo fotos: el SQL debe
excluir vídeos (f.is_video=0) y ser excluyente con «Vídeos» — ambos a la
vez devuelven vacío, sin inventar resultados.
"""
from __future__ import annotations

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _api(tmp_path, db) -> Api:
    return Api(catalogo=str(db), salida=str(tmp_path / "salida"))


def _catalogo(tmp_path):
    """Catálogo temporal con 2 fotos + 1 vídeo (archivos desechables)."""
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    img1 = tmp_path / "a.jpg"
    Image.new("RGB", (32, 32), (200, 30, 30)).save(img1)
    img2 = tmp_path / "b.jpg"
    Image.new("RGB", (32, 32), (30, 200, 30)).save(img2)
    vid = tmp_path / "clip.avi"  # .avi falso: no reproducible, como en los tests de detalle
    vid.write_bytes(b"AVI falso")
    cat.add_file(str(img1))
    cat.add_file(str(img2))
    cat.add_file(str(vid), is_video=True)
    cat.close()
    return db


def test_listar_imagen_devuelve_solo_fotos(tmp_path):
    db = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    r = a.listar({"imagen": True})
    assert r["total"] == 2
    assert all(not it["video"] for it in r["items"])
    assert sorted(it["nombre"] for it in r["items"]) == ["a.jpg", "b.jpg"]
    a.cerrar()


def test_listar_video_e_imagen_juntos_vacian(tmp_path):
    db = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    assert a.listar({"video": True})["total"] == 1
    r = a.listar({"video": True, "imagen": True})
    assert r["total"] == 0 and r["items"] == []
    a.cerrar()


def test_listar_sin_filtro_devuelve_todo(tmp_path):
    db = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    r = a.listar({})
    assert r["total"] == 3
    a.cerrar()