"""Tests de regresión para la hoja de ruta v3.2 (Fases 1–4):
- Fase 1: FTS5 trigram en búsqueda, caché rápida de orden Temática (PRAGMA data_version)
  y búsqueda semántica local por lenguaje natural (SigLIP 2 offline).
- Fase 2: Nuevas herramientas MCP/CLI (`visionai_semantic_search`, `visionai_tematica_set`).
- Fase 3: PWA instalable (`manifest.webmanifest`, `sw.js`), subida móvil (`POST /_upload`)
  y transporte HTTPS local opcional (TLS).
- Fase 4: Modularización incremental (`css/themes.css`, `js/vistas_secundarias.js`, `js/visor.js`).
"""
from __future__ import annotations

import json
import sqlite3
import ssl
import struct
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from visionai.agent.tools import TOOL_SPECS, dispatch_tool
from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "src" / "visionai" / "gui_web" / "web"


def _crear_foto(ruta: Path, color=(220, 120, 60), tam=(64, 48)) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", tam, color).save(ruta, format="JPEG", quality=88)
    return ruta


def _vec_blob(vals: list[float]) -> bytes:
    arr = np.asarray(vals, dtype=np.float32)
    norm = float(np.linalg.norm(arr)) or 1.0
    arr = arr / norm
    return arr.tobytes()


# ======================== FASE 1: FTS5 + TEMÁTICA + SEMÁNTICA ========================

def test_catalog_fts5_sincroniza_insert_update_delete(tmp_path):
    cat = Catalog(tmp_path / "catalog.db")
    try:
        assert cat.ensure_fts() is True
        p1 = _crear_foto(tmp_path / "fotos" / "vacaciones_madrid_099.jpg")
        p2 = _crear_foto(tmp_path / "fotos" / "cumple_barcelona_001.jpg")
        f1 = cat.add_file(p1, size=100, mtime=10.0)
        f2 = cat.add_file(p2, size=100, mtime=20.0)

        rows = cat.con.execute(
            "SELECT rowid FROM files_fts WHERE path MATCH ?", ('"madrid_099"',)
        ).fetchall()
        assert [int(r[0]) for r in rows] == [f1]

        # Update path -> trigger files_fts_au debe refrescar el índice FTS5
        nuevo_p = str(tmp_path / "fotos" / "viaje_sevilla_777.jpg")
        cat.con.execute("UPDATE files SET path=? WHERE id=?", (nuevo_p, f1))
        cat.con.commit()
        rows_old = cat.con.execute(
            "SELECT rowid FROM files_fts WHERE path MATCH ?", ('"madrid_099"',)
        ).fetchall()
        rows_new = cat.con.execute(
            "SELECT rowid FROM files_fts WHERE path MATCH ?", ('"sevilla_777"',)
        ).fetchall()
        assert rows_old == []
        assert [int(r[0]) for r in rows_new] == [f1]

        # Delete -> trigger files_fts_ad debe limpiar el índice FTS5
        cat.purge_file(f1)
        rows_del = cat.con.execute(
            "SELECT rowid FROM files_fts WHERE path MATCH ?", ('"sevilla_777"',)
        ).fetchall()
        assert rows_del == []
        # f2 permanece localizable
        rows_f2 = cat.con.execute(
            "SELECT rowid FROM files_fts WHERE path MATCH ?", ('"barcelona"',)
        ).fetchall()
        assert [int(r[0]) for r in rows_f2] == [f2]
    finally:
        cat.close()


