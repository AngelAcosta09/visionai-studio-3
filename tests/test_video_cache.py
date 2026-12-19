"""Cobertura del caché de transcodificación (Fase 11) con aislamientos reales.

Cubre, sin tocar nunca el catálogo del usuario:
- sondas de códec cacheadas por versión (ruta, mtime, tamaño) y veredicto web;
- nombres del caché, reutilización e invalidación al cambiar el original;
- publicación atómica (.part → rename), errores visibles y parciales limpios;
- deduplicado (un proceso ffmpeg por fid), detección de stall y limpieza;
- LRU acotado;
- la ruta /media/<token>/<fid>/c del servidor loopback (404 antes de
  transcodificar, 200/206 después, token/papelera/no-vídeo rechazados);
- el cableado Api.video_src / video_preparar / video_estado_transcod,
  incluido forzar_cache que se salta el veredicto de ffprobe.

Las pruebas de conversión REAL usan el ffmpeg del host y se saltan si no
está; generan fuentes sintéticas diminutas (testsrc + sine) en tmp_path.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from visionai.core.catalog import Catalog
from visionai.gui_web import video_cache
from visionai.gui_web.media_server import MediaServer
from visionai.gui_web.api import Api


def code(url, headers=None):
    try:
        with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers or {}), timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _esperar_estado(cv, fid, timeout=120):
    """Espera (estado listo|error) de una transcodificación; falla si no llega."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        est = cv.estado(fid)
        if est["estado"] in ("listo", "error"):
            return est
        time.sleep(0.15)
    pytest.fail(f"la transcodificación del fid {fid} no terminó en {timeout} s")


# --- sondas y veredictos ------------------------------------------------------

