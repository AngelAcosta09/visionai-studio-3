"""Pruebas de Carpetas vinculadas en Rust: solo vinculadas, renombrar, agrupar, mover en disco, papelera interna y visor interno."""
from __future__ import annotations

import base64
import os
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web import api_gestor
from visionai.gui_web.api import Api


def _crear_jpg(ruta: Path, color: tuple[int, int, int], tam: tuple[int, int] = (48, 36)) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", tam, color)
    img.save(ruta, format="JPEG", quality=92)
    return ruta


def test_rust_fm_filtra_solo_imagenes_y_videos(tmp_path: Path):
    visionai_rust = pytest.importorskip("visionai_rust", reason="extensión Rust no compilada")

    for fn in (
        "fm_list_drives",
        "fm_list_dir",
        "fm_folder_stats",
        "fm_find_dups_against",
        "fm_folder_previews",
        "fm_create_folder",
        "fm_move_files",
        "fm_rename_folder",
        "fm_move_folders",
        "fm_list_media_recursive",
    ):
        assert hasattr(visionai_rust, fn)

    drives = visionai_rust.fm_list_drives()
    assert isinstance(drives, list) and len(drives) >= 1

    raiz = tmp_path / "biblio"
    sub = raiz / "Vacaciones"
    _crear_jpg(raiz / "foto1.jpg", (200, 40, 40))
    (raiz / "clip1.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x01" * 128)
    (raiz / "notas.txt").write_text("oculto", encoding="utf-8")
    (raiz / "meta.json").write_text('{"a":1}', encoding="utf-8")
    (raiz / "doc.pdf").write_bytes(b"%PDF-1.4")
    (raiz / "app.exe").write_bytes(b"MZ\x00\x00")
    _crear_jpg(sub / "a.png", (10, 200, 10))
    _crear_jpg(sub / "b.jpg", (10, 10, 200))
    (sub / "c.mov").write_bytes(b"\x00\x00\x00\x14ftypqt  " + b"\x02" * 64)
    (sub / "ignorar.log").write_text("log", encoding="utf-8")

    dirs, files, parent = visionai_rust.fm_list_dir(str(raiz), "name", False, "all", "")
    assert parent == str(tmp_path)
    assert len(dirs) == 1
    assert dirs[0][0] == "Vacaciones"
    assert dirs[0][2] == 2
    assert dirs[0][3] == 1
    assert {f[0] for f in files} == {"foto1.jpg", "clip1.mp4"}

    profunda = raiz / "Takeout" / "Nivel2" / "Nivel3" / "Nivel4"
    _crear_jpg(profunda / "oculta_profunda.jpg", (180, 120, 40))
    prevs = dict(visionai_rust.fm_folder_previews([str(sub), str(raiz / "Takeout")], 4))
    assert len(prevs[str(sub)]) == 3
    assert len(prevs[str(raiz / "Takeout")]) == 1

    total_tot, fotos_tot, vids_tot, bytes_tot = visionai_rust.fm_folder_stats(str(raiz), True)
    assert (total_tot, fotos_tot, vids_tot) == (6, 4, 2)
    assert bytes_tot > 0


def test_rust_fm_crear_renombrar_mover_carpetas_y_archivos(tmp_path: Path):
    visionai_rust = pytest.importorskip("visionai_rust", reason="extensión Rust no compilada")

    orig = tmp_path / "Origen"
    orig.mkdir()
    foto1 = _crear_jpg(orig / "img.jpg", (50, 100, 150))
    txt = orig / "nota.txt"
    txt.write_text("no mover", encoding="utf-8")

    ok_bad, _, _ = visionai_rust.fm_create_folder(str(tmp_path), "..\\escape")
    assert ok_bad is False

    ok_new, dest_path, err = visionai_rust.fm_create_folder(str(tmp_path), "DestinoNuevo")
    assert ok_new is True and err == ""

    existente = _crear_jpg(Path(dest_path) / "img.jpg", (250, 250, 250))
    bytes_exist = existente.read_bytes()

    res = visionai_rust.fm_move_files([str(foto1), str(txt)], dest_path)
    assert res[0][2] is True and Path(res[0][1]).name == "img (2).jpg"
    assert existente.read_bytes() == bytes_exist
    assert res[1][2] is False and txt.exists()

    # Renombrar carpeta
    ok_r, ren_path, err_r = visionai_rust.fm_rename_folder(dest_path, "DestinoRenombrado")
    assert ok_r is True and err_r == ""
    assert Path(ren_path).is_dir() and not Path(dest_path).exists()

    # Mover carpeta y bloquear mover dentro de sí misma
    cont = tmp_path / "Contenedor"
    cont.mkdir()
    bad_mv = visionai_rust.fm_move_folders([ren_path], ren_path)
    assert bad_mv[0][2] is False
    ok_mv = visionai_rust.fm_move_folders([ren_path], str(cont))
    assert ok_mv[0][2] is True
    assert (cont / "DestinoRenombrado" / "img (2).jpg").is_file()


