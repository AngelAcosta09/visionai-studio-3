"""Tests de la API de la GUI web (auditoría dic 2026):

(a) Api.detalle() con vídeo width IS NULL — el backfill usa la 3-tupla de
    _video_dims (ancho, alto, duración) y completa duration con COALESCE
    (nunca pisa un valor real);
(b) exclusión de duplicados «conservar» con respaldo por hash + invalidación
    coherente de cachés al conservar/reevaluar;
(c) MediaServer: conexiones con timeout + PRAGMA busy_timeout y entrega real
    de archivos (200 + Range 206);
(d) miniaturas: executor acotado reutilizado entre lotes y cerrado en cerrar().
"""
from __future__ import annotations

import sqlite3
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web import api as api_mod
from visionai.gui_web import media_server as ms_mod
from visionai.gui_web.api import Api


def _api(tmp_path, db) -> Api:
    return Api(catalogo=str(db), salida=str(tmp_path / "salida"))


def _foto(path: Path, color=(200, 30, 30)) -> None:
    Image.new("RGB", (32, 32), color).save(path)


# --- (a) detalle(): backfill de vídeo con la 3-tupla --------------------------
def test_detalle_backfill_video_3tupla(monkeypatch, tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    vid = tmp_path / "clip.avi"  # .avi: no reproducible -> no levanta MediaServer
    vid.write_bytes(b"AVI falso")
    fid = cat.add_file(str(vid), is_video=True)  # width/height/duration quedan NULL
    cat.close()

    monkeypatch.setattr(api_mod, "_video_dims", lambda p: (1280, 720, 13.5))
    a = _api(tmp_path, db)
    d = a.detalle(fid)
    assert d["ok"]
    assert d["item"]["ancho"] == 1280 and d["item"]["alto"] == 720

    with Catalog(db) as cat2:
        fila = cat2.get_file(fid)
        assert fila["width"] == 1280 and fila["height"] == 720
        assert fila["duration"] == pytest.approx(13.5)  # duración completada
    a.cerrar()


def test_detalle_no_pisa_duración_existente(monkeypatch, tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    vid = tmp_path / "clip.avi"
    vid.write_bytes(b"AVI falso")
    fid = cat.add_file(str(vid), is_video=True, duration=3.0)  # duración real ya existe
    cat.close()

    # el vídeo «medido» trae otra duración: COALESCE debe conservar la real
    monkeypatch.setattr(api_mod, "_video_dims", lambda p: (640, 480, 99.0))
    a = _api(tmp_path, db)
    d = a.detalle(fid)
    assert d["ok"] and d["item"]["ancho"] == 640

    with Catalog(db) as cat2:
        fila = cat2.get_file(fid)
        assert fila["width"] == 640 and fila["height"] == 480
        assert fila["duration"] == pytest.approx(3.0)
    a.cerrar()


def test_detalle_video_ilegible_no_rompe(monkeypatch, tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    vid = tmp_path / "roto.avi"
    vid.write_bytes(b"esto no es un video")
    fid = cat.add_file(str(vid), is_video=True)
    cat.close()

    monkeypatch.setattr(api_mod, "_video_dims", lambda p: (None, None, None))
    a = _api(tmp_path, db)
    d = a.detalle(fid)
    assert d["ok"] and d["item"]["ancho"] is None  # sin dimensiones: no inventa
    with Catalog(db) as cat2:
        assert cat2.get_file(fid)["width"] is None
    a.cerrar()


# --- (b) exclusión «conservar»: file_id + respaldo por hash --------------------
def _grupo(f1, f2, f3, f4):
    """Estado de duplicados en la forma que consume _excluir_conservados."""
    def m(fid, path, h, score):
        return {"file_id": fid, "path": path, "nombre": Path(path).name,
                "score": score, "hash": h}
    return {"fuente": "catalogo",
            "grupos": [{"grupo": 0, "miembros": [m(f1, "uno.jpg", "H1", 0.9),
                                                 m(f2, "dos.jpg", "H2", 0.5),
                                                 m(f3, "tres.jpg", "H3", 0.6),
                                                 m(f4, "cuatro.jpg", "H4", 0.7)]}]}


def test_exclusion_conservados_respaldo_hash(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    f1 = cat.add_file("uno.jpg", hash="H1")
    f2 = cat.add_file("dos.jpg", hash="H2")
    f3 = cat.add_file("tres.jpg", hash="H3")
    f4 = cat.add_file("cuatro.jpg", hash="H4")
    # excepción sobre f1 cuyo hash guardado es el contenido de f2 (el caso
    # real: el usuario conserva «a» y el re-indexado recrea la fila de «b»)
    cat.dup_conservar(f1, "uno.jpg", "H2")
    cat.close()

    a = _api(tmp_path, db)
    a._dups = _grupo(f1, f2, f3, f4)
    d = a.duplicados()
    ids = [m["file_id"] for m in d["grupos"][0]["miembros"]]
    # f1 fuera por file_id; f2 fuera por el respaldo de hash; sobrevive el grupo
    assert ids == [f3, f4]
    assert sum(1 for m in d["grupos"][0]["miembros"] if m["mejor"]) == 1

    # reevaluar la excepción invalida las cachés de excepciones SIN perder el
    # análisis de duplicados vigente (evita tener que reanalizar toda la biblioteca)
    r = a.dups_reevaluar([f1])
    assert r["ok"] and r["n"] == 1
    assert a._keeps is None and a._keeps_hashes is None and a._dups is not None

    d2 = a.duplicados()
    assert {m["file_id"] for m in d2["grupos"][0]["miembros"]} == {f1, f2, f3, f4}

    # conservar vuelve a filtrar en vivo SIN borrar _dups ni pedir reanalizar
    r = a.dups_conservar([f1])
    assert r["ok"]
    assert a._keeps is None and a._keeps_hashes is None and a._dups is not None
    # el hash guardado ahora es el real de la fila de f1 (H1): f2 (H2) vuelve
    d3 = a.duplicados()
    assert {m["file_id"] for m in d3["grupos"][0]["miembros"]} == {f2, f3, f4}
    a.cerrar()


def test_purga_invalida_caches_de_excepciones(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    f1 = cat.add_file("uno.jpg", hash="H1")
    cat.dup_conservar(f1, "uno.jpg", "H1")
    cat.trash_file(f1)
    cat.close()

    a = _api(tmp_path, db)
    assert a._keeps_set() == {f1} and a._keeps_hashes_set() == {"H1"}
    r = a.vaciar_papelera()
    assert r["ok"] and r["n"] == 1
    # las cachés quedan obsoletas y se recargan vacías: un re-indexado del
    # mismo contenido NO queda excluido «por accidente»
    assert a._keeps is None and a._keeps_hashes is None
    assert a._keeps_set() == set() and a._keeps_hashes_set() == set()
    a.cerrar()


# --- (c) MediaServer: timeouts SQLite ------------------------------------------
def test_media_server_conecta_con_timeout_y_busy_timeout(tmp_path, monkeypatch):
    db = tmp_path / "catalog.db"
    Catalog(db).close()  # esquema real (WAL)

    vistos: list = []
    real_connect = sqlite3.connect

    def spy(*args, **kwargs):
        vistos.append(kwargs)
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    con = ms_mod._conectar(db)
    try:
        assert vistos[-1].get("timeout") == ms_mod.TIMEOUT_SQLITE == 15.0
        assert con.execute("PRAGMA busy_timeout").fetchone()[0] == 15000
        assert con.row_factory is sqlite3.Row
    finally:
        con.close()


def test_media_server_sirve_archivo_con_range(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video de prueba sintetico")
    cat.add_file(str(video), is_video=True)  # file_id = 1
    cat.close()

    srv = ms_mod.MediaServer(db)
    url = srv.start()
    try:
        assert url and url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(url + "1", timeout=10) as r:
            cuerpo = r.read()
            assert r.status == 200
            assert r.headers["Content-Type"] == "video/mp4"
            assert r.headers["Accept-Ranges"] == "bytes"
        assert cuerpo == b"video de prueba sintetico"

        req = urllib.request.Request(url + "1", headers={"Range": "bytes=0-9"})
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.status == 206
            assert len(r.read()) == 10
    finally:
        srv.stop()


# --- (d) miniaturas: executor de instancia --------------------------------------
def test_miniaturas_reutiliza_executor_y_cerrar_lo_apaga(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    for i in range(4):
        p = tmp_path / f"f{i}.jpg"
        _foto(p, (i * 40, 10, 10))
        cat.add_file(str(p))
    cat.close()

    a = _api(tmp_path, db)
    ids = [1, 2, 3, 4]
    r1 = a.miniaturas(ids, 64)
    assert len(r1) == 4 and all(v and v.startswith("data:image/jpeg") for v in r1.values())
    ex1 = a._thumbs_ex
    assert ex1 is not None

    r2 = a.miniaturas(ids, 64)
    assert a._thumbs_ex is ex1  # el MISMO executor: no se crea uno por lote
    assert len(r2) == 4

    assert a.cerrar()["ok"]
    assert a._thumbs_ex is None  # cerrado limpiamente con la ventana
    r3 = a.miniaturas(ids, 64)  # seguir funcionando tras cerrar (se recrea)
    assert len(r3) == 4
    a.cerrar()