"""Equivalencia de Api._anotar_lote: la indexación por id debe producir la
respuesta EXACTAMENTE igual (orden de items y de asociaciones incluido) que
el algoritmo anterior que barría la página entera por cada fila.

La referencia de abajo es una copia literal del código previo a la
indexación; si esta prueba falla, la indexación cambió la respuesta.
"""
from __future__ import annotations

from visionai.core.catalog import Catalog
from visionai.gui_web import api as api_mod
from visionai.gui_web.api import Api


def _semillar(db) -> None:
    """Catálogo pequeño y determinista: etiquetas manuales/auto, personas
    (una con nombre vacío y un enlace con persona NULL), enlaces rechazados,
    álbumes y temas."""
    with Catalog(db) as cat:
        for i in range(60):
            cat.add_file(f"S:/sinteticas/foto_{i:04d}.jpg",
                         mtime=1_700_000_000.0 + i, size=512 + i)
        tags = [cat.get_or_create_tag(f"etiqueta_{k}",
                                      "manual" if k % 2 else "auto")
                for k in range(6)]
        p1 = cat.create_person("Ana")
        p2 = cat.create_person("")            # nombre vacío → fallback
        p3 = cat.create_person("Luis")
        albums = [cat.create_album("Viaje"), cat.create_album("Familia")]
        temas = [cat.create_tema("Trabajo"), cat.create_tema("Personal")]
        for i in range(60):
            fid = i + 1
            for k in range(i % 3):            # 0-2 etiquetas por archivo
                cat.tag_file(fid, tags[(i + k) % 6])
            cat.con.execute(
                "INSERT INTO face_links(file_id, bbox, person_id, state) "
                "VALUES(?,?,?,?)",
                (fid, f"l{fid}_a".encode(), (p1, p2, p3)[i % 3], "accepted"))
            if i % 4 == 0:                    # varias personas por archivo
                cat.con.execute(
                    "INSERT INTO face_links(file_id, bbox, person_id, state) "
                    "VALUES(?,?,?,?)",
                    (fid, f"l{fid}_b".encode(), p3, "accepted"))
            if i % 5 == 0:                    # enlace sin persona ('auto')
                cat.con.execute(
                    "INSERT INTO face_links(file_id, bbox, person_id, state) "
                    "VALUES(?,?,?,?)",
                    (fid, f"l{fid}_c".encode(), None, "auto"))
            if i % 6 == 0:                    # rechazada: nunca se anota
                cat.con.execute(
                    "INSERT INTO face_links(file_id, bbox, person_id, state) "
                    "VALUES(?,?,?,?)",
                    (fid, f"l{fid}_d".encode(), p1, "rejected"))
            if i % 3 == 0:
                cat.add_to_album(albums[i % 2], fid)
            if i % 4 == 1:
                cat.add_to_tema(temas[i % 2], fid)
        cat.con.commit()


def _anotar_referencia(api: Api, cat, items: list) -> None:
    """Copia literal del algoritmo anterior (barrido lineal de la página por
    cada fila) — referencia de equivalencia de la indexación por id."""
    if not items:
        return
    ids = [it["id"] for it in items]
    ph = ",".join("?" * len(ids))
    for fila in cat.con.execute(
            f"SELECT ft.file_id, t.id, t.name, t.kind FROM file_tags ft "
            f"JOIN tags t ON t.id=ft.tag_id WHERE ft.file_id IN ({ph})", ids):
        for it in items:
            if it["id"] == fila["file_id"]:
                it["etiquetas"].append({"id": fila["id"], "nombre": fila["name"], "tipo": fila["kind"]})
    for fila in cat.con.execute(
            f"SELECT fl.file_id, p.id AS pid, p.name AS pname FROM face_links fl "
            f"LEFT JOIN persons p ON p.id=fl.person_id "
            f"WHERE fl.file_id IN ({ph}) AND fl.state!='rejected'", ids):
        for it in items:
            if it["id"] == fila["file_id"] and fila["pid"] is not None:
                it["personas"].append({"id": fila["pid"], "nombre": fila["pname"] or f"Persona {fila['pid']}"})
    for fila in cat.con.execute(
            f"SELECT af.file_id, af.album_id, a.name FROM album_files af "
            f"JOIN albums a ON a.id=af.album_id WHERE af.file_id IN ({ph})", ids):
        for it in items:
            if it["id"] == fila["file_id"]:
                it["albums"].append({"id": fila["album_id"], "nombre": fila["name"]})
    for fila in cat.con.execute(
            f"SELECT tf.file_id, tf.tema_id, t.name FROM tema_files tf "
            f"JOIN temas t ON t.id=tf.tema_id WHERE tf.file_id IN ({ph})", ids):
        for it in items:
            if it["id"] == fila["file_id"]:
                it["temas"].append({"id": fila["tema_id"], "nombre": fila["name"]})
    dups = api._dups_estado()
    if dups:
        mapa = {m["file_id"]: g for g in dups["grupos"] for m in g["miembros"] if m.get("file_id")}
        for it in items:
            g = mapa.get(it["id"])
            if g is not None:
                it["dup"] = {"grupo": g["grupo"],
                             "mejor": any(m.get("file_id") == it["id"] and m.get("mejor")
                                          for m in g["miembros"])}