def test_api_solo_carpetas_vinculadas_renombrar_agrupar_mover_y_papelera(tmp_path: Path):
    assert api_gestor._limpiar_ruta("F:\\") == "F:\\"
    assert api_gestor._limpiar_ruta("F:") == "F:\\"
    assert api_gestor._esta_dentro(api_gestor._norm_ruta("F:\\Fotos"), api_gestor._norm_ruta("F:\\"))

    vinc = tmp_path / "Biblioteca"
    no_vinc = tmp_path / "FueraDeBiblioteca"
    sub_a = vinc / "CarpetaA"
    sub_b = vinc / "CarpetaB"
    sub_dest = vinc / "Destino"
    sub_excl = vinc / "Desvinculada"
    sub_sin_cat = vinc / "SinVincularEnDisco"
    for d in (vinc, no_vinc, sub_a, sub_b, sub_dest, sub_excl, sub_sin_cat):
        d.mkdir(parents=True, exist_ok=True)

    fa = _crear_jpg(sub_a / "a.jpg", (200, 40, 40))
    fb = _crear_jpg(sub_b / "b.jpg", (40, 200, 40))
    fd = _crear_jpg(sub_dest / "d.jpg", (40, 40, 200))
    _crear_jpg(sub_excl / "ex.jpg", (90, 90, 90))
    _crear_jpg(sub_sin_cat / "suelta.jpg", (120, 120, 120))
    _crear_jpg(no_vinc / "privada.jpg", (10, 10, 10))

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(vinc)
        cat.add_excluded_folder(sub_excl)
        cat.add_file(fa, is_video=False, size=fa.stat().st_size, mtime=fa.stat().st_mtime)
        cat.add_file(fb, is_video=False, size=fb.stat().st_size, mtime=fb.stat().st_mtime)
        cat.add_file(fd, is_video=False, size=fd.stat().st_size, mtime=fd.stat().st_mtime)

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Bloqueo estricto de carpetas NO vinculadas y excluidas
        assert api.gestor_listar(str(no_vinc))["ok"] is False
        assert api.gestor_listar(str(sub_excl))["ok"] is False
        assert api.gestor_crear_carpeta(str(no_vinc), "Hack")["ok"] is False
        assert api.gestor_renombrar_carpeta(str(no_vinc), "Otro")["ok"] is False

        # Carpetas no vinculadas o desvinculadas NO aparecen en el listado
        ls_vinc = api.gestor_listar(str(vinc))
        assert ls_vinc["ok"] is True
        noms_vis = {c["nombre"] for c in ls_vinc["carpetas"]}
        assert noms_vis == {"CarpetaA", "CarpetaB", "Destino"}
        assert "Desvinculada" not in noms_vis
        assert "SinVincularEnDisco" not in noms_vis

        # Una carpeta nueva creada por el usuario SÍ aparece aunque esté vacía
        cr_nueva = api.gestor_crear_carpeta(str(vinc), "RecienCreada")
        assert cr_nueva["ok"] is True
        noms_vis2 = {c["nombre"] for c in api.gestor_listar(str(vinc))["carpetas"]}
        assert "RecienCreada" in noms_vis2

        # Marcar carpeta entera con una persona (resuelve IDs y asocia)
        res_ids = api.gestor_resolver_ids([], [str(sub_a), str(sub_b)])
        assert res_ids["ok"] is True
        assert res_ids["total"] == 2
        asoc = api.caras_crear_y_asociar(res_ids["ids"], "Ana", True)
        assert asoc["ok"] is True
        pers = api.personas_lista()
        assert any(p["nombre"] == "Ana" and p["archivos"] == 2 for p in pers)

        # Mover por file_ids (homogéneo desde Galería/Álbumes/Personas/Visor)
        dests = api.gestor_destinos_vinculados()
        assert dests["ok"] is True
        assert any(d["ruta"] == str(sub_dest) for d in dests["destinos"])
        with Catalog(db_path) as cat:
            fid_d = int(cat.con.execute("SELECT id FROM files WHERE path=?", (str(fd),)).fetchone()["id"])
        mv_id = api.gestor_mover_por_ids([fid_d], str(vinc / "RecienCreada"))
        assert mv_id["ok"] is True and mv_id["movidos"] == 1
        assert (vinc / "RecienCreada" / "d.jpg").is_file()

        # 2) Raíz muestra SOLO las carpetas vinculadas + disco activo
        raiz = api.gestor_listar("")
        assert raiz["ok"] is True
        assert raiz["modo"] == "raices"
        assert [c["ruta"] for c in raiz["carpetas"]] == [str(vinc)]
        assert raiz["disco"]["raiz"]

        # 3) Renombrar subcarpeta en disco + correlacionar SQLite
        ren = api.gestor_renombrar_carpeta(str(sub_a), "CarpetaARenombrada")
        assert ren["ok"] is True
        sub_a_nueva = vinc / "CarpetaARenombrada"
        assert sub_a_nueva.is_dir() and not sub_a.exists()
        assert ren["sincronizados_catalogo"] == 1
        with Catalog(db_path) as cat:
            rutas_cat = {r["path"] for r in cat.con.execute("SELECT path FROM files").fetchall()}
            assert str(sub_a_nueva / "a.jpg") in rutas_cat

        # 4) Agrupar 2 carpetas en disco + correlacionar SQLite
        grp = api.gestor_agrupar_carpetas([str(sub_a_nueva), str(sub_b)], "Agrupadas2026", str(vinc))
        assert grp["ok"] is True
        carp_grp = vinc / "Agrupadas2026"
        assert (carp_grp / "CarpetaARenombrada" / "a.jpg").is_file()
        assert (carp_grp / "CarpetaB" / "b.jpg").is_file()
        with Catalog(db_path) as cat:
            rutas_cat = {r["path"] for r in cat.con.execute("SELECT path FROM files").fetchall()}
            assert str(carp_grp / "CarpetaARenombrada" / "a.jpg") in rutas_cat
            assert str(carp_grp / "CarpetaB" / "b.jpg") in rutas_cat

        # 5) Mover carpeta entera a Destino en disco + correlacionar SQLite
        mv = api.gestor_mover_carpetas([str(carp_grp)], str(sub_dest))
        assert mv["ok"] is True
        carp_movida = sub_dest / "Agrupadas2026"
        assert (carp_movida / "CarpetaB" / "b.jpg").is_file()

        # 6) Borrar carpeta desde Carpetas -> va a la PAPELERA INTERNA (NO borra del disco aún)
        pap = api.gestor_papelera_carpetas([str(carp_movida)])
        assert pap["ok"] is True
        assert pap["archivos"] == 2
        assert (carp_movida / "CarpetaB" / "b.jpg").is_file(), "Borrar en Carpetas no debe tocar el disco"
        # Desaparece del listado de Destino en Carpetas
        ls_dest = api.gestor_listar(str(sub_dest))
        assert ls_dest["carpetas"] == []

        # 7) Restaurar desde la Papelera devuelve la carpeta a Carpetas
        with Catalog(db_path) as cat:
            tr_ids = [int(r["id"]) for r in cat.list_trash()]
        assert len(tr_ids) == 2
        api.restaurar(tr_ids)
        ls_dest2 = api.gestor_listar(str(sub_dest))
        assert [c["nombre"] for c in ls_dest2["carpetas"]] == ["Agrupadas2026"]

        # 8) Volver a enviar a Papelera y borrar DE VERDAD desde la Papelera -> borra del disco
        api.gestor_papelera_carpetas([str(carp_movida)])
        snap = api.papelera_instantanea()
        borr_real = api.papelera_borrar(snap["ids"], snap["firma"])
        assert borr_real["ok"] is True
        assert len(borr_real["borrados"]) == 2
        assert not (carp_movida / "CarpetaB" / "b.jpg").exists()
        assert not carp_movida.exists()
    finally:
        api.cerrar()


