"""Pruebas de regresión para las 8 mejoras solicitadas:

1. Botones grandes en #selbar + «Seleccionar todo» real (`Api.listar_ids`).
2. Selección por arrastre con ratón (marquee `.drag-box`).
3. Detección y agrupación de rostros: `Pipeline` persiste `face_links` +
   `embeddings('face:...')`, `detectar_y_agrupar_rostros` detecta y agrupa,
   `Api.detectar_rostros` y toast correcto en `pollar()`.
4. Arranque rápido de Mejorar IA (hardware cacheado, consulta indexada).
5. Comparativa dual de ambos vídeos (Antes/Después) en Mejorar IA
   (`mejora_preview_video` + ruta loopback `/media/<token>/mejpreview/`).
6. Tiempo estimado dinámico en `mejEstimar` según perfil, resolución,
   fidelidad, desentrelazar, audio y tamaño del lote.
7. Apertura más rápida de vídeos (paralelo `detalle` + `video_src`,
   `hls_time 1`, precarga asíncrona de `_sim_cache`, silencio ante
   `ConnectionAbortedError` en `MediaServer`).
"""
from __future__ import annotations

import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

import pytest

from visionai.core.catalog import Catalog
from visionai.core.library_analysis import detectar_y_agrupar_rostros
from visionai.core.organize import Pipeline
from visionai.engines.faces import Face
from visionai.gui_web.api import Api
from visionai.gui_web.media_server import MediaServer

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "src" / "visionai" / "gui_web" / "web"


class _FakeClassifier:
    def embed_img(self, img):
        return np.ones(8, dtype=np.float32) / np.sqrt(8)

    def embed_media(self, path):
        return np.ones(8, dtype=np.float32) / np.sqrt(8)

    def zero_shot(self, paths, labels, top_k=3, **kwargs):
        class _R:
            top = [("retrato", 0.9, 0.5)]
        return [_R() for _ in paths]


class _FakeFaceEngine:
    def __init__(self, emb_vec: np.ndarray):
        self._vec = emb_vec.astype(np.float32)

    def rostros_img(self, img):
        return [Face(bbox=(10, 12, 90, 96), det_score=0.95, embedding=self._vec)]

    def rostros(self, path):
        return [Face(bbox=(10, 12, 90, 96), det_score=0.95, embedding=self._vec)]


def _crear_foto(ruta: Path, color=(120, 80, 60)) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (160, 160), color).save(ruta, "JPEG")
    return ruta


def test_pipeline_persiste_face_links_y_embeddings_faciales(tmp_path):
    """Pipeline (Indexar) debe guardar face_links + face:<id> + library_analysis_state."""
    carp = tmp_path / "fotos"
    _crear_foto(carp / "a.jpg", (200, 100, 90))
    _crear_foto(carp / "b.jpg", (90, 100, 200))

    vec = np.zeros(16, dtype=np.float32)
    vec[0] = 1.0
    cat_path = tmp_path / "catalog.db"
    with Catalog(cat_path) as cat:
        pipe = Pipeline(cat, classifier=_FakeClassifier(),
                        face_engine=_FakeFaceEngine(vec), labels=["retrato"])
        pipe.run(carp, workers=1)
        n_links = cat.con.execute("SELECT COUNT(*) FROM face_links").fetchone()[0]
        n_embs = cat.con.execute(
            "SELECT COUNT(*) FROM embeddings WHERE kind LIKE 'face:%'"
        ).fetchone()[0]
        n_state = cat.con.execute(
            "SELECT COUNT(*) FROM library_analysis_state WHERE kind='faces'"
        ).fetchone()[0]
    assert n_links == 2
    assert n_embs == 2
    assert n_state == 2


def test_detectar_y_agrupar_rostros_crea_persona_y_agrupa(tmp_path):
    """detectar_y_agrupar_rostros detecta fotos con n_faces>0 heredadas y crea personas."""
    f1 = _crear_foto(tmp_path / "p1.jpg", (180, 110, 80))
    f2 = _crear_foto(tmp_path / "p2.jpg", (175, 115, 85))
    vec = np.zeros(16, dtype=np.float32)
    vec[3] = 1.0

    cat_path = tmp_path / "catalog.db"
    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=160, height=160, mtime=f1.stat().st_mtime, size=f1.stat().st_size)
        id2 = cat.add_file(f2, is_video=False, width=160, height=160, mtime=f2.stat().st_mtime, size=f2.stat().st_size)
        # Simular catálogo heredado: analyses tiene n_faces=1 pero face_links está vacío
        cat.store_analysis(id1, hash="h1", category="retrato", top3=[], auto_tags=[],
                           decision="organize", reasons=[], quality={}, n_faces=1, face_labels=[0])
        cat.store_analysis(id2, hash="h2", category="retrato", top3=[], auto_tags=[],
                           decision="organize", reasons=[], quality={}, n_faces=1, face_labels=[0])
        stats = detectar_y_agrupar_rostros(
            cat, _FakeFaceEngine(vec), lambda *_: None, lambda: False,
        )
        n_personas = cat.con.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
        n_links = cat.con.execute("SELECT COUNT(*) FROM face_links WHERE person_id IS NOT NULL").fetchone()[0]

    assert stats["rostros"] == 2
    assert stats["personas_creadas"] == 1
    assert n_personas == 1
    assert n_links == 2


def test_api_listar_ids_seleccionar_todo_real(tmp_path):
    """Api.listar_ids devuelve TODOS los ids del filtro activo sin recorte de paginación."""
    cat_path = tmp_path / "catalog.db"
    with Catalog(cat_path) as cat:
        for i in range(15):
            p = _crear_foto(tmp_path / f"img_{i:02d}.jpg")
            fid = cat.add_file(p, is_video=(i % 3 == 0), width=100, height=100, mtime=1000 + i, size=100)
            if i < 4:
                cat.set_favorite(fid, True)
    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        todos = api.listar_ids({})
        assert todos["ok"] is True
        assert todos["total"] == 15
        assert len(todos["ids"]) == 15

        solo_fav = api.listar_ids({"favorito": True})
        assert solo_fav["total"] == 4

        solo_vid = api.listar_ids({"video": True})
        assert solo_vid["total"] == 5
    finally:
        api.cerrar()


def test_mejora_info_cachea_hardware_y_media_server_sirve_mejpreview(tmp_path, monkeypatch):
    """mejora_info cachea estado_hardware y MediaServer sirve /mejpreview/<nombre> con seguridad."""
    cat_path = tmp_path / "catalog.db"
    Catalog(cat_path).close()
    llamadas = {"n": 0}

    def _fake_hw():
        llamadas["n"] += 1
        return {"cuda": True, "gpu": "Fake RTX", "vram_total_gb": 16.0, "vram_libre_gb": 14.0,
                "nvenc": True, "ffmpeg": False, "spandrel": False,
                "pesos_spandrel": [], "pesos_seedvr2": []}

    from visionai.engines import enhance
    monkeypatch.setattr(enhance, "estado_hardware", _fake_hw)

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        r1 = api.mejora_info()
        r2 = api.mejora_info()
        assert r1["ok"] and r2["ok"]
        assert llamadas["n"] == 1, "estado_hardware debe cachearse entre aperturas"
    finally:
        api.cerrar()

    # Verificar ruta loopback /media/<token>/mejpreview/<nombre> y bloqueo de traversal
    prev_dir = tmp_path / "previews"
    prev_dir.mkdir()
    (prev_dir / "orig_1_abc123.mp4").write_bytes(b"FAKE_MP4_BYTES")
    srv = MediaServer(cat_path, mejpreview_dir=prev_dir)
    base = srv.start()
    try:
        with urllib.request.urlopen(f"{base}mejpreview/orig_1_abc123.mp4") as resp:
            assert resp.status == 200
            assert resp.read() == b"FAKE_MP4_BYTES"
        # Nombre inválido / path traversal debe responder 404
        try:
            urllib.request.urlopen(f"{base}mejpreview/..%2Fsecret.mp4")
            assert False, "Debió rechazar path traversal"
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
    finally:
        srv.stop()


def _leer_js_web() -> str:
    """Lee `app.js` junto con todos los módulos dedicados de `web/js/*.js`."""
    partes = [(WEB_DIR / "app.js").read_text(encoding="utf-8")]
    js_dir = WEB_DIR / "js"
    if js_dir.is_dir():
        for p in sorted(js_dir.glob("*.js")):
            partes.append(p.read_text(encoding="utf-8"))
    return "\n".join(partes)


def test_contratos_ui_selbar_arrastre_estimacion_y_video_dual():
    """Verifica contratos HTML/CSS/JS de las 8 mejoras solicitadas."""
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8")
    js = _leer_js_web()

    # 1. Botón Seleccionar todo (reemplaza "Seleccionar todo lo visible") y tamaño amplio
    assert 'title="Seleccionar todo"' in html
    assert 'Seleccionar todo lo visible' not in html
    assert 'min-height:36px' in css
    assert 'listar_ids' in js

    # 2. Selección múltiple por deslizamiento estilo iPhone (sin recuadro)
    assert 'arrastrando-sel' in css
    assert 'instalarArrastreSeleccion' in js
    assert 'aplicarBarrido' in js

    # 3. Botón Detectar rostros en Personas + toast correcto en pollar()
    assert 'data-accion="personas-detectar"' in js
    assert 'detectar_rostros' in js
    assert 't.tipo === "agrupar"' in js

    # 4. Tiempo estimado dinámico + vídeo dual Antes/Después en Mejorar IA
    assert 'mejEstimarItemSeg' in js
    assert 'mejVidAntes' in js and 'mejVidDespues' in js
    assert 'mejora_preview_video' in js
    assert 'mejEstTiempo' in js

    # 5. Apertura paralela de vídeo en abrirVisor
    assert 'promSrc' in js
    assert 'cablegarVideo(visor, id, srcInicial)' in js

    # 6. Ver fotos de una persona dentro de Personas sin salir a Galería
    assert 'grid-persona' in js
    assert 'data-accion="pers-volver"' in js
    assert 'S.pers.abierta' in js

    # 7. Sin badge de temática sobre las miniaturas + botón Mejorar IA en #selbar + limpiar selección al cambiar pestaña
    assert '<span class="ia">' not in js
    assert 'data-accion="sel-mejorar"' in html
    assert 'case "sel-mejorar":' in js
    assert 'vistaConSel' in js

    # 8. Vídeo dual más junto, modo ampliado y pantalla completa + GB a liberar + SeedVR2 + Sync disco
    assert 'id="mejDualExpand"' in js
    assert 'id="mejDualFs"' in js
    assert '.mej-dual-wrap:fullscreen' in css
    assert 'body.mej-expandido' in css
    assert 'fmtEspacioGB' in js
    assert 'Espacio a liberar al borrar todos los duplicados' in js
    assert 'data-v="seedvr2"' in js
    assert 'data-accion="sync-disco"' in js
    assert 'iniciarSyncAutomatico' in js

    # 9. Selección múltiple de carpetas (gestor Rust `#selbarFm`), slider global y «No pertenece» directo en Personas/Visor
    assert 'id="selbarFm"' in html
    assert 'id="btnSelNoPertenece"' in html
    assert 'data-accion="pers-foto-rechazar"' in html
    assert 'data-accion="visor-cara-rechazar"' in js
    assert 'sliderTamHtml(' in js
    assert 'minmax(var(--thumb-w,220px),1fr)' in css
    assert '_precargarVecinosVisor' in js
    assert 'id="visorMedio"' in js
    assert 'id="visorInfo"' in js

    # 10. Arrastre estilo iPhone en carpetas/personas/papelera y Papelera en galería masonry
    assert 'id="selbarPap"' in html
    assert 'data-accion="pap-sel-todo"' in html
    assert 'data-accion="pap-restaurar-sel"' in html
    assert 'data-accion="pap-borrar-sel"' in html
    assert 'grid-papelera' in js
    assert 'figFotoPapelera' in js
    assert 'construirMasonryPapelera' in js
    assert 'data-accion="visor-restaurar"' in js
    assert 'data-accion="visor-borrar-disco"' in js
    assert '.ph .papb' in css
    assert 'modoDragActual' in js
    assert '.folder-card[data-ruta]' in js
    idx_drag_guard = js.index('if (_recienArrastro) { ev.preventDefault(); return; }')
    idx_btn_click = js.index('const btn = ev.target.closest("[data-accion]");')
    assert idx_drag_guard < idx_btn_click, "_recienArrastro debe bloquear clics de data-accion tras arrastrar"

    # 11. Panel derecho colapsable por defecto y desvinculación de subcarpetas en Ajustes
    assert 'visionai_right_colapsada' in html
    assert 'id="btnRightColapsar"' in html
    assert 'data-accion="colapsar-right"' in html
    assert 'body.right-colapsada #colRight' in css
    assert '.right-card.colapsada .rc-body' in css
    assert '.subcarp-tree' in css
    assert 'decorarPanelDerecho' in js
    assert 'sincronizarBtnRight' in js
    assert 'case "colapsar-right":' in js
    assert 'case "right-card-toggle":' in js
    assert 'case "subcarp-toggle":' in js
    assert 'case "carpeta-excluida-quitar":' in js
    assert 'carpetas_subcarpetas' in js

    # 12. Selección múltiple de subcarpetas antes de desvincular y actualizaciones en sitio (sin recargar página)
    assert 'id="subcarpBatchBar"' in js
    assert 'case "subcarp-sel":' in js
    assert 'case "subcarp-desvincular-lote":' in js
    assert 'function quitarItemsEnSitio(' in js
    assert 'function actualizarFavoritoEnSitio(' in js
    assert 'function refrescarBloqueSubcarpEnSitio(' in js
    assert '.sc-chk-btn' in css
    assert '.subcarp-batch' in css

    # 13. Biblioteca local completa con GB, botón volver arriba y vaciado asíncrono de papelera
    assert 'id="bibliotecaPeso"' in html
    assert 'id="btnSubirArriba"' in html
    assert 'data-accion="subir-arriba"' in html
    assert '.btn-top' in css
    assert '#bibliotecaResumen{display:block;font-size:11px;color:var(--mu);white-space:normal' in css
    assert 'papelera_vaciar_tarea' in js
    assert 'case "subir-arriba":' in js
    assert '#bibliotecaPeso' in js

    # 14. Conservación de estado/scroll de pestañas, navegación reorganizada, barra izquierda colapsada,
    #     tamaños ampliados [90..520], ordenar por peso, libro en Álbumes, fotos en Personas, banner Mejorar IA
    assert 'data-vista="indexar"' not in html
    assert html.index('data-vista="duplicados"') < html.index('data-vista="mejorar"')
    assert 'id="i-book"' in html
    assert '<a href="#" data-vista="albumes" aria-label="Álbumes"><svg class="ic"><use href="#i-book"/></svg>' in html
    assert 'if (col !== "0") b.classList.add("nav-colapsada")' in html
    assert 'id="ajSeccionIndexar"' in js
    assert 'renderGestorArchivos' in js
    assert 'id="persIndiceVista"' in js and 'id="persAbiertaVista"' in js
    assert 'id="mejEstadoBanner"' in js
    assert 'case "mej-cancelar-prev":' in js
    assert 'actualizarReservaScroll(' in js
    assert 'min="90" max="520"' in js
    assert '["peso", "Mayor peso"]' in js
    assert '["peso_asc", "Menor peso"]' in js


