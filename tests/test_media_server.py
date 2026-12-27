"""Fase 3: servidor local de medios — miniaturas HTTP (/thumb), HEAD, ETag,
caché de filas y límites de ?tam=. Servidor 127.0.0.1 real, sin red externa."""
from __future__ import annotations

import http.client
import io
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image

from visionai.gui_web import media_server as ms
from visionai.gui_web import thumbs


def _catalogo(tmp_path: Path) -> Path:
    """Catálogo mínimo: la tabla `files` con las columnas que lee el handler."""
    ruta = tmp_path / "catalog.db"
    con = sqlite3.connect(ruta)
    con.execute("CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT NOT NULL,"
                " is_video INTEGER NOT NULL DEFAULT 0, in_trash INTEGER NOT NULL DEFAULT 0,"
                " mtime REAL NOT NULL DEFAULT 0, width INTEGER, height INTEGER)")
    con.commit()
    con.close()
    return ruta


def _jpeg(tmp_path: Path, nombre: str = "foto.jpg") -> Path:
    ruta = tmp_path / nombre
    Image.new("RGB", (64, 48), (200, 30, 30)).save(ruta, "JPEG")
    return ruta


@pytest.fixture()
def servidor(tmp_path):
    """Servidor arrancado con una foto (id 1) y un «vídeo» (id 2, misma ruta)."""
    cat = _catalogo(tmp_path)
    foto = _jpeg(tmp_path)
    con = sqlite3.connect(cat)
    con.execute("INSERT INTO files (id, path, is_video, in_trash, mtime)"
                " VALUES (1, ?, 0, 0, 123.5)", (str(foto),))
    con.execute("INSERT INTO files (id, path, is_video, in_trash, mtime)"
                " VALUES (2, ?, 1, 0, 123.5)", (str(foto),))
    con.commit()
    con.close()
    srv = ms.MediaServer(cat, cache_dir=tmp_path / "cache", thumbs_dir=tmp_path / "thumbs")
    srv.start()
    srv.foto = foto
    yield srv
    srv.stop()


def _thumb_url(srv, ruta: str) -> str:
    return srv.url_thumbs.rstrip("/") + ruta


def _media_req(srv, method: str, headers=None):
    """GET/HEAD a /media/<token>/2 (el id 2 del fixture es el «vídeo»)."""
    u = urlparse(srv.url_base)
    con = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    con.request(method, u.path.rstrip("/") + "/2", headers=headers or {})
    r = con.getresponse()
    cuerpo = r.read()
    con.close()
    return r, cuerpo


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_thumb_sirve_jpeg_con_cabeceras(servidor):
    srv = servidor
    estado, cab, cuerpo = _get(_thumb_url(srv, "/1?tam=320"))
    assert estado == 200
    assert cab["Content-Type"] == "image/jpeg"
    assert cab["Cache-Control"] == "public, max-age=86400"
    assert cab["ETag"]
    assert cuerpo[:2] == b"\xff\xd8"  # magia JPEG
    Image.open(io.BytesIO(cuerpo)).verify()  # el JPEG es legible
    # la caché en disco quedó poblada (versión + .jpg)
    assert list((srv.thumbs_dir / thumbs._CACHE_VERSION).glob("*.jpg"))


def test_thumb_respeta_etag_if_none_match(servidor):
    srv = servidor
    _, cab, _ = _get(_thumb_url(srv, "/1?tam=320"))
    estado, _, cuerpo = _get(_thumb_url(srv, "/1?tam=320"), {"If-None-Match": cab["ETag"]})
    assert estado == 304
    assert cuerpo == b""


def test_thumb_acota_el_parametro_tam(servidor):
    srv = servidor
    # fuera de rango por encima -> 1280; por debajo -> 32; basura -> 320
    _, cab, _ = _get(_thumb_url(srv, "/1?tam=99999"))
    assert cab["ETag"].endswith('-1280"')
    _, cab, _ = _get(_thumb_url(srv, "/1?tam=1"))
    assert cab["ETag"].endswith('-32"')
    _, cab, _ = _get(_thumb_url(srv, "/1?tam=abc"))
    assert cab["ETag"].endswith('-320"')


def test_thumb_404_si_el_id_no_existe(servidor):
    srv = servidor
    estado, _, _ = _get(_thumb_url(srv, "/999?tam=320"))
    assert estado == 404


def test_thumb_404_sin_thumbs_dir(tmp_path):
    cat = _catalogo(tmp_path)
    con = sqlite3.connect(cat)
    con.execute("INSERT INTO files (id, path, is_video, in_trash, mtime)"
                " VALUES (1, ?, 0, 0, 0)", (str(_jpeg(tmp_path)),))
    con.commit()
    con.close()
    srv = ms.MediaServer(cat, cache_dir=tmp_path / "cache")  # sin thumbs_dir
    srv.start()
    try:
        estado, _, _ = _get(_thumb_url(srv, "/1?tam=320"))
        assert estado == 404
    finally:
        srv.stop()


