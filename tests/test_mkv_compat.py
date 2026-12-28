"""Compatibilidad MKV (Matroska): guardas del pipeline + reproducción end-to-end.

Saturn acepta `.mkv` de forma nativa en todo el pipeline (escaneo/índice,
miniaturas, visor). Estos tests fijan ese comportamiento para que un refactor
no lo rompa en silencio:

1. Todas las listas Python `VIDEO_EXTS` (y el escáner Rust) incluyen ".mkv".
2. `media_server.mime_de` declara ".mkv" como video/x-matroska.
3. El registrador real indexa .mkv como vídeo (is_video=1).
4. `thumbs.generar_bytes` produce JPEG desde .mkv (extracción de fotograma).
5. `Api.video_src` resuelve .mkv con el motor interno: `transcodificar` +
   `stream_url`, NUNCA reproducción nativa (WebView2/Chromium no decodifica
   Matroska; meterlo en CONTENEDOR_WEB provocaría un <video> negro).
6. `/stream` sirve fMP4 válido (ftyp/moov/moof, X-VisionAI-Codec H.264) con
   seek por parámetro `t`.
7. La caché de transcodificación produce un .mp4 reproducible (skip sin ffmpeg).
8. El MediaServer responde CORS al origen `file://` de la UI de escritorio
   (WebView2 carga index.html por file:// y sin ACAO el stream interno y el
   m3u8 de HLS quedan bloqueados → «Preparando el vídeo…» infinito en PC),
   sin abrir el acceso a páginas web externas.

Verificado además manualmente (2026-12-28) con MKV reales H.264+AAC,
H.264+FLAC y HEVC+AAC: indexado, miniatura, stream interno (avc1+aac) y
transcodificación a caché OK en los tres casos.
"""
from __future__ import annotations

import re
import shutil
import time
import urllib.request
from pathlib import Path

import pytest

from visionai.core.catalog import Catalog
from visionai.core.registrar import registrar_carpeta
from visionai.gui_web import thumbs
from visionai.gui_web.media_server import mime_de

ROOT = Path(__file__).resolve().parent.parent
SRC_PY = ROOT / "src"
SRC_RS = ROOT / "rust" / "visionai_rust" / "src"

#: Fuentes Python que declaran las extensiones de vídeo del pipeline.
_FUENTES_VIDEO_EXTS = (
    "visionai/core/registrar.py",
    "visionai/core/organize.py",
    "visionai/engines/classify.py",
    "visionai/engines/dedup.py",
    "visionai/engines/enhance.py",
    "visionai/engines/rust_bridge.py",
    "visionai/gui_web/api.py",
    "visionai/gui_web/api_gestor.py",
)

# Cubre `VIDEO_EXTS = {...}` y el fallback de organize.py
# (`VIDEO_EXTS = getattr(classify, "VIDEO_EXTS", {...})`).
_RE_CONJUNTO = re.compile(
    r"_?VIDEO_EXTS\s*=\s*(?:getattr\([^,]+,\s*\"VIDEO_EXTS\",\s*)?\{([^}]*)\}"
)


def _crear_mkv(ruta: Path, frames: int = 48, w: int = 320, h: int = 240) -> Path:
    """MKV sintético de ~2 s (mpeg4, 320x240, 24 fps) — fixture del reproductor."""
    import av
    import numpy as np

    with av.open(str(ruta), mode="w") as oc:
        st = oc.add_stream("mpeg4", rate=24)
        st.width, st.height, st.pix_fmt = w, h, "yuv420p"
        for i in range(frames):
            arr = np.full((h, w, 3), (i * 5) % 255, dtype=np.uint8)
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for p in st.encode(fr):
                oc.mux(p)
        for p in st.encode(None):
            oc.mux(p)
    return ruta


def _catalogar_mkv(tmp_path: Path):
    vid = _crear_mkv(tmp_path / "prueba.mkv")
    cat_path = tmp_path / "cat.db"
    with Catalog(cat_path) as cat:
        fid = cat.add_file(vid, is_video=True, width=320, height=240,
                           duration=2.0, mtime=10.0, size=vid.stat().st_size)
    return vid, cat_path, fid


# --- 1) guardas de las listas de extensiones ---------------------------------

def test_mkv_en_todas_las_listas_video():
    for rel in _FUENTES_VIDEO_EXTS:
        texto = (SRC_PY / rel).read_text(encoding="utf-8")
        conjuntos = _RE_CONJUNTO.findall(texto)
        assert conjuntos, f"{rel}: no declara ningún conjunto VIDEO_EXTS"
        assert any(".mkv" in c for c in conjuntos), \
            f"{rel}: VIDEO_EXTS no incluye .mkv"
    # thumbs decide vídeo-vs-imagen con un conjunto inline (sin nombre de variable).
    thumbs_py = (SRC_PY / "visionai/gui_web/thumbs.py").read_text(encoding="utf-8")
    assert '".mkv"' in thumbs_py