def test_media_server_fmthumb_y_fmmedia_solo_permiten_medios(tmp_path: Path):
    import av
    import numpy as np

    img = _crear_jpg(tmp_path / "muestra.jpg", (90, 180, 70))
    vid = tmp_path / "muestra.mp4"
    with av.open(str(vid), mode="w") as oc:
        st = oc.add_stream("mpeg4", rate=10)
        st.width, st.height, st.pix_fmt = 160, 120, "yuv420p"
        arr = np.full((120, 160, 3), (40, 160, 220), dtype=np.uint8)
        for _ in range(5):
            fr = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for pkt in st.encode(fr):
                oc.mux(pkt)
        for pkt in st.encode():
            oc.mux(pkt)
    txt = tmp_path / "secreto.txt"
    txt.write_text("no servir", encoding="utf-8")

    db_path = tmp_path / "cat.db"
    Catalog(db_path).close()
    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        srv = api._servidor_media()
        b64_img = base64.urlsafe_b64encode(str(img).encode("utf-8")).decode("ascii").rstrip("=")
        b64_vid = base64.urlsafe_b64encode(str(vid).encode("utf-8")).decode("ascii").rstrip("=")
        b64_txt = base64.urlsafe_b64encode(str(txt).encode("utf-8")).decode("ascii").rstrip("=")

        with urllib.request.urlopen(f"{srv.url_fmthumbs}?p={b64_img}&tam=160", timeout=5) as resp:
            assert resp.status == 200 and resp.read()[:2] == b"\xff\xd8"

        with urllib.request.urlopen(f"{srv.url_fmthumbs}?p={b64_vid}&tam=160", timeout=10) as resp:
            assert resp.status == 200 and resp.read()[:2] == b"\xff\xd8"

        with urllib.request.urlopen(f"{srv.url_fmmedia}{b64_img}", timeout=5) as resp:
            assert resp.status == 200 and resp.read()[:2] == b"\xff\xd8"

        for url_prohibida in (
            f"{srv.url_fmthumbs}?p={b64_txt}&tam=160",
            f"{srv.url_fmmedia}{b64_txt}",
            f"{srv.url_fmmedia}{b64_txt}/stream",
        ):
            with pytest.raises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(url_prohibida, timeout=5)
            assert exc.value.code == 403
    finally:
        api.cerrar()