def test_carpetas_agrupa_fotos_y_videos_con_nombre_padre(tmp_path):
    """Una carpeta con solo Fotos, solo Vídeos o ambas se agrupa con el nombre padre."""
    cat_path = tmp_path / "catalog.db"
    # Caso 1: Viaje_Roma/{Fotos, Vídeos} -> DEBE agruparse como "Viaje_Roma"
    p_foto = _crear_foto(tmp_path / "Viaje_Roma" / "Fotos" / "f1.jpg")
    p_vid = tmp_path / "Viaje_Roma" / "Vídeos" / "v1.mp4"
    p_vid.parent.mkdir(parents=True, exist_ok=True)
    p_vid.write_bytes(b"mp4")

    # Caso 2: Solo_Fotos/Fotos -> DEBE agruparse como "Solo_Fotos"
    p_sf = _crear_foto(tmp_path / "Solo_Fotos" / "Fotos" / "sf1.jpg")

    # Caso 3: Solo_Videos/Videos -> DEBE agruparse como "Solo_Videos"
    p_sv = tmp_path / "Solo_Videos" / "Videos" / "sv1.mp4"
    p_sv.parent.mkdir(parents=True, exist_ok=True)
    p_sv.write_bytes(b"mp4")

    # Caso 4: Mixto/{Fotos, Videos, Documentos} -> NO debe agruparse (tiene 3 subcarpetas)
    p_m1 = _crear_foto(tmp_path / "Mixto" / "Fotos" / "m1.jpg")
    p_m2 = tmp_path / "Mixto" / "Videos" / "m2.mp4"
    p_m2.parent.mkdir(parents=True, exist_ok=True)
    p_m2.write_bytes(b"mp4")
    p_m3 = _crear_foto(tmp_path / "Mixto" / "Documentos" / "m3.jpg")

    with Catalog(cat_path) as cat:
        cat.add_file(p_foto, is_video=False, width=100, height=100, mtime=10, size=100)
        cat.add_file(p_vid, is_video=True, width=100, height=100, mtime=11, size=200)
        cat.add_file(p_sf, is_video=False, width=100, height=100, mtime=12, size=150)
        cat.add_file(p_sv, is_video=True, width=100, height=100, mtime=13, size=250)
        cat.add_file(p_m1, is_video=False, width=100, height=100, mtime=14, size=100)
        cat.add_file(p_m2, is_video=True, width=100, height=100, mtime=15, size=200)
        cat.add_file(p_m3, is_video=False, width=100, height=100, mtime=16, size=100)

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        res = api.carpetas_contenido()
        assert res["ok"] is True
        por_nombre = {c["nombre"]: c for c in res["carpetas"]}
        assert "Viaje_Roma" in por_nombre
        vr = por_nombre["Viaje_Roma"]
        assert vr["agrupada_fv"] is True
        assert vr["fotos"] == 1 and vr["videos"] == 1 and vr["total"] == 2
        assert "Solo_Fotos" in por_nombre and por_nombre["Solo_Fotos"]["agrupada_fv"] is True
        assert "Solo_Videos" in por_nombre and por_nombre["Solo_Videos"]["agrupada_fv"] is True
        # Las 3 subcarpetas de Mixto siguen separadas
        nombres = [c["nombre"] for c in res["carpetas"]]
        assert "Documentos" in nombres
        assert "Mixto" not in nombres
        # Al listar Viaje_Roma con carpeta_recursiva=True salen ambos archivos
        listado = api.listar({"carpeta": vr["ruta"], "carpeta_recursiva": True})
        assert listado["total"] == 2
    finally:
        api.cerrar()


def test_duplicados_incluye_bytes_para_calcular_espacio_recuperable(tmp_path):
    """Cada miembro en duplicados() trae su tamaño real en bytes desde SQLite."""
    cat_path = tmp_path / "catalog.db"
    f1 = _crear_foto(tmp_path / "a.jpg")
    f2 = _crear_foto(tmp_path / "b.jpg")
    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=100, height=100, mtime=10, hash="samehash", size=500_000_000)
        id2 = cat.add_file(f2, is_video=False, width=100, height=100, mtime=11, hash="samehash", size=500_000_000)

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        api._dups = {
            "fuente": "analisis",
            "grupos": [{
                "grupo": 1,
                "tipo": "exacto",
                "miembros": [
                    {"file_id": id1, "path": str(f1), "nombre": "a.jpg", "score": 1.0, "hash": "samehash"},
                    {"file_id": id2, "path": str(f2), "nombre": "b.jpg", "score": 0.9, "hash": "samehash"},
                ],
            }],
        }
        d = api.duplicados()
        assert len(d["grupos"]) == 1
        ms = d["grupos"][0]["miembros"]
        assert all(m["bytes"] == 500_000_000 for m in ms)
    finally:
        api.cerrar()


def test_filtro_video_60fps_y_preview_rapido_sin_minterpolate():
    """60 fps usa framerate multihilo (sin timeout de minterpolate) y preview acota a 1080p."""
    from visionai.engines import enhance
    vf_full = enhance.construir_filtro_video(salida="4k_nativo", fidelidad=80, desentrelazar=True, rife60=True)
    assert "minterpolate" not in vf_full
    assert "framerate=fps=60" in vf_full
    vf_prev = enhance.construir_filtro_video(salida="4k_nativo", fidelidad=80, desentrelazar=True, rife60=True, es_preview=True)
    assert "min(1920,iw)" in vf_prev
    assert "minterpolate" not in vf_prev


def test_listar_tematica_sin_clasificar_y_grupos_grandes(tmp_path):
    """El filtro __sin_clasificar__ devuelve solo archivos sin temática y orden temática funciona rápido."""
    cat_path = tmp_path / "catalog.db"
    f1 = _crear_foto(tmp_path / "clas.jpg")
    f2 = _crear_foto(tmp_path / "sin.jpg")
    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=100, height=100, mtime=10, size=100)
        id2 = cat.add_file(f2, is_video=False, width=100, height=100, mtime=11, size=100)
        cat.store_analysis(id1, hash="h1", category="Playa", top3=[], auto_tags=[],
                           decision="organize", reasons=[], quality={}, n_faces=0, face_labels=[])
    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        r_sin = api.listar({"orden": "tematica", "categoria": "__sin_clasificar__"})
        assert r_sin["total"] == 1
        assert [it["id"] for it in r_sin["items"]] == [id2]
        r_pl = api.listar({"orden": "tematica", "categoria": "Playa"})
        assert r_pl["total"] == 1
        assert [it["id"] for it in r_pl["items"]] == [id1]
    finally:
        api.cerrar()


