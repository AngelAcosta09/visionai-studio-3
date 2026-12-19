"""Tests de las excepciones «conservar» de duplicados (punto 4 de la entrega):
la decisión persiste en el catálogo (tabla dup_keeps), sobrevive a re-aperturas
(del DB), se excluye de futuros análisis/re-escaneos del pipeline, es reversible
(dup_reevaluar) y desaparece en el vaciado definitivo (purge_trashed)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.organize import FileResult, Pipeline
from visionai.engines import dedup as dedup_mod
from visionai.engines.classify import ResultadoImagen


# --- motores falsos (mismo patrón que test_pipeline) -------------------------
class FakeClassifier:
    def zero_shot(self, paths, labels, top_k=3, vocabulary=None, on_progress=None):
        return [ResultadoImagen(Path(p), []) for p in paths]

    def embed_media(self, path, on_progress=None):
        return np.array([[0.5, 0.5, 0.0, 0.0]], dtype=np.float32)


class FakeFaceEngine:
    def rostros(self, path):
        return []


def _base(w=64, h=64):
    x = np.linspace(0, 1, w)[None, :]
    y = np.linspace(0, 1, h)[:, None]
    arr = (x * y * 255).astype(np.uint8)
    arr[10:30, 10:30] = 255
    return arr


def _lote(tmp_path):
    """a.png ≈ b.png (duplicados perceptuales) + c.png (distinta)."""
    carp = tmp_path / "lote"
    carp.mkdir(exist_ok=True)
    Image.fromarray(_base()).save(carp / "a.png")
    Image.fromarray(np.clip(_base().astype(int) + 3, 0, 255).astype(np.uint8)).save(carp / "b.png")
    rng = np.random.default_rng(9)
    Image.fromarray(rng.integers(0, 255, (64, 64, 3), dtype=np.uint8)).save(carp / "c.png")
    return carp


def _pipeline(tmp_path, cat):
    return Pipeline(cat, classifier=FakeClassifier(), face_engine=FakeFaceEngine(),
                    labels=["gato", "perro", "coche"], margen_minimo=0.1)


# --- persistencia en el DB (caso: recargar la app / re-abrir el catálogo) ----
def test_conservar_sobrevive_reapertura_del_catalogo(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    fid = cat.add_file(str(tmp_path / "foto.jpg"), hash="abc123")
    cat.dup_conservar(fid, str(tmp_path / "foto.jpg"), "abc123")
    cat.close()

    cat2 = Catalog(db)  # re-apertura: la decisión vive en el DB, no en memoria
    assert cat2.dup_keep_ids() == {fid}
    filas = cat2.dup_keeps_lista()
    assert len(filas) == 1
    f = filas[0]
    assert f["file_id"] == fid and f["path"].endswith("foto.jpg")
    assert f["hash"] == "abc123" and f["decided_at"] > 0 and f["in_trash"] == 0
    cat2.close()


def test_reevaluar_retira_la_excepcion(tmp_path):
    cat = Catalog(tmp_path / "catalog.db")
    fid = cat.add_file(str(tmp_path / "foto.jpg"))
    cat.dup_conservar(fid, str(tmp_path / "foto.jpg"))
    assert cat.dup_reevaluar([fid]) == 1
    assert cat.dup_keep_ids() == set()
    assert cat.dup_keeps_lista() == []
    # reevaluar ids que no eran excepción no rompe nada
    assert cat.dup_reevaluar([fid, 99999]) == 0
    cat.close()


def test_excepcion_refleja_papelera_y_purga_definitiva(tmp_path):
    cat = Catalog(tmp_path / "catalog.db")
    fid = cat.add_file(str(tmp_path / "foto.jpg"))
    cat.dup_conservar(fid, str(tmp_path / "foto.jpg"))
    cat.trash_file(fid)
    assert cat.dup_keeps_lista()[0]["in_trash"] == 1  # sigue listada, marcada
    cat.purge_trashed()                                # vaciado definitivo
    assert cat.dup_keep_ids() == set()                 # la excepción se fue con la fila
    cat.close()


# --- integración: el re-escaneo excluye lo conservado ------------------------
def test_dedup_del_lote_excluye_conservados_hasta_reevaluar(tmp_path):
    carp = _lote(tmp_path)
    cat = Catalog(tmp_path / "catalog.db")
    man = _pipeline(tmp_path, cat).run(carp, manifest_path=tmp_path / "man1.json")
    assert man["duplicate_groups"] == 1  # a ≈ b agrupados

    # el usuario marca «a» como conservar (decisión persistente)
    fid_a = cat.get_file_by_path(str(carp / "a.png"))["id"]
    cat.dup_conservar(fid_a, str(carp / "a.png"), cat.get_file(fid_a)["hash"])

    # re-escaneo con el MISMO catálogo: «a» queda fuera del dedup y el grupo
    # se queda con 1 miembro -> deja de ser duplicado.
    man2 = _pipeline(tmp_path, cat).run(carp, manifest_path=tmp_path / "man2.json")
    assert man2["duplicate_groups"] == 0
    datos = json.loads((tmp_path / "man2.json").read_text(encoding="utf-8"))
    assert all(f["duplicate_group"] is None for f in datos["files"])

    # reevaluar la excepción -> el grupo vuelve a aparecer en el próximo análisis
    cat.dup_reevaluar([fid_a])
    man3 = _pipeline(tmp_path, cat).run(carp, manifest_path=tmp_path / "man3.json")
    assert man3["duplicate_groups"] == 1
    cat.close()


# --- respaldo por hash (auditoría dic 2026, fase 2) ---------------------------
def test_dup_keep_hashes_ignora_nulos_y_vacios(tmp_path):
    cat = Catalog(tmp_path / "catalog.db")
    f1 = cat.add_file("uno.jpg", hash="H1")
    f2 = cat.add_file("dos.jpg")            # hash NULL
    f3 = cat.add_file("tres.jpg", hash="   ")  # hash de espacios: tampoco cuenta
    cat.dup_conservar(f1, "uno.jpg", "H1")
    cat.dup_conservar(f2, "dos.jpg", None)
    cat.dup_conservar(f3, "tres.jpg", "   ")
    assert cat.dup_keep_ids() == {f1, f2, f3}      # la exclusión por id los ve a todos
    assert cat.dup_keep_hashes() == {"H1"}         # el respaldo solo trae el hash real
    cat.close()


def test_dedup_excluye_por_hash_respaldo(tmp_path, monkeypatch):
    """La exclusión «conservar» tiene respaldo por hash: si un re-indexado
    recrea la fila de un archivo (nuevo file_id, mismo contenido sha256),
    sigue fuera del dedup. Se exercita _dedup con find_duplicates simulado
    para aislar la lógica de exclusión de los umbrales perceptuales."""
    cat = Catalog(tmp_path / "catalog.db")
    monkeypatch.chdir(tmp_path)
    for i in range(1, 5):
        Path(f"p{i}.jpg").write_bytes(bytes(i))
    f1 = cat.add_file("p1.jpg", hash="H1")
    f2 = cat.add_file("p2.jpg", hash="H2")   # mismo hash que la excepción…
    f3 = cat.add_file("p3.jpg", hash="H3")   # …ajenos al dedup
    f4 = cat.add_file("p4.jpg", hash="H4")
    cat.dup_conservar(f1, "p1.jpg", "H2")    # excepción con el contenido de p2

    visto: dict = {}

    def fake_find(paths, **kw):
        visto["paths"] = [str(p) for p in paths]
        return []

    monkeypatch.setattr(dedup_mod, "find_duplicates", fake_find)
    monkeypatch.setattr(dedup_mod, "calcular_hashes",
                        lambda paths, **kw: {str(p): b"\x00" * 8 for p in paths})

    pipe = Pipeline(cat, classifier=FakeClassifier(), face_engine=FakeFaceEngine())
    results = [FileResult(path="p1.jpg", hash="H1", is_video=False, decision="organize", file_id=f1),
               FileResult(path="p2.jpg", hash="H2", is_video=False, decision="organize", file_id=f2),
               FileResult(path="p3.jpg", hash="H3", is_video=False, decision="organize", file_id=f3),
               FileResult(path="p4.jpg", hash="H4", is_video=False, decision="organize", file_id=f4)]
    pipe._dedup(results)

    # p1 fuera por file_id; p2 fuera por el respaldo de hash (su id nuevo nunca
    # estuvo en dup_keeps); solo p3 y p4 llegan al dedup
    assert cat.dup_keep_ids() == {f1}          # p2 NO era excepción por id
    assert visto["paths"] == ["p3.jpg", "p4.jpg"]
    assert all(r.duplicate_group is None for r in results)
    cat.close()


def test_mejor_key_precarga_metadatos_en_lote(tmp_path):
    """_mejor_key precarga duración/resolución en UNA consulta por lote:
    get_file() por miembro está prohibido (antes era N consultas por grupo)."""
    cat = Catalog(tmp_path / "catalog.db")
    f1 = cat.add_file("v1.mp4", is_video=True, width=1920, height=1080, duration=10.0)
    f2 = cat.add_file("v2.mp4", is_video=True, width=1280, height=720, duration=25.0)
    pipe = Pipeline(cat, classifier=FakeClassifier(), face_engine=FakeFaceEngine())
    r1 = FileResult(path="v1.mp4", hash="a", is_video=True, decision="organize",
                    quality={}, file_id=f1)
    r2 = FileResult(path="v2.mp4", hash="b", is_video=True, decision="organize",
                    quality={}, file_id=f2)

    def _prohibido(file_id):
        raise AssertionError("_mejor_key no debe llamar a get_file() por miembro")
    cat.get_file = _prohibido

    key = pipe._mejor_key([r1, r2])
    # empatan a 0 de calidad: gana el desempate (duración + resolución)
    assert max([r1, r2], key=key) is r2
    cat.close()