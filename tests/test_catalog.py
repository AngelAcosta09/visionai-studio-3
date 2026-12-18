"""Tests del catálogo SQLite (T16c). Persistencia pura, sin modelos ni red."""
from __future__ import annotations

import numpy as np
import pytest

from visionai.core.catalog import Catalog


@pytest.fixture
def cat(tmp_path):
    c = Catalog(tmp_path / "catalog.db")
    yield c
    c.close()


def test_add_y_recuperar_por_ruta(cat):
    fid = cat.add_file("C:/fotos/aée ✓.jpg", is_video=False, width=10, height=20, mtime=1.0)
    row = cat.get_file_by_path("C:/fotos/aée ✓.jpg")
    assert row is not None and row["id"] == fid
    assert row["width"] == 10


def test_add_file_duplicado_mismo_id(cat):
    assert cat.add_file("/x.jpg") == cat.add_file("/x.jpg")


def test_personas(cat):
    p = cat.create_person("Ana")
    assert cat.get_person_by_name("Ana")["id"] == p
    cat.create_person(None)  # anónima
    assert len(cat.list_persons()) == 2


def test_face_link_y_estado(cat):
    fid = cat.add_file("/f.jpg")
    link = cat.add_face_link(fid, [1, 2, 3, 4])
    cat.set_link_person(link, None, "accepted")
    links = cat.links_for_file(fid)
    assert len(links) == 1
    assert links[0]["state"] == "accepted"


def test_face_link_duplicado_no_dupla(cat):
    fid = cat.add_file("/f.jpg")
    a = cat.add_face_link(fid, [1, 2, 3, 4])
    b = cat.add_face_link(fid, [1, 2, 3, 4])
    assert a == b
    assert len(cat.links_for_file(fid)) == 1


def test_correccion_undo(cat):
    fid = cat.add_file("/f.jpg")
    cat.record_correction("face_assign", file_id=fid, person_id=1,
                          payload={"prev": {"person_id": None, "state": "auto"}})
    undone = cat.undo_last("face_assign")
    assert undone["file_id"] == fid
    assert undone["payload"]["prev"]["state"] == "auto"
    assert cat.undo_last("face_assign") is None


def test_tags_manuales_se_conservan(cat):
    manual = cat.get_or_create_tag("verano", "manual")
    cat.get_or_create_tag("playa", "auto")
    fid = cat.add_file("/f.jpg")
    cat.tag_file(fid, manual)
    cat.tag_file(fid, cat.get_or_create_tag("playa", "auto"))
    cat.clear_auto_tags()
    assert {t["name"] for t in cat.tags_for_file(fid)} == {"verano"}  # ETQ-2


def test_album_borrar_no_borra_fotos(cat):
    fid = cat.add_file("/f.jpg")
    alb = cat.create_album("Viaje")
    cat.add_to_album(alb, fid)
    assert cat.album_file_ids(alb) == [fid]
    cat.delete_album(alb)
    assert cat.get_file(fid) is not None  # ALB-1: la foto sigue intacta
    assert cat.list_albums() == []


def test_papelera_reversible(cat):
    fid = cat.add_file("/f.jpg")
    cat.trash_file(fid)
    assert [r["id"] for r in cat.list_trash()] == [fid]
    cat.restore_file(fid)
    assert cat.list_trash() == []
    assert cat.get_file(fid)["in_trash"] == 0


def test_purge_trashed_elimina(cat):
    fid = cat.add_file("/f.jpg")
    cat.trash_file(fid)
    cat.purge_trashed()
    assert cat.get_file(fid) is None


def test_embeddings_roundtrip(cat):
    fid = cat.add_file("/f.jpg")
    vec = np.array([0.1, 0.2, 0.3], dtype=np.float32)
    cat.store_embedding(fid, "visual", vec)
    assert np.allclose(cat.get_embedding(fid, "visual"), vec)
    assert cat.get_embedding(fid, "inexistente") is None