def test_sr_real_resuelve_modelos_y_restaura_imagen_y_video(tmp_path):
    """Verifica que Real-ESRGAN x4plus y 4x-UltraSharp cargan y mejoran fotos y vídeos en GPU."""
    import subprocess
    from visionai.engines import enhance, sr_models

    peso_esrgan = enhance.resolver_peso_sr("equilibrado_spandrel")
    peso_ultra = enhance.resolver_peso_sr("viejos_7b")
    if peso_esrgan is None or peso_ultra is None:
        pytest.skip("sin pesos locales de Real-ESRGAN / 4x-UltraSharp")
    assert peso_esrgan is not None and "esrgan" in peso_esrgan.name.lower()
    assert peso_ultra is not None and "ultrasharp" in peso_ultra.name.lower()

    # 1) Foto real -> restaurar_foto con Real-ESRGAN x4plus
    foto_in = _crear_foto(tmp_path / "baja.jpg", (90, 140, 180))
    foto_out = tmp_path / "mejorada.jpg"
    res_f = enhance.restaurar_foto(foto_in, foto_out, salida="1080p", fidelidad=90, perfil="equilibrado_spandrel")
    assert foto_out.is_file() and foto_out.stat().st_size > 0
    assert res_f["ancho"] > res_f["ancho_antes"]

    # 2) Vídeo sintético corto (1 s, 320x240, 10 fps) -> preview dual real con Real-ESRGAN
    ff = enhance.encontrar_ffmpeg()
    if ff:
        vid_in = tmp_path / "mini.mp4"
        subprocess.run(
            [ff, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=10",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid_in)],
            check=True, timeout=30,
        )
        p_antes = tmp_path / "antes.mp4"
        p_desp = tmp_path / "desp.mp4"
        res_v = enhance.generar_preview_video(
            vid_in, p_antes, p_desp,
            perfil="equilibrado_spandrel", salida="1080p", fidelidad=85,
            duracion_s=1.0, usar_nvenc=True,
        )
        assert p_antes.is_file() and p_antes.stat().st_size > 0
        assert p_desp.is_file() and p_desp.stat().st_size > 0
        assert "RealESRGAN" in res_v.get("modelo", "")
    sr_models.liberar_cache_sr()


def test_seedvr2_grafo_y_dimensiones_seguras():
    """El grafo SeedVR2 usa los nodos oficiales de ComfyUI y acota resolución para 16 GB VRAM."""
    from visionai.engines import seedvr2
    g = seedvr2._grafo_seedvr2_imagen(
        "visionai_svr2/in.png", "visionai_svr2/out",
        unet="seedvr2_3b_int8_convrot.safetensors",
        vae="seedvr2_ema_vae_fp16.safetensors",
        multiplicador=2.0,
    )
    clases = {n["class_type"] for n in g.values()}
    assert {"LoadImage", "SeedVR2Preprocess", "VAELoader", "UNETLoader",
            "SeedVR2Conditioning", "KSampler", "VAEDecode",
            "SeedVR2PostProcessing", "SaveImage"} <= clases
    in_w, in_h, mult = seedvr2._calc_multiplicador_y_entrada(1920, 1080, 3840, 2160, es_preview=False)
    assert max(in_w, in_h) <= 960
    assert max(in_w, in_h) * mult <= 2600


def test_sincronizar_disco_detecta_nuevos_borrados_modificados_y_protege_desmontadas(tmp_path):
    """sincronizar_disco añade nuevos, retira eliminados, actualiza modificados y protege rutas desmontadas."""
    from visionai.core.sync_disco import sincronizar_disco

    cat_path = tmp_path / "catalog.db"
    carp = tmp_path / "FotosSync"
    f_keep = _crear_foto(carp / "keep.jpg", (100, 100, 100))
    f_del = _crear_foto(carp / "borrar.jpg", (120, 80, 60))
    f_mod = _crear_foto(carp / "mod.jpg", (80, 120, 60))
    carp_desmontada = tmp_path / "UnidadDesconectada"
    f_desm = carp_desmontada / "externo.jpg"

    with Catalog(cat_path) as cat:
        cat.register_linked_folder(carp)
        cat.register_linked_folder(carp_desmontada)
        cat.add_file(f_keep, is_video=False, width=160, height=160, mtime=f_keep.stat().st_mtime, size=f_keep.stat().st_size)
        cat.add_file(f_del, is_video=False, width=160, height=160, mtime=f_del.stat().st_mtime, size=f_del.stat().st_size)
        cat.add_file(f_mod, is_video=False, width=160, height=160, mtime=f_mod.stat().st_mtime - 50, size=10)
        cat.add_file(f_desm, is_video=False, width=160, height=160, mtime=100.0, size=500)

        # Cambios fuera de VisionAI: crear nuevo, borrar uno, modificar otro
        f_new = _crear_foto(carp / "sub" / "nuevo.jpg", (200, 50, 50))
        f_del.unlink()
        Image.new("RGB", (320, 240), (10, 200, 10)).save(f_mod, "JPEG")

        stats = sincronizar_disco(cat)
        assert stats["agregados"] == 1
        assert stats["eliminados"] == 1
        assert stats["actualizados"] == 1
        assert len(stats["omitidas_desmontadas"]) == 1

        rutas = {Path(r["path"]).name for r in cat.con.execute("SELECT path FROM files WHERE in_trash=0")}
        assert "nuevo.jpg" in rutas
        assert "keep.jpg" in rutas
        assert "mod.jpg" in rutas
        assert "borrar.jpg" not in rutas
        # El archivo de la unidad desmontada NO se borró del catálogo
        assert "externo.jpg" in rutas
        assert f_new.is_file()


def test_carpetas_desvincular_y_papelera_en_lote(tmp_path):
    """Permite seleccionar varias carpetas para enviarlas a papelera (deshacible) o desvincularlas en lote."""
    cat_path = tmp_path / "catalog.db"
    c1 = tmp_path / "Lote1"
    c2 = tmp_path / "Lote2"
    c3 = tmp_path / "Queda"
    f1 = _crear_foto(c1 / "a.jpg")
    f2 = _crear_foto(c2 / "sub" / "b.jpg")
    f3 = _crear_foto(c3 / "c.jpg")

    with Catalog(cat_path) as cat:
        cat.register_linked_folder(c1)
        cat.register_linked_folder(c2)
        cat.register_linked_folder(c3)
        cat.add_file(f1, is_video=False, width=100, height=100, mtime=10, size=100)
        cat.add_file(f2, is_video=False, width=100, height=100, mtime=11, size=100)
        cat.add_file(f3, is_video=False, width=100, height=100, mtime=12, size=100)

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        # 1) Papelera en lote de c1 + c2 (recursivo) y restaurar desde papelera
        rp = api.carpetas_papelera_lote([str(c1), str(c2)])
        assert rp["ok"] is True and rp["n"] == 2
        assert api.listar({})["total"] == 1
        en_pap = api.listar({"papelera": True})
        assert en_pap["total"] == 2
        assert api.restaurar([it["id"] for it in en_pap["items"]])["ok"] is True
        assert api.listar({})["total"] == 3

        # 2) Desvincular en lote c1 + c2 (sin tocar disco)
        rd = api.carpetas_desvincular_lote([str(c1), str(c2)])
        assert rd["ok"] is True and rd["eliminados"] == 2
        assert api.listar({})["total"] == 1
        assert f1.is_file() and f2.is_file()
    finally:
        api.cerrar()


def test_desvincular_carpeta_retira_del_catalogo_e_invalida_caches(tmp_path):
    """carpeta_desvincular retira entradas del catálogo, personas huérfanas y limpia cachés sin tocar disco."""
    cat_path = tmp_path / "catalog.db"
    carp_a = tmp_path / "CarpetaA"
    carp_b = tmp_path / "CarpetaB"
    fa = _crear_foto(carp_a / "a1.jpg")
    fb = _crear_foto(carp_b / "b1.jpg")

    with Catalog(cat_path) as cat:
        cat.register_linked_folder(carp_a)
        cat.register_linked_folder(carp_b)
        ida = cat.add_file(fa, is_video=False, width=100, height=100, mtime=10, size=100)
        cat.add_file(fb, is_video=False, width=100, height=100, mtime=11, size=100)
        pid = cat.create_person(None)
        cat.con.execute(
            "INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) VALUES(?,?,?,?,'auto',?)",
            (ida, "[0,0,50,50]", -1, pid, 1.0),
        )
        cat.con.commit()

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        # Calentar cachés antes de desvincular
        assert api.carpetas_contenido()["total"] == 2
        assert len(api.personas_lista()) == 1

        res = api.carpeta_desvincular(str(carp_a))
        assert res["ok"] is True
        assert res["eliminados"] == 1
        # Original en disco INTACTO (const. #3)
        assert fa.is_file()
        # Catálogo y cachés actualizados al instante
        assert api.listar({})["total"] == 1
        assert api.carpetas_contenido()["total"] == 1
        assert len(api.personas_lista()) == 0
        vinculadas = [c["ruta"] for c in api.carpetas_vinculadas()["carpetas"]]
        assert all("CarpetaA" not in r for r in vinculadas)
    finally:
        api.cerrar()


def test_desvincular_subcarpeta_excluye_de_sync_y_permite_reactivar(tmp_path):
    """Desvincular una subcarpeta la retira del catálogo, la excluye del sync y permite volver a incluirla."""
    from visionai.core.registrar import registrar_carpeta
    from visionai.core.sync_disco import sincronizar_disco

    cat_path = tmp_path / "catalog.db"
    raiz = tmp_path / "MiDisco"
    f_ok = _crear_foto(raiz / "Conservar" / "a.jpg")
    f_ex = _crear_foto(raiz / "Privado" / "SubNivel" / "b.jpg")

    with Catalog(cat_path) as cat:
        registrar_carpeta(cat, raiz)

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        # 1) Árbol de subcarpetas bajo la raíz y búsqueda por filtro
        arbol = api.carpetas_subcarpetas(raiz=str(raiz))
        assert arbol["ok"] is True
        por_nom = {s["nombre"]: s for s in arbol["subcarpetas"]}
        assert "Conservar" in por_nom and por_nom["Conservar"]["total"] == 1
        assert "Privado" in por_nom and por_nom["Privado"]["total"] == 1
        assert por_nom["Privado"]["tiene_hijos"] is True

        busq = api.carpetas_subcarpetas(filtro="subnivel")
        assert busq["total"] == 1
        assert busq["subcarpetas"][0]["nombre"] == "SubNivel"

        # 2) Desvincular subcarpeta «Privado» sin tocar disco
        res = api.carpeta_desvincular(str(raiz / "Privado"))
        assert res["ok"] is True and res["eliminados"] == 1
        assert f_ex.is_file()  # const. #3: original intacto en disco
        assert api.listar({})["total"] == 1

        vinc = api.carpetas_vinculadas()
        excl_rutas = [e["ruta"] for e in vinc["excluidas"]]
        assert any("Privado" in r for r in excl_rutas)

        # 3) Sincronizar disco y re-registrar la raíz NO reimportan la subcarpeta excluida
        with Catalog(cat_path) as cat:
            st_sync = sincronizar_disco(cat)
            assert st_sync["agregados"] == 0
            st_reg = registrar_carpeta(cat, raiz)
            assert st_reg["registrados"] == 0
        assert api.listar({})["total"] == 1

        # 4) Volver a incluir la subcarpeta y sincronizar vuelve a leerla
        rq = api.carpeta_excluida_quitar(str(raiz / "Privado"))
        assert rq["ok"] is True and rq["quitada"] is True
        with Catalog(cat_path) as cat:
            st_sync2 = sincronizar_disco(cat)
            assert st_sync2["agregados"] == 1
        assert api.listar({})["total"] == 2
        assert f_ok.is_file()
    finally:
        api.cerrar()


def test_papelera_vaciado_borra_archivos_solo_lectura_y_tarea_asincrona(tmp_path):
    """Vaciar papelera borra incluso archivos solo-lectura, limpia vínculos/portadas y corre sin congelar."""
    import os
    import stat
    import time

    cat_path = tmp_path / "catalog.db"
    f1 = _crear_foto(tmp_path / "normal1.jpg", (50, 90, 140))
    f2 = _crear_foto(tmp_path / "solo_lectura.jpg", (150, 60, 40))
    f3 = _crear_foto(tmp_path / "con_album.jpg", (40, 160, 80))

    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=160, height=160, mtime=f1.stat().st_mtime, size=f1.stat().st_size)
        id2 = cat.add_file(f2, is_video=False, width=160, height=160, mtime=f2.stat().st_mtime, size=f2.stat().st_size)
        id3 = cat.add_file(f3, is_video=False, width=160, height=160, mtime=f3.stat().st_mtime, size=f3.stat().st_size)
        aid = cat.create_album("Viaje")
        cat.add_to_album(aid, id3)
        cat.con.execute("UPDATE albums SET cover_file_id = ? WHERE id = ?", (id3, aid))
        pid = cat.create_person(None)
        cat.con.execute(
            "INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) VALUES(?,?,?,?,'auto',?)",
            (id3, "[0,0,40,40]", -1, pid, 1.0),
        )
        cat.con.commit()

    # Marcar f2 como solo lectura (típico en iCloud / Google Takeout en Windows)
    os.chmod(f2, stat.S_IREAD)
    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        api.papelera([id1, id2, id3])
        snap = api.papelera_instantanea()
        assert snap["total"] == 3
        assert snap["bytes"] > 0

        res = api.papelera_vaciar_tarea(snap["ids"], snap["firma"])
        assert res["ok"] is True
        t0 = time.monotonic()
        while time.monotonic() - t0 < 10.0:
            prog = api.progreso()
            if not prog["activa"]:
                break
            time.sleep(0.05)
        prog = api.progreso()
        assert not prog["activa"]
        assert prog["error"] is None
        out = prog["resultado"]
        assert sorted(out["borrados"]) == sorted([id1, id2, id3])
        assert out["fallidos"] == []
        assert out["bytes_borrados"] > 0
        assert not f1.exists() and not f2.exists() and not f3.exists()
        assert api.listar({"papelera": True})["total"] == 0
        assert len(api.personas_lista()) == 0
    finally:
        if f2.exists():
            os.chmod(f2, stat.S_IWRITE | stat.S_IREAD)
        api.cerrar()