def test_head_media_cabeceras_sin_cuerpo(servidor):
    srv = servidor
    r, cuerpo = _media_req(srv, "HEAD")  # id 2 es «vídeo»: pasa el filtro
    assert r.status == 200
    assert cuerpo == b""  # HEAD nunca lleva cuerpo
    assert int(r.getheader("Content-Length")) == srv.foto.stat().st_size


def test_thumb_sirve_en_papelera(servidor):
    """La papelera pide sus miniaturas por HTTP (renderPapelera -> attrsThumb):
    un 404 por in_trash las dejaría en placeholder."""
    srv = servidor
    con = sqlite3.connect(srv.ruta_catalogo)
    con.execute("INSERT INTO files (id, path, is_video, in_trash, mtime)"
                " VALUES (3, ?, 0, 1, 123.5)", (str(srv.foto),))
    con.execute("INSERT INTO files (id, path, is_video, in_trash, mtime)"
                " VALUES (4, ?, 1, 1, 123.5)", (str(srv.foto),))
    con.commit()
    con.close()
    estado, cab, cuerpo = _get(_thumb_url(srv, "/3?tam=320"))
    assert estado == 200
    assert cab["Content-Type"] == "image/jpeg"
    assert cuerpo[:2] == b"\xff\xd8"
    # in_trash sigue filtrando /media: un vídeo en papelera no se reproduce
    u = urlparse(srv.url_base)
    estado, _, _ = _get(f"http://{u.hostname}:{u.port}{u.path}4")
    assert estado == 404


def test_304_no_toca_disco(servidor, monkeypatch):
    """El 304 se decide antes de leer disco: con el ETag vigente,
    thumbs.obtener_bytes no debe llegar a llamarse."""
    srv = servidor
    _, cab, _ = _get(_thumb_url(srv, "/1?tam=320"))  # primera vez: 200
    llamadas = []
    real = thumbs.obtener_bytes

    def spy(*a, **k):
        llamadas.append(a)
        return real(*a, **k)

    monkeypatch.setattr(thumbs, "obtener_bytes", spy)
    estado, _, cuerpo = _get(_thumb_url(srv, "/1?tam=320"),
                             {"If-None-Match": cab["ETag"]})
    assert estado == 304
    assert cuerpo == b""
    assert llamadas == [], "el 304 no debe invocar thumbs.obtener_bytes"


def test_cache_filas_poda_al_superar_umbral():
    """Con TTL 0 todo caduca al instante: al superar el umbral de filas
    vivas, guardar() poda las caducadas (cota de RAM para catálogos
    grandes)."""
    cache = ms._CacheFilas(ttl=0.0)
    for i in range(1, ms._CACHE_FILAS_MAX + 1):
        cache.guardar(i, f"fila{i}")
    assert len(cache._datos) == ms._CACHE_FILAS_MAX  # aún sin podar
    cache.guardar(ms._CACHE_FILAS_MAX + 1, "fila-extra")  # supera el umbral
    assert cache._datos == {}  # todas estaban caducadas -> poda total


def test_get_media_cuerpo_completo(servidor):
    srv = servidor
    r, cuerpo = _media_req(srv, "GET")
    assert r.status == 200
    assert cuerpo == srv.foto.read_bytes()


def test_range_media_206(servidor):
    srv = servidor
    r, cuerpo = _media_req(srv, "GET", {"Range": "bytes=0-9"})
    assert r.status == 206
    assert r.getheader("Content-Range").startswith("bytes 0-9/")
    assert len(cuerpo) == 10


def test_cache_filas_evita_reconsultar(servidor, monkeypatch):
    srv = servidor
    conexiones = {"n": 0}
    real = ms._conectar

    def contar(ruta):
        conexiones["n"] += 1
        return real(ruta)

    monkeypatch.setattr(ms, "_conectar", contar)
    _get(_thumb_url(srv, "/1?tam=320"))
    despues = conexiones["n"]
    assert despues >= 1  # la primera petición sí abrió SQLite
    _get(_thumb_url(srv, "/1?tam=320"))  # mismo fid: la caché sirve la fila
    assert conexiones["n"] == despues, "la segunda petición reabrió SQLite"


def test_stop_limpia_la_cache(servidor):
    srv = servidor
    _get(_thumb_url(srv, "/1?tam=320"))
    cache = srv._srv.cache_filas
    assert cache.obtener(1) is not None
    srv.stop()
    assert cache.obtener(1) is None


def test_url_thumbs_formato(servidor):
    srv = servidor
    assert srv.url_thumbs.endswith(f"/thumb/{srv._srv.token}/")


def test_data_uri_sigue_funcionando(tmp_path):
    """Regresión del envoltorio: data_uri delega en obtener_bytes."""
    uri = thumbs.data_uri(_jpeg(tmp_path), 1, 1.0, 64, tmp_path / "th")
    assert uri and uri.startswith("data:image/jpeg;base64,")
