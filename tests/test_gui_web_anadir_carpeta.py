"""Tanda 2: alta rápida de carpeta SIN análisis + análisis posterior explícito.

Siempre con catálogos y originales sintéticos en tmp_path (nunca E:/Fotos ni
salida/catalog.db). Los motores van con espía: el registro rápido no debe
invocar ninguno (ni CLIP, ni rostros, ni calidad, ni duplicados, ni hashes de
contenido). Cubre: registro no destructivo, idempotencia, papelera intacta,
anotaciones pisadas por nada, visibilidad en galería antes del análisis,
miniaturas bajo demanda y reanudación (las filas sin analizar no se saltan ni
duplican al analizar/indexar después).
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline
from visionai.gui_web.api import Api


class EspiaMotores:
    """Cualquier llamada la registra y hace fallar el test: el registro
    rápido no debe invocar CLIP, rostros, calidad, duplicados ni inferencia."""

    def __init__(self):
        self.llamadas = []

    def __getattr__(self, nombre):
        if nombre.startswith("__"):
            raise AttributeError(nombre)

        def _llamada(*args, **kwargs):
            self.llamadas.append(nombre)
            raise AssertionError(f"el registro no debe invocar {nombre}")

        return _llamada


class FakeCls:
    """Motores falsos para el análisis/indexado POSTERIOR (decisión explícita
    del usuario): sin modelos pesados, contan lo que tocan."""

    def __init__(self):
        self.media_calls = 0

    def text_embeddings(self, prompts):
        return np.eye(len(prompts), dtype=np.float32)

    def embed_media(self, path, on_progress=None):
        self.media_calls += 1
        return np.array([[1.0, 0.0]], dtype=np.float32)

    def zero_shot(self, paths, labels, top_k=3, vocabulary=None, on_progress=None):
        from visionai.engines.classify import ResultadoImagen
        return [ResultadoImagen(Path(p), []) for p in paths]


class FakeCaras:
    def rostros(self, path):
        return []


def esperar(api, limite=20):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        t = api.progreso()
        if not t["activa"]:
            assert t["error"] is None, t
            return t
        time.sleep(0.01)
    raise AssertionError("la tarea no terminó")


def _originales(tmp_path):
    """Carpeta sintética: 3 PNG válidos, 1 «vídeo» y 1 .txt que se ignora."""
    carp = tmp_path / "originales"
    carp.mkdir()
    for i, color in enumerate([(200, 30, 30), (30, 200, 30)]):
        Image.new("RGB", (64, 64), color).save(carp / f"foto-{i}.png")
    (carp / "clip.mp4").write_bytes(b"video de prueba")
    (carp / "notas.txt").write_text("no es multimedia")
    sub = carp / "sub"
    sub.mkdir()
    Image.new("RGB", (64, 64), (30, 30, 200)).save(sub / "foto-sub.png")
    return carp


def test_anadir_carpeta_registra_sin_inferencia_ni_tocar_originales(tmp_path):
    carp = _originales(tmp_path)
    antes = {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
             for p in sorted(carp.rglob("*")) if p.is_file()}
    db = tmp_path / "test.db"
    espia = EspiaMotores()
    api = Api(catalogo=db, salida=tmp_path / "salida",
              classifier=espia, face_engine=espia)
    assert api.anadir_carpeta(str(carp))["ok"]
    t = esperar(api)
    assert t["tipo"] == "anadir_carpeta"
    r = t["resultado"]
    assert r["cancelado"] is False and r["errores"] == 0
    # 3 PNG + 1 mp4; el .txt no es multimedia y se ignora
    assert r["total"] == 4 and r["registrados"] == 4 and r["existentes"] == 0
    assert espia.llamadas == []  # sin CLIP, rostros, duplicados ni inferencias
    with Catalog(db) as cat:
        filas = cat.list_files()
        assert len(filas) == 4
        assert all(f["hash"] is None for f in filas)  # sin hash de contenido
        videos = [f for f in filas if f["path"].endswith("clip.mp4")]
        assert len(videos) == 1 and videos[0]["is_video"] == 1
        assert all(f["is_video"] == 0 for f in filas
                   if not f["path"].endswith(".mp4"))
        assert all(f["size"] for f in filas)  # el tamaño sí se registra (stat)
        assert cat.con.execute("SELECT COUNT(*) n FROM analyses").fetchone()["n"] == 0
        assert cat.con.execute("SELECT COUNT(*) n FROM embeddings").fetchone()["n"] == 0
    # originales intactos: sin mover, copiar ni eliminar
    despues = {str(p): (p.read_bytes(), p.stat().st_mtime_ns)
               for p in sorted(carp.rglob("*")) if p.is_file()}
    assert antes == despues
    assert not list((tmp_path / "salida").glob("organizado_*"))
    assert not (tmp_path / "salida" / "ultimo_manifest.json").exists()
    # visibles en la galería normal antes del análisis…
    items = api.listar({})["items"]
    assert len(items) == 4
    assert all(it["categoria"] is None for it in items)
    # …con miniaturas bajo demanda (solo se decodifica lo que se pide)
    ids_png = [it["id"] for it in items if it["nombre"].endswith(".png")]
    thumbs = api.miniaturas(ids_png, tam=64)
    assert all(v and v.startswith("data:image") for v in thumbs.values())


def test_anadir_carpeta_rechaza_ruta_vacia(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Image.new("RGB", (8, 8)).save(tmp_path / "no_importar.png")
    api = Api(catalogo=tmp_path / "test.db", salida=tmp_path / "salida")
    try:
        for ruta in ("", "   ", None, '""'):
            assert api.anadir_carpeta(ruta)["ok"] is False
        assert api.listar({})["total"] == 0
    finally:
        api.cerrar()


def test_anadir_carpeta_rechaza_ruta_inexistente(tmp_path):
    api = Api(catalogo=tmp_path / "test.db", salida=tmp_path / "salida")
    r = api.anadir_carpeta(str(tmp_path / "no-existe"))
    assert r["ok"] is False and "no existe" in r["mensaje"]


def test_anadir_carpeta_es_idempotente_y_no_resucita_papelera_ni_pisa_anotaciones(tmp_path):
    carp = _originales(tmp_path)
    db = tmp_path / "test.db"
    api = Api(catalogo=db, salida=tmp_path / "salida")
    assert api.anadir_carpeta(str(carp))["ok"]
    esperar(api)
    with Catalog(db) as cat:
        ids = {Path(f["path"]).name: f["id"] for f in cat.list_files()}
        assert len(ids) == 4
        # anotaciones humanas sobre una fila
        fid = ids["foto-0.png"]
        tag = cat.get_or_create_tag("verano", "manual")
        cat.tag_file(fid, tag)
        alb = cat.create_album("Vacaciones")
        cat.add_to_album(alb, fid)
        tema = cat.create_tema("2026")
        cat.add_to_tema(tema, fid)
        cat.set_favorite(fid, True)
        # la papelera es reversible y no se resucita al reañadir
        cat.trash_file(ids["clip.mp4"])
    # misma carpeta otra vez: idempotente, sin duplicar ni tocar nada
    assert api.anadir_carpeta(str(carp))["ok"]
    r = esperar(api)["resultado"]
    assert r["registrados"] == 0 and r["existentes"] == 4
    with Catalog(db) as cat:
        filas = cat.list_files()
        assert len(filas) == 3  # la fila en papelera sigue fuera del listado
        assert {f["id"] for f in filas} == {ids["foto-0.png"], ids["foto-1.png"],
                                            ids["foto-sub.png"]}
        trash = cat.list_trash()
        assert len(trash) == 1 and trash[0]["id"] == ids["clip.mp4"]
        # etiquetas, álbumes, temas y favoritos intactos
        assert cat.get_file(ids["foto-0.png"])["favorite"] == 1
        assert {t["name"] for t in cat.tags_for_file(fid)} == {"verano"}
        assert cat.album_file_ids(alb) == [fid]
        assert cat.tema_file_ids(tema) == [fid]
    # y una tercera vez tampoco duplica
    assert api.anadir_carpeta(str(carp))["ok"]
    r = esperar(api)["resultado"]
    assert r["registrados"] == 0 and r["existentes"] == 4


def test_filas_registradas_se_analizan_despues_sin_saltos_ni_duplicados(tmp_path):
    carp = tmp_path / "solo_fotos"
    carp.mkdir()
    for i in range(3):
        Image.new("RGB", (64, 64), (i * 60, 100, 150)).save(carp / f"f{i}.png")
    db = tmp_path / "test.db"
    api = Api(catalogo=db, salida=tmp_path / "salida")
    assert api.anadir_carpeta(str(carp))["ok"]
    esperar(api)
    with Catalog(db) as cat:
        ids_antes = {f["path"]: f["id"] for f in cat.list_files()}
        assert len(ids_antes) == 3

    # análisis explícito posterior (biblioteca): las filas sin analizar NO se
    # saltan — no tienen fila `analyses` ni estado vigente que las omita.
    cls = FakeCls()
    api2 = Api(catalogo=db, salida=tmp_path / "salida", classifier=cls,
               face_engine=FakeCaras())
    assert api2.analizar_biblioteca(etiquetas="gato,perro", tax="personal",
                                    rostros=False)["ok"]
    r = esperar(api2)["resultado"]
    assert r["procesados"] == 3 and r["omitidos"] == 0 and r["sugeridos"] == 3
    with Catalog(db) as cat:
        assert {f["path"]: f["id"] for f in cat.list_files()} == ids_antes
        n_sug = cat.con.execute(
            "SELECT COUNT(DISTINCT file_id) n FROM library_analysis_suggestions"
        ).fetchone()["n"]
        assert n_sug == 3

    # reanálisis: ahora el estado vigente sí omite (reanudación intacta)
    assert api2.analizar_biblioteca(etiquetas="gato,perro", tax="personal",
                                    rostros=False)["ok"]
    r = esperar(api2)["resultado"]
    assert r["omitidos"] == 3 and r["sugeridos"] == 0

    # indexado posterior sobre la misma carpeta: reutiliza las filas
    # (mismo id por ruta UNIQUE), no las duplica y sí les completa el análisis
    with Catalog(db) as cat:
        pipe = Pipeline(cat, classifier=FakeCls(), face_engine=FakeCaras(),
                        labels=[], margen_minimo=0.1)
        man = pipe.run(carp, workers=1)
    assert man["total"] == 3 and man["errors"] == 0
    with Catalog(db) as cat:
        filas = cat.list_files()
        assert len(filas) == 3
        assert {f["path"]: f["id"] for f in filas} == ids_antes
        assert all(f["hash"] for f in filas)  # indexar sí hashea; registrar no
        assert cat.con.execute("SELECT COUNT(*) n FROM analyses").fetchone()["n"] == 3


def test_extensiones_de_registro_coinciden_con_el_pipeline():
    """Guarda anti-drift: el registro rápido y el pipeline deben aceptar los
    mismos Multimedia (organize importa torch; registrar no puede)."""
    from visionai.core import organize, registrar
    assert registrar.IMAGE_EXTS == organize.IMAGE_EXTS
    assert registrar.VIDEO_EXTS == organize.VIDEO_EXTS