def test_auditoria_p1_p2_cola_gpu_rutas_cors_informe_y_caches(tmp_path, monkeypatch):
    """Regresión para hallazgos P1-1, P1-2, P1-3, P2-2, P2-3 y P2-4 de la auditoría."""
    import json
    import threading
    import time
    from visionai.engines import enhance

    cat_path = tmp_path / "catalog.db"
    salida = tmp_path / "salida"
    f1 = _crear_foto(tmp_path / "a" / "IMG_0001.jpg", (100, 50, 50))
    f2 = _crear_foto(tmp_path / "b" / "IMG_0001.jpg", (50, 100, 50))
    f3 = _crear_foto(tmp_path / "c" / "IMG_0001.jpg", (50, 50, 100))

    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=160, height=160, mtime=10, size=f1.stat().st_size)
        id2 = cat.add_file(f2, is_video=False, width=160, height=160, mtime=11, size=f2.stat().st_size)
        id3 = cat.add_file(f3, is_video=False, width=160, height=160, mtime=12, size=f3.stat().st_size)

    # P1-1: cola GPU secuencial (máx. 1 a la vez), jid únicos y destinos sin colisión
    activos = {"n": 0, "max": 0}
    lock_t = threading.Lock()

    def _fake_restaurar_foto(origen, destino, **_kw):
        with lock_t:
            activos["n"] += 1
            activos["max"] = max(activos["max"], activos["n"])
        time.sleep(0.06)
        Image.new("RGB", (320, 320), (80, 90, 100)).save(destino, "JPEG")
        with lock_t:
            activos["n"] -= 1
        return {"ancho": 320, "alto": 320}

    monkeypatch.setattr(enhance, "restaurar_foto", _fake_restaurar_foto)
    monkeypatch.setattr(enhance, "estado_hardware", lambda: {
        "cuda": True, "gpu": "Fake RTX", "vram_total_gb": 16.0, "vram_libre_gb": 14.0,
        "nvenc": True, "ffmpeg": True, "spandrel": False, "pesos_spandrel": [], "pesos_seedvr2": [],
    })

    api = Api(cat_path, salida=salida)
    try:
        r1 = api.mejora_lanzar(id1, "rapido_gpu", "1080p")
        r2 = api.mejora_lanzar(id2, "rapido_gpu", "1080p")
        r3 = api.mejora_lanzar(id3, "rapido_gpu", "1080p")
        jids = {r1["job"]["id"], r2["job"]["id"], r3["job"]["id"]}
        dests = {r1["job"]["salida_path"], r2["job"]["salida_path"], r3["job"]["salida_path"]}
        assert len(jids) == 3, "Cada trabajo del lote debe tener un jid único"
        assert len(dests) == 3, "Archivos con igual nombre base no deben colisionar en destino"

        t0 = time.monotonic()
        while time.monotonic() - t0 < 5.0:
            cola = api.mejora_cola()["cola"]
            if all(j["estado"] == "listo" for j in cola):
                break
            time.sleep(0.03)
        assert activos["max"] == 1, f"La GPU debe ejecutar 1 trabajo a la vez, no {activos['max']}"

        # P1-2: papelera() invalida _carpetas_cache al instante
        assert api.carpetas_contenido()["total"] >= 3
        api.papelera([id1])
        rutas_carp = [c["ruta"] for c in api.carpetas_contenido()["carpetas"]]
        assert all(str(tmp_path / "a").lower() != r.lower() for r in rutas_carp)

        # P1-3: abrir_archivo rechaza esquemas URI, ejecutables y rutas ajenas
        assert api.abrir_archivo("https://example.com")["ok"] is False
        exe_fake = tmp_path / "mal.exe"
        exe_fake.write_bytes(b"MZ")
        assert api.abrir_archivo(str(exe_fake))["ok"] is False
        ajeno = tmp_path / "fuera.txt"
        ajeno.write_text("hola", encoding="utf-8")
        assert api.abrir_archivo(str(ajeno))["ok"] is False

        # P2-2: informe() genera resumen ligero y lo reutiliza sin re-parsear el manifest
        man_path = salida / "ultimo_manifest.json"
        man_path.write_text(json.dumps({
            "folder": str(tmp_path), "total": 2, "finished_at": 123456.0, "duration_s": 1.2,
            "files": [], "duplicates": [],
        }), encoding="utf-8")
        inf1 = api.informe()
        assert inf1 is not None and (salida / "ultimo_informe_resumen.json").is_file()
        api._manifest_cache = None
        monkeypatch.setattr(api, "_manifest", lambda: (_ for _ in ()).throw(AssertionError("No debió re-leer el manifest")))
        inf2 = api.informe()
        assert inf2 == inf1

        # P2-4: caches_tamano y thumbs_limpiar
        th_dir = salida / "thumbs"
        th_dir.mkdir(parents=True, exist_ok=True)
        (th_dir / "t1.jpg").write_bytes(b"x" * 2048)
        ct = api.caches_tamano()
        assert ct["ok"] is True and ct["thumbs_bytes"] >= 2048
        cl = api.thumbs_limpiar()
        assert cl["ok"] is True and cl["borrados"] >= 1
        assert api.caches_tamano()["thumbs_bytes"] == 0
        assert f2.is_file()
    finally:
        api.cerrar()

    # P2-3: MediaServer permite CORS loopback y bloquea orígenes externos
    vid = tmp_path / "v.mp4"
    vid.write_bytes(b"FAKE_VIDEO")
    with Catalog(cat_path) as cat:
        fid_v = cat.add_file(vid, is_video=True)
    srv = MediaServer(cat_path)
    base = srv.start()
    try:
        req_local = urllib.request.Request(f"{base}{fid_v}", headers={"Origin": "http://127.0.0.1:54321"})
        with urllib.request.urlopen(req_local, timeout=5) as r:
            assert r.headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:54321"
        req_ext = urllib.request.Request(f"{base}{fid_v}", headers={"Origin": "https://evil.example"})
        with urllib.request.urlopen(req_ext, timeout=5) as r:
            assert r.headers.get("Access-Control-Allow-Origin") is None
    finally:
        srv.stop()


def test_orden_peso_personas_fotos_y_preview_estado(tmp_path):
    """Verifica orden por peso (mayor/menor), conteo de fotos en personas y API de estado/cancelación de comparativa."""
    cat_path = tmp_path / "catalog.db"
    f_peq = _crear_foto(tmp_path / "peq.jpg")
    f_med = _crear_foto(tmp_path / "med.jpg")
    f_gde = _crear_foto(tmp_path / "gde.jpg")
    with Catalog(cat_path) as cat:
        id_p = cat.add_file(f_peq, is_video=False, width=100, height=100, mtime=10, size=1_000)
        id_m = cat.add_file(f_med, is_video=False, width=100, height=100, mtime=11, size=50_000)
        id_g = cat.add_file(f_gde, is_video=False, width=100, height=100, mtime=12, size=5_000_000)
        pid = cat.create_person("Ana")
        # 2 rostros en f_peq + 1 en f_gde -> 2 fotos distintas, 3 rostros
        cat.con.execute("INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) VALUES(?,?,?,?,?,?)",
                        (id_p, "[0,0,10,10]", -1, pid, "auto", 1.0))
        cat.con.execute("INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) VALUES(?,?,?,?,?,?)",
                        (id_p, "[20,20,30,30]", -1, pid, "auto", 1.0))
        cat.con.execute("INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) VALUES(?,?,?,?,?,?)",
                        (id_g, "[0,0,10,10]", -1, pid, "auto", 1.0))
        cat.con.commit()

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        desc = api.listar({"orden": "peso"})["items"]
        assert [it["id"] for it in desc] == [id_g, id_m, id_p]
        asc = api.listar({"orden": "peso_asc"})["items"]
        assert [it["id"] for it in asc] == [id_p, id_m, id_g]

        pers = api.personas_lista()
        assert len(pers) == 1
        assert pers[0]["fotos"] == 2
        assert pers[0]["n"] == 3

        st = api.mejora_preview_estado()
        assert st["ok"] is True and st["activa"] is False
        canc = api.mejora_preview_cancelar()
        assert canc["ok"] is True
    finally:
        api.cerrar()


def test_miniaturas_cache_hit_libre_de_scan_y_scroll_rapido(tmp_path, monkeypatch):
    """Aciertos en caché de miniaturas no escanean ni podan; servidor tiene cola amplia y JS acota scroll-reserva."""
    from visionai.gui_web import media_server, thumbs

    assert thumbs.CACHE_MAX_BYTES >= 1024 * 1024 * 1024
    assert media_server._MediaHTTPServer.request_queue_size >= 64

    foto = _crear_foto(tmp_path / "rapid.jpg")
    cache = tmp_path / "thumbs"
    raw1 = thumbs.obtener_bytes(foto, 1, 100.0, 320, cache)
    assert raw1 and raw1[:2] == b"\xff\xd8"

    # En un acierto de caché, _scan y _trim NO deben invocarse jamás (cero bloqueo global)
    def _no_debe_correr(*a, **k):
        raise AssertionError("No debe escanear ni podar en aciertos de caché")

    monkeypatch.setattr(thumbs, "_scan", _no_debe_correr)
    monkeypatch.setattr(thumbs, "_trim", _no_debe_correr)
    raw2 = thumbs.obtener_bytes(foto, 1, 100.0, 320, cache)
    raw3 = thumbs.obtener_bytes_cache(foto, 1, 100.0, 320, cache)
    assert raw2 == raw1 and raw3 == raw1

    # Contratos JS: caché 320+, reintento de imágenes, scroll acotado y catch-up automático
    js = _leer_js_web()
    assert "const TAMS_THUMB = [320, 480, 640];" in js
    assert "im.dataset.thRetry" in js
    assert "function recuperarImagenesRotas(" in js
    assert "function programarCatchupScroll(" in js
    assert "function loteParaScroll(" in js
    assert "1500000" not in js
    assert "anexarThumbs(" in js

    # Restaurar pestaña Galería conserva galeriaLista=true para que el scroll infinito siga cargando
    assert 'if (v === "galeria") {\n    galeriaLista = false;' in js or 'if (v === "galeria") {\r\n    galeriaLista = false;' in js
    idx_rest = js.index("if (puedeRestaurar) {")
    bloque_rest = js[idx_rest:idx_rest + 2200]
    assert 'if (vista === "galeria") {' in bloque_rest
    assert "galeriaLista = true;" in bloque_rest
    assert "if (_huecoScrollSentinel() >= 0) programarCatchupScroll();" in bloque_rest

    # Personas: fusionar y «no son personas» actualizan en sitio sin reiniciar la pestaña
    assert "async function actualizarTarjetasPersonasEnSitio(" in js
    assert "card-saliendo" in js and "card-fusionada" in js
    idx_fus = js.index('case "persona-fusionar":')
    idx_sel = js.index('case "pers-sel":')
    bloque_pers = js[idx_fus:idx_sel]
    assert 'renderVista("personas")' not in bloque_pers
    assert "actualizarTarjetasPersonasEnSitio([id], [op.pid], true)" in bloque_pers
    assert "actualizarTarjetasPersonasEnSitio(origenes, [op.pid], true)" in bloque_pers
    assert "actualizarTarjetasPersonasEnSitio([], ids)" in bloque_pers

    # personas_lista oculta anónimas vacías tras «no son personas» (conservando filas para Deshacer)
    db_p = tmp_path / "pers_vacias.db"
    fp = _crear_foto(tmp_path / "p_face.jpg")
    with Catalog(db_p) as cat:
        fid = cat.add_file(fp, is_video=False, width=100, height=100, mtime=1, size=100)
        pid_anon = cat.create_person(None)
        pid_nom = cat.create_person("Luis")
        cat.add_face_link(fid, (0, 0, 10, 10), pid_anon, "auto")
    api_p = Api(db_p, salida=tmp_path / "out_p")
    try:
        assert {p["id"] for p in api_p.personas_lista()} == {pid_anon, pid_nom}
        assert api_p.personas_rechazar([pid_anon])["ok"] is True
        # Anónima rechazada desaparece de la vista, pero la nombrada sigue visible
        assert [p["id"] for p in api_p.personas_lista()] == [pid_nom]
        assert api_p.estado()["personas"] == 1
        # Deshacer la restaura íntegra
        assert api_p.deshacer()["ok"] is True
        assert {p["id"] for p in api_p.personas_lista()} == {pid_anon, pid_nom}
    finally:
        api_p.cerrar()


def test_sistema_temas_extensible_y_cache_negativa_thumbs(tmp_path, monkeypatch):
    """Un archivo JSON nuevo en custom/ se descubre solo, sanea tokens y persiste en ajustes."""
    import json
    from visionai.gui_web import media_server, themes_registry

    custom = tmp_path / "custom"
    custom.mkdir()
    # Plantilla con guión bajo debe ignorarse
    (custom / "_ignorar.json").write_text(json.dumps({"id": "ignorado", "nombre": "No"}), encoding="utf-8")
    # Tema nuevo válido con intento de token peligroso que debe descartarse
    (custom / "synth_neon.json").write_text(json.dumps({
        "id": "synth_neon",
        "nombre": "Synth Neon",
        "descripcion": "Tema de prueba",
        "muestra": "linear-gradient(135deg,#f0f,#0ff)",
        "fondos": {"oscuro": "#110022", "claro": "#FBF5FF"},
        "tokens": {
            "oscuro": {"--acc1": "#ff00cc", "malo": "red", "--malo2": "x}</style>"},
            "claro": {"--acc1": "#990077"},
        },
    }), encoding="utf-8")

    temas = themes_registry.cargar_temas(custom_dir=custom)
    ids = [t["id"] for t in temas]
    assert "aurora" in ids and "vaporwave" in ids and "hneu" in ids
    assert "synth_neon" in ids
    assert "ignorado" not in ids
    sn = next(t for t in temas if t["id"] == "synth_neon")
    assert sn["personalizado"] is True
    assert sn["tokens"]["oscuro"] == {"--acc1": "#ff00cc"}
    assert themes_registry.fondo_tema("synth_neon", "oscuro", custom_dir=custom) == "#110022"
    assert themes_registry.fondo_tema("Synth Neon", "claro", custom_dir=custom) == "#FBF5FF"

    # Persistir tema personalizado a través de Api.guardar_ajustes
    monkeypatch.setattr(themes_registry, "CUSTOM_THEMES_DIR", custom)
    db_t = tmp_path / "temas.db"
    with Catalog(db_t):
        pass
    api_t = Api(db_t, salida=tmp_path / "out_t")
    try:
        res_g = api_t.guardar_ajustes("synth_neon", "oscuro")
        assert res_g["ok"] is True and res_g["tema"] == "synth_neon"
        assert api_t._ajustes_web()["tema"] == "synth_neon"
        tl = api_t.temas_lista()
        assert tl["ok"] is True and any(t["id"] == "synth_neon" for t in tl["temas"])
    finally:
        api_t.cerrar()

    # Caché negativa de miniaturas en media_server
    cf = media_server._CacheFallos(ttl=60.0)
    assert cf.es_fallo((1, 10.0, 320)) is False
    cf.marcar((1, 10.0, 320))
    assert cf.es_fallo((1, 10.0, 320)) is True
    cf.limpiar()
    assert cf.es_fallo((1, 10.0, 320)) is False


