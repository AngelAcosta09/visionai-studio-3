"""Cobertura del Fase 4 (arranque rápido de vídeo): caché HLS, encoders de
hardware, detección 10-bit, remux y ruta /hls del servidor loopback.

Sin tocar nunca el catálogo del usuario:
- identidad `nombre_hls` (misma fórmula que `nombre_cache`);
- `_es_10bit` decide conversión sin esperar el fallo lento del navegador;
- `_remux_ok`: vídeo nativo + solo audio/contenedor roto → copiar vídeo;
- `encoder_video`: sondeo UNA vez por instancia, hardware si existe,
  libx264 de fallback;
- `_cmd_codificacion`: tope 1080p solo cuando el original lo supera;
- `tamaño_total`/`limpiar` incluye directorios `hls_*`;
- ruta `/media/<token>/<fid>/hls/<nombre>`: playlist y segmentos con sus
  MIME/Cache-Control; nombres estrictos (traversal y basura → 404);
- cableado Api.video_hls_preparar / estado / url / cancelar / tamano_cache;
- `Api.detalle` ya NO sondea códecs (puede_reproducir no se llama);
- cancelación determinista con ffmpeg falso (bloqueo de stdout);
- conversión HLS REAL con el ffmpeg del host (se salta si no está).
"""
from __future__ import annotations

import os
import shutil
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

FFMPEG = shutil.which("ffmpeg")


def code(url, headers=None):
    try:
        with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers or {}), timeout=5) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()


def _esperar_hls(cv, fid, timeout=120):
    """Espera (streaming|listo|error|cancelado); falla si nunca termina."""
    deadline = time.time() + timeout
    vistos = set()
    while time.time() < deadline:
        est = cv.estado_hls(fid)
        vistos.add(est["estado"])
        if est["estado"] in ("listo", "error", "cancelado"):
            return est, vistos
        time.sleep(0.1)
    pytest.fail(f"el HLS del fid {fid} no terminó en {timeout} s")


# --- identidad y detección ----------------------------------------------------

def test_nombre_hls_misma_identidad_que_nombre_cache():
    assert video_cache.nombre_hls(3, "abc123") == "hls_3_abc123"
    assert video_cache.nombre_hls(3, "abc123") != video_cache.nombre_hls(4, "abc123")
    assert video_cache.nombre_hls(3, "xyz") != video_cache.nombre_hls(3, "abc")


def test_es_10bit_detecta_formats_de_mas_de_8_bits():
    f = video_cache._es_10bit
    assert f("yuv420p10le") is True
    assert f("yuv420p12le") is True
    assert f("p010le") is True
    assert f("yuv420p10be") is True
    assert f("yuv420p") is False
    assert f("yuv444p10le") is True
    assert f("") is False
    assert f(None) is False


def test_remux_ok_solo_con_video_nativo_y_8_bits():
    cv = video_cache.CacheVideos.__new__(video_cache.CacheVideos)
    nat = {"video": "h264", "audio": "pcm_s16le", "pix": "yuv420p"}
    assert cv._remux_ok(nat) is True          # h264 nativo: solo el audio roto
    assert cv._remux_ok({"video": "hevc", "audio": "aac", "pix": "yuv420p"}) is False
    assert cv._remux_ok({"video": "h264", "audio": "aac", "pix": "yuv420p10le"}) is False
    assert cv._remux_ok(None) is False
    assert cv._remux_ok({}) is False


# --- encoders ------------------------------------------------------------------

