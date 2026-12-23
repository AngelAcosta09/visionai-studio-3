"""Cobertura del caché de transcodificación (Fase 11) con aislamientos reales.

Cubre, sin tocar nunca el catálogo del usuario:
- sondas de códec cacheadas por versión (ruta, mtime, tamaño) y veredicto web;
- identidad canónica del caché: clave por fuente resuelta + stat de alta
  resolución (dos catálogos con el mismo fid no colisionan; una versión vieja
  no se reutiliza ni se sirve, ni siquiera dentro del mismo segundo);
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
    assert sin_ff.puede_reproducir(mp4) is True         # sin veredicto: hay intento nativo
    monkeypatch.setattr(sin_ff, "sondar",
                        lambda r: {"video": "hevc", "audio": "aac"})
    assert sin_ff.puede_reproducir(mp4) is True         # intento nativo posible (aunque falle → respaldo honesto)
    monkeypatch.setattr(sin_ff, "sondar",
                        lambda r: {"video": "hevc", "audio": "dts"})
    assert sin_ff.puede_reproducir(mp4) is False        # audio incompatible: no hay intento ni ffmpeg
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
    src = tmp_path / "v.mov"
    src.write_bytes(b"contenido")
    st = src.stat()
    cv = video_cache.CacheVideos(d, ffmpeg=None, ffprobe=None, sondear=False)
    ka = video_cache.clave_original(src, st)
    assert video_cache.nombre_cache(1, ka) == f"v1_{ka}.mp4"
    (d / video_cache.nombre_cache(1, ka)).write_bytes(b"aaa")
    (d / "v2_30_40.mp4").write_bytes(b"bbbbb")   # formato heredado: no resuelve
    (d / "v3_50_60.mp4.part").write_bytes(b"c")
    assert cv.existente(1, st.st_mtime, st.st_size, ruta=src) is not None
    assert cv.existente(1, st.st_mtime, st.st_size) is None        # sin fuente: None
    otro = tmp_path / "otro.mov"
    otro.write_bytes(b"contenido")
    os.utime(otro, ns=(st.st_atime_ns, st.st_mtime_ns))  # misma versión, otra fuente
    assert cv.existente(1, st.st_mtime, st.st_size, ruta=otro) is None, (
        "la clave debe distinguir la fuente, no solo el stat")
    assert cv.existente(1, st.st_mtime + 1, st.st_size, ruta=src) is None  # versión vieja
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


def test_presupuesto_insuficiente_no_anuncia_listo(tmp_path, monkeypatch):
    """Falso «Listo» al superar el presupuesto (regresión delegada): si el
    LRU borra la entrada recién publicada porque no cabe, el estado NO puede
    ser «listo» — el visor pediría /c, recibiría 404 y transcodificaría en
    bucle. Debe ser un error que explique el motivo. Con presupuesto
    suficiente (o cuando solo ceden las entradas viejas), sí «listo»."""
    src = tmp_path / "v.mov"
    src.write_bytes(b"x")
    st = src.stat()
    contenido = {"actual": b"MP4-" + b"y" * 200}   # ~204 bytes publicados
    _fake_ffmpeg(monkeypatch, contenido)

    # presupuesto menor que el archivo: la entrada se publica y el LRU la
    # borra de inmediato → error explicativo, nada de «listo»
    cv = video_cache.CacheVideos(tmp_path / "cache1", ffmpeg="ff-falsa",
                                 ffprobe=None, presupuesto_bytes=10,
                                 sondear=False)
    est = cv.iniciar(1, src, st.st_mtime, st.st_size)
    est = _esperar_estado(cv, 1, timeout=15)
    assert est["estado"] == "error", (
        f"estado {est['estado']!r} con presupuesto insuficiente: el visor "
        "transcodificaría en bucle contra una entrada que el LRU borró")
    assert "presupuesto" in est["mensaje"].lower(), est["mensaje"]
    assert cv.existente(1, st.st_mtime, st.st_size, ruta=src) is None
    assert not list((tmp_path / "cache1").glob("v1_*.mp4"))

    # control positivo: presupuesto suficiente → «listo» y entrada disponible
    cv2 = video_cache.CacheVideos(tmp_path / "cache2", ffmpeg="ff-falsa",
                                  ffprobe=None, presupuesto_bytes=10_000,
                                  sondear=False)
    est = cv2.iniciar(1, src, st.st_mtime, st.st_size)
    est = _esperar_estado(cv2, 1, timeout=15)
    assert est["estado"] == "listo", est["mensaje"]
    assert cv2.existente(1, st.st_mtime, st.st_size, ruta=src) is not None

    # el presupuesto cabe la entrada nueva pero no las viejas: solo ceden
    # las viejas y la vigente se anuncia «listo»
    d3 = tmp_path / "cache3"
    d3.mkdir()
    viejo = d3 / "v9_aa_01.mp4"
    viejo.write_bytes(b"z" * 500)
    at = 1_600_000_000
    os.utime(viejo, (at, at))                    # atime viejo, determinista
    cv3 = video_cache.CacheVideos(d3, ffmpeg="ff-falsa", ffprobe=None,
                                  presupuesto_bytes=600, sondear=False)
    est = cv3.iniciar(1, src, st.st_mtime, st.st_size)
    est = _esperar_estado(cv3, 1, timeout=15)
    assert est["estado"] == "listo", est["mensaje"]
    assert not viejo.exists(), "las entradas viejas ceden espacio"
    assert cv3.existente(1, st.st_mtime, st.st_size, ruta=src) is not None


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

    def fake_popen(cmd, *a, **k):
        if "-encoders" in cmd:
            # el sondeo de encoders (Fase 4.2) no es una transcodificación:
            # falla y el worker usa libx264 sin registrarse en popen_calls
            raise RuntimeError("sondeo desactivado en el test")
        popen_calls.append(cmd)
        return proc

    monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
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
        if "-encoders" in cmd:
            # sondeo de encoders (Fase 4.2): no es transcodificación
            raise RuntimeError("sondeo desactivado en el test")
        # el ffmpeg falso «convierte» creando el .part con contenido
        Path(cmd[-1]).write_bytes(b"MP4-FALSO")
        return _Proc()

    monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
    st1 = src.stat()
    cv.iniciar(3, src, st1.st_mtime, st1.st_size)
    est = _esperar_estado(cv, 3, timeout=15)
    assert est["estado"] == "listo" and est["progreso"] == 100
    final = d / video_cache.nombre_cache(3, video_cache.clave_original(src, st1))
    assert final.is_file() and final.read_bytes() == b"MP4-FALSO"
    assert not list(d.glob("*.part")), "el .part se publica con rename, no se queda"
    # una versión vieja del mismo fid se limpia al publicar la nueva
    vieja = d / "v3_aaa_bbb.mp4"
    vieja.write_bytes(b"vieja")
    src.write_bytes(b"yy")                       # versión nueva (otro tamaño)
    st2 = src.stat()
    cv.iniciar(3, src, st2.st_mtime, st2.st_size)
    est = _esperar_estado(cv, 3, timeout=15)
    assert est["estado"] == "listo"
    assert not vieja.exists(), "_limpiar_viejos borra versiones anteriores"
    assert not final.exists(), "la versión anterior también se purga"
    assert (d / video_cache.nombre_cache(3, video_cache.clave_original(src, st2))).is_file()


# --- fallo de publicación (os.replace → OSError en Windows) -------------------

def test_fallo_de_publicacion_no_deja_trabajando_perpetuo(tmp_path, monkeypatch):
    """os.replace puede lanzar OSError (destino bloqueado, antivirus): el hilo
    no puede morir dejando el fid «trabajando» para siempre. Al fallar la
    publicación: se conserva la entrada final anterior si existe, se limpia
    solo el parcial propio y el fid queda reintentable."""
    d = tmp_path / "cache"
    src = tmp_path / "v.mov"
    src.write_bytes(b"x")
    cv = video_cache.CacheVideos(d, ffmpeg="ff-falsa", ffprobe=None, sondear=False)

    class _Stdout:
        def __iter__(self):
            return iter(["progress=continue\n"])

    class _Proc:
        stdout = _Stdout()

        def poll(self):
            return 0

        def wait(self):
            return 0

        def kill(self):
            pass

    def fake_popen(cmd, *a, **k):
        if "-encoders" in cmd:
            # sondeo de encoders (Fase 4.2): no es transcodificación
            raise RuntimeError("sondeo desactivado en el test")
        Path(cmd[-1]).write_bytes(b"MP4-FALSO")
        return _Proc()

    monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
    # una entrada final anterior del mismo fid debe sobrevivir al fallo
    d.mkdir(parents=True, exist_ok=True)
    viejo = d / "v3_aaa_bbb.mp4"
    viejo.write_bytes(b"VIEJO")

    real_replace = os.replace

    def replace_roto(origen, destino, *a, **kw):
        if str(destino).startswith(str(d)):
            raise PermissionError(13, "Access is denied (inyectado)", str(destino))
        return real_replace(origen, destino, *a, **kw)

    monkeypatch.setattr(video_cache.os, "replace", replace_roto)
    est = cv.iniciar(3, src, 5, 6)
    assert est["estado"] == "trabajando"
    est = _esperar_estado(cv, 3, timeout=15)
    assert est["estado"] == "error", (
        f"el fallo de publicación dejó el estado {est['estado']!r}: el fid "
        "quedaría «trabajando» para siempre y bloquearía reintentos")
    assert "publicar" in est["mensaje"]
    assert viejo.is_file(), "la entrada final anterior debe conservarse"
    assert not list(d.glob("*.part")), "solo se limpia el parcial propio"
    # reintento: restaurada la publicación, un trabajador nuevo termina «listo»
    monkeypatch.setattr(video_cache.os, "replace", real_replace)
    est = cv.iniciar(3, src, 5, 6)
    assert est["estado"] in ("trabajando", "listo")
    est = _esperar_estado(cv, 3, timeout=15)
    assert est["estado"] == "listo", est["mensaje"]
    final = d / video_cache.nombre_cache(3, video_cache.clave_original(src, src.stat()))
    assert final.is_file() and final.read_bytes() == b"MP4-FALSO"
    assert not list(d.glob("*.part"))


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
    st = video.stat()
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        assert code(base + f"{v}/c")[0] == 404        # todavía no se transcodificó
        # el nombre del caché deriva de la clave canónica de la versión vigente
        (cache / video_cache.nombre_cache(
            v, video_cache.clave_original(video, st))).write_bytes(b"TRANS")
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
        arrancadas = []
        monkeypatch.setattr(api._vcache, "iniciar",
                            lambda fid, ruta, m, t: (
                                arrancadas.append(fid),
                                {"estado": "trabajando", "progreso": 0,
                                 "mensaje": ""})[1])

        # HEVC en contenedor web con audio apto: primero se INTENTA el
        # original (modo probar_nativo) — no se transcodifica de entrada ni
        # se anuncia un fallo que el navegador quizá no tenga
        r = api.video_src(v)
        assert r["ok"] is True and r["modo"] == "probar_nativo"
        assert not r["src"].endswith("/c"), "el intento sirve el original, no el caché"
        assert code(r["src"]) == (200, b"fixture")
        assert arrancadas == [], "el intento nativo no arranca transcodificación"
        r = api.video_preparar(v)
        assert r["ok"] and r["estado"] == "trabajando"
        monkeypatch.setattr(api._vcache, "estado",
                            lambda fid: {"estado": "listo", "progreso": 100,
                                         "mensaje": ""})
        r = api.video_estado_transcod(v)
        assert r["ok"] and r["estado"] == "listo"

        # caché publicada → /c sirve el transcodificado (nombre canónico)
        cache = api._vcache.dir
        cache.mkdir(parents=True, exist_ok=True)
        (cache / video_cache.nombre_cache(
            v, video_cache.clave_original(video, st))).write_bytes(b"TRANS")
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
        # sin caché, forzar_cache no la inventa: señala transcodificar.
        # forzar_cache NUNCA reofrece el original: el navegador ya falló
        # decodificándolo y reintentarlo sería un bucle
        for p in cache.glob("v*.mp4"):
            p.unlink()
        r = api.video_src(v, forzar_cache=True)
        assert r["ok"] is False and r["transcodificar"] is True
        assert "src" not in r and r.get("modo") != "probar_nativo", (
            f"forzar_cache reofreció el original: {r}")
        # limpiar el caché desde la API
        (cache / f"v{v}_ff_ff.mp4").write_bytes(b"xyz")
        r = api.video_limpiar_cache()
        assert r["ok"] and r["borrados"] == 1 and r["liberado_bytes"] == 3
    finally:
        api.cerrar()


# --- intento nativo primero (dic 2026): probar el original antes de transcodificar
#     Medido en este equipo: WebView2 decodifica HEVC nativamente pese a
#     canPlayType vacío; la conversión completa (~12 s hasta el primer
#     fotograma) era innecesaria. El respaldo transcodificador queda intacto
#     para máquinas sin decodificador HEVC (el navegador vota con error 3/4).

def test_intentable_nativo_veredictos(tmp_path):
    """Compuerta del intento: contenedor web + audio apto + (sin veredicto
    de códec o códec con decodificador posible según la máquina). No es una
    garantía —el oráculo es el navegador—; solo evita intentos absurdos."""
    cv = video_cache.CacheVideos(tmp_path / "c", ffmpeg=None, ffprobe=None,
                                 sondear=False)
    hevc_aac = {"video": "hevc", "audio": "aac"}
    assert cv.intentable_nativo(hevc_aac, ".mp4") is True
    assert cv.intentable_nativo(hevc_aac, ".mov") is True
    assert cv.intentable_nativo({"video": "hevc", "audio": None}, ".mp4") is True  # mudo
    assert cv.intentable_nativo(None, ".mp4") is True      # sin sonda: se intenta
    assert cv.intentable_nativo(None, ".webm") is True
    # contenedores no web conservan la ruta de transcodificación
    assert cv.intentable_nativo(hevc_aac, ".avi") is False
    assert cv.intentable_nativo(None, ".avi") is False
    # audio conocido incompatible: sin intento (el navegador fallaría por audio)
    assert cv.intentable_nativo({"video": "hevc", "audio": "dts"}, ".mp4") is False
    # códecs con veredicto seguro van por su propia ruta (nativo o transcodificar)
    assert cv.intentable_nativo({"video": "h264", "audio": "aac"}, ".mp4") is False
    assert cv.intentable_nativo({"video": "prores", "audio": "aac"}, ".mov") is False


def test_video_src_hevc_prefiere_caché_vigente_sobre_el_intento(tmp_path, monkeypatch):
    """Con transcodificación vigente ya publicada se sirve (camino conocido,
    arranque caliente medido) en vez de reintentar el original: el intento
    solo aplica cuando no hay nada mejor."""
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fixture")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        st = video.stat()
        monkeypatch.setattr(api._vcache, "sondar",
                            lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")
        cache = api._vcache.dir
        cache.mkdir(parents=True, exist_ok=True)
        (cache / video_cache.nombre_cache(
            v, video_cache.clave_original(video, st))).write_bytes(b"TRANS")
        r = api.video_src(v)
        assert r["ok"] and r["modo"] == "transcodificado"
        assert r["src"].endswith(f"/{v}/c")
        assert code(r["src"]) == (200, b"TRANS")
    finally:
        api.cerrar()


def test_video_src_hevc_sin_ffmpeg_ofrece_intento_nativo(tmp_path, monkeypatch):
    """Sin ffmpeg no hay transcodificación posible, pero tampoco un fallo
    anticipado: el intento nativo también se hace. Si el navegador decodifica
    HEVC, se reproduce sin ffmpeg; si falla, video_preparar despacha el error
    honesto (prueba Node del flujo)."""
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fixture")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        monkeypatch.setattr(api._vcache, "sondar",
                            lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(api._vcache, "ffmpeg", None)
        r = api.video_src(v)
        assert r["ok"] is True and r["modo"] == "probar_nativo"
        assert code(r["src"]) == (200, b"fixture")
    finally:
        api.cerrar()


def test_video_src_sin_sonda_intenta_en_contenedor_web_y_no_fuera(tmp_path, monkeypatch):
    """Sin veredicto de códec (ffprobe ausente o sonda fallida) el navegador
    es el único oráculo: en contenedor web se intenta el original; en
    contenedor no web (.avi) se conserva la ruta de transcodificación."""
    db = tmp_path / "catalog.db"
    mp4, avi = tmp_path / "v.mp4", tmp_path / "v.avi"
    mp4.write_bytes(b"MP4")
    avi.write_bytes(b"AVI")
    with Catalog(db) as cat:
        f_mp4 = cat.add_file(str(mp4), is_video=True)
        f_avi = cat.add_file(str(avi), is_video=True)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        monkeypatch.setattr(api._vcache, "sondar", lambda r: None)
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")
        r = api.video_src(f_mp4)
        assert r["ok"] and r["modo"] == "probar_nativo"
        assert code(r["src"]) == (200, b"MP4")
        r = api.video_src(f_avi)
        assert r["ok"] is False and r["transcodificar"] is True
        assert "src" not in r
    finally:
        api.cerrar()


def test_video_src_audio_incompatible_no_intenta_nativo(tmp_path, monkeypatch):
    """Vídeo HEVC con audio conocido incompatible (dts): no se intenta el
    original —el navegador fallaría por el audio— y se va directo a la
    transcodificación."""
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fixture")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        monkeypatch.setattr(api._vcache, "sondar",
                            lambda r: {"video": "hevc", "audio": "dts"})
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")
        r = api.video_src(v)
        assert r["ok"] is False and r["transcodificar"] is True
        assert r.get("modo") != "probar_nativo"
        assert "src" not in r
    finally:
        api.cerrar()


# --- identidad canónica: catálogos y versiones ---------------------------------

def _fake_ffmpeg(monkeypatch, contenido):
    """Popen falso que «convierte» escribiendo `contenido['actual']` en el .part."""
    class _Stdout:
        def __iter__(self):
            return iter(["progress=continue\n"])

    class _Proc:
        stdout = _Stdout()

        def poll(self):
            return 0

        def wait(self):
            return 0

        def kill(self):
            pass

    def fake_popen(cmd, *a, **k):
        if "-encoders" in cmd:
            # sondeo de encoders (Fase 4.2): no es transcodificación
            raise RuntimeError("sondeo desactivado en el test")
        Path(cmd[-1]).write_bytes(contenido["actual"])
        return _Proc()

    monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)


def test_identidad_cache_entre_catalogos_mismo_fid_mtime_y_tamano(tmp_path, monkeypatch):
    """Dos catálogos distintos pueden reutilizar el mismo fid para originales
    distintos. Con el mismo tamaño y mtime, la clave vieja (fid + mtime
    truncado a segundos + tamaño) colisionaba: el visor del catálogo B
    reproducía la transcodificación del catálogo A. La identidad debe incluir
    la FUENTE (ruta normalizada) y el stat de alta resolución."""
    db_a, db_b = tmp_path / "a.db", tmp_path / "b.db"
    va, vb = tmp_path / "a.mp4", tmp_path / "b.mp4"
    va.write_bytes(b"ORIGEN-AAAA")   # 11 bytes
    vb.write_bytes(b"ORIGEN-BBBB")   # 11 bytes, mismo tamaño
    t_ns = 1_700_000_000_500_000_000  # mismo mtime exacto en ambos
    os.utime(va, ns=(t_ns, t_ns))
    os.utime(vb, ns=(t_ns, t_ns))
    with Catalog(db_a) as cat:
        fa = cat.add_file(str(va), is_video=True)
    with Catalog(db_b) as cat:
        fb = cat.add_file(str(vb), is_video=True)
    assert fa == fb, "el escenario exige el mismo fid en los dos catálogos"

    cache = tmp_path / "video_cache"
    cv = video_cache.CacheVideos(cache, ffmpeg="ff-falsa", ffprobe=None,
                                 sondear=False)
    contenido = {"actual": b"TRANS-A"}
    _fake_ffmpeg(monkeypatch, contenido)
    st_a = va.stat()
    est = cv.iniciar(fa, va, st_a.st_mtime, st_a.st_size)
    assert est["estado"] == "trabajando"
    est = _esperar_estado(cv, fa, timeout=15)
    assert est["estado"] == "listo", est["mensaje"]

    # El caché de B (mismo fid, mismo mtime, mismo tamaño, OTRA fuente)
    # debe ser MISS: la identidad no es (fid, stat truncado).
    st_b = vb.stat()
    assert cv.existente(fb, st_b.st_mtime, st_b.st_size) is None, (
        "B reutilizó la transcodificación de A: fid + mtime truncado + "
        "tamaño no son identidad")

    # Y el servidor de B no debe servir el contenido de A en /c…
    srv = MediaServer(db_b, cache_dir=cache)
    base = srv.start()
    try:
        assert code(base + f"{fb}/c")[0] == 404, (
            "el servidor reprodujo una transcodificación de otro catálogo")
    finally:
        srv.stop()
    # …controles positivos: el de A sirve la suya (API y servidor).
    srv_a = MediaServer(db_a, cache_dir=cache)
    base_a = srv_a.start()
    try:
        assert code(base_a + f"{fa}/c") == (200, b"TRANS-A")
    finally:
        srv_a.stop()
    api_a = Api(catalogo=db_a, salida=tmp_path)
    api_b = Api(catalogo=db_b, salida=tmp_path)
    hevc = {"video": "hevc", "audio": "aac", "w": 64, "h": 64,
            "pix": "yuv420p", "duracion_ms": 1000}
    try:
        for a in (api_a, api_b):
            monkeypatch.setattr(a._vcache, "sondar", lambda r: hevc)
        r_a = api_a.video_src(fa)
        assert r_a["ok"] and r_a["modo"] == "transcodificado"
        assert code(r_a["src"]) == (200, b"TRANS-A")
        r_b = api_b.video_src(fb)
        # B no recibe la transcodificación de A: sin caché propia, se le
        # ofrece su PROPIO original (intento nativo) — nunca la entrada de A
        assert not (r_b["ok"] and r_b.get("modo") == "transcodificado"), (
            f"la API de B prometió la transcodificación de A: {r_b}")
        assert r_b["ok"] and r_b["modo"] == "probar_nativo", (
            f"B debe intentar su propio original: {r_b}")
        assert code(r_b["src"]) == (200, b"ORIGEN-BBBB"), (
            "el intento nativo de B no sirve su propio original")
    finally:
        api_a.cerrar()
        api_b.cerrar()


def test_version_obsoleta_no_se_sirve_ni_se_reutiliza(tmp_path, monkeypatch):
    """Si el original cambia (aun dentro del mismo segundo y con el mismo
    tamaño), la transcodificación de la versión anterior no debe reutilizarse
    ni servirse: la clave usa el stat de alta resolución (mtime_ns) y el
    servidor solo sirve la entrada que corresponde al stat vigente."""
    db = tmp_path / "c.db"
    v = tmp_path / "v.mp4"
    v.write_bytes(b"VERSION-1")            # 9 bytes
    t_ns = 1_700_000_000_500_000_000       # mitad de segundo, lejos del borde
    os.utime(v, ns=(t_ns, t_ns))
    with Catalog(db) as cat:
        fid = cat.add_file(str(v), is_video=True)
    cache = tmp_path / "video_cache"
    cv = video_cache.CacheVideos(cache, ffmpeg="ff-falsa", ffprobe=None,
                                 sondear=False)
    contenido = {"actual": b"TRANS-V1"}
    _fake_ffmpeg(monkeypatch, contenido)
    st1 = v.stat()
    est = cv.iniciar(fid, v, st1.st_mtime, st1.st_size)
    est = _esperar_estado(cv, fid, timeout=15)
    assert est["estado"] == "listo", est["mensaje"]

    # el original cambia: MISMO tamaño, MISMO segundo, OTRA versión (mtime_ns)
    v.write_bytes(b"VERSION-2")
    os.utime(v, ns=(t_ns, t_ns + 2_000_000))
    st2 = v.stat()
    assert st2.st_size == st1.st_size
    assert int(st2.st_mtime) == int(st1.st_mtime)
    assert st2.st_mtime_ns != st1.st_mtime_ns

    # la entrada vieja no puede tratarse como la versión vigente…
    assert cv.existente(fid, st2.st_mtime, st2.st_size) is None, (
        "reutilizó la transcodificación de la versión anterior "
        "(clave truncada a segundos)")
    # …ni el servidor la sirve en /c.
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        assert code(base + f"{fid}/c")[0] == 404, (
            "el servidor reprodujo una versión obsoleta del original")
    finally:
        srv.stop()

    # al retranscodificar se publica la versión nueva y la vieja se purga
    contenido["actual"] = b"TRANS-V2"
    est = cv.iniciar(fid, v, st2.st_mtime, st2.st_size)
    est = _esperar_estado(cv, fid, timeout=15)
    assert est["estado"] == "listo", est["mensaje"]
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        assert code(base + f"{fid}/c") == (200, b"TRANS-V2")
    finally:
        srv.stop()
    assert len(list(cache.glob(f"v{fid}_*.mp4"))) == 1, (
        "la versión obsoleta debe purgarse al publicar la vigente")


def test_servidor_no_sirve_entradas_que_no_corresponden_al_original(tmp_path):
    """El servidor solo sirve la entrada cuya clave canónica coincide con la
    fuente y el stat vigentes del original: entradas de otro fid o de formato
    viejo nunca se adivinan por glob ni por mtime de caché."""
    db = tmp_path / "c.db"
    v = tmp_path / "v.mp4"
    v.write_bytes(b"0123456789")
    with Catalog(db) as cat:
        fid = cat.add_file(str(v), is_video=True)
    cache = tmp_path / "video_cache"
    cache.mkdir()
    (cache / f"v{fid}_aaaa_bbbb.mp4").write_bytes(b"VIEJO-FORMATO")
    (cache / f"v{fid + 1}_cccc_eeee.mp4").write_bytes(b"OTRO-FID")
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        assert code(base + f"{fid}/c")[0] == 404, (
            "sirvió una entrada que no corresponde al original vigente")
        # el original sigue sirviéndose por la ruta normal
        assert code(base + f"{fid}") == (200, b"0123456789")
    finally:
        srv.stop()


def test_clave_canonica_incluye_fuente_y_version_alta_resolucion(tmp_path):
    """La clave canónica es determinista, distingue fuente y versión de alta
    resolución, y no expone la ruta en el nombre del caché."""
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    a.write_bytes(b"12345")
    b.write_bytes(b"12345")
    t = 1_700_000_000_000_000_000
    os.utime(a, ns=(t, t))
    os.utime(b, ns=(t, t))
    sa, sb = a.stat(), b.stat()
    ka = video_cache.clave_original(a, sa)
    assert ka == video_cache.clave_original(a, sa)      # determinista
    assert ka != video_cache.clave_original(b, sb)      # otra fuente, mismo stat
    # otra versión del mismo archivo: la clave debe cambiar. El delta es de
    # 1 ms y no de 1 ns porque NTFS solo guarda timestamps con resolución de
    # 100 ns — un delta de 1 ns ni siquiera es representable en disco.
    os.utime(a, ns=(t, t + 1_000_000))
    assert video_cache.clave_original(a, a.stat()) != ka  # otra versión
    nombre = video_cache.nombre_cache(7, ka)
    assert nombre == f"v7_{ka}.mp4"
    # El digest hexadecimal puede acabar en «a» justo antes de «.mp4»;
    # valida la estructura del nombre en vez de una coincidencia accidental.
    assert len(ka) == 64 and set(ka) <= set("0123456789abcdef")


def test_cambio_de_catalogo_durante_conversion_no_toca_el_activo(tmp_path, monkeypatch):
    """(Caso anotado en la auditoría) Dos catálogos temporales comparten el
    mismo fid para originales distintos. Una conversión del catálogo A queda
    pausada justo antes de publicar; se cambia al catálogo B (D-1) y se
    reanuda el trabajo anterior. Al reanudar, el trabajo viejo debe publicar
    SU entrada bajo su propia clave canónica, pero NO puede borrar,
    reemplazar ni alterar la entrada del catálogo activo: ni purgando
    entradas de fid homónimo, ni expulsándolas por LRU, ni dejando su estado
    en la instancia activa. El presupuesto se fija mínimo a propósito: sin
    aislamiento, el LRU del trabajo viejo también expulsaría la entrada de B.
    """
    out = tmp_path / "out"
    db_a, db_b = tmp_path / "cat_a.db", tmp_path / "cat_b.db"
    vid_a, vid_b = tmp_path / "a.mov", tmp_path / "b.mov"
    vid_a.write_bytes(b"ORIGINAL-DE-A")
    vid_b.write_bytes(b"ORIGINAL-DE-B")
    with Catalog(db_a) as cat:
        fid_a = cat.add_file(str(vid_a), is_video=True)
    with Catalog(db_b) as cat:
        fid_b = cat.add_file(str(vid_b), is_video=True)
    assert fid_a == fid_b, "el escenario exige el mismo fid en los dos catálogos"

    api = Api(catalogo=db_a, salida=out)
    cache = api._vcache.dir
    vc_a = api._vcache                        # instancia con la conversión en vuelo
    api._vcache.presupuesto = len(b"TRANS-B")  # el más pequeño posible
    try:
        # Conversión de A pausada justo antes de publicar (os.replace).
        _fake_ffmpeg(monkeypatch, {"actual": b"TRANS-A"})
        real_replace = os.replace
        en_bloqueo = threading.Event()
        liberar = threading.Event()

        def replace_pausado(origen, destino, *a, **kw):
            if str(destino).startswith(str(cache)):
                en_bloqueo.set()
                if not liberar.wait(30):
                    raise TimeoutError("la publicación no se liberó a tiempo")
            return real_replace(origen, destino, *a, **kw)

        monkeypatch.setattr(video_cache.os, "replace", replace_pausado)
        monkeypatch.setattr(vc_a, "sondar", lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(vc_a, "ffmpeg", "ff")
        st_a = vid_a.stat()
        est = vc_a.iniciar(fid_a, vid_a, st_a.st_mtime, st_a.st_size)
        assert est["estado"] == "trabajando"
        assert en_bloqueo.wait(20), "el trabajador no llegó a la publicación"

        # B ya tiene su propia entrada publicada para el MISMO fid.
        st_b = vid_b.stat()
        nombre_b = video_cache.nombre_cache(fid_b, video_cache.clave_original(vid_b, st_b))
        cache.mkdir(parents=True, exist_ok=True)
        (cache / nombre_b).write_bytes(b"TRANS-B")

        # Cambio de catálogo con la conversión de A todavía en vuelo.
        res = api.usar_catalogo(db_b)
        assert res["ok"], res.get("mensaje")
        assert api._vcache.dir == cache       # sigue la caché compartida

        # Reanudar el trabajo anterior.
        liberar.set()

        # El trabajo viejo NO borró ni alteró la entrada del catálogo activo
        # (ni purga de fid homónimo, ni LRU): se comprueba ANTES del estado
        # para que el fallo señale el borrado, no el presupuesto.
        assert (cache / nombre_b).is_file(), (
            "el trabajo anterior borró la entrada del catálogo activo")
        assert (cache / nombre_b).read_bytes() == b"TRANS-B", (
            "el trabajo anterior alteró la entrada del catálogo activo")
        # Terminó «listo» en SU instancia, sin dejar estado en la activa.
        est = _esperar_estado(vc_a, fid_a, timeout=20)
        assert est["estado"] == "listo", est.get("mensaje")
        est_b = api.video_estado_transcod(fid_b)
        assert est_b["estado"] == "desconocido", (
            f"el estado del trabajo anterior se filtró al catálogo activo: {est_b}")
        # La entrada propia de A sí se publicó (bajo su clave canónica): no
        # interfiere con B y queda disponible si se vuelve al catálogo A.
        nombre_a = video_cache.nombre_cache(fid_a, video_cache.clave_original(vid_a, st_a))
        assert (cache / nombre_a).is_file()
        # El visor de B sigue resolviendo SU transcodificado.
        r_b = api.video_src(fid_b, forzar_cache=True)
        assert r_b["ok"] and r_b.get("modo") == "transcodificado", r_b
        assert code(r_b["src"]) == (200, b"TRANS-B")
    finally:
        liberar.set()
        api.cerrar()


def test_secuencia_a_b_a_reutiliza_el_trabajo_en_curso(tmp_path, monkeypatch):
    """(Tanda: secuencia A→B→A) Volver al catálogo original antes de que
    termine la conversión anterior NO debe arrancar un segundo ffmpeg sobre
    el MISMO archivo parcial: el trabajo en curso se reutiliza (clave
    canónica idéntica), el estado se consulta como siempre y la entrada
    publicada al terminar la sirve el catálogo activo.
    """
    out = tmp_path / "out"
    db_a, db_b = tmp_path / "cat_a.db", tmp_path / "cat_b.db"
    vid = tmp_path / "video.mov"
    vid.write_bytes(b"ORIGINAL")
    with Catalog(db_a) as cat:
        fid_a = cat.add_file(str(vid), is_video=True)
    with Catalog(db_b) as cat:
        cat.add_file(str(tmp_path / "otro.mov"), is_video=True)

    api = Api(catalogo=db_a, salida=out)
    cache = api._vcache.dir
    vc_a = api._vcache                  # instancia que lanza la primera conversión
    try:
        # Popen falso que CUENTA las conversiones y anota el parcial de cada
        # una: si se arrancara un segundo worker sobre el mismo vídeo, el
        # parcial compartido delataría la colisión.
        llamadas = []

        class _Proc:
            class _Stdout:
                def __iter__(self):
                    return iter(["progress=continue\n"])

            stdout = _Stdout()

            def poll(self):
                return 0

            def wait(self):
                return 0

            def kill(self):
                pass

        def fake_popen(cmd, *a, **k):
            if "-encoders" in cmd:
                # sondeo de encoders (Fase 4.2): no es transcodificación
                raise RuntimeError("sondeo desactivado en el test")
            llamadas.append(str(cmd[-1]))
            Path(cmd[-1]).write_bytes(b"TRANS")
            return _Proc()

        monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
        # Primera conversión (A), pausada justo antes de publicar.
        real_replace = os.replace
        en_bloqueo = threading.Event()
        liberar = threading.Event()

        def replace_pausado(origen, destino, *a, **kw):
            if str(destino).startswith(str(cache)):
                en_bloqueo.set()
                if not liberar.wait(30):
                    raise TimeoutError("la publicación no se liberó a tiempo")
            return real_replace(origen, destino, *a, **kw)

        monkeypatch.setattr(video_cache.os, "replace", replace_pausado)
        monkeypatch.setattr(vc_a, "sondar", lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(vc_a, "ffmpeg", "ff")
        st = vid.stat()
        est = api.video_preparar(fid_a)
        assert est["estado"] == "trabajando"
        assert en_bloqueo.wait(20), "el trabajador no llegó a la publicación"
        assert len(llamadas) == 1, llamadas

        # A → B → A con la conversión todavía en vuelo.
        assert api.usar_catalogo(db_b)["ok"]
        assert api.usar_catalogo(db_a)["ok"]
        assert api._vcache is not vc_a, "el cambio de catálogo debe reconstruir la caché"

        # Reproducir de nuevo en A: se reutiliza el trabajo en curso.
        monkeypatch.setattr(api._vcache, "sondar", lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")
        est2 = api.video_preparar(fid_a)
        assert est2["estado"] == "trabajando", est2
        time.sleep(0.5)   # da tiempo a APARECER un segundo ffmpeg si lo hubiera
        assert len(llamadas) == 1, (
            f"se arrancó un segundo worker sobre el mismo parcial: {llamadas}")
        # El estado se consulta igual que siempre (el trabajo se comparte).
        est3 = api.video_estado_transcod(fid_a)
        assert est3["estado"] == "trabajando", est3

        # Termina el trabajo en curso y se publica UNA entrada.
        liberar.set()
        est4 = _esperar_estado(api._vcache, fid_a, timeout=20)
        assert est4["estado"] == "listo", est4.get("mensaje")
        nombre = video_cache.nombre_cache(fid_a, video_cache.clave_original(vid, st))
        assert (cache / nombre).read_bytes() == b"TRANS"
        assert not list(cache.glob("v*.part")), "no debe quedar ningún parcial"
        # El catálogo activo sirve la entrada publicada.
        r = api.video_src(fid_a, forzar_cache=True)
        assert r["ok"] and r.get("modo") == "transcodificado", r
        assert code(r["src"]) == (200, b"TRANS")
    finally:
        liberar.set()
        api.cerrar()


def test_trabajo_desconectado_no_reemplaza_entrada_publicada(tmp_path, monkeypatch):
    """(Tanda A→B→A, invariante) Un trabajo antiguo que termina después de
    que el catálogo activo ya publicó la MISMA versión no la reemplaza:
    descarta su parcial y termina «listo» conservando la entrada publicada.
    """
    out = tmp_path / "out"
    db_a, db_b = tmp_path / "cat_a.db", tmp_path / "cat_b.db"
    vid = tmp_path / "video.mov"
    vid.write_bytes(b"ORIGINAL")
    with Catalog(db_a) as cat:
        fid = cat.add_file(str(vid), is_video=True)
    with Catalog(db_b) as cat:
        cat.add_file(str(vid), is_video=True)

    api = Api(catalogo=db_a, salida=out)
    cache = api._vcache.dir
    vc_a = api._vcache
    try:
        # «ffmpeg» en marcha: escribe el parcial y se detiene ANTES de
        # publicar (la stdout bloquea hasta liberar) — la conversión queda
        # pausada con el trabajo de A en vuelo.
        en_bloqueo = threading.Event()
        liberar = threading.Event()

        class _Stdout:
            def __iter__(self):
                en_bloqueo.set()
                if not liberar.wait(30):
                    raise TimeoutError("la conversión no se liberó a tiempo")
                return iter(["progress=continue\n"])

        class _Proc:
            stdout = _Stdout()

            def poll(self):
                return 0

            def wait(self):
                return 0

            def kill(self):
                pass

        def fake_popen(cmd, *a, **k):
            if "-encoders" in cmd:
                # sondeo de encoders (Fase 4.2): no es transcodificación
                raise RuntimeError("sondeo desactivado en el test")
            Path(cmd[-1]).write_bytes(b"TRANS-VIEJO")
            return _Proc()

        monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
        monkeypatch.setattr(vc_a, "sondar", lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(vc_a, "ffmpeg", "ff")
        st = vid.stat()
        est = api.video_preparar(fid)
        assert est["estado"] == "trabajando"
        assert en_bloqueo.wait(20), "el trabajador no llegó a la conversión"

        # El catálogo activo publica su entrada de la MISMA versión mientras
        # el trabajo de A sigue en vuelo.
        nombre = video_cache.nombre_cache(fid, video_cache.clave_original(vid, st))
        cache.mkdir(parents=True, exist_ok=True)
        (cache / nombre).write_bytes(b"PUB-ACTIVO")

        # A → B con la conversión en vuelo: el trabajo queda desconectado.
        assert api.usar_catalogo(db_b)["ok"]
        liberar.set()
        est = _esperar_estado(vc_a, fid, timeout=20)
        assert est["estado"] == "listo", est.get("mensaje")
        # La entrada publicada por el activo se conserva intacta…
        assert (cache / nombre).read_bytes() == b"PUB-ACTIVO", (
            "el trabajo antiguo reemplazó la entrada publicada por el activo")
        # …y su parcial propio se descartó.
        assert not (cache / (nombre + ".part")).exists()
    finally:
        liberar.set()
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
    final = cv.existente(5, st.st_mtime, st.st_size, ruta=src)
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
    assert cv.existente(5, st3.st_mtime, st3.st_size, ruta=src) is None
    cv.iniciar(5, src, st3.st_mtime, st3.st_size)
    est = _esperar_estado(cv, 5, timeout=120)
    assert est["estado"] == "listo", est["mensaje"]
    assert len(list(cache.glob("v5_*.mp4"))) == 1
    assert cv.existente(5, st3.st_mtime, st3.st_size, ruta=src) is not None


@pytest.mark.skipif(video_cache.encontrar_ffmpeg() is None,
                    reason="ffmpeg no instalado en este equipo")
def test_real_fallo_de_publicacion_una_vez_y_reintento(tmp_path, monkeypatch):
    """ffmpeg REAL + fallo de E/S inyectado en la primera publicación: el fid
    debe terminar «error» (nunca «trabajando» perpetuo), sin parciales ni
    entradas falsas; el reintento con ffmpeg real publica H.264 vigente."""
    ff = video_cache.encontrar_ffmpeg()
    cache = tmp_path / "cache"
    src = tmp_path / "fuente.avi"
    gen = subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-t", "1", "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(src)],
        capture_output=True)
    if gen.returncode != 0:
        pytest.skip(f"ffmpeg no pudo generar la fuente: {gen.stderr[-200:]}")
    cv = video_cache.CacheVideos(cache)
    st = src.stat()
    real_replace = os.replace
    fallos = {"n": 0}

    def replace_una_vez(origen, destino, *a, **kw):
        if fallos["n"] == 0:
            fallos["n"] += 1
            raise PermissionError(13, "Access is denied (inyectado)", str(destino))
        return real_replace(origen, destino, *a, **kw)

    monkeypatch.setattr(video_cache.os, "replace", replace_una_vez)
    cv.iniciar(8, src, st.st_mtime, st.st_size)
    est = _esperar_estado(cv, 8, timeout=120)
    assert est["estado"] == "error", (
        f"el fallo de publicación dejó el estado {est['estado']!r}")
    assert not list(cache.glob("*.part")), "el parcial propio se limpia"
    assert cv.existente(8, st.st_mtime, st.st_size, ruta=src) is None
    # reintento con ffmpeg real: debe publicar H.264/AAC vigente
    est = cv.iniciar(8, src, st.st_mtime, st.st_size)
    assert est["estado"] in ("trabajando", "listo")
    est = _esperar_estado(cv, 8, timeout=120)
    assert est["estado"] == "listo", est["mensaje"]
    final = cv.existente(8, st.st_mtime, st.st_size, ruta=src)
    assert final is not None
    info = cv.sondar(final)
    assert info and info["video"] == "h264" and cv.es_nativo_web(info)
    assert not list(cache.glob("*.part"))


# --- identidad del caché: versión vigente y aislamiento por catálogo ----------

def test_ruta_cache_solo_sirve_la_version_vigente(tmp_path):
    """La ruta /c debe servir EXACTAMENTE la versión vigente del original:
    si el archivo cambió, la caché anterior no puede reproducirse como si
    tal (debe señalarse «aún no transcodificado» hasta reconvertir)."""
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"version-1")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
    cache = tmp_path / "cache"
    cache.mkdir()
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        st = video.stat()
        (cache / video_cache.nombre_cache(
            v, video_cache.clave_original(video, st))).write_bytes(b"V1")
        assert code(base + f"{v}/c") == (200, b"V1")
        # el original cambia de versión: la caché vieja NO debe servirse
        video.write_bytes(b"version-2-mas-larga")
        st2 = video.stat()
        assert st2.st_size != st.st_size
        assert code(base + f"{v}/c")[0] == 404, (
            "se sirvió una versión anterior del original desde la caché")
        # transcodificada la versión vigente, sí se sirve
        (cache / video_cache.nombre_cache(
            v, video_cache.clave_original(video, st2))).write_bytes(b"V2")
        assert code(base + f"{v}/c") == (200, b"V2")
        # si el original desaparece, /c no resuelve (aunque existiera caché)
        video.unlink()
        assert code(base + f"{v}/c")[0] == 404
    finally:
        srv.stop()


def test_cache_aislado_por_catalogo_y_cambio_de_catalogo(tmp_path, monkeypatch):
    """El caché es un directorio plano compartido entre catálogos: la
    identidad vive en la clave canónica de cada entrada (fuente resuelta +
    versión de alta resolución). Con fid, mtime y tamaño colisionados a
    propósito, el visor del catálogo B nunca recibe la transcodificación del
    catálogo A, y el cambio de catálogo (D-1) no hereda estados."""
    out = tmp_path / "out"
    db_a, db_b = tmp_path / "cat_a.db", tmp_path / "cat_b.db"
    vid_a, vid_b = tmp_path / "a.mov", tmp_path / "b.mov"
    mtime_fijo = 1_766_000_000.123456789
    vid_a.write_bytes(b"CONTENIDO-DE-A" + b"\x00" * 4)
    vid_b.write_bytes(b"CONTENIDO-DE-B" + b"\x00" * 4)
    for p in (vid_a, vid_b):
        os.utime(p, ns=(int(mtime_fijo * 1e9), int(mtime_fijo * 1e9)))
    with Catalog(db_a) as cat:
        fid_a = cat.add_file(str(vid_a), is_video=True,
                             mtime=mtime_fijo, size=vid_a.stat().st_size)
    with Catalog(db_b) as cat:
        fid_b = cat.add_file(str(vid_b), is_video=True,
                             mtime=mtime_fijo, size=vid_b.stat().st_size)
    assert fid_a == fid_b == 1, "la colisión de fid es el punto de la prueba"
    api = Api(catalogo=db_a, salida=out)
    try:
        dir_a = api._vcache.dir
        assert dir_a == out / "video_cache", (
            "el caché es plano: la identidad de cada entrada va en su clave")
        # se publica la transcodificación del catálogo A con SU clave canónica
        st_a = vid_a.stat()
        dir_a.mkdir(parents=True, exist_ok=True)
        (dir_a / video_cache.nombre_cache(
            fid_a, video_cache.clave_original(vid_a, st_a))).write_bytes(b"CACHE-DE-A")
        monkeypatch.setattr(api._vcache, "sondar", lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")
        r = api.video_src(fid_a)
        assert r["ok"] and r["modo"] == "transcodificado"
        assert code(r["src"]) == (200, b"CACHE-DE-A")
        # cambio de catálogo (D-1): mismo directorio (la identidad vive en la
        # clave), instancia nueva de caché…
        res = api.usar_catalogo(db_b)
        assert res["ok"]
        assert api._vcache.dir == dir_a
        monkeypatch.setattr(api._vcache, "sondar", lambda r: {"video": "hevc", "audio": "aac"})
        monkeypatch.setattr(api._vcache, "ffmpeg", "ff")
        # …pero la clave del fid homónimo del catálogo B (otra fuente) no
        # resuelve la entrada del catálogo A
        st_b = vid_b.stat()
        assert api._vcache.existente(fid_b, st_b.st_mtime, st_b.st_size, ruta=vid_b) is None, (
            "la caché del catálogo anterior se sirve para otro catálogo")
        # sin caché propia, el visor de B intenta SU PROPIO original (no la
        # entrada de A ni un fallo anticipado)
        r2 = api.video_src(fid_b)
        assert r2["ok"] and r2["modo"] == "probar_nativo", (
            f"B debe intentar su propio original: {r2}")
        assert code(r2["src"]) == (200, b"CONTENIDO-DE-B\x00\x00\x00\x00"), (
            "el intento nativo de B no sirve su propio original")
        # un servidor nuevo del catálogo B tampoco encuentra nada que servir
        srv_b = MediaServer(db_b, cache_dir=dir_a)
        base_b = srv_b.start()
        try:
            assert code(base_b + f"{fid_b}/c")[0] == 404
        finally:
            srv_b.stop()
    finally:
        api.cerrar()


# --- rutas sensibles a mayúsculas: A.mov y a.mov nunca comparten entrada ------

def test_clave_original_no_colapsa_rutas_por_mayusculas(tmp_path):
    """(Tanda: rutas sensibles a mayúsculas) La clave canónica usa la ruta
    con su caja original: en un filesystem sensible a mayúsculas «A.mov» y
    «a.mov» son archivos DISTINTOS y no deben compartir entrada ni con el
    mismo mtime y tamaño. Se prueba la normalización de forma aislada
    (rutas inexistentes: resolve() no reescribe la caja ni consulta el
    disco) con el mismo stat."""
    base = tmp_path / "base.mov"
    base.write_bytes(b"X" * 16)
    st = base.stat()
    ruta_a = tmp_path / "carpeta" / "A.mov"
    ruta_b = tmp_path / "carpeta" / "a.mov"
    ka = video_cache.clave_original(ruta_a, st)
    kb = video_cache.clave_original(ruta_b, st)
    assert ka != kb, (
        "A.mov y a.mov colapsan en la misma clave: archivos distintos "
        "compartirían entrada")
    # Se conserva el determinismo: la misma ruta da siempre la misma clave.
    assert ka == video_cache.clave_original(ruta_a, st)


def _directorio_sensible_mayusculas(base: Path) -> bool:
    """Habilita la sensibilidad a mayúsculas de `base` en NTFS (fsutil) y
    devuelve si el filesystem distingue la caja. En cualquier otro entorno
    (o sin permisos) devuelve False y la prueba en disco se salta."""
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    a, b = base / "CsProbeA.tmp", base / "CsProbea.tmp"

    def _probe() -> bool:
        """True si el filesystem distingue caja (crear `a` no crea `b`)."""
        try:
            a.write_bytes(b"1")
        except OSError:
            return False
        try:
            return not b.exists()
        finally:
            try:
                a.unlink(missing_ok=True)
            except OSError:
                pass

    if _probe():
        return True                       # ya era sensible
    if os.name != "nt":
        return False
    import subprocess
    try:
        r = subprocess.run(
            ["fsutil", "file", "setCaseSensitiveInfo", str(base), "enable"],
            capture_output=True, timeout=30)
        if r.returncode != 0:
            return False
        return _probe()                   # verificación tras habilitar
    except (OSError, subprocess.TimeoutExpired):
        return False


def test_choque_a_mov_y_a_mov_en_disco(tmp_path):
    """(Tanda: rutas sensibles a mayúsculas, EN DISCO) A.mov y a.mov con el
    MISMO tamaño y marca de tiempo son archivos distintos: no comparten
    clave, no comparten nombre de caché y publicar la transcodificación de
    uno no da entrada al otro. Solo corre cuando el entorno permite un
    directorio sensible a mayúsculas (NTFS + fsutil); si no, se salta de
    forma explícita (la normalización queda cubierta en aislado arriba)."""
    d = tmp_path / "cs_dir"
    if not _directorio_sensible_mayusculas(d):
        pytest.skip("entorno sin filesystem sensible a mayúsculas "
                     "(verificación en disco no posible)")
    fa, fb = d / "A.mov", d / "a.mov"
    fa.write_bytes(b"ORIGINAL-A")
    fb.write_bytes(b"ORIGINAL-B")
    t = 1_700_000_000_000_000_000
    os.utime(fa, ns=(t, t))
    os.utime(fb, ns=(t, t))
    st_a, st_b = fa.stat(), fb.stat()
    assert fa.is_file() and fb.is_file()
    # Ojo: WindowsPath compara insensible a mayúsculas en Windows; la
    # distinción se verifica con cadenas.
    assert str(fa) != str(fb), "el directorio no distingue mayúsculas"
    assert st_a.st_size == st_b.st_size and st_a.st_mtime_ns == st_b.st_mtime_ns
    # Claves distintas → nombres de caché distintos (con la clave anterior,
    # que convertía la ruta a minúsculas, colisionaban).
    ka = video_cache.clave_original(fa, st_a)
    kb = video_cache.clave_original(fb, st_b)
    assert ka != kb
    assert video_cache.nombre_cache(1, ka) != video_cache.nombre_cache(1, kb)
    # El catálogo los indexa como dos archivos distintos.
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        fid_a = cat.add_file(str(fa), is_video=True)
        fid_b = cat.add_file(str(fb), is_video=True)
    assert fid_a != fid_b
    # Publicar la transcodificación de A no da entrada a B.
    cache = tmp_path / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    (cache / video_cache.nombre_cache(fid_a, ka)).write_bytes(b"TRANS-A")
    cv = video_cache.CacheVideos(cache, ffmpeg=None, ffprobe=None, sondear=False)
    assert cv.existente(fid_a, st_a.st_mtime, st_a.st_size, ruta=fa) is not None
    assert cv.existente(fid_b, st_b.st_mtime, st_b.st_size, ruta=fb) is None, (
        "a.mov recibió la entrada publicada para A.mov")