def test_contratos_ui_carpetas_en_rust_y_orden_menu():
    web = Path(__file__).resolve().parents[1] / "src" / "visionai" / "gui_web" / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    app_js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (web / "app.js", web / "js" / "vistas_secundarias.js", web / "js" / "visor.js")
    )
    fm_js = (web / "js" / "gestor_archivos.js").read_text(encoding="utf-8")
    css = (web / "app.css").read_text(encoding="utf-8")

    # Carpetas debe aparecer DEBAJO de Duplicados en el menú lateral
    pos_dups = html.index('data-vista="duplicados"')
    pos_carp = html.index('data-vista="carpetas"')
    assert pos_carp > pos_dups

    assert 'src="js/gestor_archivos.js' in html
    assert "renderGestorArchivos" in app_js
    assert "manejarAccionGestor" in app_js
    assert "visorRutaPasar" in app_js
    for token in (
        "fm-drive-bar",
        "folder-mosaic",
        "fm-nueva-carpeta",
        "fm-renombrar-sel",
        "fm-agrupar-dirs",
        "fm-mover-dirs",
        "fm-papelera-dirs",
        "fm-mover-sel",
        "fm-dups-carpeta",
        "abrirVisorRuta",
        "gestor_renombrar_carpeta",
        "gestor_agrupar_carpetas",
        "gestor_mover_carpetas",
        "gestor_papelera_carpetas",
        "gestor_papelera_archivos",
        "cablegarVideo",
    ):
        assert token in fm_js
    assert ".fm-drive-bar" in css
    assert ".fm-dups-card" in css
    assert ".fm-selbar" in css
    for token_watch in (
        "fmComprobarCambiosDisco",
        "iniciarVigilanciaCarpetas",
        "detenerVigilanciaCarpetas",
        "gestor_huella",
        "gestor_sincronizar_vista",
    ):
        assert token_watch in fm_js