def test_virtualizacion_bidireccional_e_hibernacion_de_pestanas():
    """Verifica el módulo de descarga de bloques fuera de pantalla y su cableado en HTML, CSS y app.js."""
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    html = (web_dir / "index.html").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    app_js = _leer_js_web()

    # 1) index.html carga virtual_chunks.js antes de app.js
    idx_v = html.index('src="js/virtual_chunks.js')
    idx_a = html.index('src="app.js')
    assert idx_v < idx_a

    # 2) virtual_chunks.js expone el API completo y libera <img> y DOM al desmontar
    for simbolo in (
        "crearHtmlColumna",
        "anexarChunkEnColumna",
        "actualizarVista",
        "programarBarrido",
        "hibernarVista",
        "recalibrarAncho",
        "quitarItems",
        "limpiarContenedor",
        'removeAttribute("src")',
        'el.innerHTML = ""',
    ):
        assert simbolo in vjs, f"Falta {simbolo} en virtual_chunks.js"

    # 3) app.css aplica contención estricta a bloques desmontados y content-visibility a tarjetas
    assert ".masonry-cols .mcol-chunk" in css
    assert '.masonry-cols .mcol-chunk[data-mounted="0"]' in css
    assert "contain: strict;" in css
    assert "content-visibility:auto" in css
    assert "body.scrolling .ph,body.scrolling .folder-card,body.scrolling .card-t{pointer-events:none}" in css

    # 4) app.js cablea hibernación, barrido de scroll, limpieza y sincronización de borrados/redimensionado
    for llamada in (
        "VisionAIVirtual.hibernarVista(secAnt)",
        "VisionAIVirtual.actualizarVista(contScroll, true)",
        "VisionAIVirtual.programarBarrido(secAct)",
        "VisionAIVirtual.actualizarVista(secAct, true)",
        "VisionAIVirtual.quitarItems(sec, quitar)",
        "VisionAIVirtual.recalibrarAncho(grid, colW)",
        "VisionAIVirtual.limpiarContenedor(contAb)",
        "VisionAIVirtual.ordenVisualGrid(grid, lista)",
        "_sincronizarEstadoProg(",
        "visibilitychange",
    ):
        assert llamada in app_js, f"Falta {llamada} en app.js"
    assert "anexarGridUniforme" in vjs

    # 5) Progreso flotante desplaza #btnSubirArriba y personas.js virtualiza su rejilla
    pers_js = (web_dir / "js" / "personas.js").read_text(encoding="utf-8")
    aj_js = (web_dir / "js" / "ajustes.js").read_text(encoding="utf-8")
    assert "body.prog-on:not(.prog-colapsado) .btn-top" in css
    assert "body.app-oculta" in css
    assert ".vgrid-chunk[data-mounted=\"0\"]" in css
    assert 'crearHtmlGridUniforme("personas-grid"' in pers_js
    assert "filtrarChunks(" in pers_js
    assert "ordenVisualGrid" in vjs and "data-hib-src" in vjs
    assert 'mod.siglip2 ? "pesos encontrados (GPU)."' in aj_js


def test_dinov2_disponible_y_pool_ro_media_server(tmp_path):
    """DINOv2-small está descargado en local y MediaServer reutiliza conexiones RO por hilo."""
    from visionai.engines import visual_embed
    from visionai.gui_web.media_server import MediaServer

    if not visual_embed.available():
        pytest.skip("sin pesos locales de DINOv2-small")

    cat_path = tmp_path / "pool.db"
    foto = _crear_foto(tmp_path / "p.jpg")
    with Catalog(cat_path) as cat:
        fid = cat.add_file(foto, is_video=False, width=160, height=160, mtime=10.0, size=foto.stat().st_size)
    srv = MediaServer(cat_path, thumbs_dir=tmp_path / "thumbs")
    srv.start()
    try:
        assert srv._srv.pool_ro is not None
        with urllib.request.urlopen(f"{srv.url_thumbs}{fid}?tam=320", timeout=5) as r:
            assert r.status == 200 and r.read()[:2] == b"\xff\xd8"
        # Limpiar caché de filas y forzar segunda consulta usando la conexión RO reutilizada
        srv._srv.cache_filas.limpiar()
        with urllib.request.urlopen(f"{srv.url_thumbs}{fid}?tam=320", timeout=5) as r2:
            assert r2.status == 200
    finally:
        srv.stop()
    assert srv._srv is None


def test_acciones_ligeras_con_tarea_pesada_progreso_colapsable_y_reorganizar_rostros(tmp_path):
    """Acciones ligeras («no pertenece», asociar) corren incluso con una tarea pesada activa;
    el progreso es colapsable hacia la derecha; y reorganizar_rostros limpia intrusos y duplicadas."""
    import numpy as np
    from visionai.core.library_analysis import reorganizar_rostros
    from visionai.gui_web.media_server import MediaServer

    # 1) Contratos UI de tira colapsable hacia la derecha y botón Reorganizar rostros
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    html = (web_dir / "index.html").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    app_js = _leer_js_web()
    pers_js = (web_dir / "js" / "personas.js").read_text(encoding="utf-8")
    assert 'id="progToggle"' in html and 'id="progPct"' in html
    assert ".prog.colapsado" in css and ".prog-tab" in css
    assert "body.prog-on:not(.prog-colapsado) .btn-top" in css
    assert "_setProgColapsado" in app_js and "attrsThumbFace" in app_js
    assert 'data-accion="reorganizar-rostros"' in pers_js and "attrsThumbFace(" in pers_js

    # 2) Acciones ligeras NO se bloquean aunque haya un proceso pesado activo (self._tarea["activa"] = True)
    cat_path = tmp_path / "ligeras.db"
    f1 = _crear_foto(tmp_path / "f1.jpg")
    f2 = _crear_foto(tmp_path / "f2.jpg")
    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=160, height=160, mtime=10.0, size=100)
        id2 = cat.add_file(f2, is_video=False, width=160, height=160, mtime=11.0, size=100)
        p1 = cat.create_person("Ana")
        p2 = cat.create_person("Luis")
        l1 = cat.add_face_link(id1, (20, 20, 100, 100), p1, "auto")
        l2 = cat.add_face_link(id2, (15, 15, 95, 95), p1, "auto")
        cat.store_embedding(id1, f"face:{l1}", np.array([1.0, 0.0, 0.0], dtype=np.float32))
        cat.store_embedding(id2, f"face:{l2}", np.array([1.0, 0.0, 0.0], dtype=np.float32))

    api = Api(cat_path, salida=tmp_path / "out_lig")
    try:
        # Simular proceso pesado en curso (p. ej. duplicados o detección masiva)
        api._tarea["activa"] = True
        api._tarea["tipo"] = "duplicados"

        r_rej = api.caras_rechazar([id1], p1)
        assert r_rej["ok"] is True and r_rej.get("directo") is True and r_rej["cambios"] == 1

        r_aso = api.caras_asociar([id2], p2)
        assert r_aso["ok"] is True and r_aso.get("directo") is True and r_aso["cambios"] == 1

        # Coexistencia (semántica nueva de _asociar_directo con link_ids=None): al
        # asociar a Luis NO se sobrescribe el enlace de Ana en id2. Ana conserva su
        # recorte facial real; Luis queda con un enlace manual sin bbox, así que su
        # portada_bbox es None y la tarjeta cae a la miniatura completa.
        lista_p = {p["id"]: p for p in api.personas_lista()}
        assert lista_p[p1]["portada_bbox"] == [15, 15, 95, 95]  # Ana intacta (no pisada)
        assert lista_p[p2]["portada_bbox"] is None               # Luis coexiste sin bbox propio
    finally:
        api._tarea["activa"] = False
        api.cerrar()

    # 3) Recorte facial HTTP (?face=x1,y1,x2,y2) en MediaServer
    srv = MediaServer(cat_path, thumbs_dir=tmp_path / "thumbs_face")
    srv.start()
    try:
        with urllib.request.urlopen(f"{srv.url_thumbs}{id2}?tam=320&face=15,15,95,95", timeout=5) as resp:
            assert resp.status == 200
            assert "-f15_15_95_95" in resp.headers.get("ETag", "")
            assert resp.read()[:2] == b"\xff\xd8"
    finally:
        srv.stop()

    # 4) reorganizar_rostros expulsa intrusos (outlier) y fusiona personas anónimas duplicadas
    cat_r = tmp_path / "reorg.db"
    v_ana = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    v_ana2 = np.array([0.96, 0.28, 0.0, 0.0], dtype=np.float32)
    v_intruso = np.array([0.0, 0.0, 1.0, 0.0], dtype=np.float32)
    with Catalog(cat_r) as cat:
        p_grande = cat.create_person(None)
        p_duplicada = cat.create_person(None)
        for i in range(4):
            fp = _crear_foto(tmp_path / f"a{i}.jpg")
            fid = cat.add_file(fp, is_video=False, width=160, height=160, mtime=10.0 + i, size=100)
            lid = cat.add_face_link(fid, (10, 10, 90, 90), p_grande, "auto")
            cat.store_embedding(fid, f"face:{lid}", v_ana)
        # Intruso ortogonal metido por el antiguo encadenamiento
        fi = _crear_foto(tmp_path / "intr.jpg")
        fidi = cat.add_file(fi, is_video=False, width=160, height=160, mtime=20.0, size=100)
        lidi = cat.add_face_link(fidi, (10, 10, 90, 90), p_grande, "auto")
        cat.store_embedding(fidi, f"face:{lidi}", v_intruso)
        # Persona anónima duplicada (mismo rostro)
        fd = _crear_foto(tmp_path / "dup.jpg")
        fidd = cat.add_file(fd, is_video=False, width=160, height=160, mtime=30.0, size=100)
        lidd = cat.add_face_link(fidd, (10, 10, 90, 90), p_duplicada, "auto")
        cat.store_embedding(fidd, f"face:{lidd}", v_ana2)

        st = reorganizar_rostros(cat, lambda *a: None, lambda: False)
        assert st["expulsados"] == 1
        assert st["fusionadas"] == 1
        # El intruso fue separado a otra persona, mientras la duplicada se unió a p_grande
        pid_intruso = cat.links_for_file(fidi)[0]["person_id"]
        pid_dup = cat.links_for_file(fidd)[0]["person_id"]
        assert pid_intruso != p_grande
        assert pid_dup == p_grande


def test_auditoria_completa_albumes_dups_cache_portada_modo_etiquetar_y_papelera(tmp_path):
    """Regresión integral: deduplicación en álbumes/personas, fusión al crear persona,
    portada de persona, duplicados por carpeta desde caché, Modo Etiquetar persistente,
    papelera sin bloqueo durante IA y contratos UI (cuadrícula perfecta, recuadros faciales,
    renombrado de persona sin tocar h1, quitar temática sin pantalla en blanco)."""
    import numpy as np

    cat_path = tmp_path / "integral.db"
    carp_a = tmp_path / "CarpA"
    carp_b = tmp_path / "CarpB"
    f1 = _crear_foto(carp_a / "uno.jpg", (120, 80, 40))
    f2 = _crear_foto(carp_b / "uno_copia.jpg", (120, 80, 40))
    f3 = _crear_foto(carp_a / "sin_cara.jpg", (40, 120, 180))
    f_pap = _crear_foto(carp_a / "borrar.jpg", (200, 30, 30))

    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=160, height=160, mtime=10.0, size=f1.stat().st_size)
        id2 = cat.add_file(f2, is_video=False, width=160, height=160, mtime=11.0, size=f2.stat().st_size)
        id3 = cat.add_file(f3, is_video=False, width=160, height=160, mtime=12.0, size=f3.stat().st_size)
        id_pap = cat.add_file(f_pap, is_video=False, width=160, height=160, mtime=13.0, size=f_pap.stat().st_size)
        p_anon = cat.create_person(None)
        l1 = cat.add_face_link(id1, (20, 20, 100, 100), p_anon, "auto")
        cat.store_embedding(id1, f"face:{l1}", np.array([1.0, 0.0, 0.0], dtype=np.float32))

    api = Api(cat_path, salida=tmp_path / "out_int")
    try:
        # 1) Álbumes: nunca duplica y reporta ya_estaban
        alb = api.album_crear("Favoritos")
        assert alb["ok"] is True
        ra1 = api.album_anadir([id1, id1, id2], alb["id"])
        assert ra1["n"] == 2 and ra1["ya_estaban"] == 0
        ra2 = api.album_anadir([id1, id3], alb["id"])
        assert ra2["n"] == 1 and ra2["ya_estaban"] == 1

        # 2) Crear persona nueva sobre foto de persona anónima -> fusiona previa y permite fotos sin rostro
        rc = api.caras_crear_y_asociar([id1, id3], "Riley Reid", True)
        assert rc["ok"] is True and rc["directo"] is True and rc["fusionadas"] == 1
        pid_nueva = rc["person_id"]
        # Volver a asociar las mismas fotos no crea duplicados
        rc_dup = api.caras_asociar([id1, id3], pid_nueva)
        assert rc_dup["cambios"] == 0 and rc_dup["ya_estaban"] == 2

        # 3) Elegir foto de portada de la persona
        rp = api.persona_portada(pid_nueva, id3)
        assert rp["ok"] is True and rp["portada_id"] == id3
        p_info = next(p for p in api.personas_lista() if p["id"] == pid_nueva)
        assert p_info["portada_id"] == id3

        # 4) Modo Etiquetar: solo_sin_revisar oculta revisadas (id1, id3) y tras confirmar id2 desaparece
        pend1 = api.listar({"solo_sin_revisar": True})
        ids_p1 = {it["id"] for it in pend1["items"]}
        assert id2 in ids_p1 and id1 not in ids_p1 and id3 not in ids_p1
        ok_rev = api.archivo_confirmar_etiquetado([id2], True)
        assert ok_rev["ok"] is True and ok_rev["n"] == 1
        pend2 = api.listar({"solo_sin_revisar": True})
        assert id2 not in {it["id"] for it in pend2["items"]}
        # Sin solo_sin_revisar siguen existiendo todas (nunca borradas)
        assert {it["id"] for it in api.listar({})["items"]} >= {id1, id2, id3}

        # 5) Papelera se puede vaciar incluso con una tarea pesada de detección de rostros activa
        api.papelera([id_pap])
        snap = api.papelera_instantanea()
        api._tarea["activa"] = True
        api._tarea["tipo"] = "detectar_rostros"
        rv = api.papelera_vaciar_tarea(snap["ids"], snap["firma"])
        assert rv["ok"] is True and rv.get("directo") is True
        assert not f_pap.exists()
        api._tarea["activa"] = False

        # 6) Duplicados por carpeta filtra al instante sobre análisis previo sin reescanear
        api._dups = {
            "fuente": "catalogo",
            "grupos": [{
                "grupo": 0, "tipo": "exacto",
                "miembros": [
                    {"file_id": id1, "path": str(f1), "nombre": "uno.jpg", "carpeta": str(carp_a), "score": 0.9, "mejor": True},
                    {"file_id": id2, "path": str(f2), "nombre": "uno_copia.jpg", "carpeta": str(carp_b), "score": 0.8, "mejor": False},
                ],
            }],
        }
        rd = api.duplicados_carpeta_en_otras(str(carp_a), True, False)
        assert rd["ok"] is True and rd.get("directo") is True and rd.get("desde_cache") is True
        assert rd["grupos"] == 1
    finally:
        api._tarea["activa"] = False
        api.cerrar()

    # 7) Contratos UI de todas las mejoras y correcciones
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    assert "$(\"#persAbiertaVista h1\")" in app_js
    assert 'case "visor-tematica-quitar":' in app_js
    idx_vtq = app_js.index('case "visor-tematica-quitar":')
    assert 'renderVista("galeria"' not in app_js[idx_vtq:idx_vtq + 500]
    assert 'marcarOtrasVistasSucias(["albumes"])' in app_js
    assert 'data-accion="grid-perfecto-toggle"' in app_js
    assert 'data-accion="modo-etiquetar"' in app_js
    assert 'data-accion="visor-persona-anadir"' in app_js
    assert 'data-accion="visor-persona-portada"' in app_js
    assert 'data-accion="dups-reanalizar-carpeta"' in app_js
    assert 'safe("detectar_rostros", true)' in app_js
    assert ".visor-face-box" in css and "body.grid-perfecto" in css
    assert "reagruparVgrids" in vjs and "VGRID_FILAS_POR_CHUNK" in vjs


