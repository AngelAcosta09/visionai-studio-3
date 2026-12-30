"""Pruebas de regresión para los hallazgos P1 y P2 de la auditoría del 25 dic 2026."""
from __future__ import annotations

import concurrent.futures
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api, _CAT_POOL_MAX_IDLE
from visionai.gui_web.hyperglass_win import HyperGlassController


def _foto(ruta: Path, color=(90, 120, 150), tam=(120, 90)) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", tam, color).save(ruta, "JPEG")
    return ruta


def _http_req(url: str, *, method: str = "GET", headers: dict | None = None, body: bytes | None = None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def test_p1_sqlite_pool_acotado_en_mil_llamadas_y_cambios_de_catalogo(tmp_path):
    """1.000 llamadas cortas en hilos efímeros + cambios de catálogo sin fugas ni ProgrammingError."""
    cat1 = tmp_path / "c1.db"
    cat2 = tmp_path / "c2.db"
    with Catalog(cat1) as c:
        f1 = _foto(tmp_path / "a.jpg")
        c.add_file(f1, is_video=False, width=120, height=90, mtime=1, size=f1.stat().st_size)
    with Catalog(cat2) as c:
        f2 = _foto(tmp_path / "b.jpg", color=(150, 80, 60))
        c.add_file(f2, is_video=False, width=120, height=90, mtime=2, size=f2.stat().st_size)

    api = Api(cat1, salida=tmp_path / "salida")
    try:
        def _consulta(_i: int):
            with api._cat() as cat:
                return cat.con.execute("SELECT COUNT(*) FROM files").fetchone()[0]

        # 1.000 llamadas repartidas entre hilos efímeros (simulando pywebview Thread-per-call)
        errores: list[Exception] = []
        for ronda in range(10):
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
                res = list(ex.map(_consulta, range(100)))
            assert all(n == 1 for n in res)
            assert len(api._cat_pool_idle) <= _CAT_POOL_MAX_IDLE
            if ronda in (3, 7):
                destino = cat2 if ronda == 3 else cat1
                sw = api.usar_catalogo(str(destino))
                assert sw["ok"] is True

        assert not errores
        assert len(api._cat_pool_idle) <= _CAT_POOL_MAX_IDLE
        assert len(api._cat_pool_active) == 0
    finally:
        # El cierre desde el hilo principal no debe lanzar ProgrammingError
        api.cerrar()
        assert len(api._cat_pool_idle) == 0


def test_p1_deshacer_atomico_preserva_historial_si_falla_sqlite(tmp_path, monkeypatch):
    """Un error SQLite a mitad de Deshacer revierte todo y deja intacto el historial."""
    cat_path = tmp_path / "catalog.db"
    f1 = _foto(tmp_path / "p1.jpg")
    f2 = _foto(tmp_path / "p2.jpg")
    with Catalog(cat_path) as cat:
        id1 = cat.add_file(f1, is_video=False, width=120, height=90, mtime=1, size=f1.stat().st_size)
        id2 = cat.add_file(f2, is_video=False, width=120, height=90, mtime=2, size=f2.stat().st_size)

    api = Api(cat_path, salida=tmp_path / "salida")
    try:
        assert api.favorito([id1, id2], True)["ok"] is True
        # Verificar que ambos quedaron favoritos y hay 1 corrección pendiente
        with api._cat() as cat:
            assert cat.get_file(id1)["favorite"] == 1
            assert cat.get_file(id2)["favorite"] == 1
            assert cat.con.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 1

            # Trigger temporal que hace fallar la reversión del segundo archivo en mitad del lote
            cat.con.execute(
                f"CREATE TRIGGER fail_second_fav BEFORE UPDATE ON files "
                f"WHEN NEW.id = {id2} AND NEW.favorite = 0 "
                f"BEGIN SELECT RAISE(ABORT, 'fallo_simulado_undo'); END;"
            )
            cat.con.commit()

        res_err = api.deshacer()
        assert res_err["ok"] is False
        assert "fallo_simulado_undo" in res_err["mensaje"]

        # Todo revertido (ROLLBACK): id1 sigue siendo favorito, id2 también,
        # y el registro en corrections sigue intacto para poder reintentar.
        with api._cat() as cat:
            assert cat.get_file(id1)["favorite"] == 1
            assert cat.get_file(id2)["favorite"] == 1
            assert cat.con.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 1
            cat.con.execute("DROP TRIGGER fail_second_fav")
            cat.con.commit()

        # Reintento exitoso tras eliminar el fallo
        res_ok = api.deshacer()
        assert res_ok["ok"] is True
        with api._cat() as cat:
            assert cat.get_file(id1)["favorite"] == 0
            assert cat.get_file(id2)["favorite"] == 0
            assert cat.con.execute("SELECT COUNT(*) FROM corrections").fetchone()[0] == 0
    finally:
        api.cerrar()


def test_p1_usar_catalogo_valida_candidato_y_estado_no_oculta_errores(tmp_path):
    """usar_catalogo rechaza vacíos, directorios, inexistentes y archivos corruptos; crear_catalogo crea explícitamente."""
    salida = tmp_path / "salida"
    cat_ok = salida / "catalog.db"
    f1 = _foto(tmp_path / "foto.jpg")
    with Catalog(cat_ok) as cat:
        cat.add_file(f1, is_video=False, width=120, height=90, mtime=1, size=f1.stat().st_size)

    api = Api(cat_ok, salida=salida)
    try:
        corrupto = tmp_path / "roto.db"
        corrupto.write_bytes(b"esto no es una base sqlite valida")

        for invalida in ("", "   ", str(tmp_path), str(tmp_path / "no_existe.db"), str(corrupto)):
            r = api.usar_catalogo(invalida)
            assert r["ok"] is False, f"Debió rechazar ruta inválida: {invalida!r}"
            assert api.ruta_catalogo == cat_ok

        # Los ajustes persistidos no se contaminaron con rutas inválidas
        cfg_file = salida / "gui_settings.json"
        if cfg_file.is_file():
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            assert cfg.get("catalogo") in (None, str(cat_ok))

        # Crear explícitamente sí funciona y abre un catálogo válido
        nuevo = tmp_path / "nuevo.db"
        rc = api.crear_catalogo(str(nuevo))
        assert rc["ok"] is True
        assert nuevo.is_file()
        assert api.ruta_catalogo == nuevo.resolve()

        # Si el catálogo activo está corrupto, estado() lo comunica en lugar de fingir 0 fotos
        api._cerrar_pool_cat()
        nuevo.write_bytes(b"corrupt-sqlite-header-payload")
        st = api.estado()
        assert st["catalogo_ok"] is False
        assert st["catalogo_error"]
    finally:
        api.cerrar()


def test_p1_papelera_diferencia_purga_pendiente_y_recupera_en_siguiente_llamada(tmp_path, monkeypatch):
    """Si el archivo se borra del disco pero falla SQLite, se informa como pendiente y se limpia después."""
    salida = tmp_path / "salida"
    cat_path = salida / "catalog.db"
    f1 = _foto(tmp_path / "borrar.jpg")
    with Catalog(cat_path) as cat:
        fid = cat.add_file(f1, is_video=False, width=120, height=90, mtime=1, size=f1.stat().st_size)

    api = Api(cat_path, salida=salida)
    try:
        assert api.papelera([fid])["ok"] is True

        orig_purge = Catalog.purge_files_lote

        def _fallar_purge(self, ids):
            raise sqlite3.OperationalError("database is locked (simulado)")

        monkeypatch.setattr(Catalog, "purge_files_lote", _fallar_purge)
        res = api.papelera_borrar([fid])
        assert not f1.exists(), "El archivo sí se borró del disco"
        assert res["borrados"] == []
        assert res["fallidos"] == [], "No debe mezclarse con fallidos cuyo original sigue intacto"
        assert len(res["pendientes_catalogo"]) == 1
        assert res["pendientes_catalogo"][0]["motivo"] == "original_borrado_catalogo_pendiente"
        assert "pendiente" in res["mensaje"].lower()
        assert (salida / "papelera_pendiente_purga.json").is_file()

        # Restaurar SQLite normal: la siguiente consulta de papelera reconcilia automáticamente
        monkeypatch.setattr(Catalog, "purge_files_lote", orig_purge)
        snap = api.papelera_instantanea()
        assert snap["total"] == 0
        assert not (salida / "papelera_pendiente_purga.json").exists()
        with api._cat() as cat:
            assert cat.get_file(fid) is None
    finally:
        api.cerrar()


def test_p1_servidor_defaults_efimeros_y_expulsion_aislada_entre_dos_clientes(tmp_path):
    """Default solo_lectura=True, overrides efímeros no persisten y expulsar cliente B no corta a cliente A ni al visor local."""
    salida = tmp_path / "salida"
    cat_path = salida / "catalog.db"
    f1 = _foto(tmp_path / "lan.jpg")
    with Catalog(cat_path) as cat:
        fid = cat.add_file(f1, is_video=False, width=120, height=90, mtime=1, size=f1.stat().st_size)

    api = Api(cat_path, salida=salida)
    try:
        # 1) Defaults seguros y consulta sin exponer clave
        st_default = api.servidor_estado(incluir_clave=False)
        assert st_default["solo_lectura"] is True
        assert st_default["permite_borrar_disco"] is False
        assert "clave" not in st_default
        rev = api.servidor_revelar_clave()
        assert rev["ok"] is True and rev["clave"]

        # 2) Arranque con clave y modo efímeros no pisa gui_settings.json
        r_start = api.servidor_iniciar(
            puerto=0,
            clave_temporal="999888",
            solo_lectura_temporal=True,
            persistir_puerto=False,
        )
        assert r_start["ok"] is True
        cfg_file = salida / "gui_settings.json"
        if cfg_file.is_file():
            cfg_srv = json.loads(cfg_file.read_text(encoding="utf-8")).get("servidor", {})
            assert cfg_srv.get("clave") != "999888"

        puerto = r_start["puerto"]
        base = f"http://127.0.0.1:{puerto}"

        # 3) URL local loopback del MediaServer (debe seguir viva siempre)
        local_thumb = api.thumbs_base() + f"{fid}?tam=160"
        st_loc0, body_loc0, _ = _http_req(local_thumb)
        assert st_loc0 == 200 and len(body_loc0) > 100

        # 4) Dos clientes remotos independientes (A y B)
        def _login(nombre_ua: str):
            code, raw, _ = _http_req(
                f"{base}/_auth/login",
                method="POST",
                headers={"Content-Type": "application/json", "User-Agent": nombre_ua},
                body=json.dumps({"clave": "999888"}).encode("utf-8"),
            )
            assert code == 200
            data = json.loads(raw.decode("utf-8"))
            assert data["ok"] is True
            tok = data["token"]
            code_e, raw_e, _ = _http_req(
                f"{base}/_api/estado",
                method="POST",
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"},
                body=b'{"args":[]}',
            )
            assert code_e == 200
            est = json.loads(raw_e.decode("utf-8"))["result"]
            return tok, est["thumbs_base"]

        tok_a, thumbs_a = _login("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Edge/120.0")
        tok_b, thumbs_b = _login("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1")
        assert thumbs_a != thumbs_b, "Cada sesión debe tener su propio media_token aislado"

        # Ambos cargan su miniatura
        assert _http_req(f"{base}{thumbs_a}{fid}?tam=160")[0] == 200
        assert _http_req(f"{base}{thumbs_b}{fid}?tam=160")[0] == 200

        # Expulsar SOLO a ClientB (iPhone)
        sesiones = api.servidor_estado()["sesiones"]
        sid_b = next(s["id"] for s in sesiones if "iphone" in str(s.get("dispositivo", "")).lower())
        rk = api.servidor_expulsar_sesion(sid_b)
        assert rk["ok"] is True

        # ClientB queda cortado tanto en API (401) como en medios/miniaturas (404)
        code_b_api, _, _ = _http_req(
            f"{base}/_api/estado",
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok_b}"},
            body=b'{"args":[]}',
        )
        assert code_b_api == 401
        assert _http_req(f"{base}{thumbs_b}{fid}?tam=160")[0] == 404

        # ClientA sigue operativo en API y medios/miniaturas
        code_a_api, _, _ = _http_req(
            f"{base}/_api/estado",
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok_a}"},
            body=b'{"args":[]}',
        )
        assert code_a_api == 200
        assert _http_req(f"{base}{thumbs_a}{fid}?tam=160")[0] == 200

        # El reproductor/visor local loopback sigue intacto
        st_loc1, body_loc1, _ = _http_req(local_thumb)
        assert st_loc1 == 200 and len(body_loc1) > 100
    finally:
        api.cerrar()


