"""Tests para el modo Carpetas (separado de la galería) y elección de copia a conservar."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "src" / "visionai" / "gui_web" / "web"


def _foto(ruta: Path, seed=1) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(seed, tuple):
        seed = sum(seed)
    arr = np.random.default_rng(int(seed)).integers(0, 255, (64, 64, 3), dtype=np.uint8)
    Image.fromarray(arr).save(ruta)
    return ruta


def test_carpetas_contenido_y_listar_por_carpeta_y_subcarpetas(tmp_path):
    db = tmp_path / "catalog.db"
    c_2025 = tmp_path / "Fotos_2025"
    c_sub = c_2025 / "Viaje"
    c_2024 = tmp_path / "Fotos_2024"

    f1 = _foto(c_2025 / "a.jpg", (10, 20, 30))
    f2 = c_2025 / "clip.mp4"
    f2.write_bytes(b"0" * 512)
    f3 = _foto(c_sub / "sub.jpg", (90, 10, 10))
    f4 = _foto(c_2024 / "old.jpg", (10, 90, 10))
    f_trash = _foto(c_2024 / "borrada.jpg", (5, 5, 5))

    with Catalog(db) as cat:
        id1 = cat.add_file(f1, is_video=False, size=f1.stat().st_size, mtime=100.0)
        id2 = cat.add_file(f2, is_video=True, size=512, mtime=200.0)
        id3 = cat.add_file(f3, is_video=False, size=f3.stat().st_size, mtime=300.0)
        id4 = cat.add_file(f4, is_video=False, size=f4.stat().st_size, mtime=50.0)
        id_tr = cat.add_file(f_trash, is_video=False, size=f_trash.stat().st_size, mtime=10.0)
        cat.trash_file(id_tr)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        res = api.carpetas_contenido()
        assert res["ok"] is True
        assert res["total"] == 3
        por_nombre = {c["nombre"]: c for c in res["carpetas"]}
        assert set(por_nombre) == {"Fotos_2025", "Viaje", "Fotos_2024"}
        assert por_nombre["Fotos_2025"]["fotos"] == 1
        assert por_nombre["Fotos_2025"]["videos"] == 1
        assert por_nombre["Fotos_2025"]["total"] == 2
        assert por_nombre["Fotos_2024"]["total"] == 1  # la de papelera no cuenta

        # Listado exacto (no recursivo): solo los 2 archivos directos de Fotos_2025
        dir_solo = api.listar({"carpeta": str(c_2025), "carpeta_recursiva": False})
        assert dir_solo["total"] == 2
        assert {it["id"] for it in dir_solo["items"]} == {id1, id2}

        # Filtro combinado: solo vídeos de Fotos_2025
        dir_vid = api.listar({"carpeta": str(c_2025), "carpeta_recursiva": False, "video": True})
        assert [it["id"] for it in dir_vid["items"]] == [id2]

        # Listado recursivo: incluye Viaje/sub.jpg
        dir_rec = api.listar({"carpeta": str(c_2025), "carpeta_recursiva": True})
        assert dir_rec["total"] == 3
        assert {it["id"] for it in dir_rec["items"]} == {id1, id2, id3}

        # carpeta_ids devuelve los ids exactos para «Conservar elegidos»
        ids_res = api.carpeta_ids(str(c_2025), recursiva=False)
        assert ids_res["ok"] is True
        assert sorted(ids_res["ids"]) == sorted([id1, id2])

        # La galería general sigue intacta con los 4 archivos activos
        gal = api.listar({})
        assert gal["total"] == 4
        assert {it["id"] for it in gal["items"]} == {id1, id2, id3, id4}
    finally:
        api.cerrar()


def test_dups_elegir_cambia_copia_a_conservar_y_persiste(tmp_path):
    db = tmp_path / "catalog.db"
    out = tmp_path / "out"
    v1 = tmp_path / "video_a.mp4"
    v2 = tmp_path / "video_b.mp4"
    v1.write_bytes(b"video-data-1")
    v2.write_bytes(b"video-data-2")

    with Catalog(db) as cat:
        id1 = cat.add_file(v1, is_video=True, size=12)
        id2 = cat.add_file(v2, is_video=True, size=12)

    api = Api(catalogo=str(db), salida=str(out))
    try:
        api._dups = {
            "fuente": "catalogo",
            "grupos": [{
                "grupo": 0,
                "tipo": "exacto",
                "miembros": [
                    {"file_id": id1, "path": str(v1), "nombre": "video_a.mp4", "score": 0.95, "hash": "h1", "mejor": True},
                    {"file_id": id2, "path": str(v2), "nombre": "video_b.mp4", "score": 0.20, "hash": "h1", "mejor": False},
                ],
            }],
        }
        # Por defecto id1 gana por puntuación (0.95 > 0.20)
        d0 = api.duplicados()
        assert [m["file_id"] for m in d0["grupos"][0]["miembros"] if m["mejor"]] == [id1]

        # El usuario elige conservar id2 aunque tenga menor score automático
        r = api.dups_elegir(0, id2)
        assert r["ok"] is True
        assert r["file_id"] == id2

        d1 = api.duplicados()
        g1 = d1["grupos"][0]
        assert g1["elegida_id"] == id2
        assert [m["file_id"] for m in g1["miembros"] if m["mejor"]] == [id2]
        assert [m["file_id"] for m in g1["miembros"] if not m["mejor"]] == [id1]

        # Error controlado si el archivo no pertenece al grupo
        err = api.dups_elegir(0, 999999)
        assert err["ok"] is False
    finally:
        api.cerrar()

    # Al reabrir la app (nueva instancia Api), la elección persiste desde ultimo_dups.json
    api2 = Api(catalogo=str(db), salida=str(out))
    try:
        d2 = api2.duplicados()
        g2 = d2["grupos"][0]
        assert g2["elegida_id"] == id2
        assert [m["file_id"] for m in g2["miembros"] if m["mejor"]] == [id2]
    finally:
        api2.cerrar()


def _esperar(api: Api, limite: float = 20.0):
    fin = time.monotonic() + limite
    while time.monotonic() < fin:
        t = api.progreso()
        if not t["activa"]:
            assert t["error"] is None, t
            return t
        time.sleep(0.01)
    raise AssertionError("tarea no terminó")


def test_duplicados_carpeta_en_otras_solo_cruza_y_protege_origen(tmp_path):
    db = tmp_path / "catalog.db"
    c_buena = tmp_path / "CarpetaBuena"
    c_otra1 = tmp_path / "Otra1"
    c_otra2 = tmp_path / "Otra2"

    # 1) Foto en CarpetaBuena repetida en Otra1
    p_orig = _foto(c_buena / "vacaciones.jpg", (120, 40, 200))
    p_copia = c_otra1 / "vacaciones_copia.jpg"
    c_otra1.mkdir(parents=True, exist_ok=True)
    p_copia.write_bytes(p_orig.read_bytes())

    # 2) Vídeo en CarpetaBuena repetido en Otra2
    v_orig = c_buena / "clip.mp4"
    v_orig.write_bytes(b"VIDEO_BYTES_UNICO_123456" * 30)
    c_otra2.mkdir(parents=True, exist_ok=True)
    v_copia = c_otra2 / "clip_dup.mp4"
    v_copia.write_bytes(v_orig.read_bytes())

    # 3) Par duplicado SOLO entre Otra1 y Otra2 (NO está en CarpetaBuena -> NO debe salir)
    ajeno1 = _foto(c_otra1 / "ajeno1.jpg", (10, 220, 30))
    ajeno2 = c_otra2 / "ajeno2.jpg"
    ajeno2.write_bytes(ajeno1.read_bytes())

    # 4) Par duplicado SOLO dentro de CarpetaBuena (NO está en otras -> NO debe salir)
    int1 = _foto(c_buena / "interno1.jpg", (220, 180, 10))
    int2 = c_buena / "interno2.jpg"
    int2.write_bytes(int1.read_bytes())

    with Catalog(db) as cat:
        id_p_orig = cat.add_file(p_orig, is_video=False, size=p_orig.stat().st_size)
        id_p_copia = cat.add_file(p_copia, is_video=False, size=p_copia.stat().st_size)
        id_v_orig = cat.add_file(v_orig, is_video=True, size=v_orig.stat().st_size)
        id_v_copia = cat.add_file(v_copia, is_video=True, size=v_copia.stat().st_size)
        cat.add_file(ajeno1, is_video=False, size=ajeno1.stat().st_size)
        cat.add_file(ajeno2, is_video=False, size=ajeno2.stat().st_size)
        cat.add_file(int1, is_video=False, size=int1.stat().st_size)
        cat.add_file(int2, is_video=False, size=int2.stat().st_size)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        r = api.duplicados_carpeta_en_otras(str(c_buena), incluir_subcarpetas=True)
        assert r["ok"] is True
        _esperar(api)

        d = api.duplicados()
        assert d["fuente"] == "carpeta"
        assert d["carpeta_origen"] == str(c_buena)
        assert len(d["grupos"]) == 2, f"solo deben salir los 2 grupos cruzados, salieron: {d['grupos']}"

        fids_en_grupos = {m["file_id"] for g in d["grupos"] for m in g["miembros"]}
        assert fids_en_grupos == {id_p_orig, id_p_copia, id_v_orig, id_v_copia}

        # En todos los grupos: los archivos de CarpetaBuena están protegidos (en_origen=True, mejor=True)
        for g in d["grupos"]:
            assert g["tipo"] == "exacto"
            origs = [m for m in g["miembros"] if m["en_origen"]]
            otras = [m for m in g["miembros"] if not m["en_origen"]]
            assert len(origs) == 1 and origs[0]["mejor"] is True
            assert len(otras) == 1 and otras[0]["mejor"] is False

        # Al papelar las copias de las OTRAS carpetas, CarpetaBuena queda intacta y los grupos desaparecen
        api.papelera([id_p_copia, id_v_copia])
        assert api.duplicados()["grupos"] == []
        activos_buena = {it["id"] for it in api.listar({"carpeta": str(c_buena)})["items"]}
        assert {id_p_orig, id_v_orig}.issubset(activos_buena)
    finally:
        api.cerrar()


def test_dir_path_backfill_y_caches_carpetas_facetas(tmp_path):
    db = tmp_path / "catalog.db"
    f1 = _foto(tmp_path / "AlbumA" / "1.jpg")
    f2 = _foto(tmp_path / "AlbumB" / "2.jpg")
    with Catalog(db) as cat:
        id1 = cat.add_file(f1, size=f1.stat().st_size, mtime=10.0)
        cat.add_file(f2, size=f2.stat().st_size, mtime=20.0)
        # Simular catálogo heredado con dir_path NULL
        cat.con.execute("UPDATE files SET dir_path = NULL")
        cat.con.commit()
        n = cat.ensure_dir_paths()
        assert n == 2
        assert cat.ensure_dir_paths() == 0

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        c1 = api.carpetas_contenido()
        c2 = api.carpetas_contenido()
        assert c1 is c2, "segunda llamada debe salir de caché"
        assert c1["total"] == 2

        fac1 = api.facetas()
        fac2 = api.facetas()
        assert fac1 is fac2, "facetas() debe reutilizar caché sin cambios"

        # Papelar f1 invalida la caché de carpetas inmediatamente
        api.papelera([id1])
        c3 = api.carpetas_contenido()
        assert c3["total"] == 1
    finally:
        api.cerrar()


def test_album_ids_mejora_lote_y_dups_quitar_carpeta(tmp_path):
    db = tmp_path / "catalog.db"
    f1 = _foto(tmp_path / "A" / "1.jpg", seed=11)
    f2 = _foto(tmp_path / "A" / "2.jpg", seed=22)
    f3 = _foto(tmp_path / "B" / "1_copia.jpg", seed=11)
    f3.write_bytes(f1.read_bytes())

    with Catalog(db) as cat:
        id1 = cat.add_file(f1, size=f1.stat().st_size, mtime=10.0)
        id2 = cat.add_file(f2, size=f2.stat().st_size, mtime=20.0)
        id3 = cat.add_file(f3, size=f3.stat().st_size, mtime=30.0)
        aid = cat.create_album("Favoritas 2025")
        cat.add_to_album(aid, id1)
        cat.add_to_album(aid, id2)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        alb = api.album_ids(aid)
        assert alb["ok"] is True
        assert alb["nombre"] == "Favoritas 2025"
        assert set(alb["ids"]) == {id1, id2}
        assert len(alb["archivos"]) == 2

        lote = api.mejora_archivos_info([id2, id1, id2, 999999])
        assert lote["ok"] is True
        assert [a["id"] for a in lote["archivos"]] == [id2, id1]

        # Guardar duplicados globales previos, entrar en modo carpeta y luego quitar carpeta
        api._dups = {
            "fuente": "catalogo",
            "grupos": [{
                "grupo": 0, "tipo": "exacto",
                "miembros": [
                    {"file_id": id1, "path": str(f1), "nombre": "1.jpg", "score": 0.8, "hash": "h"},
                    {"file_id": id3, "path": str(f3), "nombre": "1_copia.jpg", "score": 0.5, "hash": "h"},
                ],
            }],
        }
        api.duplicados_carpeta_en_otras(str(tmp_path / "A"), True)
        _esperar(api)
        assert api.duplicados()["fuente"] == "carpeta"

        q = api.duplicados_quitar_carpeta()
        assert q["ok"] is True
        d_post = api.duplicados()
        assert d_post["fuente"] == "catalogo"
        assert len(d_post["grupos"]) == 1
    finally:
        api.cerrar()


def test_arranque_estado_no_importa_torch(tmp_path):
    import json
    import os
    import subprocess
    import sys

    db = tmp_path / "catalog.db"
    Catalog(db).close()
    code = (
        "import json, sys, time; "
        "from visionai.gui_web.api import Api; "
        f"t0 = time.perf_counter(); a = Api(catalogo=r'{db}', salida=r'{tmp_path / 'out'}'); "
        "e = a.estado(); dt = time.perf_counter() - t0; a.cerrar(); "
        "print(json.dumps({'dt_ms': round(dt*1000, 1), 'torch': 'torch' in sys.modules, "
        "'cv2': 'cv2' in sys.modules, 'open_clip': 'open_clip' in sys.modules}))"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(RAIZ / "src")
    res = subprocess.run([sys.executable, "-c", code], cwd=RAIZ, env=env, text=True, capture_output=True, check=True)
    info = json.loads(res.stdout)
    assert info["torch"] is False, f"estado() importó torch al arrancar: {info}"
    assert info["cv2"] is False
    assert info["open_clip"] is False


def test_contratos_ui_carpetas_y_elegir_conservar():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = "\n".join(
        [(WEB / "app.js").read_text(encoding="utf-8")]
        + [p.read_text(encoding="utf-8") for p in sorted((WEB / "js").glob("*.js"))]
    )
    css = (WEB / "app.css").read_text(encoding="utf-8")

    # Pestaña Carpetas separada de Galería (y Galería sigue antes que Indexar)
    assert 'data-vista="carpetas"' in html
    assert 'id="v-carpetas"' in html
    assert html.index('data-vista="galeria"') < html.index('data-vista="carpetas"') < html.index('data-vista="albumes"')

    # Se retiró la barra de chips aleatorios en Mejorar IA
    assert 'class="mej-top-tabs"' not in js

    # Acciones de Carpetas, columnas sin huecos, duplicados por carpeta, exclusión, Mejorar IA y scroll infinito
    for marca in (
        'renderCarpetas',
        'construirMasonryCarpetas',
        'anadirAColumnasCarpeta',
        'refluirCarpetas',
        'decoding="async"',
        'observarScrollInfinito',
        'scroll-sentinel',
        'data-accion="carp-abrir"',
        'data-accion="carp-conservar-sel"',
        'data-accion="carp-dups-otras"',
        'data-accion="dups-carpeta-elegir"',
        'data-accion="dups-excluir-carpeta"',
        'data-accion="dups-quitar-carpeta"',
        'data-accion="dups-elegir"',
        'data-accion="visor-dups-elegir"',
        'data-accion="mej-elegir-galeria"',
        'data-accion="mej-elegir-album"',
        'data-accion="mej-pick-confirmar"',
        'safe("duplicados_carpeta_en_otras"',
        'safe("duplicados_quitar_carpeta")',
        'safe("album_ids"',
        'safe("mejora_archivos_info"',
        'safe("dups_elegir"',
        'safe("carpetas_contenido")',
    ):
        assert marca in js, f"falta {marca} en app.js"

    assert ".folder-grid" in css
    assert ".folder-mosaic" in css
    assert ".mini.keep-pick" in css
    assert ".dup-origin-banner" in css
    assert ".dup-actions" in css
    assert ".mej-pick-bar" in css
    assert ".scroll-sentinel" in css
    assert "#grid-carpeta.masonry-cols" in css