def test_albumes_lote_duplicados_y_rostros_en_paralelo_y_vgrid_sin_huecos(tmp_path):
    """Álbumes: borrado en lote y clic en tarjeta sin botón abrir; Ajustes: duplicados + rostros
    en paralelo; vgrid usa ResizeObserver + --vgrid-cols explícito; Duplicados sin overflow clipping."""
    import time
    import numpy as np
    from visionai.engines.faces import Face

    cat_path = tmp_path / "par.db"
    f1 = _crear_foto(tmp_path / "d1.jpg", (90, 90, 90))
    f2 = _crear_foto(tmp_path / "d2.jpg", (90, 90, 90))
    with Catalog(cat_path) as cat:
        cat.add_file(f1, is_video=False, width=160, height=160, mtime=10.0, size=f1.stat().st_size)
        cat.add_file(f2, is_video=False, width=160, height=160, mtime=11.0, size=f2.stat().st_size)

    class _FakeFaceEngine:
        def rostros_img(self, img):
            return [Face((10, 10, 90, 90), 0.95, np.array([1.0, 0.0, 0.0], dtype=np.float32))]

    api = Api(cat_path, salida=tmp_path / "out_par", face_engine=_FakeFaceEngine())
    try:
        # 1) albums_borrar_lote borra varios álbumes de golpe sin tocar fotos
        a1 = api.album_crear("Alb1")["id"]
        a2 = api.album_crear("Alb2")["id"]
        a3 = api.album_crear("Alb3")["id"]
        rb = api.albums_borrar_lote([a1, a2])
        assert rb["ok"] is True and rb["n"] == 2
        assert [a["id"] for a in api.albums_lista()] == [a3]
        assert f1.is_file() and f2.is_file()

        # 2) duplicados_y_rostros corre ambos motores en paralelo en una sola tarea
        res = api.duplicados_y_rostros(incluir_videos=True)
        assert res["ok"] is True
        t0 = time.monotonic()
        while time.monotonic() - t0 < 15.0:
            prog = api.progreso()
            if not prog["activa"]:
                break
            time.sleep(0.05)
        prog = api.progreso()
        assert not prog["activa"]
        assert prog["error"] is None
        out = prog["resultado"]
        assert out["grupos"] >= 1
        assert out["rostros"] == 2
        assert out["personas_creadas"] == 1
    finally:
        api.cerrar()

    # 3) Contratos UI: --vgrid-cols + ResizeObserver, sin overflow:hidden en .dup-m,
    #    álbum sin botón ojo y botón dups-y-rostros en Ajustes
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    html = (web_dir / "index.html").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    aj_js = (web_dir / "js" / "ajustes.js").read_text(encoding="utf-8")
    app_js = _leer_js_web()
    assert 'id="selbarAlb"' in html
    assert "repeat(var(--vgrid-cols" in css
    assert ".dup-m{margin:0;min-width:0;overflow:visible}" in css
    assert "ResizeObserver" in vjs and "--vgrid-cols" in vjs
    assert 'data-accion="dups-y-rostros"' in aj_js
    assert 'data-accion="album-borrar-lote"' in html and 'case "album-borrar-lote":' in app_js
    idx_ra = app_js.index("async function renderAlbumes()")
    bloque_alb = app_js[idx_ra:idx_ra + 1500]
    assert 'ic("eye")' not in bloque_alb
    assert 'data-accion="album-abrir"' in bloque_alb
    assert 'data-accion="album-sel-toggle"' in bloque_alb


def test_subcarp_colapsable_album_contenedor_personas_fusion_y_fix_renombrar():
    """Verifica las 4 mejoras UX de la tanda actual:
    1) Subcarpetas desvinculadas colapsables por defecto en Ajustes.
    2) Álbumes con contenedor interno propio (#albIndiceVista / #albAbiertaVista), sin redirigir a Galería.
    3) Tarjetas de Personas clicables completas (sin botón ojo) + fusión desde 1 persona con buscador.
    4) Fix del doble diálogo al pulsar Enter renombrando dentro de una persona.
    """
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    pers_js = (web_dir / "js" / "personas.js").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    html = (web_dir / "index.html").read_text(encoding="utf-8")

    # 1) Subcarpetas desvinculadas colapsables por defecto
    assert 'data-accion="subcarp-excl-toggle"' in app_js
    assert 'case "subcarp-excl-toggle":' in app_js
    assert "exclAbierta: false" in app_js
    assert ".subcarp-excl-toggle" in css and ".subcarp-excl-body[hidden]" in css

    # 2) Álbumes con contenedor interno propio (sin go("galeria"))
    assert 'id="albIndiceVista"' in app_js and 'id="albAbiertaVista"' in app_js
    assert 'id="grid-album"' in app_js and 'data-accion="album-volver"' in app_js
    assert "async function cargarMasAlbum()" in app_js
    assert 'case "album-volver":' in app_js and 'case "album-quitar-sel":' in app_js
    idx_aa = app_js.index('case "album-abrir":')
    idx_av = app_js.index('case "album-volver":')
    assert 'go("galeria"' not in app_js[idx_aa:idx_av]

    # 3) Personas: tarjeta clicable completa (sin botón ojo), modo selección y fusión con 1+ personas
    idx_tp = pers_js.index("function _tarjetaPersonaHtml(p)")
    bloque_tp = pers_js[idx_tp:idx_tp + 1200]
    assert 'data-accion="persona-fotos"' in bloque_tp
    assert 'data-accion="pers-sel"' in bloque_tp
    assert 'ic("eye")' not in bloque_tp
    assert 'data-accion="pers-modo-sel"' in pers_js
    assert 'case "pers-modo-sel":' in app_js
    idx_fl = app_js.index('case "pers-fusionar-lote":')
    idx_rl = app_js.index('case "pers-rechazar-lote":')
    bloque_fl = app_js[idx_fl:idx_rl]
    assert "ids.length < 2" not in bloque_fl
    assert "permitirCrear: true" in bloque_fl
    assert "Fusionar con…" in html

    # 4) Fix del doble diálogo al pulsar Enter al renombrar una persona
    idx_dp = app_js.index("function dlgPrompt(")
    bloque_dp = app_js[idx_dp:idx_dp + 1600]
    assert "e.preventDefault();" in bloque_dp and "e.stopPropagation();" in bloque_dp
    idx_cd = app_js.index("function cerrarDialogo()")
    bloque_cd = app_js[idx_cd:idx_cd + 600]
    assert "setTimeout(() => _restaurarFoco(prev), 0)" in bloque_cd
    idx_pr = app_js.index('case "persona-renombrar":')
    idx_pb = app_js.index('case "persona-borrar":')
    bloque_pr = app_js[idx_pr:idx_pb]
    assert '$$("#persAbiertaVista [data-n]")' in bloque_pr


def test_personas_scroll_borrado_visor_scroll_y_responsive():
    """Verifica:
    1) persona-borrar usa actualizarTarjetasPersonasEnSitio (no reaparece tras hibernar/volver).
    2) _restaurarIndiceScroll + VisionAIVirtual.ubicarItem anclan la tarjeta al salir de una persona.
    3) Visor con .visor-info-scroll desplazable + .visor-acc fija + filas agrupadas .visor-face-row.
    4) Responsive: la barra lateral nunca desaparece (rail compacto <=768px) y el visor adapta a <=768px / <=680px alto.
    """
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")

    # 1) Borrar persona sincroniza chunks virtuales (no reaparece al entrar/salir de otra persona)
    idx_pb = app_js.index('case "persona-borrar":')
    idx_pf = app_js.index('case "persona-fusionar":')
    bloque_pb = app_js[idx_pb:idx_pf]
    assert "actualizarTarjetasPersonasEnSitio([id], [], false)" in bloque_pb
    assert "card.remove()" not in bloque_pb

    # 2) Restauración de scroll anclada a la tarjeta pulsada
    assert "function _restaurarIndiceScroll(" in app_js
    assert "function ubicarItem(" in vjs and "ubicarItem," in vjs
    idx_pv = app_js.index('case "pers-volver":')
    bloque_pv = app_js[idx_pv:idx_pv + 1200]
    assert "_restaurarIndiceScroll(" in bloque_pv

    # 3) Visor: contenedor desplazable + pie fijo + rostros agrupados en filas ordenadas
    assert 'class="visor-info-scroll"' in app_js
    assert 'class="visor-face-list"' in app_js and 'class="visor-face-row' in app_js
    assert 'class="visor-sec-acc"' in app_js
    assert ".visor-info-scroll{" in css and "grid-template-rows:minmax(0,1fr)" in css
    assert ".visor-face-row{" in css

    # 4) Responsive en ventanas estrechas y bajas
    assert ".col-side{display:none}" not in css
    assert "@media (max-width:768px)" in css or "@media (max-width: 768px)" in css
    assert "@media (max-height:680px)" in css or "@media (max-height: 680px)" in css


