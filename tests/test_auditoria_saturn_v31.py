"""Pruebas de regresión de la auditoría integral Saturn v3.1 (Bloques 1-4)."""
from __future__ import annotations

import json
import time
from pathlib import Path

from PIL import Image

from visionai.agent.tools import TOOL_SPECS, dispatch_tool
from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _crear_jpg(path: Path, color: tuple[int, int, int] = (120, 140, 180)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), color).save(path, format="JPEG", quality=85)
    return path


def test_b1_b2_b6_i1_deshacer_papelera_favorito_fusion_cover_y_caches(tmp_path: Path):
    """B1+B2+B6+I1: deshacer() cubre papelera (Galería+Carpetas), favoritos,
    conserva cover_file_id/cover_bbox en fusiones e invalida cachés incluyendo
    cache_fallos y _fm_raices_cache del MediaServer."""
    vinc = tmp_path / "Fotos"
    sub = vinc / "Viaje"
    f1 = _crear_jpg(vinc / "a.jpg", (200, 60, 60))
    f2 = _crear_jpg(sub / "b.jpg", (60, 200, 60))

    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        cat.register_linked_folder(vinc)
        id1 = cat.add_file(f1, size=f1.stat().st_size, mtime=f1.stat().st_mtime)
        id2 = cat.add_file(f2, size=f2.stat().st_size, mtime=f2.stat().st_mtime)
        p1 = cat.create_person("Ana")
        p2 = cat.create_person("Berta")
        cat.con.execute(
            "UPDATE persons SET cover_file_id=?, cover_bbox=? WHERE id=?",
            (id1, "[1,2,3,4]", p1),
        )
        cat.con.execute(
            "UPDATE persons SET cover_file_id=?, cover_bbox=? WHERE id=?",
            (id2, "[5,6,7,8]", p2),
        )
        cat.add_face_link(id1, [1, 2, 3, 4], person_id=p1, state="accepted")
        cat.add_face_link(id2, [5, 6, 7, 8], person_id=p2, state="accepted")
        cat.con.commit()

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        # Preparar MediaServer para comprobar B2
        srv = api._servidor_media()._srv
        srv.cache_fallos.marcar(("test_key", 1, 220))
        srv._fm_raices_cache = (time.monotonic(), [str(vinc)], [])
        assert srv.cache_fallos.es_fallo(("test_key", 1, 220)) is True

        # 1) B6: Fusionar p2 -> p1 y deshacer restaura cover_file_id/cover_bbox
        with api._cat() as cat:
            cat.person_fusionar(p2, p1)
        res_u1 = api.deshacer()
        assert res_u1["ok"] is True
        # B1 + B2: cachés limpias tras deshacer()
        assert srv.cache_fallos.es_fallo(("test_key", 1, 220)) is False
        assert srv._fm_raices_cache is None
        with api._cat() as cat:
            row_p2 = cat.con.execute("SELECT name, cover_file_id, cover_bbox FROM persons WHERE id=?", (p2,)).fetchone()
            assert row_p2 is not None
            assert row_p2["name"] == "Berta"
            assert row_p2["cover_file_id"] == id2
            assert row_p2["cover_bbox"] == "[5,6,7,8]"

        # 2) I1: Favorito + deshacer
        r_fav = api.favorito([id1], True)
        assert r_fav["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id1)["favorite"]) == 1
        assert api.deshacer()["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id1)["favorite"]) == 0

        # 3) I1: Papelera desde Galería + deshacer
        r_pap = api.papelera([id1])
        assert r_pap["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id1)["in_trash"]) == 1
        assert api.deshacer()["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id1)["in_trash"]) == 0

        # 4) I1: Papelera de carpeta desde Carpetas + deshacer restaura archivos y trashed_folders
        r_pc = api.gestor_papelera_carpetas([str(sub)])
        assert r_pc["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id2)["in_trash"]) == 1
            assert cat.con.execute("SELECT COUNT(*) FROM trashed_folders").fetchone()[0] == 1
        assert api.deshacer()["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(id2)["in_trash"]) == 0
            assert cat.con.execute("SELECT COUNT(*) FROM trashed_folders").fetchone()[0] == 0
    finally:
        api.cerrar()


def test_r1_informe_compactado_limita_listas_y_preserva_totales(tmp_path: Path):
    """R1: informe() nunca serializa miles de filas en cola_revision/duplicados
    y reescribe automáticamente un ultimo_informe_resumen.json antiguo sobredimensionado."""
    db = tmp_path / "cat.db"
    Catalog(db).close()
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)

    # Crear manifiesto mínimo + resumen antiguo gigante (250 ítems en cola_revision)
    man_path = out / "ultimo_manifest.json"
    man_path.write_text(json.dumps({"folder": "F:\\Test", "total": 250, "files": []}), encoding="utf-8")
    st_m = man_path.stat()
    resumen_viejo = {
        "manifest_mtime_ns": int(st_m.st_mtime_ns),
        "manifest_size": int(st_m.st_size),
        "estado": {"carpeta": "F:\\Test", "total": 250},
        "informe": {
            "resumen": {"carpeta": "F:\\Test", "total": 250, "organizadas": 0, "revision": 250, "grupos_duplicados": 90},
            "por_categoria": {"fotos": 250},
            "cola_revision": [{"path": f"F:\\Test\\img_{i}.jpg", "reasons": ["baja_confianza"]} for i in range(250)],
            "duplicados": [{"grupo": i, "miembros": []} for i in range(90)],
        },
    }
    res_path = out / "ultimo_informe_resumen.json"
    res_path.write_text(json.dumps(resumen_viejo), encoding="utf-8")
    tam_antes = res_path.stat().st_size

    api = Api(catalogo=str(db), salida=str(out))
    try:
        rep = api.informe()
        assert rep is not None
        assert len(rep["cola_revision"]) == 60
        assert rep["cola_revision_total"] == 250
        assert len(rep["duplicados"]) == 60
        assert rep["duplicados_total"] == 90
        # Reescrito compacto en disco
        assert res_path.stat().st_size < tam_antes
    finally:
        api.cerrar()


def test_r2_r4_i2_optimizar_catalogo_poda_huerfanas_e_indices_y_query_indexada(tmp_path: Path):
    """R2+R4+I2: optimizar_catalogo poda personas anónimas huérfanas, elimina
    los 3 índices redundantes y gestor_listar usa índice (no SCAN files)."""
    vinc = tmp_path / "Lib"
    f1 = _crear_jpg(vinc / "foto.jpg")
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        cat.register_linked_folder(vinc)
        fid = cat.add_file(f1, size=f1.stat().st_size, mtime=f1.stat().st_mtime)
        # Crear índices redundantes heredados artificialmente para verificar su borrado
        cat.con.execute("CREATE INDEX IF NOT EXISTS idx_face_links_person ON face_links(person_id)")
        cat.con.execute("CREATE INDEX IF NOT EXISTS idx_files_trash_mtime ON files(in_trash, mtime)")
        cat.con.execute("CREATE INDEX IF NOT EXISTS idx_files_trash_size ON files(in_trash, size)")
        # Crear 2 personas anónimas huérfanas, 1 anónima viva y 1 nombrada sin fotos (se conserva)
        p_huerf1 = cat.create_person(None)
        p_huerf2 = cat.create_person(None)
        p_viva = cat.create_person(None)
        p_nombrada = cat.create_person("Carlos")
        cat.add_face_link(fid, [0, 0, 10, 10], person_id=p_viva, state="auto")
        # Rechazado apuntando a p_huerf2 (debe limpiarse FK sin error)
        cat.add_face_link(fid, [10, 10, 20, 20], person_id=p_huerf2, state="rejected")
        cat.con.commit()

        # Verificar R2: EXPLAIN QUERY PLAN usa idx_files_trash_dir_mtime
        plan = " ".join(
            str(r[3]) for r in cat.con.execute(
                "EXPLAIN QUERY PLAN SELECT id FROM files WHERE in_trash IN (0, 1) AND dir_path IN (?, ?)",
                ("a", "b"),
            ).fetchall()
        )
        assert "idx_files_trash_dir_mtime" in plan

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        r_opt = api.catalogo_optimizar()
        assert r_opt["ok"] is True
        assert r_opt["personas_podadas"] == 2
        assert r_opt["indices_eliminados"] == 3
        with api._cat() as cat:
            ids_restantes = {int(r["id"]) for r in cat.list_persons()}
            assert p_huerf1 not in ids_restantes
            assert p_huerf2 not in ids_restantes
            assert p_viva in ids_restantes
            assert p_nombrada in ids_restantes
            idxs = {
                r[0] for r in cat.con.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }
            assert "idx_face_links_person" not in idxs
            assert "idx_files_trash_mtime" not in idxs
            assert "idx_files_trash_size" not in idxs
    finally:
        api.cerrar()


def test_b4_cerrar_detiene_procesos_mejora_ia(tmp_path: Path):
    """B4: Api.cerrar() detiene procesos activos de Mejorar IA y guarda checkpoint."""
    db = tmp_path / "cat.db"
    Catalog(db).close()
    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    killed = []

    class _FakeProc:
        def kill(self):
            killed.append(True)

    api._mejora_init_estado()
    ckpt = tmp_path / "out" / "mejoradas" / ".ckpt_test"
    api._mej_jobs["job-test"] = {
        "id": "job-test",
        "file_id": 1,
        "nombre": "clip.mp4",
        "es_video": True,
        "perfil_lbl": "GPU",
        "estado": "corriendo",
        "ckpt_dir": str(ckpt),
        "proc": _FakeProc(),
    }
    api.cerrar()
    assert killed == [True]
    assert api._mej_jobs["job-test"]["estado"] == "pausado"
    assert (ckpt / "state.json").is_file()


def test_i4_herramientas_mcp_sync_optimize_y_undo(tmp_path: Path):
    """I4: las herramientas MCP visionai_folders_sync, visionai_catalog_optimize
    y visionai_undo están registradas y operativas."""
    nombres = {t["name"] for t in TOOL_SPECS}
    assert "visionai_folders_sync" in nombres
    assert "visionai_catalog_optimize" in nombres
    assert "visionai_undo" in nombres

    vinc = tmp_path / "Media"
    f1 = _crear_jpg(vinc / "uno.jpg")
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        cat.register_linked_folder(vinc)
        fid = cat.add_file(f1, size=f1.stat().st_size, mtime=f1.stat().st_mtime)
        cat.create_person(None)  # huérfana

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        # Añadir foto en disco y sincronizar vía MCP
        _crear_jpg(vinc / "dos.jpg", (50, 90, 210))
        r_sync = dispatch_tool(api, "visionai_folders_sync", {"ruta": str(vinc)})
        assert r_sync["ok"] is True
        assert r_sync["agregados"] == 1

        # Optimizar catálogo vía MCP
        r_opt = dispatch_tool(api, "visionai_catalog_optimize", {})
        assert r_opt["ok"] is True
        assert r_opt["personas_podadas"] == 1

        # Papelera + deshacer vía MCP
        r_tr = dispatch_tool(api, "visionai_trash_move", {"file_ids": [fid]})
        assert r_tr["ok"] is True
        r_un = dispatch_tool(api, "visionai_undo", {})
        assert r_un["ok"] is True
        with api._cat() as cat:
            assert int(cat.get_file(fid)["in_trash"]) == 0
    finally:
        api.cerrar()


def test_m2_sin_paquete_customtkinter_y_servidor_saturn():
    """M2+I3: src/visionai/gui/ fue eliminado y MediaServer se identifica como Saturn."""
    raiz = Path(__file__).resolve().parents[1]
    assert not (raiz / "src" / "visionai" / "gui").exists()
    assert not (raiz / "tests" / "test_gui.py").exists()
    from visionai.gui_web.media_server import _Handler
    assert _Handler.server_version == "Saturn-Media/1.0"