def test_sonda_cached_by_version_and_web_verdict(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    src = tmp_path / "v.avi"
    src.write_bytes(b"1234")
    cv = video_cache.CacheVideos(d, ffmpeg="ff-falsa", ffprobe="probe-falsa")

    class _R:
        returncode = 0
        stdout = json.dumps({
            "streams": [
                {"codec_type": "video", "codec_name": "hevc",
                 "width": 64, "height": 64, "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "aac"}],
            "format": {"duration": "2.5"}})

    llamadas = []
    monkeypatch.setattr(video_cache.subprocess, "run",
                        lambda cmd, **kw: (llamadas.append(cmd), _R())[1])
    info = cv.sondar(src)
    assert info["video"] == "hevc" and info["audio"] == "aac"
    assert info["duracion_ms"] == 2500
    assert cv.sondar(src) == info
    assert len(llamadas) == 1, "la segunda sonda debe venir de la caché"
    src.write_bytes(b"12345")  # cambió el tamaño → clave nueva → se re-sondea
    cv.sondar(src)
    assert len(llamadas) == 2
    assert cv.es_nativo_web(info) is False          # hevc no lo decodifica el navegador
    assert cv.es_nativo_web({"video": "h264", "audio": "aac"}) is True
    assert cv.es_nativo_web(None) is False


def test_puede_reproducir_decide_por_codecs_contenedor_y_ffmpeg(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    mp4, avi = tmp_path / "a.mp4", tmp_path / "a.avi"
    for p in (mp4, avi):
        p.write_bytes(b"x")
    sin_ff = video_cache.CacheVideos(d, ffmpeg=None, ffprobe=None, sondear=False)
    con_ff = video_cache.CacheVideos(d, ffmpeg="ff", ffprobe=None, sondear=False)

    monkeypatch.setattr(sin_ff, "sondar", lambda r: None)
    assert sin_ff.puede_reproducir(mp4) is False        # sin info ni ffmpeg
    monkeypatch.setattr(sin_ff, "sondar",
                        lambda r: {"video": "hevc", "audio": "aac"})
    assert sin_ff.puede_reproducir(mp4) is False        # códec no nativo, sin ffmpeg
    monkeypatch.setattr(sin_ff, "sondar",
                        lambda r: {"video": "h264", "audio": "aac"})
    assert sin_ff.puede_reproducir(mp4) is True         # nativo en contenedor web
    assert sin_ff.puede_reproducir(avi) is False        # .avi no es contenedor web
    assert con_ff.puede_reproducir(mp4) is True         # con ffmpeg siempre hay camino
    monkeypatch.setattr(con_ff, "sondar",
                        lambda r: {"video": "hevc", "audio": "aac"})
    assert con_ff.puede_reproducir(mp4) is True         # transcodificable


def test_parse_out_time():
    assert video_cache._parse_out_time("0:00:01.500000") == 1500.0
    assert video_cache._parse_out_time("0:01:00.000000") == 60000.0
    assert video_cache._parse_out_time("basura") is None


# --- nombres, reutilización, invalidación, LRU, limpiar -----------------------

def test_cache_names_existente_and_limpiar(tmp_path):
    d = tmp_path / "cache"
    d.mkdir()
    cv = video_cache.CacheVideos(d, ffmpeg=None, ffprobe=None, sondear=False)
    viejo = d / "v1_10_20.mp4"
    nuevo = d / "v2_30_40.mp4"
    part = d / "v3_50_60.mp4.part"
    viejo.write_bytes(b"aaa")
    nuevo.write_bytes(b"bbbbb")
    part.write_bytes(b"c")
    assert cv._nombre(1, 0x10, 0x20) == "v1_10_20.mp4"
    assert cv.existente(1, 0x10, 0x20) == viejo
    assert cv.existente(1, 0x11, 0x20) is None          # otra versión → miss
    assert cv.tamaño_total() == 8                      # solo v*_*.mp4
    liberados, borrados = cv.limpiar()
    assert (liberados, borrados) == (9, 3)             # mp4 + .part
    assert not list(d.iterdir())


def test_evict_lru_removes_oldest_first(tmp_path):
    d = tmp_path / "cache"
    d.mkdir()
    cv = video_cache.CacheVideos(d, ffmpeg=None, ffprobe=None, sondear=False,
                                 presupuesto_bytes=12)
    ps = {}
    for i, (fid, tam) in enumerate([(1, 6), (2, 6), (3, 6)]):
        p = d / f"v{fid}_aa_{tam:02x}.mp4"
        p.write_bytes(b"x" * tam)
        at = 1_000_000 + i * 100
        os.utime(p, (at, at))                          # orden determinista por atime
        ps[fid] = p
    cv._evict_lru()
    assert not ps[1].exists(), "el más antiguo se borra primero"
    assert ps[2].exists() and ps[3].exists()
    assert cv.tamaño_total() == 12


def test_iniciar_errors_without_ffmpeg_or_missing_file(tmp_path):
    d = tmp_path / "cache"
    src = tmp_path / "v.mov"
    src.write_bytes(b"x")
    sin_ff = video_cache.CacheVideos(d, ffmpeg=None, ffprobe=None, sondear=False)
    est = sin_ff.iniciar(1, src, 1, 2)
    assert est["estado"] == "error" and "ffmpeg" in est["mensaje"]
    assert sin_ff.estado(1)["estado"] == "desconocido"  # no se registró hijo
    con_ff = video_cache.CacheVideos(d, ffmpeg="ff", ffprobe=None, sondear=False)
    est = con_ff.iniciar(2, tmp_path / "no_existe.mov", 1, 2)
    assert est["estado"] == "error" and "ya no existe" in est["mensaje"]


# --- trabajador: deduplicado, stall y error (ffmpeg falso inyectado) ----------

def test_dedup_stall_kills_hung_ffmpeg(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    src = tmp_path / "v.mov"
    src.write_bytes(b"x" * 10)
    cv = video_cache.CacheVideos(d, ffmpeg="ff-falsa", ffprobe=None, sondear=False)
    ev = threading.Event()

    class _Stdout:
        def __iter__(self):
            ev.wait()            # sin salida nunca: simula un ffmpeg colgado
            return iter(())

    class _Proc:
        def __init__(self):
            self.stdout = _Stdout()
            self.killed = False

        def poll(self):
            return None          # sigue «vivo»

        def wait(self):
            ev.wait()
            return 0

        def kill(self):
            self.killed = True
            ev.set()

    proc = _Proc()
    popen_calls = []
    monkeypatch.setattr(video_cache.subprocess, "Popen",
                        lambda *a, **k: (popen_calls.append(a), proc)[1])
    monkeypatch.setattr(video_cache, "_STALL_S", 2)

    r1 = cv.iniciar(7, src, 111, 222)
    assert r1["estado"] == "trabajando"
    deadline = time.time() + 5
    while not popen_calls and time.time() < deadline:
        time.sleep(0.05)          # el trabajador arranca en su propio hilo
    r2 = cv.iniciar(7, src, 111, 222)               # deduplicado: mismo trabajador
    assert r2["estado"] == "trabajando"
    assert len(popen_calls) == 1, "no debe arrancarse un segundo ffmpeg"
    est = _esperar_estado(cv, 7, timeout=15)
    assert est["estado"] == "error"
    assert "detuvo" in est["mensaje"] or "dejó de producir" in est["mensaje"]
    assert proc.killed, "el ffmpeg colgado debe ser terminado"
    assert not list(d.glob("*.part")), "el parcial del proceso muerto se limpia"


def test_ffmpeg_error_reports_text_and_cleans_up(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    src = tmp_path / "v.mov"
    src.write_bytes(b"x")
    cv = video_cache.CacheVideos(d, ffmpeg="ff-falsa", ffprobe=None, sondear=False)

    class _Stdout:
        def __iter__(self):
            return iter(["Error while decoding: codec roto\n"])

    class _Proc:
        stdout = _Stdout()

        def poll(self):
            return 1

        def wait(self):
            return 1

        def kill(self):
            pass

    monkeypatch.setattr(video_cache.subprocess, "Popen",
                        lambda *a, **k: _Proc())
    cv.iniciar(9, src, 1, 2)
    est = _esperar_estado(cv, 9, timeout=15)
    assert est["estado"] == "error"
    assert "codec roto" in est["mensaje"]
    assert not list(d.glob("v9_*")), "un fallo no publica nada ni deja parciales"


def test_atomic_publish_and_old_version_cleanup(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    src = tmp_path / "v.mov"
    src.write_bytes(b"x")
    cv = video_cache.CacheVideos(d, ffmpeg="ff-falsa", ffprobe=None, sondear=False)

    class _Stdout:
        def __iter__(self):
            return iter(["out_time=00:00:01.000000\n", "progress=continue\n"])

    class _Proc:
        def __init__(self):
            self.stdout = _Stdout()

        def poll(self):
            return 0

        def wait(self):
            return 0

        def kill(self):
            pass

    def fake_popen(cmd, *a, **k):
        # el ffmpeg falso «convierte» creando el .part con contenido
        Path(cmd[-1]).write_bytes(b"MP4-FALSO")
        return _Proc()

    monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
    cv.iniciar(3, src, 5, 6)
    est = _esperar_estado(cv, 3, timeout=15)
    assert est["estado"] == "listo" and est["progreso"] == 100
    final = d / cv._nombre(3, 5, 6)
    assert final.is_file() and final.read_bytes() == b"MP4-FALSO"
    assert not list(d.glob("*.part")), "el .part se publica con rename, no se queda"
    # una versión vieja del mismo fid se limpia al publicar la nueva
    vieja = d / "v3_aaa_bbb.mp4"
    vieja.write_bytes(b"vieja")
    cv.iniciar(3, src, 0xdeadbeef, 0xc0ffee)
    est = _esperar_estado(cv, 3, timeout=15)
    assert est["estado"] == "listo"
    assert not vieja.exists(), "_limpiar_viejos borra versiones anteriores"
    assert not final.exists(), "la versión anterior (5,6) también se purga"
    assert (d / cv._nombre(3, 0xdeadbeef, 0xc0ffee)).is_file()


# --- servidor loopback: ruta /c -----------------------------------------------

def test_c_route_serves_only_current_cache(tmp_path):
    db = tmp_path / "catalog.db"
    video, photo, trash = (tmp_path / n for n in ("v.mp4", "p.jpg", "t.mp4"))
    for p in (video, photo, trash):
        p.write_bytes(b"0123456789")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
        p = cat.add_file(str(photo), is_video=False)
        t = cat.add_file(str(trash), is_video=True)
        cat.trash_file(t)
    cache = tmp_path / "cache"
    cache.mkdir()
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        assert code(base + f"{v}/c")[0] == 404        # todavía no se transcodificó
        (cache / f"v{v}_aa_bb.mp4").write_bytes(b"TRANS")
        assert code(base + f"{v}/c") == (200, b"TRANS")
        assert code(base + f"{v}/c", {"Range": "bytes=1-2"}) == (206, b"RA")
        assert code(base.replace("/media/", "/media/malo/") + f"{v}/c")[0] == 404
        assert code(base + f"{t}/c")[0] == 404        # en papelera
        assert code(base + f"{p}/c")[0] == 404        # no es vídeo
        assert code(base + f"{v}") == (200, b"0123456789")  # el original sigue sirviéndose
    finally:
        srv.stop()
    srv2 = MediaServer(db)                            # sin cache_dir → /c nunca
    base2 = srv2.start()
    try:
        assert code(base2 + f"{v}/c")[0] == 404
    finally:
        srv2.stop()


def test_api_video_src_preparar_estado_and_forzar_cache(tmp_path, monkeypatch):
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fixture")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True, width=320, height=240)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        st = video.stat()
        hevc = {"video": "hevc", "audio": "aac", "w": 64, "h": 64,
                "pix": "yuv420p", "duracion_ms": 1000}
        h264 = {"video": "h264", "audio": "aac", "w": 64, "h": 64,
                "pix": "yuv420p", "duracion_ms": 1000}
        monkeypatch.setattr(api._vcache, "sondar", lambda r: hevc)
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")

        r = api.video_src(v)
        assert r["ok"] is False and r["transcodificar"] is True
        monkeypatch.setattr(api._vcache, "iniciar",
                            lambda fid, ruta, m, t: {"estado": "trabajando",
                                                     "progreso": 0, "mensaje": ""})
        r = api.video_preparar(v)
        assert r["ok"] and r["estado"] == "trabajando"
        monkeypatch.setattr(api._vcache, "estado",
                            lambda fid: {"estado": "listo", "progreso": 100,
                                         "mensaje": ""})
        r = api.video_estado_transcod(v)
        assert r["ok"] and r["estado"] == "listo"

        # caché publicada → /c sirve el transcodificado
        cache = api._vcache.dir
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"v{v}_{int(st.st_mtime):x}_{int(st.st_size):x}.mp4").write_bytes(b"TRANS")
        r = api.video_src(v)
        assert r["ok"] and r["modo"] == "transcodificado"
        assert r["src"].endswith(f"/{v}/c")
        assert code(r["src"]) == (200, b"TRANS")
        # forzar_cache se salta el veredicto nativo de ffprobe
        monkeypatch.setattr(api._vcache, "sondar", lambda r: h264)
        r = api.video_src(v)
        assert r["ok"] and r["modo"] == "nativo" and not r["src"].endswith("/c")
        assert code(r["src"]) == (200, b"fixture")    # el original se sirve tal cual
        r = api.video_src(v, forzar_cache=True)
        assert r["ok"] and r["modo"] == "transcodificado"
        assert r["src"].endswith(f"/{v}/c")
        assert code(r["src"]) == (200, b"TRANS")
        # sin caché, forzar_cache no la inventa: señala transcodificar
        for p in cache.glob("v*.mp4"):
            p.unlink()
        r = api.video_src(v, forzar_cache=True)
        assert r["ok"] is False and r["transcodificar"] is True
        # limpiar el caché desde la API
        (cache / f"v{v}_ff_ff.mp4").write_bytes(b"xyz")
        r = api.video_limpiar_cache()
        assert r["ok"] and r["borrados"] == 1 and r["liberado_bytes"] == 3
    finally:
        api.cerrar()


# --- conversión REAL con el ffmpeg del host ------------------------------------

@pytest.mark.skipif(video_cache.encontrar_ffmpeg() is None,
                    reason="ffmpeg no instalado en este equipo")
def test_real_transcode_to_h264_reuse_and_invalidation(tmp_path):
    ff = video_cache.encontrar_ffmpeg()
    cache = tmp_path / "cache"
    # Fuente sintética diminuta con códec que el navegador NO decodifica
    # (mpeg4 + pcm): el camino real es ffmpeg → MP4 H.264/AAC.
    src = tmp_path / "fuente.avi"
    gen = subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "testsrc=size=128x128:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-t", "1", "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(src)],
        capture_output=True)
    if gen.returncode != 0:
        pytest.skip(f"ffmpeg no pudo generar la fuente: {gen.stderr[-200:]}")
    cv = video_cache.CacheVideos(cache)               # ffmpeg/ffprobe reales
    st = src.stat()
    antes = hashlib.sha256(src.read_bytes()).hexdigest()
    info = cv.sondar(src)
    assert info and not cv.es_nativo_web(info)
    r = cv.iniciar(5, src, st.st_mtime, st.st_size)
    assert r["estado"] in ("trabajando", "listo")
    est = _esperar_estado(cv, 5, timeout=120)
    assert est["estado"] == "listo", est["mensaje"]
    final = cv.existente(5, st.st_mtime, st.st_size)
    assert final is not None and final.name.startswith("v5_")
    info2 = cv.sondar(final)
    assert info2["video"] == "h264" and info2["audio"] == "aac"
    assert cv.es_nativo_web(info2)
    # el original NO se toca
    assert hashlib.sha256(src.read_bytes()).hexdigest() == antes
    st_after = src.stat()
    assert st_after.st_size == st.st_size and st_after.st_mtime_ns == st.st_mtime_ns
    assert not list(cache.glob("*.part"))
    # reutilización: misma versión → listo inmediato, sin hilo nuevo
    r2 = cv.iniciar(5, src, st.st_mtime, st.st_size)
    assert r2["estado"] == "listo" and r2["progreso"] == 100
    assert cv._hijos[5]["thread"] is None
    # invalidación: el archivo cambia → clave nueva; la versión vieja se purga
    src.write_bytes(src.read_bytes() + b"\x00\x00")
    st3 = src.stat()
    assert cv.existente(5, st3.st_mtime, st3.st_size) is None
    cv.iniciar(5, src, st3.st_mtime, st3.st_size)
    est = _esperar_estado(cv, 5, timeout=120)
    assert est["estado"] == "listo", est["mensaje"]
    assert len(list(cache.glob("v5_*.mp4"))) == 1
    assert cv.existente(5, st3.st_mtime, st3.st_size) is not None