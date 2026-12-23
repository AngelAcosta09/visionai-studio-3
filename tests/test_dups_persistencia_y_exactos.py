"""Pruebas de persistencia de duplicados, «Conservar» sin borrar el resto de
grupos, filtrado en vivo de la papelera y separación de exactos vs DINOv2."""
from __future__ import annotations

import time
from pathlib import Path

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _esperar(api: Api, limite: float = 20.0):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        t = api.progreso()
        if not t["activa"]:
            assert t["error"] is None, t
            return t
        time.sleep(0.01)
    raise AssertionError("tarea no terminó")


def test_conservar_y_papelera_conservan_otros_grupos_y_persisten_en_disco(tmp_path):
    # Crear 2 grupos exactos independientes con patrones distintos (pHash muy distante)
    import numpy as np
    rng = np.random.default_rng(42)
    img_a = tmp_path / "a1.png"
    img_a2 = tmp_path / "a2.png"
    img_b = tmp_path / "b1.png"
    img_b2 = tmp_path / "b2.png"
    Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)).save(img_a)
    img_a2.write_bytes(img_a.read_bytes())
    Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)).save(img_b)
    img_b2.write_bytes(img_b.read_bytes())

    db = tmp_path / "catalog.db"
    salida = tmp_path / "salida"
    with Catalog(db) as cat:
        fa1 = cat.add_file(img_a)
        fa2 = cat.add_file(img_a2)
        fb1 = cat.add_file(img_b)
        fb2 = cat.add_file(img_b2)

    api = Api(catalogo=db, salida=salida)
    try:
        assert api.duplicados_analizar()["ok"]
        _esperar(api)

        d0 = api.duplicados()
        assert len(d0["grupos"]) == 2
        assert all(g["tipo"] == "exacto" for g in d0["grupos"])
        assert (salida / "ultimo_dups.json").is_file()

        # Al pulsar «Conservar» en a1, SOLO desaparece el grupo A; el grupo B
        # permanece intacto sin pedir reanalizar todo de nuevo.
        r = api.dups_conservar([fa1])
        assert r["ok"]
        d1 = api.duplicados()
        assert len(d1["grupos"]) == 1
        ids_b = {m["file_id"] for m in d1["grupos"][0]["miembros"]}
        assert ids_b == {fb1, fb2}

        # Reevaluar a1 hace reaparecer ambos grupos al instante sin reanalizar
        r2 = api.dups_reevaluar([fa1])
        assert r2["ok"]
        d2 = api.duplicados()
        assert len(d2["grupos"]) == 2

        # Enviar a2 a la papelera elimina el grupo A en vivo y conserva B
        assert api.papelera([fa2])["ok"]
        d3 = api.duplicados()
        assert len(d3["grupos"]) == 1
        assert {m["file_id"] for m in d3["grupos"][0]["miembros"]} == {fb1, fb2}
    finally:
        api.cerrar()

    # Al reiniciar la app (nueva instancia Api), el análisis persiste desde ultimo_dups.json
    api2 = Api(catalogo=db, salida=salida)
    try:
        d4 = api2.duplicados()
        assert len(d4["grupos"]) == 1
        assert {m["file_id"] for m in d4["grupos"][0]["miembros"]} == {fb1, fb2}
    finally:
        api2.cerrar()


def test_exactos_siempre_ordenados_antes_que_similares(tmp_path):
    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        f1 = cat.add_file(tmp_path / "s1.jpg")
        f2 = cat.add_file(tmp_path / "s2.jpg")
        f3 = cat.add_file(tmp_path / "e1.jpg")
        f4 = cat.add_file(tmp_path / "e2.jpg")
    api = Api(catalogo=db, salida=tmp_path / "salida")
    try:
        api._dups = {
            "fuente": "catalogo",
            "grupos": [
                {"grupo": 0, "tipo": "similar", "miembros": [
                    {"file_id": f1, "path": "s1.jpg", "nombre": "s1.jpg", "score": 0.5, "hash": "S1"},
                    {"file_id": f2, "path": "s2.jpg", "nombre": "s2.jpg", "score": 0.4, "hash": "S2"},
                ]},
                {"grupo": 1, "tipo": "exacto", "miembros": [
                    {"file_id": f3, "path": "e1.jpg", "nombre": "e1.jpg", "score": 0.5, "hash": "EX"},
                    {"file_id": f4, "path": "e2.jpg", "nombre": "e2.jpg", "score": 0.5, "hash": "EX"},
                ]},
            ],
        }
        d = api.duplicados()
        assert [g["tipo"] for g in d["grupos"]] == ["exacto", "similar"]
    finally:
        api.cerrar()
