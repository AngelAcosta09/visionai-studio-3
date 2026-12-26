"""Pruebas de HLS CORS, pHash acelerado en GPU, Mejorar IA local, arranque sin
destello de Aurora, animaciones suaves y retirada de Etiquetas en la UI."""
from __future__ import annotations

import hashlib
import subprocess
import time
import urllib.request
from pathlib import Path

import imagehash
import numpy as np
import pytest
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.engines import dedup, enhance
from visionai.gui_web import app as gui_app
from visionai.gui_web.api import Api
from visionai.gui_web.api_mejora import ApiMejoraMixin
from visionai.gui_web.media_server import MediaServer

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "src" / "visionai" / "gui_web" / "web"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_media_server_cors_para_hls_y_options(tmp_path):
    """hls.js realiza peticiones XHR cross-origin entre puertos de 127.0.0.1:
    sin Access-Control-Allow-Origin fallaba y caía a transcodificación MP4."""
    db = tmp_path / "catalog.db"
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"datos-hls-de-prueba")
    with Catalog(db) as cat:
        fid = cat.add_file(vid, is_video=True)
    srv = MediaServer(db, cache_dir=tmp_path / "cache", thumbs_dir=tmp_path / "thumbs")
    url = srv.start()
    try:
        req_opt = urllib.request.Request(f"{url}{fid}", method="OPTIONS")
        with urllib.request.urlopen(req_opt, timeout=5) as r:
            assert r.status == 204
            assert r.headers.get("Access-Control-Allow-Origin") == "*"
            assert "GET" in (r.headers.get("Access-Control-Allow-Methods") or "")

        with urllib.request.urlopen(f"{url}{fid}", timeout=5) as r:
            assert r.status == 200
            assert r.headers.get("Access-Control-Allow-Origin") == "*"
            assert "Content-Range" in (r.headers.get("Access-Control-Expose-Headers") or "")
    finally:
        srv.stop()


def test_phash_lote_coincide_con_imagehash(tmp_path):
    """El cálculo por lotes (GPU CUDA si existe o CPU) debe ser bit a bit
    equivalente a imagehash.phash."""
    rng = np.random.default_rng(123)
    rutas = []
    for i in range(18):
        p = tmp_path / f"img_{i:02d}.png"
        Image.fromarray(rng.integers(0, 255, (128, 96, 3), dtype=np.uint8)).save(p)
        rutas.append(p)
    lote = dedup.calcular_hashes(rutas, workers=2, compactos=False)
    assert len(lote) == 18
    for p in rutas:
        esperado = imagehash.phash(Image.open(p))
        assert (lote[str(p)] - esperado) == 0


def test_mejora_foto_preview_y_restauracion_sin_tocar_original(tmp_path):
    foto = tmp_path / "vieja.png"
    rng = np.random.default_rng(7)
    Image.fromarray(rng.integers(20, 230, (180, 240, 3), dtype=np.uint8)).save(foto)
    hash_orig = _sha(foto)

    db = tmp_path / "catalog.db"
    salida = tmp_path / "salida"
    with Catalog(db) as cat:
        fid = cat.add_file(foto, width=240, height=180)

    api = Api(catalogo=db, salida=salida)
    try:
        assert isinstance(api, ApiMejoraMixin)
        info = api.mejora_info()
        assert info["ok"] and len(info["candidatos"]) == 1

        prev = api.mejora_preview(fid, "rapido_gpu", "1080p", 80, False, 0)
        assert prev["ok"]
        assert prev["antes"].startswith("data:image/jpeg;base64,")
        assert prev["despues"].startswith("data:image/jpeg;base64,")

        lanz = api.mejora_lanzar(fid, "rapido_gpu", "1080p", 80, False, True, False)
        assert lanz["ok"]
        jid = lanz["job"]["id"]
        fin = time.monotonic() + 30
        job_final = None
        while time.monotonic() < fin:
            cola = api.mejora_cola()["cola"]
            job_final = next((j for j in cola if j["id"] == jid), None)
            if job_final and job_final["estado"] in ("listo", "error"):
                break
            time.sleep(0.05)
        assert job_final and job_final["estado"] == "listo", job_final
        copia = Path(job_final["salida_path"])
        assert copia.is_file()
        assert copia.parent == salida / "mejoradas"
        # Original intacto byte a byte
        assert _sha(foto) == hash_orig
        # Copia registrada y enlazada en SQLite
        with Catalog(db) as cat:
            enlaces = cat.list_enhanced_for(fid)
            assert len(enlaces) == 1
            assert enlaces[0]["file_id"] == job_final["salida_file_id"]
    finally:
        api.cerrar()


