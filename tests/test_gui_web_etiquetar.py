"""etiquetar() desde visor y galería: añadir y quitar en fotos Y vídeos,
persistencia, deshacer y convivencia con etiquetas automáticas previas.

El etiquetado manual del visor reutiliza api.etiquetar; estos tests verifican
los casos que la existencia del método no garantiza por sí solo (referencia:
auditoría dic 2026).
"""
from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _manuales(db, fid):
    with Catalog(db) as c:
        return {r["name"] for r in c.con.execute(
            "SELECT t.name FROM file_tags ft JOIN tags t ON t.id=ft.tag_id "
            "WHERE ft.file_id=? AND t.kind='manual'", (fid,))}


def test_etiquetar_fotos_y_videos_deshacer_y_etiquetas_auto(tmp_path):
    db = tmp_path / "catalog.db"
    cat = Catalog(db)
    foto = tmp_path / "a.jpg"
    video = tmp_path / "b.mp4"
    foto.write_bytes(b"x")
    video.write_bytes(b"x")
    fid_f = cat.add_file(str(foto), is_video=False)
    fid_v = cat.add_file(str(video), is_video=True)
    cat.get_or_create_tag("gato", kind="auto")
    tid_auto = cat.con.execute("SELECT id FROM tags WHERE name='gato' AND kind='auto'").fetchone()["id"]
    cat.tag_file(fid_f, tid_auto)  # etiqueta IA previa sobre la foto
    cat.close()

    a = Api(catalogo=str(db), salida=str(tmp_path / "salida"))

    # añadir a foto y vídeo en la misma llamada: los dos medios
    r = a.etiquetar([fid_f, fid_v], "gato")
    assert r["ok"] and r["n"] == 2
    assert _manuales(db, fid_f) == {"gato"}
    assert _manuales(db, fid_v) == {"gato"}
    # la automática previa convive: mismo nombre, kind distinto, enlace intacto
    with Catalog(db) as c:
        kinds = sorted(x["kind"] for x in c.con.execute(
            "SELECT t.kind FROM file_tags ft JOIN tags t ON t.id=ft.tag_id "
            "WHERE ft.file_id=?", (fid_f,)))
    assert kinds == ["auto", "manual"]

    # deshacer el alta: desaparecen las manuales; la auto sigue enlazada
    d = a.deshacer()
    assert d["ok"] and "gato" in d["mensaje"]
    assert _manuales(db, fid_f) == set()
    assert _manuales(db, fid_v) == set()
    with Catalog(db) as c:
        n_auto = c.con.execute(
            "SELECT COUNT(*) n FROM file_tags ft JOIN tags t ON t.id=ft.tag_id "
            "WHERE ft.file_id=? AND t.kind='auto'", (fid_f,)).fetchone()["n"]
    assert n_auto == 1

    # quitar también es deshacible: deshacer revive la etiqueta manual
    a.etiquetar([fid_f], "gato")
    q = a.etiquetar([fid_f], "gato", quitar=True)
    assert q["ok"] and q["n"] == 1
    assert _manuales(db, fid_f) == set()
    a.deshacer()
    assert _manuales(db, fid_f) == {"gato"}
    a.cerrar()