def test_encoder_video_sondea_una_sola_vez_y_hardware_gana(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    cv = video_cache.CacheVideos(d, ffmpeg="ff", ffprobe=None)
    llamadas = []

    class _R:
        returncode = 0
        stdout = "VFSI h264_nvenc NVIDIA NVENC h264\n VFSI libx264 ...\n"

    monkeypatch.setattr(video_cache.subprocess, "run",
                        lambda cmd, **kw: (llamadas.append(cmd), _R())[1])
    nombre, args = cv.encoder_video()
    assert nombre == "h264_nvenc"
    assert args == ["-preset", "p4", "-cq", "23"]
    cv.encoder_video()  # segunda llamada: sin nuevo sondeo
    assert len(llamadas) == 1
    assert llamadas[0][:2] == ["ff", "-hide_banner"]


def test_encoder_video_fallback_libx264_si_el_sondeo_falla(tmp_path, monkeypatch):
    cv = video_cache.CacheVideos(tmp_path / "cache", ffmpeg="ff", ffprobe=None)

    def boom(cmd, **kw):
        raise OSError("sin ffmpeg")

    monkeypatch.setattr(video_cache.subprocess, "run", boom)
    assert cv.encoder_video() == ("libx264", ["-preset", "veryfast", "-crf", "20"])


def test_encoder_video_sin_ffmpeg_es_libx264(tmp_path):
    cv = video_cache.CacheVideos(tmp_path / "cache", ffmpeg=None, ffprobe=None)
    assert cv.encoder_video()[0] == "libx264"


def test_cmd_codificacion_tope_1080p_solo_si_hace_falta(tmp_path):
    cv = video_cache.CacheVideos(tmp_path / "cache", ffmpeg="ff", ffprobe=None)
    part = tmp_path / "x.part"
    cmd4k = cv._cmd_codificacion(Path("v.mp4"), part, "libx264",
                                 ["-preset", "veryfast", "-crf", "20"],
                                 {"h": 2160})
    idx = cmd4k.index("-vf")
    assert cmd4k[idx + 1] == "scale=-2:1080"
    cmd720 = cv._cmd_codificacion(Path("v.mp4"), part, "libx264",
                                  ["-preset", "veryfast", "-crf", "20"],
                                  {"h": 720})
    assert "-vf" not in cmd720
    # el original nunca se escala hacia arriba: 1080 exacto tampoco filtra
    cmd1080 = cv._cmd_codificacion(Path("v.mp4"), part, "libx264", [], {"h": 1080})
    assert "-vf" not in cmd1080


# --- tamaño y limpieza incluyen hls ---------------------------------------------

def test_tamano_total_y_limpiar_incluyen_directorios_hls(tmp_path):
    d = tmp_path / "cache"
    d.mkdir()
    (d / "v1_abc.mp4").write_bytes(b"12345")
    cv = video_cache.CacheVideos(d, ffmpeg="ff", ffprobe=None)
    # el hls se crea DESPUÉS del init: el constructor purga hls_* huérfanos
    hls = d / video_cache.nombre_hls(1, "abc")
    hls.mkdir()
    (hls / "index.m3u8").write_text("#EXTM3U\n")
    (hls / "seg_0000.ts").write_bytes(b"67890")
    # tamaños leídos de disco: write_text convierte los saltos de línea en Windows
    esperado = ((d / "v1_abc.mp4").stat().st_size
                + (hls / "index.m3u8").stat().st_size
                + (hls / "seg_0000.ts").stat().st_size)
    assert cv.tamaño_total() == esperado
    liberados, borrados = cv.limpiar()
    assert not d.exists() or not list(d.iterdir())
    assert borrados >= 1
    assert cv.tamaño_total() == 0


# --- ruta /hls del servidor loopback --------------------------------------------

def test_ruta_hls_sirve_playlist_y_segmentos_con_sus_headers(tmp_path):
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
    nombre = video_cache.nombre_hls(v, video_cache.clave_original(video, st))
    hls = cache / nombre
    hls.mkdir()
    (hls / "index.m3u8").write_text("#EXTM3U\n#EXTINF:2.0,\nseg_0000.ts\n")
    (hls / "seg_0000.ts").write_bytes(b"SEGMENTO")
    srv = MediaServer(db, cache_dir=cache)
    base = srv.start()
    try:
        est, hdr, body = code(base + f"{v}/hls/index.m3u8")
        assert est == 200 and body.startswith(b"#EXTM3U")
        assert hdr.get("content-type") == "application/vnd.apple.mpegurl"
        assert hdr.get("cache-control") == "no-store"  # la playlist crece
        est, hdr, body = code(base + f"{v}/hls/seg_0000.ts")
        assert est == 200 and body == b"SEGMENTO"
        assert hdr.get("content-type") == "video/mp2t"
        assert "max-age" in (hdr.get("cache-control") or "")  # segmento estable
        # nombres estrictos: cualquier otro archivo del directorio → 404
        (hls / "notas.txt").write_text("x")
        assert code(base + f"{v}/hls/notas.txt")[0] == 404
        assert code(base + f"{v}/hls/index.m3u8x")[0] == 404
        assert code(base + f"{v}/hls/..")[0] == 404
        # token, papelera y no-vídeo siguen rechazados
        assert code(base.replace("/media/", "/media/malo/") + f"{v}/hls/index.m3u8")[0] == 404
        assert code(base + f"{t}/hls/index.m3u8")[0] == 404
        assert code(base + f"{p}/hls/index.m3u8")[0] == 404
        # sin playlist generada → 404 (aún no se transcodifica)
        otro = cache / video_cache.nombre_hls(99999, "zzz")
        assert code(base + f"{v}/hls/seg_0001.ts")[0] == 404
    finally:
        srv.stop()


def test_ruta_hls_sin_cache_dir_es_404(tmp_path):
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"0123456789")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
    srv = MediaServer(db)  # sin cache_dir
    base = srv.start()
    try:
        assert code(base + f"{v}/hls/index.m3u8")[0] == 404
    finally:
        srv.stop()