def test_api_listar_fts5_cubre_ruta_etiqueta_persona_y_override(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    p1 = _crear_foto(tmp_path / "f" / "playa_verano.jpg")
    p2 = _crear_foto(tmp_path / "f" / "img_0002.jpg")
    p3 = _crear_foto(tmp_path / "f" / "img_0003.jpg")
    p4 = _crear_foto(tmp_path / "f" / "img_0004.jpg")
    f1 = cat.add_file(p1, size=100, mtime=10.0)
    f2 = cat.add_file(p2, size=100, mtime=20.0)
    f3 = cat.add_file(p3, size=100, mtime=30.0)
    f4 = cat.add_file(p4, size=100, mtime=40.0)
    tid = cat.get_or_create_tag("montaña_nevada")
    cat.tag_file(f2, tid)
    pid = cat.create_person("Alejandra")
    cat.add_face_link(f3, [1, 1, 20, 20], person_id=pid, state="accepted")
    cat.set_files_tematica([f4], "conciertos_rock")
    cat.close()

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        assert [it["id"] for it in api.listar({"q": "verano"})["items"]] == [f1]
        assert [it["id"] for it in api.listar({"q": "montaña"})["items"]] == [f2]
        assert [it["id"] for it in api.listar({"q": "alejan"})["items"]] == [f3]
        assert [it["id"] for it in api.listar({"q": "conciertos"})["items"]] == [f4]
    finally:
        api.cerrar()


def test_listar_tematica_cache_rapida_e_invalidacion_externa(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    f1 = cat.add_file(_crear_foto(tmp_path / "f" / "a.jpg"), size=10, mtime=10.0)
    f2 = cat.add_file(_crear_foto(tmp_path / "f" / "b.jpg"), size=10, mtime=20.0)
    cat.set_files_tematica([f1], "viajes")
    cat.set_files_tematica([f2], "animales")
    cat.close()

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        r1 = api.listar({"orden": "tematica"})
        assert [it["id"] for it in r1["items"]] == [f2, f1]
        cache1 = api._tematica_orden_cache
        assert cache1 is not None and len(cache1) == 3

        # Segunda llamada idéntica reutiliza exactamente el mismo objeto de caché rápida
        r2 = api.listar({"orden": "tematica"})
        assert [it["id"] for it in r2["items"]] == [f2, f1]
        assert api._tematica_orden_cache is cache1

        # Escritura externa en otra conexión SQLite altera PRAGMA data_version e invalida
        ext = sqlite3.connect(db)
        ext.execute(
            "UPDATE file_tematica_override SET tematica='zz_final' WHERE file_id=?", (f2,)
        )
        ext.commit()
        ext.close()

        r3 = api.listar({"orden": "tematica"})
        assert [it["id"] for it in r3["items"]] == [f1, f2]
        assert api._tematica_orden_cache is not cache1
    finally:
        api.cerrar()


class _FakeClassifier:
    def __init__(self, vec_fn):
        self._vec_fn = vec_fn

    def text_embeddings(self, textos):
        return np.stack([self._vec_fn(t) for t in textos], axis=0).astype(np.float32)


def test_buscar_semantica_ranking_filtros_y_errores_honestos(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    f1 = cat.add_file(_crear_foto(tmp_path / "f" / "playa.jpg"), size=100, mtime=10.0)
    f2 = cat.add_file(_crear_foto(tmp_path / "f" / "bosque.jpg"), size=100, mtime=20.0)
    f3 = cat.add_file(_crear_foto(tmp_path / "f" / "gato.jpg"), size=100, mtime=30.0)
    cat.set_favorite(f2, True)
    cat.close()

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        # 1) Sin embeddings CLIP -> respuesta honesta
        r0 = api.buscar_semantica("playa soleada")
        assert r0["ok"] is False and r0.get("sin_embeddings") is True

        # Insertar embeddings CLIP sintéticos (dim=4)
        with api._cat() as c:
            c.store_embedding_blob(f1, "clip", _vec_blob([1.0, 0.0, 0.0, 0.0]))
            c.store_embedding_blob(f2, "clip", _vec_blob([0.6, 0.8, 0.0, 0.0]))
            c.store_embedding_blob(f3, "clip", _vec_blob([0.0, 0.0, 1.0, 0.0]))
        api._gen_emb += 1

        # 2) Clasificador determinista inyectado -> f1 debe salir #1 con similitud ~1.0
        api._clip_text_clf = _FakeClassifier(
            lambda _t: np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        )
        r1 = api.buscar_semantica("playa al atardecer")
        assert r1["ok"] is True
        assert r1["modo"] == "semantica"
        ids = [it["id"] for it in r1["items"]]
        assert ids[0] == f1
        assert r1["items"][0]["similitud"] > 0.95
        assert f3 not in ids  # similitud 0.0 < umbral mínimo

        # 3) Respetar filtros activos de galería (favorito=True)
        r_fav = api.buscar_semantica("playa al atardecer", filtros={"favorito": True})
        assert r_fav["ok"] is True
        assert [it["id"] for it in r_fav["items"]] == [f2]
    finally:
        api.cerrar()


# ======================== FASE 2: AGENT MCP / CLI ========================

def test_agent_tools_semantic_search_y_tematica_set(tmp_path):
    nombres = {spec["name"] for spec in TOOL_SPECS}
    assert "visionai_semantic_search" in nombres
    assert "visionai_tematica_set" in nombres

    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    f1 = cat.add_file(_crear_foto(tmp_path / "f" / "foto.jpg"), size=120, mtime=10.0)
    cat.close()

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        r_set = dispatch_tool(api, "visionai_tematica_set", {"file_ids": [f1], "tematica": "arquitectura"})
        assert r_set["ok"] is True
        det = api.detalle(f1)
        assert det["item"]["tematica"] == "arquitectura"

        r_sem = dispatch_tool(api, "visionai_semantic_search", {"consulta": "edificio moderno"})
        assert isinstance(r_sem, dict) and r_sem.get("sin_embeddings") is True
    finally:
        api.cerrar()


# ======================== FASE 3: PWA + UPLOAD + TLS ========================

def _http_req(url: str, *, method: str = "GET", headers: dict | None = None,
              data: bytes | None = None, ctx: ssl.SSLContext | None = None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


def test_saturn_server_pwa_y_upload_movil(tmp_path):
    db = tmp_path / "catalog.db"
    carp_vinc = tmp_path / "MisFotos"
    carp_vinc.mkdir()
    cat = Catalog(db)
    cat.register_linked_folder(carp_vinc)
    cat.close()

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        est = api.servidor_iniciar(puerto=0, bind_host="127.0.0.1", clave_temporal="654321", solo_lectura_temporal=True)
        assert est["ok"] is True
        base = f"http://127.0.0.1:{est['puerto']}"

        # 1) PWA: manifest.webmanifest y sw.js
        st_m, hdr_m, raw_m = _http_req(f"{base}/manifest.webmanifest")
        assert st_m == 200
        man = json.loads(raw_m.decode("utf-8"))
        assert man["name"] == "Saturn" and man["display"] == "standalone"

        st_sw, hdr_sw, raw_sw = _http_req(f"{base}/sw.js")
        assert st_sw == 200
        assert "Service-Worker-Allowed" in hdr_sw or "service-worker-allowed" in {k.lower() for k in hdr_sw}
        assert b"skipWaiting" in raw_sw

        # Login para obtener token Bearer
        st_l, _, raw_l = _http_req(
            f"{base}/_auth/login",
            method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"clave": "654321", "dispositivo": "iPhone Test"}).encode("utf-8"),
        )
        assert st_l == 200
        tok = json.loads(raw_l.decode("utf-8"))["token"]
        auth_h = {"Authorization": f"Bearer {tok}"}

        # 2) En solo_lectura=True debe rechazar subida con 403
        jpg_bytes = _crear_foto(tmp_path / "origen.jpg", tam=(80, 60)).read_bytes()
        st_ro, _, _ = _http_req(
            f"{base}/_upload",
            method="POST",
            headers={**auth_h, "X-Saturn-Filename": "foto_movil.jpg"},
            data=jpg_bytes,
        )
        assert st_ro == 403

        # Activar escritura remota
        api._saturn_server.solo_lectura = False

        # 3) Rechaza extensiones no multimedia (.exe)
        st_bad, _, _ = _http_req(
            f"{base}/_upload",
            method="POST",
            headers={**auth_h, "X-Saturn-Filename": "virus.exe"},
            data=b"MZ1234",
        )
        assert st_bad == 400

        # 4) Sube JPEG válido -> se guarda en <vinculada>/Subidas_Saturn y entra en SQLite con dims
        st_up1, _, raw_up1 = _http_req(
            f"{base}/_upload",
            method="POST",
            headers={**auth_h, "X-Saturn-Filename": urllib.parse.quote("café_móvil.jpg")},
            data=jpg_bytes,
        )
        assert st_up1 == 200
        res1 = json.loads(raw_up1.decode("utf-8"))
        assert res1["ok"] is True
        p_guard = Path(res1["ruta"])
        assert p_guard.is_file()
        assert p_guard.parent.name == "Subidas_Saturn"
        det = api.detalle(res1["file_id"])
        assert det["ok"] is True
        assert det["item"]["ancho"] == 80 and det["item"]["alto"] == 60

        # 5) Subida con mismo nombre NO sobrescribe (crea sufijo (1))
        st_up2, _, raw_up2 = _http_req(
            f"{base}/_upload",
            method="POST",
            headers={**auth_h, "X-Saturn-Filename": urllib.parse.quote("café_móvil.jpg")},
            data=jpg_bytes,
        )
        assert st_up2 == 200
        res2 = json.loads(raw_up2.decode("utf-8"))
        assert res2["ruta"] != res1["ruta"]
        assert Path(res2["ruta"]).is_file()
    finally:
        api.cerrar()


def test_saturn_server_https_tls_autofirmado(tmp_path):
    db = tmp_path / "catalog.db"
    Catalog(db).close()
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        gen = api.servidor_generar_cert_tls()
        if not gen.get("ok"):
            pytest.skip(f"Sin herramienta TLS local en este entorno: {gen.get('mensaje')}")
        assert Path(gen["tls_cert"]).is_file()
        assert Path(gen["tls_key"]).is_file()

        est = api.servidor_iniciar(
            puerto=0,
            bind_host="127.0.0.1",
            clave_temporal="778899",
            solo_lectura_temporal=True,
            tls_activo=True,
        )
        assert est["ok"] is True
        assert est["transporte"] == "https"
        assert est["url_local"].startswith("https://127.0.0.1:")

        ctx = ssl._create_unverified_context()
        st, _, raw = _http_req(f"{est['url_local']}/_auth/status", ctx=ctx)
        assert st == 200
        data = json.loads(raw.decode("utf-8"))
        assert data["ok"] is True and data["transporte"] == "https"

        st_l, hdr_l, _ = _http_req(
            f"{est['url_local']}/_auth/login",
            method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"clave": "778899"}).encode("utf-8"),
            ctx=ctx,
        )
        assert st_l == 200
        set_cookie = hdr_l.get("Set-Cookie") or hdr_l.get("set-cookie") or ""
        assert "Secure" in set_cookie
    finally:
        api.cerrar()


# ======================== FASE 4: MODULARIZACIÓN ========================

def test_modularizacion_css_y_js_contratos():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'href="css/themes.css' in html
    assert 'src="js/vistas_secundarias.js' in html
    assert 'src="js/visor.js' in html
    assert 'rel="manifest" href="manifest.webmanifest"' in html

    themes_css = (WEB / "css" / "themes.css").read_text(encoding="utf-8")
    assert "body[data-th=vaporwave]" in themes_css
    assert "body[data-th=neu]" in themes_css
    assert "body[data-th=hneu]" in themes_css
    assert "body[data-th=hyperglass]" in themes_css

    vistas_js = (WEB / "js" / "vistas_secundarias.js").read_text(encoding="utf-8")
    assert "async function renderAlbumes()" in vistas_js
    assert "async function renderDuplicados(" in vistas_js
    assert "async function renderPapelera(" in vistas_js
    assert "async function renderInforme()" in vistas_js

    visor_js = (WEB / "js" / "visor.js").read_text(encoding="utf-8")
    assert "async function abrirVisor(" in visor_js
    assert "function cablegarVideo(" in visor_js
    assert "function detenerVideo()" in visor_js