def test_mkv_en_escaner_rust():
    for nombre in ("scanner.rs", "file_manager.rs"):
        texto = (SRC_RS / nombre).read_text(encoding="utf-8")
        assert '".mkv"' in texto, f"{nombre}: las extensiones de Rust no incluyen .mkv"


def test_mime_de_mkv():
    assert mime_de(".mkv") == "video/x-matroska"


# --- 2) pipeline real: índice y miniatura -------------------------------------

def test_registrar_indexa_mkv_como_video(tmp_path):
    _crear_mkv(tmp_path / "prueba.mkv")
    cat_path = tmp_path / "cat.db"
    with Catalog(cat_path) as cat:
        r = registrar_carpeta(cat, tmp_path)
        assert r["registrados"] == 1 and r["errores"] == 0, r
        fila = cat.con.execute("SELECT is_video FROM files").fetchone()
        assert fila is not None
        assert int(fila["is_video"]) == 1


def test_miniatura_mkv(tmp_path):
    vid = _crear_mkv(tmp_path / "prueba.mkv")
    raw = thumbs.generar_bytes(vid, 320, es_video=True)
    assert raw and raw.startswith(b"\xff\xd8")  # JPEG SOI


# --- 3) reproducción: motor interno, nunca nativo ------------------------------

def test_video_src_mkv_usa_motor_interno_y_stream_fmp4(tmp_path):
    from visionai.gui_web.api import Api
    from visionai.gui_web.video_engine import disponible

    assert disponible() is True, "motor interno de vídeo no disponible"
    _, cat_path, fid = _catalogar_mkv(tmp_path)

    api = Api(catalogo=cat_path, salida=tmp_path / "out")
    try:
        r = api.video_src(fid)
        # Chromium/WebView2 no decodifica Matroska: nunca debe prometer nativo.
        assert r.get("reproducible") is True
        assert r.get("transcodificar") is True
        assert r.get("modo") != "nativo"
        url = r.get("stream_url") or ""
        assert url.endswith("/stream"), r
        # fMP4 chunked con seek en caliente (mismo contrato que los tests del motor).
        for t_ms in (0, 1000, 200):
            with urllib.request.urlopen(f"{url}?t={t_ms}", timeout=30) as resp:
                assert resp.status == 200
                codec = resp.headers.get("X-VisionAI-Codec") or ""
                assert codec.startswith('video/mp4; codecs="avc1.')
                raw = resp.read(65536)
                assert b"ftyp" in raw and b"moov" in raw and b"moof" in raw
    finally:
        api.cerrar()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg no disponible")
def test_transcodificacion_cache_mkv_a_mp4(tmp_path):
    from visionai.gui_web.api import Api

    _, cat_path, fid = _catalogar_mkv(tmp_path)
    api = Api(catalogo=cat_path, salida=tmp_path / "out")
    try:
        r0 = api.video_preparar(fid)
        assert r0.get("ok") is True, r0
        estado = None
        t0 = time.time()
        while time.time() - t0 < 90:
            estado = api.video_estado_transcod(fid)
            if estado.get("estado") in ("listo", "error", "fallo"):
                break
            time.sleep(0.5)
        assert estado and estado.get("estado") == "listo", estado
        r = api.video_src(fid)
        assert r.get("modo") == "transcodificado"
        assert r.get("ok") is True
        with urllib.request.urlopen(r["src"], timeout=30) as resp:
            assert resp.status == 200
            assert (resp.headers.get("Content-Type") or "") == "video/mp4"
            assert b"ftyp" in resp.read(65536)
    finally:
        api.cerrar()


def test_cors_file_y_loopback_en_media_server(tmp_path):
    """CORS de escritorio: la UI va por file:// (WebView2) y su Origin debe
    recibir ACAO — si no, el fetch del stream interno y el m3u8 de HLS se
    bloquean y el reproductor de PC se queda en «Preparando el vídeo…»
    mientras el móvil (SaturnServer, mismo origen) sí reproduce. Los orígenes
    externos deben seguir sin cabecera."""
    from visionai.gui_web.api import Api
    from visionai.gui_web.video_engine import disponible

    assert disponible() is True, "motor interno de vídeo no disponible"
    _, cat_path, fid = _catalogar_mkv(tmp_path)

    api = Api(catalogo=cat_path, salida=tmp_path / "out")
    try:
        url = api.video_src(fid).get("stream_url")
        assert url, "sin stream_url"

        def acao(origin: str):
            req = urllib.request.Request(url + "?t=0", headers={"Origin": origin})
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read(1024)
                return resp.headers.get("Access-Control-Allow-Origin")

        # UI de escritorio (WebView2 carga index.html por file://)
        assert acao("file://") == "file://"
        assert acao("file:") == "file:"
        # páginas opacas y loopback: comportamiento previo intacto
        assert acao("null") == "null"
        assert acao("http://127.0.0.1:54321") == "http://127.0.0.1:54321"
        # páginas web externas siguen bloqueadas
        assert acao("https://evil.example") is None
    finally:
        api.cerrar()