# --- cableado Api -----------------------------------------------------------------

def test_api_hls_cableado_y_detalle_sin_sondeo_de_codecs(tmp_path, monkeypatch):
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fixture")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True, width=320, height=240)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        # detalle ya NO puede sondear códecs: si lo intentara, estallaría
        def _no_calls(*a, **k):
            raise AssertionError("detalle() volvió a sondear códecs")

        monkeypatch.setattr(api._vcache, "puede_reproducir", _no_calls)
        d = api.detalle(v)
        assert d["ok"] and d["reproducible"] is None

        # video_hls_preparar/estado usan el registro _hls del caché
        monkeypatch.setattr(api._vcache, "iniciar_hls",
                            lambda fid, ruta, mtime, tam: {"estado": "trabajando",
                                                           "progreso": 0, "mensaje": ""})
        r = api.video_hls_preparar(v)
        assert r["ok"] and r["estado"] == "trabajando"
        monkeypatch.setattr(api._vcache, "estado_hls",
                            lambda fid: {"estado": "streaming", "progreso": 40,
                                         "mensaje": ""})
        r = api.video_hls_estado(v)
        assert r["estado"] == "streaming" and r["progreso"] == 40

        # video_hls_url arranca el servidor y apunta a la playlist
        r = api.video_hls_url(v)
        assert r["ok"] and r["src"].endswith(f"/hls/index.m3u8")
        assert f"/media/" in r["src"] and str(v) in r["src"]

        # cancelar y tamaño
        monkeypatch.setattr(api._vcache, "cancelar", lambda fid: True)
        assert api.video_cancelar(v)["cancelado"] is True
        monkeypatch.setattr(api._vcache, "tamaño_total", lambda: 4096)
        assert api.video_tamano_cache()["bytes"] == 4096
    finally:
        api.cerrar()


def test_api_hls_rechaza_no_video_y_archivo_muerto(tmp_path):
    db = tmp_path / "catalog.db"
    video = tmp_path / "v.mp4"
    photo = tmp_path / "p.jpg"
    video.write_bytes(b"x")
    photo.write_bytes(b"y")
    with Catalog(db) as cat:
        v = cat.add_file(str(video), is_video=True)
        p = cat.add_file(str(photo), is_video=False)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        assert api.video_hls_preparar(p)["ok"] is False
        video.unlink()
        r = api.video_hls_preparar(v)
        assert r["ok"] is False and "disco" in r["mensaje"].lower()
    finally:
        api.cerrar()


# --- cancelación determinista (ffmpeg falso que bloquea) --------------------------