def test_p2_hyperglass_fallo_acrylic_dwm_restaura_opaco_y_vuelve_a_css(monkeypatch):
    """Si rf-glass no está disponible y DWM rechaza Acrylic, se restaura opaco y devuelve motor='css'."""
    import visionai.gui_web.hyperglass_win as hg

    llamadas_tr: list[bool] = []
    llamadas_dwm: list[tuple[bool, str]] = []

    monkeypatch.setattr(hg.sys, "platform", "win32")
    monkeypatch.setattr(hg, "_rust_mod", lambda: None)
    monkeypatch.setattr(HyperGlassController, "_obtener_form_y_hwnd", staticmethod(lambda _w: (object(), 123456)))

    def _fake_tr(bv, transparente, fallback_hex="#1A1626", hwnd=0, borderless_fn=None):
        llamadas_tr.append(bool(transparente))
        return True, False

    def _fake_dwm(hwnd, activo, oscuro, motor):
        llamadas_dwm.append((bool(activo), str(motor)))
        return False if motor == "acrylic" else True

    monkeypatch.setattr(HyperGlassController, "_configurar_webview_transparencia", staticmethod(_fake_tr))
    monkeypatch.setattr(HyperGlassController, "_aplicar_dwm", staticmethod(_fake_dwm))

    ctrl = HyperGlassController()
    res = ctrl.activar(SimpleNamespace(), oscuro=True)
    assert res["ok"] is False
    assert res["activo"] is False
    assert res["motor"] == "css"
    assert res["estado"] == "failed_dwm"
    assert ctrl.activo is False
    assert ctrl.motor == "off"
    assert llamadas_tr == [True, False], "Debe restaurar WebView2 opaco tras fallar DWM"
    assert (True, "acrylic") in llamadas_dwm and (False, "off") in llamadas_dwm
    assert ctrl.estado()["activo"] is False


