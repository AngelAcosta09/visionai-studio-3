"""Tests de la galería de personas (T10/T10b). Usan un motor facial falso para
no depender de imágenes con rostros reales; la lógica (links, clustering,
asociar/rechazar, deshacer, anti-rescan) se prueba completa."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.engines.faces import Face
from visionai.gallery import FaceGallery


def _face(emb, bbox=(0, 0, 10, 10)):
    return Face(bbox=bbox, det_score=0.9,
                embedding=np.asarray(emb, dtype=np.float32))


class FakeEngine:
    """Devuelve rostros predefinidos por ruta (sin cargar buffalo_l)."""

    def __init__(self, faces_por_path=None, umbral=0.4):
        self._map = {str(k): list(v) for k, v in (faces_por_path or {}).items()}
        self.umbral = umbral
        self.det_size = (640, 640)

    def rostros(self, path):
        return list(self._map.get(str(path), []))


@pytest.fixture
def entorno(tmp_path):
    cat = Catalog(tmp_path / "cat.db")

    def archivo(nombre):
        p = tmp_path / nombre
        Image.new("RGB", (32, 32), (10, 10, 10)).save(p)
        return p

    yield cat, archivo
    cat.close()


def test_index_file_crea_link_y_embedding(entorno):
    cat, archivo = entorno
    p = archivo("a.png")
    eng = FakeEngine({str(p): [_face([1.0, 0.0, 0.0])]})
    gal = FaceGallery(cat, engine=eng)
    fid, n = gal.index_file(p)
    assert n == 1
    links = cat.links_for_file(fid)
    assert len(links) == 1
    assert cat.get_embedding(fid, f"face:{links[0]['id']}") is not None


def test_reindex_no_duplica_entorno(entorno):
    cat, archivo = entorno
    p = archivo("a.png")
    eng = FakeEngine({str(p): [_face([1.0, 0.0, 0.0])]})
    gal = FaceGallery(cat, engine=eng)
    fid, _ = gal.index_file(p)
    fid2, _ = gal.index_file(p)
    assert fid2 == fid
    assert len(cat.links_for_file(fid)) == 1


def test_cluster_crea_personas_anonimas(entorno):
    cat, archivo = entorno
    pa, pb, pc = archivo("a.png"), archivo("b.png"), archivo("c.png")
    eng = FakeEngine({
        str(pa): [_face([1.0, 0.0, 0.0])],
        str(pb): [_face([0.99, 0.14, 0.0])],
        str(pc): [_face([0.0, 1.0, 0.0])],
    }, umbral=0.5)
    gal = FaceGallery(cat, engine=eng, umbral=0.5)
    for p in (pa, pb, pc):
        gal.index_file(p)
    personas = gal.cluster()
    assert len(personas) == 2
    fa = cat.links_for_file(cat.get_file_by_path(pa)["id"])[0]["person_id"]
    fb = cat.links_for_file(cat.get_file_by_path(pb)["id"])[0]["person_id"]
    fc = cat.links_for_file(cat.get_file_by_path(pc)["id"])[0]["person_id"]
    assert fa == fb and fa != fc


def test_register_y_recognize(entorno):
    cat, archivo = entorno
    p = archivo("ana.png")
    emb = [1.0, 0.0, 0.0]
    eng = FakeEngine({str(p): [_face(emb)]})
    gal = FaceGallery(cat, engine=eng, umbral=0.4)
    pid = gal.register_face(p, "Ana")
    assert cat.get_person_by_name("Ana")["id"] == pid
    q = archivo("ana2.png")
    eng._map[str(q)] = [_face(emb)]
    res = gal.recognize(q)
    assert res and res[0][0] == pid


def test_assign_y_undo(entorno):
    cat, archivo = entorno
    p = archivo("a.png")
    eng = FakeEngine({str(p): [_face([1.0, 0.0, 0.0])]})
    gal = FaceGallery(cat, engine=eng)
    fid, _ = gal.index_file(p)
    pid = cat.create_person("Bob")
    gal.assign_to_person([fid], pid)
    assert cat.links_for_file(fid)[0]["state"] == "accepted"
    gal.undo()
    assert cat.links_for_file(fid)[0]["state"] == "auto"


def test_reject_persiste_anti_rescan_y_undo(entorno):
    cat, archivo = entorno
    p = archivo("a.png")
    eng = FakeEngine({str(p): [_face([1.0, 0.0, 0.0])]})
    gal = FaceGallery(cat, engine=eng)
    fid, _ = gal.index_file(p)
    pid = cat.create_person("Carol")
    gal.assign_to_person([fid], pid)
    gal.reject_from_person([fid], pid)
    assert cat.links_for_file(fid)[0]["state"] == "rejected"
    # re-index no debe reasociar (el rechazo persiste)
    gal.index_file(p)
    assert cat.links_for_file(fid)[0]["state"] == "rejected"
    # deshacer el rechazo devuelve el estado previo (accepted)
    gal.undo()
    assert cat.links_for_file(fid)[0]["state"] == "accepted"


def test_migrate_v2_condicional(entorno):
    cat, archivo = entorno
    gal = FaceGallery(cat, engine=FakeEngine())
    # la galería v2 está vacía o ausente: mensaje sin tocar datos
    assert isinstance(gal.migrate_v2(), str)