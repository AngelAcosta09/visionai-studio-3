"""Tests del borrado permanente de la papelera (Fase 6, dic 2026).

Autorización explícita del usuario: «quiero un borrado permanente». Solo
archivos temporales (tmp_path); jamás el catálogo real. Cubre:
- borrado físico + retiro de la fila solo para ids en papelera;
- ids None = toda la papelera;
- fallo de disco (parcial): la fila se conserva y el archivo sigue allí;
- original ya desaparecido del disco: se purga igual;
- id inexistente: reportado sin tocar nada.
"""
from __future__ import annotations

import os

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _api(tmp_path, db) -> Api:
    return Api(catalogo=str(db), salida=str(tmp_path / "salida"))


def _catalogo(tmp_path, n_fotos=2):
    """Catálogo temporal: n_fotos jpgs + 1 jpg normal (fuera de papelera)."""
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    paths = []
    for i in range(n_fotos):
        p = tmp_path / f"f{i}.jpg"
        Image.new("RGB", (32, 32), (i * 40 % 255, 30, 90)).save(p)
        cat.add_file(str(p))
        paths.append(p)
    normal = tmp_path / "normal.jpg"
    Image.new("RGB", (32, 32), (10, 200, 10)).save(normal)
    cat.add_file(str(normal))
    cat.close()
    return db, paths, normal


def _ids_por_nombre(a) -> dict:
    return {it["nombre"]: it["id"] for it in a.listar({})["items"]}


def test_borrado_permanente_solo_en_papelera(tmp_path):
    db, fotos, normal = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    ids = _ids_por_nombre(a)
    a.papelera([ids["f0.jpg"], ids["f1.jpg"]])
    r = a.papelera_borrar([ids["f0.jpg"], ids["normal.jpg"]])
    assert r["borrados"] == [ids["f0.jpg"]]
    assert len(r["fallidos"]) == 1
    assert r["fallidos"][0]["motivo"] == "no_en_papelera"
    assert not fotos[0].exists(), 'el original se borró del disco'
    assert fotos[1].exists(), 'en papelera: intacto'
    assert normal.exists(), 'fuera de papelera: intacto'
    en_papelera = {it["nombre"] for it in a.listar({"papelera": True})["items"]}
    assert en_papelera == {"f1.jpg"}
    a.cerrar()


def test_borrado_toda_la_papelera_con_ids_none(tmp_path):
    db, fotos, normal = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    ids = _ids_por_nombre(a)
    a.papelera([ids["f0.jpg"], ids["f1.jpg"]])
    r = a.papelera_borrar(None)
    assert sorted(r["borrados"]) == sorted([ids["f0.jpg"], ids["f1.jpg"]])
    assert r["fallidos"] == []
    assert not fotos[0].exists() and not fotos[1].exists()
    assert normal.exists()
    assert a.listar({"papelera": True})["total"] == 0
    a.cerrar()


def test_fallo_de_disco_conserva_el_archivo_en_el_catalogo(tmp_path, monkeypatch):
    db, fotos, normal = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    ids = _ids_por_nombre(a)
    a.papelera([ids["f0.jpg"]])

    import visionai.gui_web.api as api_mod

    def boom(_ruta):
        raise PermissionError("bloqueado por otro proceso")

    monkeypatch.setattr(api_mod.os, "remove", boom)
    r = a.papelera_borrar([ids["f0.jpg"]])
    assert r["borrados"] == []
    assert r["fallidos"][0]["motivo"] == "bloqueado por otro proceso"
    assert fotos[0].exists(), 'el original sigue en el disco'
    assert a.listar({"papelera": True})["total"] == 1, 'sigue recuperable'
    a.cerrar()


def test_original_ya_desaparecido_del_disco_se_purga_igual(tmp_path):
    db, fotos, normal = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    ids = _ids_por_nombre(a)
    a.papelera([ids["f0.jpg"]])
    os.remove(fotos[0])  # el usuario lo borró a mano fuera de la app
    r = a.papelera_borrar([ids["f0.jpg"]])
    assert r["borrados"] == [ids["f0.jpg"]]
    assert r["fallidos"] == []
    assert a.listar({"papelera": True})["total"] == 0
    a.cerrar()


def test_id_inexistente_se_reporta_sin_tocar_nada(tmp_path):
    db, fotos, normal = _catalogo(tmp_path)
    a = _api(tmp_path, db)
    r = a.papelera_borrar([999999])
    assert r["borrados"] == []
    assert r["fallidos"][0]["motivo"] == "no_existe"
    assert a.listar({})["total"] == 3
    a.cerrar()