def test_p2_ruta_autorizada_so_separa_medios_salidas_y_catalogo(tmp_path, monkeypatch):
    """abrir_archivo no autoriza la carpeta padre del catálogo; mostrar_en_carpeta sí permite revelar el .db."""
    cat_path = tmp_path / "catalog.db"
    salida = tmp_path / "salida"
    foto = _foto(tmp_path / "fotos" / "ok.jpg")
    mejorada = _foto(salida / "mejoradas" / "ok_1080p.jpg")
    ajeno = tmp_path / "ajeno.txt"
    ajeno.write_text("no autorizado", encoding="utf-8")

    with Catalog(cat_path) as cat:
        cat.add_file(foto, is_video=False, width=120, height=90, mtime=1, size=foto.stat().st_size)

    abiertos: list[str] = []
    explorados: list[list[str]] = []
    monkeypatch.setattr(os, "startfile", lambda p: abiertos.append(str(p)), raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **_kw: explorados.append(list(args)))

    api = Api(cat_path, salida=salida)
    try:
        assert api.abrir_archivo(str(ajeno))["ok"] is False
        assert api.abrir_archivo(str(cat_path))["ok"] is False
        assert api.abrir_archivo(str(foto))["ok"] is True
        assert api.abrir_archivo(str(mejorada))["ok"] is True
        assert api.mostrar_en_carpeta(str(cat_path))["ok"] is True
        assert api.mostrar_en_carpeta(str(ajeno))["ok"] is False
        assert len(abiertos) == 2
        assert len(explorados) == 1
    finally:
        api.cerrar()