def test_gestor_detecta_y_sincroniza_cambios_externos_en_disco_sin_reiniciar(tmp_path: Path):
    """Cambios hechos fuera de la app (añadir/borrar/renombrar archivos o carpetas)
    deben reflejarse inmediatamente en Carpetas sin reiniciar `Api`."""
    vinc = tmp_path / "Biblioteca"
    sub_ini = vinc / "Inicial"
    sub_excl = vinc / "Excluida"
    for d in (vinc, sub_ini, sub_excl):
        d.mkdir(parents=True, exist_ok=True)

    f1 = _crear_jpg(vinc / "uno.jpg", (200, 50, 50))
    f2 = _crear_jpg(sub_ini / "dos.jpg", (50, 200, 50))
    _crear_jpg(sub_excl / "oculta.jpg", (80, 80, 80))

    db_path = tmp_path / "cat.db"
    with Catalog(db_path) as cat:
        cat.register_linked_folder(vinc)
        cat.add_excluded_folder(sub_excl)
        cat.add_file(f1, is_video=False, size=f1.stat().st_size, mtime=f1.stat().st_mtime)
        cat.add_file(f2, is_video=False, size=f2.stat().st_size, mtime=f2.stat().st_mtime)

    api = Api(catalogo=str(db_path), salida=str(tmp_path / "out"))
    try:
        # 1) Estado inicial (calienta _fm_dirs_cache y _fm_muestras_cache)
        ls0 = api.gestor_listar(str(vinc))
        assert ls0["ok"] is True
        assert ls0["desincronizado"] is False
        assert {c["nombre"] for c in ls0["carpetas"]} == {"Inicial"}
        assert {a["nombre"] for a in ls0["archivos"]} == {"uno.jpg"}
        h0 = api.gestor_huella(str(vinc))
        assert h0["ok"] is True and h0["existe"] is True
        assert h0["huella"] == ls0["huella"]

        # 2) Cambios EXTERNOS en disco (como en el Explorador de Windows):
        #    - Nuevo archivo en la carpeta actual
        #    - Nueva subcarpeta con foto
        #    - Archivo borrado en disco
        #    - Archivo nuevo dentro de carpeta excluida (debe seguir oculta)
        _crear_jpg(vinc / "nueva_externa.jpg", (50, 50, 220))
        sub_nueva = vinc / "Viaje2026"
        _crear_jpg(sub_nueva / "playa.jpg", (220, 220, 40))
        f1.unlink()
        _crear_jpg(sub_excl / "sigue_oculta.jpg", (10, 10, 10))

        # La huella cambia inmediatamente
        h1 = api.gestor_huella(str(vinc))
        assert h1["ok"] is True and h1["existe"] is True
        assert h1["huella"] != h0["huella"]

        # gestor_listar puro detecta la divergencia antes de sincronizar
        ls_pre = api.gestor_listar(str(vinc))
        assert ls_pre["desincronizado"] is True

        # Sincronización rápida de vista actualiza SQLite e invalida cachés
        sync = api.gestor_sincronizar_vista(str(vinc), False)
        assert sync["ok"] is True
        assert sync["agregados"] == 2  # nueva_externa.jpg + Viaje2026/playa.jpg
        assert sync["eliminados"] == 1  # uno.jpg
        assert sync["existe"] is True

        # Sin reiniciar Api, gestor_listar refleja TODO y sigue ocultando Excluida
        ls1 = api.gestor_listar(str(vinc))
        assert ls1["ok"] is True
        assert ls1["desincronizado"] is False
        assert {c["nombre"] for c in ls1["carpetas"]} == {"Inicial", "Viaje2026"}
        assert {a["nombre"] for a in ls1["archivos"]} == {"nueva_externa.jpg"}
        assert ls1["archivos"][0]["file_id"] is not None
        assert "Excluida" not in {c["nombre"] for c in ls1["carpetas"]}

        # 3) Si la carpeta abierta actualmente se borra fuera de la app:
        #    gestor_huella reporta existe=False y sincronizar sube al padre vivo
        (sub_nueva / "playa.jpg").unlink()
        sub_nueva.rmdir()
        h_dead = api.gestor_huella(str(sub_nueva))
        assert h_dead["ok"] is True and h_dead["existe"] is False
        sync_dead = api.gestor_sincronizar_vista(str(sub_nueva), False)
        assert sync_dead["ok"] is True
        assert sync_dead["existe"] is False
        assert os.path.normcase(sync_dead["ruta_sugerida"]) == os.path.normcase(str(vinc))
        ls2 = api.gestor_listar(str(vinc))
        assert {c["nombre"] for c in ls2["carpetas"]} == {"Inicial"}
    finally:
        api.cerrar()
