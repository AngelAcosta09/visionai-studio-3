"""Pruebas de sacar archivos/carpetas, duplicados dentro de la misma carpeta e interfaz para Agentes (CLI + MCP + UI)."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

from visionai.agent.cli import main as agent_cli_main
from visionai.agent.mcp_server import handle_jsonrpc_message, run_stdio_server
from visionai.agent.tools import dispatch_tool
from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _jpg(ruta: Path, color: tuple[int, int, int], tam: tuple[int, int] = (64, 48), patron: int = 0) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", tam, color)
    if patron == 1:
        px = img.load()
        for y in range(tam[1]):
            for x in range(tam[0]):
                if (x // 8 + y // 8) % 2 == 0:
                    px[x, y] = (255 - color[0], 255 - color[1], 255 - color[2])
    elif patron == 2:
        px = img.load()
        for y in range(tam[1]):
            for x in range(tam[0]):
                if x < tam[0] // 2:
                    px[x, y] = (15, 15, 15)
                else:
                    px[x, y] = (240, 240, 240)
    img.save(ruta, format="JPEG", quality=92)
    return ruta


def test_sacar_imagenes_videos_y_carpetas_a_carpeta_padre(tmp_path: Path):
    raiz = tmp_path / "Biblio"
    cont = raiz / "Contenedor"
    hija = cont / "SubHija"
    hija.mkdir(parents=True)

    f_en_cont = _jpg(cont / "foto.jpg", (210, 50, 50), (80, 120))
    f_en_hija = _jpg(hija / "dentro.jpg", (50, 210, 50), (120, 60))

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        cat.add_file(f_en_cont, is_video=False, size=f_en_cont.stat().st_size, mtime=f_en_cont.stat().st_mtime)
        cat.add_file(f_en_hija, is_video=False, size=f_en_hija.stat().st_size, mtime=f_en_hija.stat().st_mtime)

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # Verificar dimensiones reales para Masonry en gestor_listar
        ls = api.gestor_listar(str(cont))
        assert ls["ok"] is True
        assert ls["archivos"][0]["ancho"] == 80 and ls["archivos"][0]["alto"] == 120

        # 1) Sacar la foto de Contenedor -> sube a Biblio
        res_f = api.gestor_sacar_de_carpeta(rutas_archivos=[str(f_en_cont)])
        assert res_f["ok"] is True
        assert (raiz / "foto.jpg").is_file()
        assert not f_en_cont.exists()

        # 2) Sacar la subcarpeta SubHija de Contenedor -> sube a Biblio/SubHija
        res_d = api.gestor_sacar_de_carpeta(rutas_carpetas=[str(hija)])
        assert res_d["ok"] is True
        assert (raiz / "SubHija" / "dentro.jpg").is_file()
        assert not hija.exists()

        # 3) No permite sacar fuera de la raíz vinculada Biblio
        res_bloqueado = api.gestor_sacar_de_carpeta(rutas_archivos=[str(raiz / "foto.jpg")])
        assert res_bloqueado["ok"] is False

        # SQLite correlacionado
        with Catalog(db_path) as cat:
            rutas = {r["path"] for r in cat.con.execute("SELECT path FROM files WHERE in_trash=0").fetchall()}
            assert rutas == {str(raiz / "foto.jpg"), str(raiz / "SubHija" / "dentro.jpg")}
    finally:
        api.cerrar()


def test_duplicados_dentro_de_la_misma_carpeta(tmp_path: Path):
    raiz = tmp_path / "Biblio"
    carp_a = raiz / "CarpetaA"
    carp_b = raiz / "CarpetaB"
    carp_a.mkdir(parents=True)
    carp_b.mkdir(parents=True)

    f1 = _jpg(carp_a / "igual_1.jpg", (100, 140, 180), patron=1)
    f2 = carp_a / "igual_2.jpg"
    f2.write_bytes(f1.read_bytes())
    # Otra copia en CarpetaB NO debe mezclarse cuando buscamos dentro de CarpetaA
    f3 = carp_b / "igual_en_b.jpg"
    f3.write_bytes(f1.read_bytes())
    # Foto única con patrón distinto en CarpetaA
    f4 = _jpg(carp_a / "unica.jpg", (10, 250, 20), patron=2)

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        for p in (f1, f2, f3, f4):
            cat.add_file(p, is_video=False, size=p.stat().st_size, mtime=p.stat().st_mtime)

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Análisis directo solo dentro de CarpetaA
        res = api.duplicados_dentro_carpeta(str(carp_a), True, True)
        assert res["ok"] is True
        for _ in range(600):
            prog = api.progreso()
            if not prog.get("activa"):
                break
            time.sleep(0.05)
        assert not prog.get("activa"), f"Tarea sigue activa: {prog}"
        assert not prog.get("error"), f"Error en tarea: {prog}"

        dups = api.duplicados()
        assert dups["fuente"] == "carpeta_interna"
        assert len(dups["grupos"]) == 1
        miembros = dups["grupos"][0]["miembros"]
        nombres = {m["nombre"] for m in miembros}
        assert nombres == {"igual_1.jpg", "igual_2.jpg"}
        assert "igual_en_b.jpg" not in nombres

        # 2) Análisis global y luego filtrado instantáneo (sin reanálisis) dentro de CarpetaA
        res_g = api.duplicados_analizar()
        assert res_g["ok"] is True
        for _ in range(600):
            prog = api.progreso()
            if not prog.get("activa"):
                break
            time.sleep(0.05)
        assert not prog.get("activa")

        res_fast = api.duplicados_dentro_carpeta(str(carp_a), True, False)
        assert res_fast["ok"] is True
        assert res_fast.get("directo") is True
        dups_fast = api.duplicados()
        assert dups_fast["fuente"] == "carpeta_interna"
        assert len(dups_fast["grupos"]) == 1
        assert {m["nombre"] for m in dups_fast["grupos"][0]["miembros"]} == {"igual_1.jpg", "igual_2.jpg"}
    finally:
        api.cerrar()


def test_agent_mcp_server_y_cli_json(tmp_path: Path, capsys):
    raiz = tmp_path / "Biblio"
    sub = raiz / "Viajes"
    sub.mkdir(parents=True)
    f1 = _jpg(sub / "playa.jpg", (40, 120, 240))

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        cat.add_file(f1, is_video=False, size=f1.stat().st_size, mtime=f1.stat().st_mtime)

    # 1) CLI capabilities y call
    rc_cap = agent_cli_main(["capabilities"])
    assert rc_cap == 0
    cap_json = json.loads(capsys.readouterr().out)
    assert cap_json["ok"] is True
    tool_names = {t["name"] for t in cap_json["tools"]}
    assert {
        "visionai_status",
        "visionai_folders_list",
        "visionai_extract_to_parent",
        "visionai_duplicates_within_folder",
        "visionai_persons_assign",
        "visionai_trash_purge_disk",
    }.issubset(tool_names)

    rc_st = agent_cli_main(["--catalogo", str(db_path), "--salida", str(tmp_path / "out"), "call", "visionai_status"])
    assert rc_st == 0
    st_json = json.loads(capsys.readouterr().out)
    assert st_json["ok"] is True
    assert len(st_json["result"]["carpetas_vinculadas"]) == 1

    # 2) Servidor MCP sobre stdio (initialize, tools/list, tools/call)
    mensajes = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "visionai_persons_assign",
            "arguments": {"rutas_carpetas": [str(sub)], "nombre_nueva": "Elena"},
        }},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "visionai_trash_purge_disk",
            "arguments": {"ids": [1]},  # falta firma -> debe bloquearse
        }},
    ]
    inp = io.StringIO("\n".join(json.dumps(m) for m in mensajes) + "\n")
    out = io.StringIO()
    rc_mcp = run_stdio_server(catalogo=str(db_path), salida=str(tmp_path / "out"), inp=inp, out=out)
    assert rc_mcp == 0
    resps = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert [r["id"] for r in resps] == [1, 2, 3, 4]
    assert resps[0]["result"]["serverInfo"]["name"] == "visionai-studio-3"
    assert len(resps[1]["result"]["tools"]) >= 15
    assert resps[2]["result"]["isError"] is False
    assert resps[3]["result"]["isError"] is True  # firma obligatoria


def test_contratos_ui_seleccion_masonry_duplicados_y_agente():
    web = Path(__file__).resolve().parents[1] / "src" / "visionai" / "gui_web" / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    app_js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (web / "app.js", web / "js" / "vistas_secundarias.js", web / "js" / "visor.js")
    )
    fm_js = (web / "js" / "gestor_archivos.js").read_text(encoding="utf-8")
    ag_js = (web / "js" / "agent_bridge.js").read_text(encoding="utf-8")
    css = (web / "app.css").read_text(encoding="utf-8")

    assert 'id="selbarFm"' in html
    assert 'src="js/agent_bridge.js' in html
    assert "dups-carpeta-interna-elegir" in app_js
    assert "duplicados_dentro_carpeta" in app_js
    assert 'modo === "fm-dirs"' in app_js
    assert 'modo === "fm-files"' in app_js
    assert "fmRefluirMedia" in fm_js
    assert "pintaSelFm" in fm_js
    assert "fm-sacar-dirs" in fm_js
    assert "fm-sacar-files" in fm_js
    assert "fm-media-masonry" in fm_js
    assert ".fm-media-masonry" in css
    assert "VisionAIAgent" in ag_js
    assert "dlgElegirTiemposRostro" in app_js
    assert ".dlg-ts-tools" in css
    assert "visorTiemposMenu" in app_js
    assert "visor-ts-asignar" in app_js
    assert "visor-ts-rechazar" in app_js
    assert "carasTodas" in app_js
    assert ".visor-ts-menu" in css
    assert "fmMoverArrastrados" in fm_js
    assert "fm-drop-target" in app_js
    assert "instalarBotonesNavegacionMouse" in app_js
    assert "navegarHistorialAtras" in app_js
    assert "navegarHistorialAdelante" in app_js
    assert "ev.button === 3" in app_js
    assert "ev.button === 4" in app_js
    assert ".fm-drag-ghost" in css
    assert ".fm-drop-target" in css


def test_coexistencia_dos_personas_y_tiempos_video(tmp_path: Path):
    raiz = tmp_path / "Biblio"
    raiz.mkdir()
    vid = raiz / "clip.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    foto = _jpg(raiz / "pareja.jpg", (120, 80, 180), patron=1)

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        vid_id = cat.add_file(vid, is_video=True, size=vid.stat().st_size, mtime=vid.stat().st_mtime)
        foto_id = cat.add_file(foto, is_video=False, size=foto.stat().st_size, mtime=foto.stat().st_mtime)
        # Vídeo limpiado previamente: 3 timestamps detectados y rechazados
        l1 = cat.add_face_link(vid_id, (10, 10, 50, 50), person_id=None, state="rejected", time_ms=10_000)
        l2 = cat.add_face_link(vid_id, (20, 20, 60, 60), person_id=None, state="rejected", time_ms=45_000)
        l3 = cat.add_face_link(vid_id, (30, 30, 70, 70), person_id=None, state="rejected", time_ms=90_000)

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Crear Persona 1 (Ana) asignando SOLO los 2 primeros tiempos (0:10 y 0:45)
        r1 = api.caras_crear_y_asociar([vid_id], "Ana", False, [l1, l2])
        assert r1["ok"] is True
        pid_ana = r1["person_id"]

        # 2) Crear Persona 2 (Berta) asignando SOLO el 3er tiempo (1:30): NO debe sustituir a Ana
        r2 = api.caras_crear_y_asociar([vid_id], "Berta", False, [l3])
        assert r2["ok"] is True
        pid_berta = r2["person_id"]

        # 3) Crear Persona 3 (Carla) sin tiempos (link_ids=[]): debe coexistir con Ana y Berta
        r3 = api.caras_crear_y_asociar([vid_id], "Carla", False, [])
        assert r3["ok"] is True
        pid_carla = r3["person_id"]

        det_vid = api.detalle(vid_id)
        activas_vid = [c for c in det_vid["caras"] if c["state"] != "rejected"]
        por_persona = {}
        for c in activas_vid:
            por_persona.setdefault(c["persona_id"], []).append(c["time_ms"])
        assert sorted(por_persona[pid_ana]) == [10_000, 45_000]
        assert por_persona[pid_berta] == [90_000]
        assert len(por_persona[pid_carla]) == 1 and por_persona[pid_carla][0] < 0

        # Deshacer quita solo a Carla; Ana y Berta permanecen
        u = api.deshacer()
        assert u["ok"] is True
        det_vid2 = api.detalle(vid_id)
        pids_tras_undo = {c["persona_id"] for c in det_vid2["caras"] if c["state"] != "rejected"}
        assert pids_tras_undo == {pid_ana, pid_berta}

        # Descartar 1 minuto concreto de Ana vía cara_links_rechazar (menú integrado del visor)
        r_disc = api.cara_links_rechazar([l1])
        assert r_disc["ok"] is True and r_disc["cambios"] == 1
        det_vid3 = api.detalle(vid_id)
        tiempos_ana = [c["time_ms"] for c in det_vid3["caras"] if c["persona_id"] == pid_ana and c["state"] != "rejected"]
        assert tiempos_ana == [45_000]
        # Deshacer restaura l1 en Ana
        assert api.deshacer()["ok"] is True

        # 4) En una foto sin tiempos, crear 2 personas consecutivas (sin link_ids) también coexisten
        rf1 = api.caras_crear_y_asociar([foto_id], "Ana", True)
        rf2 = api.caras_crear_y_asociar([foto_id], "Berta", True)
        assert rf1["ok"] is True and rf2["ok"] is True
        det_foto = api.detalle(foto_id)
        pids_foto = {c["persona_id"] for c in det_foto["caras"] if c["state"] != "rejected"}
        assert pids_foto == {pid_ana, pid_berta}
    finally:
        api.cerrar()


def test_agent_remove_batch_set_only_pagination_y_resumen_recursivo(tmp_path: Path):
    raiz = tmp_path / "Biblio"
    sub = raiz / "Subcarpeta"
    sub.mkdir(parents=True)
    f1 = _jpg(sub / "a1.jpg", (200, 40, 40), patron=1)
    f2 = sub / "a2.jpg"
    f2.write_bytes(f1.read_bytes())
    f3 = _jpg(sub / "b1.jpg", (40, 200, 40), patron=2)
    f4 = sub / "b2.jpg"
    f4.write_bytes(f3.read_bytes())

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        ids = [
            cat.add_file(p, is_video=False, size=p.stat().st_size, mtime=p.stat().st_mtime)
            for p in (f1, f2, f3, f4)
        ]

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Resumen de folders_list distingue directos (0) vs recursivo (4)
        fl = dispatch_tool(api, "visionai_folders_list", {"ruta": str(raiz)})
        assert fl["ok"] is True
        assert fl["resumen"]["directos"]["total"] == 0
        assert fl["resumen"]["recursivo"]["total"] == 4

        # 2) Asignar 2 personas a toda la carpeta y quitar solo 1 y luego todas en 1 transacción atómica
        r_a = dispatch_tool(api, "visionai_persons_assign", {"rutas_carpetas": [str(sub)], "nombre_nueva": "Uno"})
        r_b = dispatch_tool(api, "visionai_persons_assign", {"rutas_carpetas": [str(sub)], "nombre_nueva": "Dos"})
        assert r_a["ok"] and r_b["ok"]
        pid_uno, pid_dos = r_a["person_id"], r_b["person_id"]

        rm_uno = dispatch_tool(api, "visionai_persons_remove", {
            "rutas_carpetas": [str(sub)],
            "person_ids": [pid_uno],
        })
        assert rm_uno["ok"] is True
        assert rm_uno["cambios"] == 4
        assert pid_uno in rm_uno["personas_eliminadas"]
        # Dos sigue presente
        assert any(p["id"] == pid_dos for p in api.personas_lista())

        # Quitar todas en lote atómico
        rm_all = dispatch_tool(api, "visionai_persons_remove", {
            "rutas_carpetas": [str(sub)],
            "todas": True,
        })
        assert rm_all["ok"] is True
        assert rm_all["cambios"] == 4
        assert pid_dos in rm_all["personas_eliminadas"]

        # 3) visionai_persons_set_only en lote
        r_only = dispatch_tool(api, "visionai_persons_set_only", {
            "file_ids": ids[:2],
            "nombres_nuevos": ["Sola"],
        })
        assert r_only["ok"] is True
        assert len(r_only["personas"]) == 1

        # 4) Paginación en visionai_duplicates_get
        api._dups = {
            "fuente": "catalogo",
            "grupos": [
                {"grupo": 0, "tipo": "exacto", "miembros": [
                    {"file_id": ids[0], "path": str(f1), "nombre": "a1.jpg", "score": 1.0, "mejor": True, "bytes": 100},
                    {"file_id": ids[1], "path": str(f2), "nombre": "a2.jpg", "score": 0.9, "mejor": False, "bytes": 100},
                ]},
                {"grupo": 1, "tipo": "exacto", "miembros": [
                    {"file_id": ids[2], "path": str(f3), "nombre": "b1.jpg", "score": 1.0, "mejor": True, "bytes": 200},
                    {"file_id": ids[3], "path": str(f4), "nombre": "b2.jpg", "score": 0.9, "mejor": False, "bytes": 200},
                ]},
            ],
        }
        p1 = dispatch_tool(api, "visionai_duplicates_get", {"offset": 0, "limit": 1, "tipo": "exacto"})
        assert p1["ok"] is True
        assert p1["total_grupos"] == 2
        assert p1["total_filtrados"] == 2
        assert len(p1["grupos"]) == 1
        assert p1["has_more"] is True
        assert p1["next_offset"] == 1
        assert p1["bytes_recuperables"] == (f2.stat().st_size + f4.stat().st_size)

        p2 = dispatch_tool(api, "visionai_duplicates_get", {"offset": 1, "limit": 1, "tipo": "exacto"})
        assert len(p2["grupos"]) == 1
        assert p2["has_more"] is False
        assert p2["next_offset"] is None

        # 5) visionai_batch ejecuta varias tools en 1 llamada y bloquea anidado
        bat = dispatch_tool(api, "visionai_batch", {
            "calls": [
                {"name": "visionai_status", "arguments": {}},
                {"name": "visionai_persons_list", "arguments": {}},
                {"name": "visionai_batch", "arguments": {"calls": []}},
            ],
        })
        assert bat["total"] == 3
        assert bat["ok_count"] == 2
        assert bat["error_count"] == 1
        assert bat["ok"] is False
    finally:
        api.cerrar()


def test_agent_utf8_cp1252_y_arranque_perezoso_mcp(tmp_path: Path):
    # 1) Arranque perezoso: initialize/ping/tools/list NO instancian Api
    llamadas_factory = []

    def _factory():
        llamadas_factory.append(1)
        raise AssertionError("Api no debe instanciarse antes de tools/call")

    r_init = handle_jsonrpc_message(_factory, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    r_ping = handle_jsonrpc_message(_factory, {"jsonrpc": "2.0", "id": 2, "method": "ping"})
    r_list = handle_jsonrpc_message(_factory, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert r_init["result"]["serverInfo"]["name"] == "visionai-studio-3"
    assert r_ping["result"] == {}
    assert len(r_list["result"]["tools"]) >= 25
    assert llamadas_factory == []

    # 2) Subproceso MCP real bajo PYTHONIOENCODING=cp1252 y SIN PYTHONPATH con nombres cirílicos/CJK
    raiz = tmp_path / "Biblio"
    sub = raiz / "Папка_テスト"
    sub.mkdir(parents=True)
    f_cyr = _jpg(sub / "привет_テスト.jpg", (90, 150, 210), patron=1)
    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        cat.add_file(f_cyr, is_video=False, size=f_cyr.stat().st_size, mtime=f_cyr.stat().st_mtime)

    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["PYTHONIOENCODING"] = "cp1252"
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "visionai_folders_list",
            "arguments": {"ruta": str(sub)},
        }},
    ]
    payload = ("\n".join(json.dumps(m, ensure_ascii=False) for m in msgs) + "\n").encode("utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "visionai.agent", "--catalogo", str(db_path), "--salida", str(tmp_path / "out"), "mcp"],
        input=payload,
        capture_output=True,
        env=env,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    lines = [ln for ln in proc.stdout.decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    res_call = json.loads(lines[1])
    assert res_call["result"]["isError"] is False
    data = json.loads(res_call["result"]["content"][0]["text"])
    assert data["ok"] is True
    assert data["archivos"][0]["nombre"] == "привет_テスト.jpg"


def test_auditoria_pool_sqlite_bytes_raiz_portada_y_seguridad_media(tmp_path: Path):
    import urllib.error
    import urllib.request
    from visionai.gui_web.api_gestor import _b64_ruta

    raiz = tmp_path / "Vinculada"
    fuera = tmp_path / "FueraDeBiblioteca"
    raiz.mkdir()
    fuera.mkdir()
    f_ok = _jpg(raiz / "dentro.jpg", (80, 140, 220), patron=1)
    f_out = _jpg(fuera / "privada.jpg", (220, 60, 60), patron=2)

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        fid = cat.add_file(f_ok, is_video=False, size=f_ok.stat().st_size, mtime=f_ok.stat().st_mtime)

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Pool SQLite thread-local reutiliza la misma conexión en llamadas sucesivas
        with api._cat() as c1:
            con1 = c1.con
        with api._cat() as c2:
            con2 = c2.con
        assert con1 is con2

        # 2) Vista raíz de Carpetas devuelve bytes reales (>0), no 0
        ls_raiz = api.gestor_listar("")
        assert ls_raiz["ok"] is True
        assert ls_raiz["carpetas"][0]["bytes"] == f_ok.stat().st_size
        assert ls_raiz["resumen"]["recursivo"]["bytes"] == f_ok.stat().st_size

        # 3) Album portada vía herramienta agente `visionai_albums_manage`
        alb = dispatch_tool(api, "visionai_albums_manage", {"accion": "crear", "nombre": "Favoritas"})
        assert alb["ok"] is True
        port = dispatch_tool(api, "visionai_albums_manage", {
            "accion": "portada", "album_id": alb["id"], "file_id": fid,
        })
        assert port["ok"] is True

        # 4) MediaServer /fmthumb y /fmmedia: ETag determinista y bloqueo 403 fuera de carpetas vinculadas
        srv = api._servidor_media()
        url_ok = f"{srv.url_fmthumbs}?p={_b64_ruta(str(f_ok))}&tam=160"
        with urllib.request.urlopen(url_ok, timeout=5) as resp:
            assert resp.status == 200
            etag1 = resp.headers.get("ETag")
            assert etag1 and etag1.startswith('"fm-')
        req_304 = urllib.request.Request(url_ok, headers={"If-None-Match": etag1})
        try:
            urllib.request.urlopen(req_304, timeout=5)
            assert False, "Debió devolver 304 Not Modified con ETag determinista"
        except urllib.error.HTTPError as exc:
            assert exc.code == 304

        url_out = f"{srv.url_fmthumbs}?p={_b64_ruta(str(f_out))}&tam=160"
        try:
            urllib.request.urlopen(url_out, timeout=5)
            assert False, "Debió bloquear con 403 archivo fuera de carpetas vinculadas"
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        api.cerrar()


def test_tematica_custom_sale_primero_con_sus_archivos_en_orden_tematica(tmp_path: Path):
    raiz = tmp_path / "Biblio"
    raiz.mkdir()
    f_auto = _jpg(raiz / "arcoiris.jpg", (20, 120, 220), patron=1)
    f_custom = _jpg(raiz / "mi_custom.jpg", (220, 80, 120), patron=2)
    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        id_auto = cat.add_file(f_auto, is_video=False, size=f_auto.stat().st_size, mtime=10.0)
        id_custom = cat.add_file(f_custom, is_video=False, size=f_custom.stat().st_size, mtime=20.0)
        cat.con.execute(
            "INSERT INTO analyses(file_id, category, analyzed_at) VALUES(?, ?, 1.0)",
            (id_auto, "arcoíris"),
        )
        cat.create_tematica("ZCustom")
        cat.con.execute(
            "INSERT INTO file_tematica_override(file_id, tematica, updated_at) VALUES(?, ?, 1.0)",
            (id_custom, "ZCustom"),
        )
        cat.con.commit()

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        idx = api.galeria_indice_tematicas({})
        assert idx["ok"] is True
        assert idx["tematicas"][0]["nombre"] == "ZCustom"
        assert idx["tematicas"][0]["custom"] is True
        assert idx["tematicas"][0]["n"] == 1

        # En orden "tematica", aunque ZCustom empiece por Z, sus archivos llegan en la primera página (limite=1)
        ls = api.listar({"orden": "tematica", "limite": 1, "offset": 0})
        assert len(ls["items"]) == 1
        assert ls["items"][0]["id"] == id_custom
        assert ls["items"][0]["tematica"] == "ZCustom"
    finally:
        api.cerrar()


def test_busqueda_tematica_exacta_no_mezcla_otras_ni_top3_ni_carpeta_padre(tmp_path: Path):
    raiz = tmp_path / "Porno"
    raiz.mkdir()
    f_porno = _jpg(raiz / "clip1.jpg", (210, 50, 90), patron=1)
    f_meme_en_porno = _jpg(raiz / "chiste.jpg", (50, 210, 90), patron=2)
    f_selfie = _jpg(raiz / "yo.jpg", (90, 90, 220), patron=1)
    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(raiz)
        id_porno = cat.add_file(f_porno, is_video=False, size=f_porno.stat().st_size, mtime=10.0)
        id_meme = cat.add_file(f_meme_en_porno, is_video=False, size=f_meme_en_porno.stat().st_size, mtime=20.0)
        id_selfie = cat.add_file(f_selfie, is_video=False, size=f_selfie.stat().st_size, mtime=30.0)
        cat.ensure_dir_paths()
        cat.create_tematica("Porno")
        cat.create_tematica("memes")
        cat.con.execute(
            "INSERT INTO file_tematica_override(file_id, tematica, updated_at) VALUES(?, 'Porno', 1.0)",
            (id_porno,),
        )
        # chiste.jpg vive en carpeta "Porno" y tenía análisis previo "selfie" + top3 "selfie",
        # pero fue movido explícitamente a la temática "memes" -> NO debe salir al buscar "porno" ni "selfie"
        cat.con.execute(
            "INSERT INTO analyses(file_id, category, top3, analyzed_at) VALUES(?, 'selfie', '[[\"selfie\",0.9]]', 1.0)",
            (id_meme,),
        )
        cat.con.execute(
            "INSERT INTO file_tematica_override(file_id, tematica, updated_at) VALUES(?, 'memes', 1.0)",
            (id_meme,),
        )
        cat.con.execute(
            "INSERT INTO analyses(file_id, category, analyzed_at) VALUES(?, 'selfie', 1.0)",
            (id_selfie,),
        )
        cat.con.commit()

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Buscar "porno" en orden tematica: devuelve SOLO Porno, primero, sin memes
        idx_p = api.galeria_indice_tematicas({"q": "porno"})
        assert idx_p["tematicas"][0]["nombre"] == "Porno"
        ls_p = api.listar({"q": "porno", "orden": "tematica", "limite": 50, "offset": 0})
        assert [it["id"] for it in ls_p["items"]] == [id_porno]

        # 2) Buscar "selfie" en orden recientes: devuelve SOLO el selfie real, sin el meme reasignado
        ls_s = api.listar({"q": "selfie", "orden": "recientes", "limite": 50, "offset": 0})
        assert [it["id"] for it in ls_s["items"]] == [id_selfie]
    finally:
        api.cerrar()