def test_reasignar_persona_y_recuadro_rostro_manual_con_deshacer(tmp_path):
    """Cambiar una foto de una persona a otra, descartar falsos positivos sueltos
    y trazar un recuadro facial manual en el visor con soporte completo de Deshacer."""
    cat_path = tmp_path / "manual_faces.db"
    f1 = _crear_foto(tmp_path / "foto_a.jpg", (120, 80, 60))
    f2 = _crear_foto(tmp_path / "foto_manual.jpg", (60, 120, 180))
    with Catalog(cat_path) as cat:
        fid1 = cat.add_file(f1, is_video=False, width=200, height=200, mtime=10.0, size=f1.stat().st_size)
        fid2 = cat.add_file(f2, is_video=False, width=300, height=240, mtime=11.0, size=f2.stat().st_size)
        p_ana = cat.create_person("Ana")
        p_luis = cat.create_person("Luis")
        cat.add_face_link(fid1, (10, 10, 80, 80), person_id=p_ana, state="auto")
        lid_fp = cat.add_face_link(fid2, (5, 5, 30, 30), person_id=None, state="auto")

    api = Api(cat_path, salida=tmp_path / "out_mf")
    try:
        # 1) Reasignar foto_a de Ana -> Luis directamente
        r_re = api.caras_reasignar([fid1], p_ana, p_luis)
        assert r_re["ok"] is True and r_re["cambios"] == 1 and r_re["destino_id"] == p_luis
        assert api.listar({"persona_id": p_ana})["total"] == 0
        assert api.listar({"persona_id": p_luis})["total"] == 1
        # Deshacer devuelve la foto a Ana
        assert api.deshacer()["ok"] is True
        assert api.listar({"persona_id": p_ana})["total"] == 1
        assert api.listar({"persona_id": p_luis})["total"] == 0

        # Reasignar creando una persona nueva sobre la marcha
        r_new = api.caras_reasignar([fid1], p_ana, None, "Sofía")
        assert r_new["ok"] is True and r_new["destino_nombre"] == "Sofía"
        p_sofia = r_new["destino_id"]
        assert api.listar({"persona_id": p_sofia})["total"] == 1

        # 2) Descartar un falso positivo sin asignar (lid_fp) y luego trazar recuadro manual real
        r_fp = api.cara_link_rechazar(lid_fp)
        assert r_fp["ok"] is True
        r_man = api.cara_manual_asociar(fid2, [80, 50, 190, 170], p_luis)
        assert r_man["ok"] is True and r_man["bbox"] == [80, 50, 190, 170]
        assert api.listar({"persona_id": p_luis})["total"] == 1

        # El detalle devuelve el recuadro manual visible de inmediato (no ocultado por sin_huella)
        det = api.detalle(fid2)
        assert det["ok"] is True
        activas = [c for c in det["caras"] if c["state"] != "rejected"]
        assert len(activas) == 1
        assert activas[0]["persona_id"] == p_luis
        assert activas[0]["bbox"] == [80, 50, 190, 170]

        # La portada manual recoge el recuadro exacto
        rp = api.persona_portada(p_luis, fid2)
        assert rp["ok"] is True and rp["portada_bbox"] == [80, 50, 190, 170]

        # Deshacer elimina el recuadro creado manualmente sin dejar huérfanos
        assert api.deshacer()["ok"] is True
        assert api.listar({"persona_id": p_luis})["total"] == 0
    finally:
        api.cerrar()

    # 3) Contratos UI
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    html = (web_dir / "index.html").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    assert 'data-accion="visor-cara-reasignar"' in app_js and 'case "visor-cara-reasignar":' in app_js
    assert 'data-accion="pers-foto-reasignar"' in html and 'case "pers-foto-reasignar":' in app_js
    assert 'data-accion="visor-dibujar-rostro"' in app_js and "function _cablearDibujoRostro(" in app_js
    assert 'data-accion="visor-link-rechazar"' in app_js and 'case "visor-link-rechazar":' in app_js
    assert ".visor-face-draft" in css and ".visor-pic-wrap.dibujando-rostro" in css


def test_rebalanceo_al_quitar_foco_dialogo_y_estilos_independientes_por_categoria():
    """Verifica:
    1) quitarItemsEnSitio reordena columnas automáticamente (_rebalancearGridTrasQuitar)
       y filtrarChunks reempaqueta vgrid-wrap para eliminar huecos.
    2) El diálogo de búsqueda evita recortes del foco con Tab y alinea el botón «Crear…».
    3) El tamaño (tamPorVista) y el factor de forma (gridPorVista) son independientes por categoría.
    """
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")

    # 1) Rebalanceo automático sin huecos al quitar archivos o tarjetas
    assert "function _rebalancearGridTrasQuitar(" in app_js
    idx_qi = app_js.index("function quitarItemsEnSitio(ids)")
    idx_qc = app_js.index("function actualizarFavoritoEnSitio(")
    bloque_qi = app_js[idx_qi:idx_qc]
    assert "_rebalancearGridTrasQuitar(" in bloque_qi
    assert "vgridsAfectados" in vjs and "_reconstruirVgridWrap(w, gid, todos" in vjs

    # 2) Foco limpio con Tab en .dlg-list y botón «+ Crear…» alineado
    assert ".dlg-op:focus-visible{" in css
    assert ".dlg-op > .ic:last-child{" in css
    assert ".dlg-crear-btn b {" in css

    # 3) Tamaño y cuadrícula independientes por categoría
    assert "function claveEstiloVista(" in app_js
    assert "function sincronizarEstiloVista(" in app_js
    assert "TAM_POR_VISTA_KEY" in app_js and "GRID_POR_VISTA_KEY" in app_js
    assert '"carpetas_abierta"' in app_js and '"personas_abierta"' in app_js and '"albumes_abierto"' in app_js

    # 4) Bajar de golpe con la barra de scroll nunca cae en un vacío de 24 000 px en blanco
    assert "function _asegurarSentinelNoPasado()" in app_js
    assert "const PASO = 24000;" not in app_js
    assert "catchupScrollRacha < 4" not in app_js


def test_scroll_virtual_acceso_aleatorio_y_saltos_offset(tmp_path):
    """Verifica el motor VisionAIScroll de acceso aleatorio real por páginas
    (barra de tamaño fijo sin encogerse ni regresar) y saltos directos por OFFSET en SQLite."""
    cat_path = tmp_path / "scroll_jump.db"
    with Catalog(cat_path) as cat:
        for i in range(60):
            p = tmp_path / f"img_{i:03d}.jpg"
            p.write_bytes(b"\xff\xd8\xff\xd9")
            cat.add_file(p, is_video=False, width=400, height=300, mtime=1000.0 + i, size=100 + i)

    api = Api(cat_path, salida=tmp_path / "out_sj")
    try:
        p0 = api.listar({"orden": "recientes", "limite": 12, "offset": 0})
        assert p0["total"] == 60 and len(p0["items"]) == 12
        # Salto directo al 50% (offset=30) y al final (offset=48) sin cargar las páginas intermedias
        p_mid = api.listar({"orden": "recientes", "limite": 12, "offset": 30, "omitir_total": True})
        p_end = api.listar({"orden": "recientes", "limite": 12, "offset": 48, "omitir_total": True})
        assert len(p_mid["items"]) == 12 and len(p_end["items"]) == 12
        ids_0 = {it["id"] for it in p0["items"]}
        ids_mid = {it["id"] for it in p_mid["items"]}
        ids_end = {it["id"] for it in p_end["items"]}
        assert ids_0.isdisjoint(ids_mid) and ids_mid.isdisjoint(ids_end) and ids_0.isdisjoint(ids_end)
        # El último bloque contiene los mtime más antiguos en orden recientes
        assert p0["items"][0]["mtime"] > p_mid["items"][0]["mtime"] > p_end["items"][0]["mtime"]
    finally:
        api.cerrar()

    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    app_js = _leer_js_web()
    pers_js = (web_dir / "js" / "personas.js").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    assert "global.VisionAIScroll = {" in vjs
    assert "MAX_FETCH_CONCURRENTES" in vjs and "vpage-cargando" in vjs
    assert "function _renderJustificadoHtml(" in vjs and "function _recortarPaginasFinales(" in vjs
    assert "function _irArribaScroll(" in vjs and "irArriba: _irArribaScroll" in vjs
    assert 'if (typeof window !== "undefined") window.S = S;' in app_js
    assert "window.VisionAIScroll.irArriba(" in app_js
    assert "function construirGridVirtual(" in app_js
    assert 'construirGridVirtual(\n      "grid",' in app_js or 'construirGridVirtual(\r\n      "grid",' in app_js
    assert '"grid-album",' in app_js and '"grid-papelera",' in app_js
    assert '"grid-persona",' in pers_js
    assert ".vpage-list {" in css and ".vpage.vpage-cargando {" in css and ".jrow {" in css


def test_fijar_personas_exclusivas_en_archivo_o_lote_con_deshacer(tmp_path):
    """Fijar «solo 1 persona» o «solo un grupo elegido» en uno o varios archivos
    quita todas las demás personas (anti-rescan), conserva las elegidas y deshace todo en 1 paso."""
    cat_path = tmp_path / "fijar_pers.db"
    f1 = _crear_foto(tmp_path / "g1.jpg", (100, 90, 80))
    f2 = _crear_foto(tmp_path / "g2.jpg", (80, 100, 120))
    with Catalog(cat_path) as cat:
        fid1 = cat.add_file(f1, is_video=False, width=300, height=200, mtime=10.0, size=f1.stat().st_size)
        fid2 = cat.add_file(f2, is_video=False, width=300, height=200, mtime=11.0, size=f2.stat().st_size)
        p_ana = cat.create_person("Ana")
        p_luis = cat.create_person("Luis")
        p_extra = cat.create_person("Extra")
        # f1 tenía a Ana + Extra + un falso positivo sin asignar
        cat.add_face_link(fid1, (10, 10, 80, 80), person_id=p_ana, state="auto")
        cat.add_face_link(fid1, (120, 10, 180, 80), person_id=p_extra, state="auto")
        cat.add_face_link(fid1, (200, 10, 250, 80), person_id=None, state="auto")
        # f2 tenía solo a Extra
        cat.add_face_link(fid2, (20, 20, 90, 90), person_id=p_extra, state="auto")

    api = Api(cat_path, salida=tmp_path / "out_fp")
    try:
        # 1) Fijar «solo Ana y Luis» en ambos archivos (lote) + crear una persona nueva «Marta»
        r = api.caras_fijar_personas([fid1, fid2], [p_ana, p_luis], ["Marta"])
        assert r["ok"] is True and r["archivos"] == 2
        assert len(r["personas"]) == 3
        p_marta = next(p["id"] for p in r["personas"] if p["nombre"] == "Marta")

        # Extra ya NO aparece en ninguno de los dos archivos
        assert api.listar({"persona_id": p_extra})["total"] == 0
        # Ana, Luis y Marta aparecen en ambos archivos
        assert api.listar({"persona_id": p_ana})["total"] == 2
        assert api.listar({"persona_id": p_luis})["total"] == 2
        assert api.listar({"persona_id": p_marta})["total"] == 2

        # En detalle(fid1) solo salen activas Ana, Luis y Marta (ni Extra ni el falso positivo)
        det1 = api.detalle(fid1)
        activas_ids = {c["persona_id"] for c in det1["caras"] if c["state"] != "rejected"}
        assert activas_ids == {p_ana, p_luis, p_marta}

        # 2) Deshacer revierte todo el lote de golpe: vuelve Extra y desaparecen los añadidos manuales
        assert api.deshacer()["ok"] is True
        assert api.listar({"persona_id": p_extra})["total"] == 2
        assert api.listar({"persona_id": p_ana})["total"] == 1
        assert api.listar({"persona_id": p_luis})["total"] == 0
        assert api.listar({"persona_id": p_marta})["total"] == 0

        # 3) Fijar «solo 1 persona» (Ana) en f2 (que tenía 1 recuadro real de Extra): reutiliza el recuadro
        r1 = api.caras_fijar_personas([fid2], [p_ana], [])
        assert r1["ok"] is True
        det2 = api.detalle(fid2)
        activas2 = [c for c in det2["caras"] if c["state"] != "rejected"]
        assert len(activas2) == 1 and activas2[0]["persona_id"] == p_ana
        assert activas2[0]["bbox"] == [20, 20, 90, 90]
    finally:
        api.cerrar()

    # 4) Contratos UI
    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    html = (web_dir / "index.html").read_text(encoding="utf-8")
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    assert "function dlgPersonasExclusivas(" in app_js and "async function accionFijarPersonas(" in app_js
    assert 'data-accion="visor-personas-fijar"' in app_js and 'case "visor-personas-fijar":' in app_js
    assert 'data-accion="cara-fijar-personas"' in html and 'case "cara-fijar-personas":' in app_js
    assert ".dlg-chips{" in css and ".dlg-op.sel{" in css