def test_anotar_lote_equivalencia_con_barrido_referencia(tmp_path):
    db = tmp_path / "catalog.db"
    _semillar(db)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        # ruta de producción (código actual)
        items_nuevos = api.listar({"limite": 1000})["items"]
        # referencia: misma consulta que listar sin filtros + algoritmo viejo
        with api._cat() as cat:
            sql = ("SELECT f.*, a.category, a.decision, a.reasons, a.top3, a.auto_tags, "
                   "a.quality, a.n_faces, a.analyzed_at FROM files f "
                   "LEFT JOIN analyses a ON a.file_id=f.id "
                   "WHERE f.in_trash = ? ORDER BY "
                   + api_mod._ORDENES["recientes"] + " LIMIT ? OFFSET ?")
            rows = cat.con.execute(sql, [0, 1000, 0]).fetchall()
            items_ref = [api._item(cat, r) for r in rows]
            _anotar_referencia(api, cat, items_ref)
        assert len(items_nuevos) == len(items_ref) == 60
        assert items_nuevos == items_ref, (
            "la indexación por id cambió la respuesta (orden o asociaciones)")
        # no vacuidad: el catálogo sí tiene las cuatro clases de asociación
        assert any(it["etiquetas"] for it in items_ref)
        assert any(it["personas"] for it in items_ref)
        assert any(it["albums"] for it in items_ref)
        assert any(it["temas"] for it in items_ref)
        # el fallback de nombre vacío se ejercita y las enlaces sin persona
        # / rechazados no se cuele en las asociaciones
        with api._cat() as cat:
            n_aceptadas = cat.con.execute(
                "SELECT COUNT(*) n FROM face_links "
                "WHERE state != 'rejected' AND person_id IS NOT NULL"
            ).fetchone()["n"]
        assert n_aceptadas > 0
        assert sum(len(it["personas"]) for it in items_ref) == n_aceptadas
        assert any(p["nombre"].startswith("Persona ") for p in
                   (p for it in items_ref for p in it["personas"])), (
            "el fallback de persona sin nombre no se ejercitó")
    finally:
        api.cerrar()


def test_anotar_lote_lote_vacio_y_unitario(tmp_path):
    """Los dos bordes que usan los llamadores: lote vacío (guard) y lote
    unitario (detalle() anota [item])."""
    db = tmp_path / "catalog.db"
    _semillar(db)
    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        with api._cat() as cat:
            api._anotar_lote(cat, [])                  # no debe lanzar
            rows = cat.con.execute(
                "SELECT f.*, a.category FROM files f "
                "LEFT JOIN analyses a ON a.file_id=f.id "
                "WHERE f.in_trash = 0 ORDER BY f.id LIMIT 1").fetchall()
            item = api._item(cat, rows[0])
            api._anotar_lote(cat, [item])
            assert isinstance(item["etiquetas"], list)
            assert isinstance(item["personas"], list)
    finally:
        api.cerrar()