def test_cancelar_hls_mata_el_proceso_y_limpia(tmp_path, monkeypatch):
    d = tmp_path / "cache"
    src = tmp_path / "v.mp4"
    src.write_bytes(b"1234")
    cv = video_cache.CacheVideos(d, ffmpeg="ff", ffprobe=None, sondear=False)
    ev = threading.Event()

    class _Stdout:
        def __iter__(self):
            ev.wait()            # sin salida: simula un ffmpeg en curso
            return iter(())

    class _Proc:
        def __init__(self):
            self.stdout = _Stdout()
            self.killed = False

        def poll(self):
            return None          # sigue «vivo» hasta el kill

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
            # el sondeo de encoders (Fase 4.2) no es transcodificación
            raise RuntimeError("sondeo desactivado en el test")
        popen_calls.append(cmd)
        return proc

    monkeypatch.setattr(video_cache.subprocess, "Popen", fake_popen)
    est = cv.iniciar_hls(7, src, 1, 2)
    assert est["estado"] == "trabajando"
    deadline = time.time() + 5
    while not popen_calls and time.time() < deadline:
        time.sleep(0.05)          # el worker arranca en su propio hilo
    assert popen_calls, "el worker no llegó a lanzar ffmpeg"
    assert cv.cancelar(7) is True
    est, _ = _esperar_hls(cv, 7, timeout=15)
    assert est["estado"] == "cancelado"
    assert proc.killed
    # el directorio temporal del HLS se limpió al cancelar
    assert not (list(d.glob("hls_*")) if d.exists() else [])


def test_estado_streaming_al_aparecer_el_primer_segmento(tmp_path, monkeypatch):
    """El worker pasa a «streaming» en cuanto existe index.m3u8 (Fase 4.3):
    el visor puede conectar hls.js sin esperar a que termine la codificación."""
    d = tmp_path / "cache"
    src = tmp_path / "v.mp4"
    src.write_bytes(b"1234")
    cv = video_cache.CacheVideos(d, ffmpeg="ff", ffprobe=None, sondear=False)
    ev = threading.Event()
    # el directorio lo calcula el worker con la clave REAL del archivo
    st0 = src.stat()
    hls_dir = d / video_cache.nombre_hls(13, video_cache.clave_original(src, st0))

    class _Stdout:
        def __iter__(self):
            yield "frame=10\n"
            hls_dir.mkdir(parents=True, exist_ok=True)
            (hls_dir / "index.m3u8").write_text("#EXTM3U\n")  # 1er segmento
            yield "out_time=00:00:01.000000\n"
            ev.wait()            # ffmpeg «sigue codificando» hasta el kill

    class _Proc:
        def __init__(self):
            self.stdout = _Stdout()
            self.killed = False

        def poll(self):
            return None

        def wait(self):
            ev.wait()
            return 0

        def kill(self):
            self.killed = True
            ev.set()

    proc = _Proc()
    monkeypatch.setattr(video_cache.subprocess, "Popen",
                        lambda cmd, *a, **k: proc)
    cv.iniciar_hls(13, str(src), 1, 2)
    deadline = time.time() + 5
    estado = ""
    while time.time() < deadline:
        estado = cv.estado_hls(13)["estado"]
        if estado == "streaming":
            break
        time.sleep(0.05)
    assert estado == "streaming", f"nunca llegó a streaming (último: {estado})"
    cv.cancelar(13)
    est, _ = _esperar_hls(cv, 13, timeout=10)
    assert est["estado"] == "cancelado"
    assert proc.killed


# --- conversión HLS real (se salta sin ffmpeg) -----------------------------------

@pytest.mark.skipif(not FFMPEG, reason="ffmpeg del host no disponible")
def test_hls_real_genera_playlist_y_segmentos(tmp_path):
    d = tmp_path / "cache"
    src = tmp_path / "v.mov"
    subprocess.run([FFMPEG, "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=128x96:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-c:v", "h264", "-c:a", "aac", "-shortest", str(src)],
                   capture_output=True, timeout=120)
    assert src.is_file()
    st = src.stat()
    cv = video_cache.CacheVideos(d, ffmpeg=FFMPEG, ffprobe=FFMPEG)
    est = cv.iniciar_hls(11, src, st.st_mtime, st.st_size)
    assert est["estado"] in ("trabajando", "streaming")
    est, vistos = _esperar_hls(cv, 11, timeout=120)
    assert est["estado"] == "listo", est["mensaje"]
    nombre = video_cache.nombre_hls(11, video_cache.clave_original(src, st))
    hls = d / nombre
    playlist = hls / "index.m3u8"
    assert playlist.is_file()
    texto = playlist.read_text()
    assert texto.startswith("#EXTM3U")
    segs = list(hls.glob("seg_*.ts"))
    assert segs, "deben quedar segmentos .ts en el directorio"
    # reutilización: una segunda llamada con la misma versión no arranca otro proceso
    est2 = cv.iniciar_hls(11, src, st.st_mtime, st.st_size)
    assert est2["estado"] == "listo"
    cv.limpiar()