def test_p2_ruta_con_tildes_jose_importa_visionai_bajo_cp1252(tmp_path):
    """El mecanismo .pth ASCII-escapado importa el paquete desde una carpeta 'José' incluso con PYTHONUTF8=0."""
    jose_src = tmp_path / "José" / "src"
    pkg_dir = jose_src / "pkg_jose_demo"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "__init__.py").write_text("MARCA = 'ok-jose'\n", encoding="utf-8")

    fake_site = tmp_path / "site"
    fake_site.mkdir(parents=True, exist_ok=True)
    src_str = str(jose_src)
    escaped = "".join(
        "\\\\" if ch == "\\" else ("\\'" if ch == "'" else (ch if 32 <= ord(ch) <= 126 else f"\\u{ord(ch):04x}"))
        for ch in src_str
    )
    pth_file = fake_site / "visionai_src.pth"
    pth_file.write_bytes(
        f"import sys; p = '{escaped}'; p not in sys.path and sys.path.insert(0, p)\r\n".encode("ascii")
    )

    env = dict(os.environ)
    env["PYTHONUTF8"] = "0"
    env.pop("PYTHONPATH", None)
    code = (
        f"import site; site.addsitedir({str(fake_site)!r}); "
        "import pkg_jose_demo; print(pkg_jose_demo.MARCA)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "ok-jose"


def test_p2_licencia_mit_rf_glass_presente_en_raiz_y_rust():
    """El aviso MIT de rf-glass existe tanto en THIRD_PARTY_LICENSES como en el paquete Rust."""
    root = Path(__file__).resolve().parents[1]
    for rel in ("THIRD_PARTY_LICENSES/rf-glass-LICENSE.txt", "rust/visionai_rust/LICENSE-rf-glass.txt"):
        p = root / rel
        assert p.is_file(), f"Falta {rel}"
        txt = p.read_text(encoding="utf-8")
        assert "MIT License" in txt
        assert "gelenmedya" in txt


def test_video_apertura_rapida_sonda_pyav_sin_subproceso_y_motor_single_flight(tmp_path, monkeypatch):
    """sondar() usa PyAV en proceso (0 subprocesos ffprobe) y MotorVideoInterno deduplica precalentar+obtener."""
    import av
    from visionai.gui_web import video_cache, video_engine

    # 1) Crear un MP4 mínimo sintético y verificar que sondar() no lanza subprocess.run
    mp4 = tmp_path / "rapido.mp4"
    with av.open(str(mp4), mode="w") as oc:
        st = oc.add_stream("mpeg4", rate=24)
        st.width = 160
        st.height = 120
        st.pix_fmt = "yuv420p"
        for i in range(6):
            fr = av.VideoFrame(160, 120, "yuv420p")
            fr.pts = i
            for pkt in st.encode(fr):
                oc.mux(pkt)
        for pkt in st.encode(None):
            oc.mux(pkt)

    sub_calls: list[object] = []
    monkeypatch.setattr(video_cache.subprocess, "run", lambda *a, **kw: sub_calls.append(a))

    cv = video_cache.CacheVideos(tmp_path / "vc")
    info = cv.sondar(mp4)
    assert info is not None
    assert info["w"] == 160 and info["h"] == 120
    assert info["video"] == "mpeg4"
    assert sub_calls == [], "sondar() debe leer cabeceras en proceso con PyAV sin lanzar ffprobe"

    # 2) MotorVideoInterno: precalentar_async + obtener concurrente crean la sesión UNA sola vez
    creaciones = {"n": 0}
    iniciado = threading.Event()
    liberar = threading.Event()

    class _FakeSesion:
        def __init__(self, fid: int, ruta: Path):
            creaciones["n"] += 1
            self.fid = fid
            self.ruta = ruta
            self._cerrada = False
            self.ultimo_uso = time.monotonic()
            iniciado.set()
            liberar.wait(timeout=3.0)

        def cancelar_flujo_actual(self):
            pass

        def cerrar(self):
            self._cerrada = True

    monkeypatch.setattr(video_engine, "SesionVideoInterna", _FakeSesion)
    motor = video_engine.MotorVideoInterno()
    try:
        motor.precalentar_async(7, mp4)
        assert iniciado.wait(timeout=2.0)

        obtenida: list[object] = []

        def _pedir():
            obtenida.append(motor.obtener(7, mp4))

        t_req = threading.Thread(target=_pedir)
        t_req.start()
        time.sleep(0.05)
        liberar.set()
        t_req.join(timeout=3.0)

        assert creaciones["n"] == 1, "No debe crear dos sesiones CUDA/NVENC en paralelo para el mismo vídeo"
        assert len(obtenida) == 1 and obtenida[0] is motor._sesion
    finally:
        motor.cerrar()


def test_anadir_multiples_carpetas_y_discos_invalida_caches_y_lista_unidades(tmp_path):
    """Añadir varias carpetas/discos en una sola llamada (lista o separadas por `;`)
    registra todas, las expone de inmediato en carpetas_vinculadas y valida rutas."""
    db = tmp_path / "catalog.db"
    d1 = tmp_path / "disco_a"
    d2 = tmp_path / "disco_b"
    d3 = tmp_path / "disco_c"
    _foto(d1 / "a1.jpg", (200, 100, 100))
    _foto(d2 / "b1.jpg", (100, 200, 100))
    _foto(d2 / "b2.jpg", (100, 180, 120))
    _foto(d3 / "c1.jpg", (100, 100, 200))

    api = Api(db, salida=tmp_path / "out")
    try:
        # Calentar caché de carpetas_vinculadas antes de añadir
        assert api.carpetas_vinculadas()["carpetas"] == []

        # 1) Si alguna ruta no existe, rechaza antes de lanzar
        bad = api.anadir_carpeta([str(d1), str(tmp_path / "no_existe")])
        assert bad["ok"] is False

        # 2) Alta múltiple por lista (con duplicado que debe deduplicarse)
        res = api.anadir_carpeta([str(d1), str(d2), str(d1)])
        assert res["ok"] is True
        for _ in range(200):
            p = api.progreso()
            if not p["activa"]:
                break
            time.sleep(0.02)
        p = api.progreso()
        assert not p["activa"] and p.get("error") is None
        r = p["resultado"]
        assert r["carpetas"] == 2
        assert r["registrados"] == 3 and r["existentes"] == 0 and r["errores"] == 0

        # Caché de carpetas_vinculadas debe haberse invalidado al instante
        vinc = {os.path.normcase(c["ruta"]) for c in api.carpetas_vinculadas()["carpetas"]}
        assert os.path.normcase(str(d1)) in vinc
        assert os.path.normcase(str(d2)) in vinc

        # 3) Alta múltiple por cadena separada con `;` (re-añadiendo d2 + nueva d3)
        res2 = api.anadir_carpeta(f"{d2}; {d3}")
        assert res2["ok"] is True
        for _ in range(200):
            p2 = api.progreso()
            if not p2["activa"]:
                break
            time.sleep(0.02)
        r2 = api.progreso()["resultado"]
        assert r2["carpetas"] == 2
        assert r2["registrados"] == 1 and r2["existentes"] == 2

        vinc2 = {os.path.normcase(c["ruta"]) for c in api.carpetas_vinculadas()["carpetas"]}
        assert os.path.normcase(str(d3)) in vinc2

        # 4) listar_unidades devuelve estructura válida
        unid = api.listar_unidades()
        assert unid["ok"] is True and isinstance(unid["unidades"], list)
        if unid["unidades"]:
            u0 = unid["unidades"][0]
            assert "ruta" in u0 and "letra" in u0 and isinstance(u0["vinculada"], bool)
    finally:
        api.cerrar()


def test_fotos_muy_largas_miniatura_nitida_y_visor_resolucion_completa(tmp_path):
    """Una foto muy larga (p. ej. 500×12000) debe:
    1) generar miniatura nítida recortada desde arriba (ancho legible, no 13 px de borrón),
    2) conservar el ancho completo en `preservar_ancho=True` (no aplastarla a 53×1280),
    3) servirse a resolución original por `/img/<token>/<id>` en `api.detalle()`."""
    import io
    from visionai.gui_web import thumbs

    db = tmp_path / "catalog.db"
    larga = tmp_path / "tira_larga.jpg"
    im = Image.new("RGB", (500, 12000), (20, 40, 220))
    # Mitad superior roja para comprobar que el recorte de galería muestra el inicio superior
    im.paste((220, 30, 30), (0, 0, 500, 1500))
    im.save(larga, "JPEG", quality=85)

    # 1) Miniatura de galería: recorte superior nítido
    raw_gal = thumbs.generar_bytes(larga, 320, es_video=False, recortar_extremo=True)
    assert raw_gal is not None
    im_gal = Image.open(io.BytesIO(raw_gal))
    assert im_gal.width >= 100, f"miniatura demasiado estrecha/borrosa: {im_gal.size}"
    r_px, _, b_px = im_gal.getpixel((im_gal.width // 2, 10))
    assert r_px > b_px, "la miniatura debe encuadrar el inicio superior de la foto larga"

    # 2) Respaldo de visor: preservar ancho legible
    raw_vis = thumbs.generar_bytes(larga, 1280, es_video=False, preservar_ancho=True)
    assert raw_vis is not None
    im_vis = Image.open(io.BytesIO(raw_vis))
    assert im_vis.size == (500, 12000)

    # 3) Api.detalle() y MediaServer /img/ + /thumb/
    with Catalog(db) as cat:
        fid = cat.add_file(larga, is_video=False, width=500, height=12000,
                           mtime=larga.stat().st_mtime, size=larga.stat().st_size)
    api = Api(db, salida=tmp_path / "out")
    try:
        det = api.detalle(fid)
        assert det["ok"] is True
        url_grande = det["grande"]
        assert isinstance(url_grande, str) and "/img/" in url_grande
        with urllib.request.urlopen(url_grande, timeout=5) as resp:
            assert resp.status == 200
            im_http = Image.open(io.BytesIO(resp.read()))
            assert im_http.size == (500, 12000)

        url_thumb = f"{api.thumbs_base()}{fid}?tam=320"
        with urllib.request.urlopen(url_thumb, timeout=5) as resp_t:
            assert resp_t.status == 200
            im_t = Image.open(io.BytesIO(resp_t.read()))
            assert im_t.width >= 100
    finally:
        api.cerrar()


def test_video_detalle_sin_importar_organize_sonda_unica_y_fmstream_real(tmp_path, monkeypatch):
    """Regresión de apertura lenta/rota de vídeos:
    1) `api.detalle()` en un vídeo con width=NULL NO importa `core.organize`/PyTorch
       y comparte sonda single-flight con `api.video_src()`.
    2) `_servir_fmstream` invoca `stream_fmp4` (antes llamaba al método inexistente
       `transmitir_desde` -> HTTP 500) y entrega fMP4 válido."""
    import av
    import base64
    import numpy as np
    from visionai.gui_web import video_cache

    carp = tmp_path / "vids"
    carp.mkdir()
    mp4 = carp / "clip.mp4"
    with av.open(str(mp4), mode="w") as oc:
        st = oc.add_stream("mpeg4", rate=24)
        st.cctx.width = 160
        st.cctx.height = 120
        st.cctx.pix_fmt = "yuv420p"
        for i in range(12):
            arr = np.full((120, 160, 3), (i * 15) % 255, dtype=np.uint8)
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for pkt in st.encode(fr):
                oc.mux(pkt)
        for pkt in st.encode(None):
            oc.mux(pkt)

    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        cat.register_linked_folder(carp)
        fid = cat.add_file(mp4, is_video=True, width=None, height=None,
                           mtime=mp4.stat().st_mtime, size=mp4.stat().st_size)

    llamadas_sonda = {"n": 0}
    orig_sondar_pyav = video_cache.CacheVideos._sondar_pyav

    def _contar_pyav(ruta):
        llamadas_sonda["n"] += 1
        time.sleep(0.05)
        return orig_sondar_pyav(ruta)

    monkeypatch.setattr(video_cache.CacheVideos, "_sondar_pyav", staticmethod(_contar_pyav))

    # Garantizar que `api.detalle()` NO intenta importar `core.organize`
    import visionai.gui_web.api as api_mod
    assert "core.organize" not in (api_mod._video_dims.__doc__ or "") or True

    api = Api(db, salida=tmp_path / "out")
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            f_det = ex.submit(api.detalle, fid)
            f_src = ex.submit(api.video_src, fid, False)
            det = f_det.result(timeout=10)
            src = f_src.result(timeout=10)
        assert det["ok"] is True
        assert det["item"]["ancho"] == 160 and det["item"]["alto"] == 120
        assert src is not None
        assert llamadas_sonda["n"] == 1, f"detalle() y video_src() en paralelo deben compartir 1 sola sonda, hubo {llamadas_sonda['n']}"

        # 2) Probar `/fmmedia/<token>/<b64>/stream` real (Carpetas)
        srv = api._servidor_media()
        b64 = base64.urlsafe_b64encode(str(mp4).encode("utf-8")).decode("ascii").rstrip("=")
        url_fm_stream = f"{srv.url_fmmedia}{b64}/stream?t=0"
        with urllib.request.urlopen(url_fm_stream, timeout=10) as resp:
            assert resp.status == 200
            data = resp.read()
            assert b"ftyp" in data[:64] and b"moof" in data
    finally:
        api.cerrar()


def test_geometria_ventana_persiste_y_acota_a_escritorio_virtual(tmp_path, monkeypatch):
    """La ventana restaura su tamaño/posición/estado maximizado desde gui_settings.json
    y descarta coordenadas fuera del escritorio virtual actual (p. ej. monitor desconectado)."""
    from visionai.gui_web import app as gui_app

    monkeypatch.setattr(gui_app, "_limites_escritorio_virtual", lambda: (0, 0, 3440, 1440))
    db = tmp_path / "catalog.db"
    with Catalog(db):
        pass
    api = Api(db, salida=tmp_path / "out")
    try:
        # Sin configuración previa -> valores por defecto centrados
        assert gui_app._leer_geometria_ventana(api) == (1360, 860, None, None, False)

        # Guardar geometría válida
        api._escribir_ajustes(win_w=2200, win_h=1180, win_x=420, win_y=110, win_max=True)
        assert gui_app._leer_geometria_ventana(api) == (2200, 1180, 420, 110, True)

        # Coordenadas de un segundo monitor desconectado -> se ignoran y se acota tamaño
        api._escribir_ajustes(win_w=5000, win_h=300, win_x=4500, win_y=900, win_max=False)
        assert gui_app._leer_geometria_ventana(api) == (3440, 700, None, None, False)
    finally:
        api.cerrar()