@pytest.mark.skipif(not enhance.encontrar_ffmpeg(), reason="ffmpeg no disponible")
def test_mejora_video_por_bloques_y_preview(tmp_path):
    ff = enhance.encontrar_ffmpeg()
    vid = tmp_path / "vhs.mp4"
    subprocess.run([
        ff, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(vid)
    ], check=True)
    hash_orig = _sha(vid)

    db = tmp_path / "catalog.db"
    salida = tmp_path / "salida"
    with Catalog(db) as cat:
        fid = cat.add_file(vid, is_video=True, width=320, height=240, duration=2.0)

    api = Api(catalogo=db, salida=salida)
    try:
        prev = api.mejora_preview(fid, "viejos_7b", "1080p", 75, True, 0.5)
        assert prev["ok"] and prev["despues"].startswith("data:image/jpeg;base64,")

        lanz = api.mejora_lanzar(fid, "rapido_gpu", "1080p", 75, True, True, False)
        assert lanz["ok"]
        jid = lanz["job"]["id"]
        fin = time.monotonic() + 60
        job_final = None
        while time.monotonic() < fin:
            cola = api.mejora_cola()["cola"]
            job_final = next((j for j in cola if j["id"] == jid), None)
            if job_final and job_final["estado"] in ("listo", "error"):
                break
            time.sleep(0.1)
        assert job_final and job_final["estado"] == "listo", job_final
        assert Path(job_final["salida_path"]).is_file()
        assert _sha(vid) == hash_orig
    finally:
        api.cerrar()


def test_ui_sin_etiquetas_con_mejorar_ia_y_sin_destello_aurora(tmp_path):
    # Color de fondo inicial coincide con el tema guardado (no siempre Aurora)
    api = Api(catalogo=tmp_path / "cat.db", salida=tmp_path / "out")
    try:
        api.guardar_ajustes("vaporwave", "oscuro")
        assert gui_app._color_fondo_inicial(api) == "#0d0221"
        api.guardar_ajustes("hyperglass", "claro")
        assert gui_app._color_fondo_inicial(api) == "#F0F0F3"
    finally:
        api.cerrar()

    html = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (WEB / "app.js", WEB / "js" / "vistas_secundarias.js", WEB / "js" / "visor.js")
    )

    # Sin pestaña ni sección de Etiquetas en la UI
    assert 'data-vista="etiquetas"' not in html
    assert 'id="v-etiquetas"' not in html
    assert 'id="cntEtiquetas"' not in html
    assert 'data-accion="tag-add"' not in html

    # Con pestaña Mejorar IA y script anti-destello síncrono
    assert 'data-vista="mejorar"' in html
    assert 'id="v-mejorar"' in html
    assert 'localStorage.getItem("visionai_tema")' in html
    assert 'class="arrancando"' in html

    # Animaciones suaves de arranque y cambio de tema
    assert "body.arrancando .app" in css
    assert "body.listo .app" in css
    assert "body.tema-transicion" in css
    assert "function transicionTema()" in js
    assert "function revelarApp()" in js
    # Paleta exacta de barra de título DWM para los 5 temas × 2 modos (sin rgba(0,0,0,0))
    for tema in ("aurora", "vaporwave", "neu", "hneu", "hyperglass"):
        for modo in ("oscuro", "claro"):
            assert f'"{tema}:{modo}"' in js
    # Reproductor HLS actualiza duración dinámicamente
    assert "durationchange" in js
    assert "LEVEL_UPDATED" in js
    assert "duracionTotal" in js


def test_video_hls_url_incluye_duracion_total(tmp_path):
    db = tmp_path / "cat.db"
    vid = tmp_path / "largo.mp4"
    vid.write_bytes(b"0" * 64)
    with Catalog(db) as cat:
        fid = cat.add_file(vid, is_video=True, duration=125.5)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        res = api.video_hls_url(fid)
        assert res["ok"] and res["duracion_ms"] == 125500 and res["inicio_ms"] == 0
        assert res["src"].endswith(f"/{fid}/hls/index.m3u8")

        res_seek = api.video_hls_url(fid, inicio_ms=45000)
        assert res_seek["ok"] and res_seek["inicio_ms"] == 45000
        assert res_seek["src"].endswith(f"/{fid}/hls/s45000/index.m3u8")
    finally:
        api.cerrar()


@pytest.mark.skipif(not enhance.encontrar_ffmpeg(), reason="ffmpeg no disponible")
def test_hls_salto_libre_genera_tramo_desde_segundo_exacto(tmp_path):
    ff = enhance.encontrar_ffmpeg()
    vid = tmp_path / "largo.mp4"
    subprocess.run([
        ff, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=8",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(vid)
    ], check=True)
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        fid = cat.add_file(vid, is_video=True, duration=8.0)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        r = api.video_hls_preparar(fid, inicio_s=4.0)
        assert r["ok"] and r["inicio_ms"] == 4000
        fin = time.monotonic() + 30
        est = r
        while time.monotonic() < fin:
            est = api.video_hls_estado(fid)
            if est["estado"] in ("streaming", "listo", "error"):
                break
            time.sleep(0.05)
        assert est["estado"] in ("streaming", "listo"), est
        u = api.video_hls_url(fid, 4000)
        assert u["ok"] and "/hls/s4000/index.m3u8" in u["src"]
        with urllib.request.urlopen(u["src"], timeout=5) as resp:
            cuerpo = resp.read().decode("utf-8")
            assert resp.status == 200 and "#EXTM3U" in cuerpo
    finally:
        api.cerrar()