def test_visor_rechazar_personas_en_lote_y_poda_automatica_sin_archivos(tmp_path):
    """Seleccionar varias personas en el visor para marcar «No pertenecen» en un clic,
    eliminación automática de personas que quedan con 0 archivos y restauración con Deshacer."""
    cat_path = tmp_path / "poda_auto.db"
    f1 = _crear_foto(tmp_path / "p1.jpg", (90, 90, 90))
    f2 = _crear_foto(tmp_path / "p2.jpg", (120, 120, 120))
    with Catalog(cat_path) as cat:
        fid1 = cat.add_file(f1, is_video=False, width=300, height=200, mtime=10.0, size=f1.stat().st_size)
        fid2 = cat.add_file(f2, is_video=False, width=300, height=200, mtime=11.0, size=f2.stat().st_size)
        p_real = cat.create_person("Real")
        p_solo1 = cat.create_person("Falsa1")
        p_solo2 = cat.create_person(None)  # anónima solo en f1
        cat.add_face_link(fid1, (10, 10, 60, 60), person_id=p_real, state="auto")
        cat.add_face_link(fid2, (10, 10, 60, 60), person_id=p_real, state="auto")
        cat.add_face_link(fid1, (90, 10, 140, 60), person_id=p_solo1, state="auto")
        cat.add_face_link(fid1, (160, 10, 210, 60), person_id=p_solo2, state="auto")

    api = Api(cat_path, salida=tmp_path / "out_pa")
    try:
        assert {p["id"] for p in api.personas_lista()} == {p_real, p_solo1, p_solo2}
        # Rechazar en lote Falsa1 y anónima desde el visor sobre f1
        r = api.caras_rechazar_personas_de_archivo(fid1, [p_solo1, p_solo2])
        assert r["ok"] is True and r["cambios"] == 2
        # Al quedarse sin archivos, ambas se eliminan automáticamente del catálogo
        assert set(r["personas_eliminadas"]) == {p_solo1, p_solo2}
        assert [p["id"] for p in api.personas_lista()] == [p_real]

        # Deshacer restaura ambas personas (incluido su nombre) y sus vínculos
        assert api.deshacer()["ok"] is True
        por_id = {p["id"]: p["nombre"] for p in api.personas_lista()}
        assert set(por_id.keys()) == {p_real, p_solo1, p_solo2}
        assert por_id[p_solo1] == "Falsa1"

        # También al rechazar la única foto de Falsa1 con caras_rechazar, se elimina automáticamente
        r_uno = api.caras_rechazar([fid1], p_solo1)
        assert r_uno["ok"] is True and r_uno["personas_eliminadas"] == [p_solo1]
        assert p_solo1 not in {p["id"] for p in api.personas_lista()}

        # Fusionar varias personas detectadas en el mismo archivo (mismo flujo que visor-caras-fusionar-lote)
        assert api.deshacer()["ok"] is True
        r_fus = api.personas_fusionar([p_real, p_solo1, p_solo2], p_real)
        assert r_fus["ok"] is True and r_fus["n"] == 2
        assert [p["id"] for p in api.personas_lista()] == [p_real]
        with Catalog(cat_path) as cat:
            caras_f1 = [c for c in cat.links_for_file(fid1) if c["state"] != "rejected"]
        assert len(caras_f1) == 3 and all(c["person_id"] == p_real for c in caras_f1)
        assert api.deshacer()["ok"] is True
        assert {p["id"] for p in api.personas_lista()} == {p_real, p_solo1, p_solo2}
    finally:
        api.cerrar()

    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    css = (web_dir / "app.css").read_text(encoding="utf-8")
    assert 'data-accion="visor-cara-sel"' in app_js and 'case "visor-cara-sel":' in app_js
    assert 'data-accion="visor-cara-no-persona"' in app_js and 'case "visor-cara-no-persona":' in app_js
    assert 'data-accion="visor-caras-fusionar-lote"' in app_js and 'case "visor-caras-fusionar-lote":' in app_js
    assert 'data-accion="visor-caras-no-personas-lote"' in app_js and 'case "visor-caras-no-personas-lote":' in app_js
    assert 'data-accion="visor-caras-rechazar-lote"' in app_js and 'case "visor-caras-rechazar-lote":' in app_js
    assert "function _cablearCarasVideo(" in app_js and "vp._enfocarCara" in app_js
    assert "async function _aplicarPersonasEliminadasUI(" in app_js
    assert ".vfr-chk{" in css and ".visor-face-batch{" in css and ".visor-face-box.sel" in css
    assert ".vp-face-box.azul{" in css and ".vfr-ts.activa{" in css


def test_hevc_yuvj420p_personas_resumen_y_cero_parpadeo(tmp_path):
    """Verifica:
    1) HEVC con pix_fmt full-range (yuvj420p / color_range=pc, grabaciones de pantalla iOS)
       y formatos 4:2:2/4:4:4 evitan el intento nativo con pantalla negra en WebView2.
    2) personas_lista() (CTE de una sola pasada) y personas_resumen(ids) devuelven
       los mismos conteos/portadas con consulta O(k).
    3) Contratos anti-parpadeo en JS: mismoVideoVivo, detectarSinImagen,
       reempaquetado DOM-preserving en virtual_chunks y buscador instantáneo en Personas.
    """
    from visionai.gui_web.video_cache import CacheVideos

    vc = CacheVideos(tmp_path / "vc", ffmpeg="ffmpeg", ffprobe=None, sondear=False)
    # Grabación de pantalla iOS: HEVC Main yuvj420p (pc) + AAC en .mp4 -> directo a HLS/transcod
    info_ios = {"video": "hevc", "audio": "aac", "w": 1180, "h": 2556, "pix": "yuvj420p", "color_range": "pc"}
    assert vc.es_nativo_web(info_ios) is False
    assert vc.intentable_nativo(info_ios, ".mp4") is False
    # HEVC 8-bit estándar (yuv420p, tv) sigue siendo intentable nativo
    info_hevc_tv = {"video": "hevc", "audio": "aac", "w": 1920, "h": 1080, "pix": "yuv420p", "color_range": "tv"}
    assert vc.intentable_nativo(info_hevc_tv, ".mp4") is True
    # H.264 4:4:4 tampoco se marca como nativo web
    info_444 = {"video": "h264", "audio": "aac", "w": 1920, "h": 1080, "pix": "yuv444p"}
    assert vc.es_nativo_web(info_444) is False

    # personas_lista (CTE) y personas_resumen(ids) en catálogo temporal
    cat_path = tmp_path / "perf_personas.db"
    f1 = _crear_foto(tmp_path / "c1.jpg", (50, 80, 120))
    f2 = _crear_foto(tmp_path / "c2.jpg", (90, 110, 60))
    with Catalog(cat_path) as cat:
        fid1 = cat.add_file(f1, is_video=False, width=200, height=200, mtime=10.0, size=f1.stat().st_size)
        fid2 = cat.add_file(f2, is_video=True, width=200, height=200, mtime=11.0, size=f2.stat().st_size)
        p1 = cat.create_person("Ana")
        p2 = cat.create_person(None)
        cat.add_face_link(fid1, (10, 10, 50, 50), person_id=p1, state="auto")
        cat.add_face_link(fid2, (20, 20, 60, 60), person_id=p1, state="auto", time_ms=1000)
        cat.add_face_link(fid1, (80, 10, 120, 50), person_id=p2, state="auto")

    api = Api(cat_path, salida=tmp_path / "out_pp")
    try:
        todas = api.personas_lista()
        assert len(todas) == 2
        res_p1 = api.personas_resumen([p1])
        assert len(res_p1) == 1
        assert res_p1[0] == next(p for p in todas if p["id"] == p1)
        assert res_p1[0]["fotos"] == 1 and res_p1[0]["videos"] == 1 and res_p1[0]["portada_id"] == fid1
    finally:
        api.cerrar()

    web_dir = Path(__file__).resolve().parent.parent / "src" / "visionai" / "gui_web" / "web"
    app_js = _leer_js_web()
    pjs = (web_dir / "js" / "personas.js").read_text(encoding="utf-8")
    vjs = (web_dir / "js" / "virtual_chunks.js").read_text(encoding="utf-8")
    assert "const mismoVideoVivo =" in app_js and "detectarSinImagen" in app_js and "totalVideoFrames" in app_js
    assert 'data-accion="visor-caras-sel-todas"' in app_js
    assert "personas_resumen" in pjs and "persBusqInput" in pjs and 'data-accion="pers-abierta-no-persona"' in pjs
    assert "nodosExistentes" in vjs and "div.appendChild(ex)" in vjs


def test_motor_video_interno_fmp4_y_bbox_escala_4k(tmp_path):
    """Verifica el reproductor interno (100% autocontenido, sin VLC externo):
    1) _dimensiones_salida calcula 1080x1920 para 4K vertical rotado (3840x2160 @ 90°)
       y respeta resoluciones <=1080p sin reescalar hacia arriba.
    2) _avc1_desde_extradata extrae el codec string válido para MediaSource MSE.
    3) MotorVideoInterno + MediaServer /stream entregan fMP4 chunked válido con
       cabeceras X-VisionAI-Codec / X-VisionAI-Start-Ms y saltos repetidos en caliente.
    4) faces.py actualiza el par (time_ms, bbox) conjuntamente; app.js integra
       iniciarStreamInterno y dimsBbox (2160x3840 vs 1080x1920).
    """
    import av
    import numpy as np
    import urllib.request
    from visionai.gui_web.video_engine import (
        disponible,
        _dimensiones_salida,
        _avc1_desde_extradata,
    )
    from visionai.gui_web.media_server import MediaServer

    assert disponible() is True
    # 4K horizontal con rotación 90° (iPhone vertical) -> pre 1920x1080, salida 1080x1920
    assert _dimensiones_salida(3840, 2160, 90) == (1920, 1080, 1080, 1920)
    # 720p sin rotación -> se conserva intacto
    assert _dimensiones_salida(1280, 720, 0) == (1280, 720, 1280, 720)
    assert _avc1_desde_extradata(bytes([1, 0x64, 0x00, 0x28, 0xFF])) == "avc1.640028"

    # Crear vídeo sintético de 2 segundos en tmp_path y probar /stream end-to-end
    vid = tmp_path / "prueba.mkv"
    with av.open(str(vid), mode="w") as oc:
        st = oc.add_stream("mpeg4", rate=24)
        st.width, st.height, st.pix_fmt = 320, 240, "yuv420p"
        for i in range(48):
            arr = np.full((240, 320, 3), (i * 5) % 255, dtype=np.uint8)
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for p in st.encode(fr):
                oc.mux(p)
        for p in st.encode(None):
            oc.mux(p)

    cat_path = tmp_path / "stream.db"
    with Catalog(cat_path) as cat:
        fid = cat.add_file(vid, is_video=True, width=320, height=240, duration=2.0, mtime=10.0, size=vid.stat().st_size)

    ms = MediaServer(cat_path)
    base = ms.start()
    try:
        for t_ms in (0, 1000, 200):
            with urllib.request.urlopen(f"{base}{fid}/stream?t={t_ms}", timeout=10) as resp:
                assert resp.status == 200
                codec = resp.headers.get("X-VisionAI-Codec") or ""
                assert codec.startswith('video/mp4; codecs="avc1.')
                raw = resp.read(65536)
                assert b"ftyp" in raw and b"moov" in raw and b"moof" in raw
    finally:
        ms.stop()

    root = Path(__file__).resolve().parent.parent
    assert not (root / "src" / "visionai" / "gui_web" / "vlc_player.py").exists()
    faces_py = (root / "src" / "visionai" / "engines" / "faces.py").read_text(encoding="utf-8")
    assert "prev[0], prev[1], prev[2], prev[3] = time_ms, face.bbox, emb, face.det_score" in faces_py
    app_js = _leer_js_web()
    assert "const dimsBbox =" in app_js and "iniciarStreamInterno" in app_js
    assert "vlc_abrir" not in app_js and "vlc-nativo" not in app_js


def test_asociar_foto_sin_rostro_y_library_analysis_state_real(tmp_path):
    """Permite añadir una foto sin rostros detectados a una o varias personas,
    fijar «solo estas personas» y dibujar un rostro manual sin fallar con
    el esquema real de `library_analysis_state` (sin columna `analyzed_at`)."""
    cat_path = tmp_path / "sin_rostro.db"
    foto = _crear_foto(tmp_path / "escaleras.jpg")
    with Catalog(cat_path) as cat:
        fid = cat.add_file(foto, is_video=False, width=120, height=90, mtime=10.0, size=foto.stat().st_size)
        # Esquema real creado por core/library_analysis.py (sin analyzed_at)
        cat.con.execute(
            "CREATE TABLE IF NOT EXISTS library_analysis_state ("
            "file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE, "
            "kind TEXT NOT NULL, signature TEXT NOT NULL, mtime_ns INTEGER NOT NULL, "
            "size INTEGER NOT NULL, PRIMARY KEY(file_id, kind))"
        )
        cat.con.commit()

    api = Api(catalogo=cat_path, salida=tmp_path / "out")
    try:
        # 1) Crear y asociar a persona aunque NO haya rostro detectado
        r1 = api.caras_crear_y_asociar([fid], "Lucía", True)
        assert r1["ok"] is True and r1["cambios"] == 1
        pid1 = r1["person_id"]

        # 2) Añadir segunda persona coexistente en la misma foto sin rostro
        r2 = api.caras_crear_y_asociar([fid], "Carlos", False)
        assert r2["ok"] is True and r2["cambios"] == 1
        pid2 = r2["person_id"]
        assert pid2 != pid1

        # 3) Fijar «solo Lucía» (toca library_analysis_state sin fallar)
        r3 = api.caras_fijar_personas([fid], [pid1], [])
        assert r3["ok"] is True

        # 4) Marcar rostro manual (toca library_analysis_state sin fallar)
        r4 = api.cara_manual_asociar(fid, [20, 20, 80, 75], person_id=pid1)
        assert r4["ok"] is True, r4

        with Catalog(cat_path) as cat:
            row_las = cat.con.execute(
                "SELECT signature, mtime_ns, size FROM library_analysis_state WHERE file_id=? AND kind='faces'",
                (fid,),
            ).fetchone()
            assert row_las is not None and row_las["signature"] == "manual-face-v1"
    finally:
        api.cerrar()

    # Contratos JS: _visorDetalleObtener definido y arrastre de mover en Carpetas solo con Ctrl
    app_js = _leer_js_web()
    assert "async function _visorDetalleObtener(" in app_js
    assert "if (ev.ctrlKey && !enCheck && !ev.shiftKey && !esRaizSinPadre)" in app_js
    assert 'if (ev.key === "Control" && drag && drag.tipo === "fm-move")' in app_js









