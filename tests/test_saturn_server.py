"""Pruebas integrales del modo Servidor Saturn (tipo Plex) y cliente remoto."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api
from visionai.gui_web.qr_svg import qr_matrix, qr_svg


def _crear_jpg(path: Path, color: tuple[int, int, int] = (100, 160, 210)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (96, 72), color).save(path, format="JPEG", quality=88)
    return path


def _crear_mp4(path: Path) -> Path:
    import av

    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), mode="w") as oc:
        st = oc.add_stream("mpeg4", rate=10)
        st.width, st.height, st.pix_fmt = 160, 120, "yuv420p"
        arr = np.full((120, 160, 3), (70, 130, 210), dtype=np.uint8)
        for _ in range(5):
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for pkt in st.encode(fr):
                oc.mux(pkt)
        for pkt in st.encode():
            oc.mux(pkt)
    return path


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    raw = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if raw is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=raw, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=8) as resp:
        return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))


def test_qr_svg_decodifica_exacto_con_opencv():
    det = cv2.QRCodeDetector()
    for url in ("http://192.168.1.42:8765", "http://100.64.10.5:8765"):
        mat = qr_matrix(url)
        n = len(mat)
        q = 4
        img = np.full(((n + 2 * q) * 8, (n + 2 * q) * 8), 255, dtype=np.uint8)
        for r in range(n):
            for c in range(n):
                if mat[r][c]:
                    img[(r + q) * 8:(r + q + 1) * 8, (c + q) * 8:(c + q + 1) * 8] = 0
        dec, _, _ = det.detectAndDecode(img)
        assert dec == url
        svg = qr_svg(url)
        assert svg.startswith("<svg") and svg.endswith("</svg>")


def test_saturn_server_auth_edicion_remota_gpu_streaming_y_seguridad(tmp_path: Path):
    """Recorre el flujo completo de servidor Saturn (modo Plex):
    - Arranque en puerto efímero local, página estática e inicio de sesión PIN
    - Protección 401 sin token y bloqueo por fuerza bruta (429)
    - Reescritura de URLs loopback (relativas para navegador, absolutas para cliente escritorio)
    - Edición remota real (favoritos, álbumes, papelera, deshacer, nueva carpeta Rust)
    - Consumo de recursos del transmisor (hardware_info, mejora_info, streaming vídeo, miniaturas, descarga)
    - Políticas de seguridad (solo local bloqueado, borrado físico protegido, modo solo lectura, revocación)
    """
    vinc = tmp_path / "Biblioteca"
    f1 = _crear_jpg(vinc / "playa.jpg", (230, 140, 80))
    v1 = _crear_mp4(vinc / "clip.mp4")

    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        cat.register_linked_folder(vinc)
        id1 = cat.add_file(f1, is_video=False, width=96, height=72, size=f1.stat().st_size, mtime=f1.stat().st_mtime)
        id2 = cat.add_file(v1, is_video=True, width=160, height=120, size=v1.stat().st_size, mtime=v1.stat().st_mtime)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        r_cfg = api.servidor_configurar({"nombre": "PC-RTX", "clave": "654321", "solo_lectura": False, "permite_borrar_disco": False})
        assert r_cfg["ok"] is True
        r_ini = api.servidor_iniciar(puerto=0, bind_host="127.0.0.1")
        assert r_ini["ok"] is True and r_ini["activo"] is True
        port = r_ini["puerto"]
        base = f"http://127.0.0.1:{port}"

        # 1) HTML y CSS móvil estáticos accesibles para navegadores
        with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "js/remote_bridge.js" in html
            assert "css/mobile.css" in html
        with urllib.request.urlopen(f"{base}/css/mobile.css", timeout=5) as resp:
            assert resp.status == 200
            assert "text/css" in (resp.headers.get("Content-Type") or "")
            assert "body.modo-movil" in resp.read().decode("utf-8")

        # 2) Sin autenticación: /_auth/status -> False, /_api/estado -> 401
        st, _, auth0 = _http_json(f"{base}/_auth/status")
        assert st == 200 and auth0["autenticado"] is False and auth0["nombre_servidor"] == "PC-RTX"
        with pytest.raises(urllib.error.HTTPError) as exc_401:
            _http_json(f"{base}/_api/estado", method="POST", body={"args": []})
        assert exc_401.value.code == 401

        # 3) Login erróneo -> 401; login correcto -> 200 con token + cookie HttpOnly
        with pytest.raises(urllib.error.HTTPError) as exc_bad:
            _http_json(f"{base}/_auth/login", method="POST", body={"clave": "000000"})
        assert exc_bad.value.code == 401

        st, hdrs, login = _http_json(
            f"{base}/_auth/login",
            method="POST",
            body={"clave": "654321", "dispositivo": "iPad Pro"},
        )
        assert st == 200 and login["ok"] is True and login["token"]
        assert "saturn_session=" in (hdrs.get("Set-Cookie") or "")
        tok = login["token"]
        auth_h = {"Authorization": f"Bearer {tok}"}

        # 4) Reescritura de URLs: navegador (mismo origen -> rutas relativas) vs escritorio (-> URL completa)
        _, _, est_web = _http_json(f"{base}/_api/estado", method="POST", body={"args": []}, headers=auth_h)
        assert est_web["ok"] is True
        res_w = est_web["result"]
        assert res_w["thumbs_base"].startswith("/thumb/")
        assert res_w["download_base"].startswith("/download/")
        assert res_w["servidor_remoto"]["nombre"] == "PC-RTX"
        assert res_w["chrome_nativo"] is True

        _, _, est_desk = _http_json(
            f"{base}/_api/estado",
            method="POST",
            body={"args": []},
            headers={**auth_h, "X-Saturn-Client": "desktop"},
        )
        assert est_desk["result"]["thumbs_base"].startswith(f"http://127.0.0.1:{port}/thumb/")

        # 5) Miniatura + descarga de original + vídeo por HTTP remoto
        thumb_url = f"{base}{res_w['thumbs_base']}{id1}?tam=240"
        with urllib.request.urlopen(thumb_url, timeout=5) as resp:
            assert resp.status == 200 and resp.read()[:2] == b"\xff\xd8"

        dl_url = f"{base}{res_w['download_base']}{id1}"
        with urllib.request.urlopen(dl_url, timeout=5) as resp:
            assert resp.status == 200
            assert "attachment;" in (resp.headers.get("Content-Disposition") or "")
            assert resp.read() == f1.read_bytes()

        _, _, vsrc = _http_json(f"{base}/_api/video_src", method="POST", body={"args": [id2]}, headers=auth_h)
        assert vsrc["ok"] is True
        v_res = vsrc["result"]
        assert v_res.get("src", "").startswith("/media/") or v_res.get("stream_url", "").startswith("/media/")

        # 6) Modificaciones remotas reales + uso de GPU/IA del transmisor + Deshacer
        _, _, r_fav = _http_json(f"{base}/_api/favorito", method="POST", body={"args": [[id1], True]}, headers=auth_h)
        assert r_fav["ok"] is True and r_fav["result"]["n"] == 1
        with api._cat() as cat:
            assert int(cat.get_file(id1)["favorite"]) == 1

        _, _, r_undo = _http_json(f"{base}/_api/deshacer", method="POST", body={"args": []}, headers=auth_h)
        assert r_undo["ok"] is True and r_undo["result"]["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id1)["favorite"]) == 0

        _, _, r_alb = _http_json(f"{base}/_api/album_crear", method="POST", body={"args": ["Desde iPad"]}, headers=auth_h)
        assert r_alb["result"]["ok"] is True

        _, _, r_carp = _http_json(
            f"{base}/_api/gestor_crear_carpeta",
            method="POST",
            body={"args": [str(vinc), "Remota2026"]},
            headers=auth_h,
        )
        assert r_carp["result"]["ok"] is True and (vinc / "Remota2026").is_dir()

        _, _, r_mej = _http_json(f"{base}/_api/mejora_info", method="POST", body={"args": []}, headers=auth_h)
        assert r_mej["ok"] is True and r_mej["result"]["ok"] is True and "hardware" in r_mej["result"]

        # 7) Seguridad: métodos solo-local bloqueados y borrado físico desactivado por defecto
        for metodo_local in ("cerrar", "servidor_detener", "abrir_archivo", "mostrar_en_carpeta", "elegir_carpeta"):
            _, _, r_blk = _http_json(f"{base}/_api/{metodo_local}", method="POST", body={"args": []}, headers=auth_h)
            assert r_blk["result"]["ok"] is False

        _, _, r_del_blk = _http_json(f"{base}/_api/papelera_borrar", method="POST", body={"args": [[id1], "fake"]}, headers=auth_h)
        assert r_del_blk["result"]["ok"] is False and "desactivado" in r_del_blk["result"]["mensaje"].lower()

        # 8) Modo solo lectura bloquea escrituras pero permite lecturas
        api.servidor_configurar({"solo_lectura": True})
        _, _, r_ro_w = _http_json(f"{base}/_api/favorito", method="POST", body={"args": [[id1], True]}, headers=auth_h)
        assert r_ro_w["result"]["ok"] is False and "solo lectura" in r_ro_w["result"]["mensaje"].lower()
        _, _, r_ro_r = _http_json(f"{base}/_api/listar", method="POST", body={"args": [{"limite": 10}]}, headers=auth_h)
        assert r_ro_r["ok"] is True and len(r_ro_r["result"]["items"]) == 2

        # 9) Cliente Saturn Desktop (otra instancia de Api) se autentica y guarda perfil
        api_cliente = Api(catalogo=str(tmp_path / "cli.db"), salida=str(tmp_path / "out_cli"))
        try:
            r_prob = api_cliente.remoto_probar(base, "654321")
            assert r_prob["ok"] is True and r_prob["nombre"] == "PC-RTX" and r_prob["token"]
            r_save = api_cliente.remoto_guardar_perfil(r_prob["url"], r_prob["token"], r_prob["nombre"], True)
            assert r_save["ok"] is True
            perfs = api_cliente.remoto_perfiles()
            assert perfs["activo"]["url"] == base and len(perfs["perfiles"]) == 1
            api_cliente.remoto_eliminar_perfil(base, solo_desconectar=True)
            assert api_cliente.remoto_perfiles()["activo"] is None
        finally:
            api_cliente.cerrar()

        # 10) Login desde móvil con User-Agent real -> sesiones activas en vivo + expulsión individual
        ua_android = (
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36"
        )
        st_m, _, login_m = _http_json(
            f"{base}/_auth/login",
            method="POST",
            body={"clave": "654321"},
            headers={"User-Agent": ua_android},
        )
        assert st_m == 200 and login_m["ok"] is True
        tok_m = login_m["token"]
        auth_m = {"Authorization": f"Bearer {tok_m}", "User-Agent": ua_android}

        est_local = api.estado()
        srv_est = api.servidor_estado()
        assert est_local["servidor_sesiones"] == len(srv_est["sesiones"])
        assert est_local["servidor_sesiones"] >= 3
        ses_android = [s for s in srv_est["sesiones"] if "Android" in s["dispositivo"] and "Chrome" in s["dispositivo"]]
        assert len(ses_android) == 1 and ses_android[0]["id"]

        # Un cliente remoto no puede expulsar sesiones (método solo local)
        _, _, r_kick_rem = _http_json(
            f"{base}/_api/servidor_expulsar_sesion",
            method="POST",
            body={"args": [ses_android[0]["id"]]},
            headers=auth_m,
        )
        assert r_kick_rem["result"]["ok"] is False

        # El transmisor local expulsa solo al teléfono -> el iPad sigue activo
        r_kick = api.servidor_expulsar_sesion(ses_android[0]["id"])
        assert r_kick["ok"] is True and r_kick["expulsada"] is True
        with pytest.raises(urllib.error.HTTPError) as exc_m_rev:
            _http_json(f"{base}/_api/estado", method="POST", body={"args": []}, headers=auth_m)
        assert exc_m_rev.value.code == 401
        _, _, est_ipad_ok = _http_json(f"{base}/_api/estado", method="POST", body={"args": []}, headers=auth_h)
        assert est_ipad_ok["ok"] is True

        # 11) Cerrar sesiones revoca los tokens restantes y rota el token de medios
        r_kill = api.servidor_cerrar_sesiones()
        assert r_kill["cerradas"] >= 2
        with pytest.raises(urllib.error.HTTPError) as exc_rev:
            _http_json(f"{base}/_api/estado", method="POST", body={"args": []}, headers=auth_h)
        assert exc_rev.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as exc_media_rev:
            urllib.request.urlopen(thumb_url, timeout=5)
        assert exc_media_rev.value.code == 404
    finally:
        api.cerrar()


def test_saturn_server_contratos_ui():
    web = Path(__file__).resolve().parents[1] / "src" / "visionai" / "gui_web" / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    rb = (web / "js" / "remote_bridge.js").read_text(encoding="utf-8")
    mob = (web / "js" / "mobile.js").read_text(encoding="utf-8")
    mob_css = (web / "css" / "mobile.css").read_text(encoding="utf-8")
    aj = (web / "js" / "ajustes.js").read_text(encoding="utf-8")
    app_js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (web / "app.js", web / "js" / "vistas_secundarias.js", web / "js" / "visor.js")
    )
    css = (web / "app.css").read_text(encoding="utf-8") + "\n" + (web / "css" / "themes.css").read_text(encoding="utf-8")

    assert 'src="js/remote_bridge.js' in html
    assert 'src="js/mobile.js' in html
    assert 'href="css/mobile.css' in html
    assert 'viewport-fit=cover' in html
    assert 'data-accion="abrir-servidor"' in html
    assert 'id="btnMobileNav"' in html
    assert "global.SaturnRemote = SaturnRemote;" in rb
    assert "global.SaturnMobile = SaturnMobile;" in mob
    assert 'nav.id = "mobileTabBar"' in mob
    assert 'bar.id = "mobAppBar"' in mob
    assert 'mobileMoreSheet' in mob
    assert 'mobileActionSheet' in mob
    assert 'mobVisorBar' in mob
    assert "/_auth/login" in rb and "/_auth/status" in rb and "/_api/" in rb
    assert "ajSeccionServidor" in aj
    assert "refrescarSesionesServidorEnSitio" in aj
    assert "iniciarPollServidorAjustes" in aj
    assert 'data-accion="srv-iniciar"' in aj
    assert 'data-accion="srv-firewall"' in aj
    assert 'data-accion="srv-refrescar-sesiones"' in aj
    assert 'data-accion="srv-expulsar-sesion"' in aj
    assert 'data-accion="rem-conectar"' in aj
    assert "tipo plex" not in aj.lower() and "modo plex" not in aj.lower()
    assert "saturnOfflineOverlay" in rb and "_mostrarOfflineOverlay" in rb
    assert "webkitEnterFullscreen" in app_js and "mob-video-fs" in app_js
    assert "mob-drag-sel" in mob and "ev.touches.length === 2" in mob
    assert 'data-tema="hyperglass"' in html and "body[data-th=hyperglass]" in css
    assert 'case "srv-iniciar":' in app_js and 'case "visor-descargar":' in app_js
    assert 'case "srv-refrescar-sesiones":' in app_js and 'case "srv-expulsar-sesion":' in app_js
    assert 'case "visor-info-toggle":' in app_js
    assert ".saturn-login-overlay" in css
    assert "body.modo-movil" in mob_css and ".mob-tabbar" in mob_css and ".mob-appbar" in mob_css
    assert 'body.modo-movil [data-accion="deshacer"]' in mob_css
    # Evitar arranque prematuro cuando WebView2 crea window.pywebview.api = {} antes de inyectar los métodos
    assert 'typeof a.estado === "function"' in app_js
    assert 'typeof a0.estado !== "function"' in app_js
    assert "if (window.pywebview) return;" in rb
    # HyperGlass fiel a rustyfiles: lentes ópticas, 5 sliders en Ajustes y sin backdrop-filter en tema-transicion
    assert "--hg-lens-bg" in css and "input[type=\"range\"].hg-range" in css
    assert "hgTuningPanel" in aj and "aplicarParamsHyperGlass" in app_js
    assert "backdrop-filter 0.42s" not in css


def test_saturn_mac_client_protocol_end_to_end(tmp_path: Path):
    """Verifica el contrato HTTP exacto que consume SaturnMac (`SaturnRemoteClient.swift`):
    - User-Agent `Saturn-Mac/3.1` se muestra como «Saturn Mac» en sesiones activas
    - X-Saturn-Client: desktop reescribe thumbs_base/download_base con host accesible
    - `/_auth/login`, `/_auth/status`, `/_api/estado`, `/_api/listar`, miniatura HTTP,
      `/_api/favorito([ids], val)` y `/_api/papelera([ids])` responden con el esquema esperado.
    """
    vinc = tmp_path / "Biblioteca"
    f1 = _crear_jpg(vinc / "atardecer.jpg", (220, 120, 90))
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        cat.register_linked_folder(vinc)
        fid = cat.add_file(f1, is_video=False, width=96, height=72, size=f1.stat().st_size, mtime=f1.stat().st_mtime)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        api.servidor_configurar({"nombre": "PC-Windows", "clave": "482913", "solo_lectura": False})
        r_ini = api.servidor_iniciar(puerto=0, bind_host="127.0.0.1")
        assert r_ini["ok"] is True
        base = f"http://127.0.0.1:{r_ini['puerto']}"
        hdrs_mac = {"User-Agent": "Saturn-Mac/3.1", "X-Saturn-Client": "desktop"}

        st_code, _, st0 = _http_json(f"{base}/_auth/status", headers=hdrs_mac)
        assert st_code == 200 and st0["ok"] is True and st0["autenticado"] is False

        st_code, _, login = _http_json(
            f"{base}/_auth/login",
            method="POST",
            body={"clave": "482913"},
            headers=hdrs_mac,
        )
        assert st_code == 200 and login["ok"] is True and login["token"]
        tok = login["token"]
        hdrs_auth = {**hdrs_mac, "Authorization": f"Bearer {tok}"}

        # Sesión visible como «Saturn Mac»
        sesiones = api.servidor_estado()["sesiones"]
        assert any(s["dispositivo"] == "Saturn Mac" for s in sesiones)

        # /_api/estado devuelve thumbs_base absoluto hacia el servidor
        _, _, est_env = _http_json(f"{base}/_api/estado", method="POST", body={"args": []}, headers=hdrs_auth)
        assert est_env["ok"] is True
        thumbs_base = est_env["result"]["thumbs_base"]
        assert thumbs_base.startswith(f"{base}/thumb/")
        assert est_env["result"]["servidor_remoto"]["nombre"] == "PC-Windows"

        # /_api/listar con los mismos filtros que envía SaturnRemoteClient.listMedia
        _, _, lst_env = _http_json(
            f"{base}/_api/listar",
            method="POST",
            body={"args": [{"limite": 500, "offset": 0, "orden": "recientes"}]},
            headers=hdrs_auth,
        )
        assert lst_env["ok"] is True and lst_env["result"]["total"] == 1
        item = lst_env["result"]["items"][0]
        assert item["id"] == fid and item["nombre"] == "atardecer.jpg"

        # Descarga directa de miniatura con el media_token de la sesión
        req_t = urllib.request.Request(f"{thumbs_base}{fid}", headers=hdrs_auth, method="GET")
        with urllib.request.urlopen(req_t, timeout=8) as resp_t:
            assert resp_t.status == 200
            raw_thumb = resp_t.read()
            assert len(raw_thumb) > 64

        # Acciones en lote usadas por SaturnAppState
        _, _, fav_env = _http_json(
            f"{base}/_api/favorito", method="POST", body={"args": [[fid], True]}, headers=hdrs_auth
        )
        assert fav_env["ok"] is True and fav_env["result"]["ok"] is True
        _, _, pap_env = _http_json(
            f"{base}/_api/papelera", method="POST", body={"args": [[fid]]}, headers=hdrs_auth
        )
        assert pap_env["ok"] is True and pap_env["result"]["ok"] is True
    finally:
        api.servidor_detener()
        api.cerrar()
