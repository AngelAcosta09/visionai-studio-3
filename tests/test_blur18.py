"""B01 · blur «+18» manual (docs/auditoria-progreso-tareas.md §8, spec skill references/blur-18.md).

Cubre §8.3 (pruebas backend exigidas):
- ``Catalog.set_blur18``: lote + persistencia entre reaperturas + ids inexistentes ignorados.
- ``Api.blur18_marcar`` marca/quita y el cambio se refleja en ``listar()``.
- ``guardar_ajustes(..., blur18=…)``: desactivado por defecto si falta la clave, no pisa
  tema/modo/tam_thumb cuando los argumentos vienen como None, y persiste al reconstruir Api.
- ``deshacer()`` revierte una marca en lote (corrección ``blur18_batch``).

Reglas duras que se verifican: nada de detección automática (aquí sólo hay API explícita),
originales intactos (sólo se toca la columna SQLite; ningún test borra/mueve archivos) y
«Mostrar» es temporal (estado en memoria, no se prueba aquí — ver test node de UI).

Siempre con catálogos/ajustes sintéticos en tmp_path; NUNCA contra el catálogo real.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


@pytest.fixture
def db(tmp_path):
    return tmp_path / "catalog.db"


@pytest.fixture
def cat(db):
    c = Catalog(db)
    yield c
    c.close()


def _api(tmp_path, db) -> Api:
    # salida/tmp ⇒ gui_settings.json también en tmp (nunca el real del usuario).
    return Api(catalogo=db, salida=tmp_path / "salida")


def _filas(cat):
    # add_file normaliza la ruta (en Windows → backslashes); indexamos por basename.
    return {Path(r["path"]).name: r for r in cat.list_files()}


# ---------------------------------------------------------------- §8.3 catalog

def test_set_blur18_lote_y_persistencia(db, tmp_path):
    with Catalog(db) as c:
        i1 = c.add_file("C:/fotos/a.jpg", mtime=1.0)
        i2 = c.add_file("C:/fotos/b.jpg", mtime=1.0)
        i3 = c.add_file("C:/videos/v.mp4", is_video=True, mtime=1.0)
        n = c.set_blur18([i1, i2, i3], True)
    assert n == 3
    # Persistencia: al REABRIR el catálogo la marca sigue (vive en SQLite, no en memoria).
    with Catalog(db) as c:
        filas = _filas(c)
        assert all(r["blur18"] == 1 for r in filas.values())
        # Desmarcar uno sólo afecta a ese.
        c.set_blur18([i2], False)
    with Catalog(db) as c:
        filas = {nombre: r["blur18"] for nombre, r in _filas(c).items()}
        assert filas == {"a.jpg": 1, "b.jpg": 0, "v.mp4": 1}


def test_set_blur18_vacio_no_emite_ni_falla(cat):
    assert cat.set_blur18([], True) == 0
    assert cat.set_blur18(None, False) == 0


def test_set_blur18_ids_inexistentes_ignorados(cat):
    fid = cat.add_file("C:/fotos/real.jpg", mtime=1.0)
    # No debe reventar: el UPDATE simplemente no afecta al id fantasma.
    cat.set_blur18([fid, 999_999], True)
    filas = _filas(cat)
    assert filas["real.jpg"]["blur18"] == 1


# ------------------------------------------------- §8.3 api blur18_marcar

def test_blur18_marcar_refleja_en_listar(tmp_path, db):
    with Catalog(db) as c:
        fid = c.add_file("C:/fotos/a.jpg", mtime=1.0)
    api = _api(tmp_path, db)
    r = api.blur18_marcar([fid], True)
    assert r["ok"] is True and r["valor"] is True and r["n"] >= 1
    items = {it["id"]: it for it in api.listar()["items"]}
    assert items[fid]["blur18"] is True
    # Quitar vuelve a False y también se refleja.
    api.blur18_marcar([fid], False)
    items = {it["id"]: it for it in api.listar()["items"]}
    assert items[fid]["blur18"] is False


def test_blur18_marcar_deshacer(tmp_path, db):
    with Catalog(db) as c:
        i1 = c.add_file("C:/fotos/a.jpg", mtime=1.0)
        i2 = c.add_file("C:/fotos/b.jpg", mtime=1.0)
    api = _api(tmp_path, db)
    assert api.blur18_marcar([i1, i2], True)["ok"]
    with Catalog(db) as c:
        assert all(r["blur18"] == 1 for r in c.list_files())
    d = api.deshacer()
    assert d.get("ok") is not False
    with Catalog(db) as c:
        assert all(r["blur18"] == 0 for r in c.list_files()), "deshacer no revirtió blur18_batch"


def test_blur18_marcar_sin_cambio_no_genera_correccion(tmp_path, db):
    with Catalog(db) as c:
        fid = c.add_file("C:/fotos/a.jpg", mtime=1.0)
    api = _api(tmp_path, db)
    api.blur18_marcar([fid], False)  # ya estaba desmarcado ⇒ cambios vacío
    n_corr = _correcciones(db)
    assert n_corr == 0


def _correcciones(db) -> int:
    with Catalog(db) as c:
        try:
            return int(c.con.execute("SELECT COUNT(*) FROM corrections").fetchone()[0])
        except Exception:
            # Nombre de tabla distinto según versión: buscamos por contenido.
            tablas = [r[0] for r in c.con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")]
            cand = [t for t in tablas if "correct" in t.lower() or "undo" in t.lower()]
            assert not cand, f"tabla de correcciones inesperada: {cand}"
            return 0


# ------------------------------------------------- §8.3 ajustes (interruptor global)

def test_blur18_activo_desactivado_por_defecto(tmp_path):
    api = _api(tmp_path, tmp_path / "catalog.db")
    # Instalación nueva: gui_settings.json no existe o no trae la clave ⇒ False.
    assert api._ajustes_web()["blur18_activo"] is False


def test_guardar_ajustes_blur18_no_pisa_el_resto(tmp_path, db):
    with Catalog(db):
        pass  # catálogo vacío válido; los ajustes viven en salida/, no en el .db
    api = _api(tmp_path, db)
    r0 = api._ajustes_web()
    tema0, modo0, tam0 = r0["tema"], r0["modo"], r0["tam_thumb"]
    r = api.guardar_ajustes(tema0, modo0, None, True)
    assert r["ok"] is True
    r1 = api._ajustes_web()
    assert r1["blur18_activo"] is True
    assert (r1["tema"], r1["modo"], r1["tam_thumb"]) == (tema0, modo0, tam0)


def test_guardar_ajustes_blur18_persiste_entre_instancias(tmp_path, db):
    api = _api(tmp_path, db)
    api.guardar_ajustes(api._ajustes_web()["tema"], "claro", None, True)
    api2 = _api(tmp_path, db)  # nueva instancia: lee el json del disco de nuevo
    assert api2._ajustes_web()["blur18_activo"] is True
    # Llamada posterior SIN el argumento no lo pisa a la baja.
    api2.guardar_ajustes(api2._ajustes_web()["tema"], "claro")
    assert _api(tmp_path, db)._ajustes_web()["blur18_activo"] is True


def test_json_sin_clave_se_lee_como_apagado(tmp_path):
    # Simula una instalación previa a B01: json existente SIN la clave blur18_activo.
    salida = tmp_path / "salida"
    salida.mkdir(parents=True, exist_ok=True)
    (salida / "gui_settings.json").write_text(
        json.dumps({"tema": "Aurora", "modo": "oscuro"}), encoding="utf-8")
    api = _api(tmp_path, tmp_path / "catalog.db")
    assert api._ajustes_web()["blur18_activo"] is False


# ------------------------------------------------- originales intactos (D-1)

def test_marcar_no_toca_archivos_en_disco(tmp_path):
    carp = tmp_path / "fotos"
    carp.mkdir()
    f = carp / "a.jpg"
    f.write_bytes(b"\xff\xd8fake-jpeg-bytes")
    antes = f.read_bytes()
    db = tmp_path / "catalog.db"
    with Catalog(db) as c:
        fid = c.add_file(str(f), mtime=1.0)
    api = _api(tmp_path, db)
    api.blur18_marcar([fid], True)
    assert f.read_bytes() == antes  # la marca es SÓLO presentación (columna SQLite)


# ------------------------------------------------- Blur por personas y carpetas

def test_blur18_marcar_personas_lote_y_deshacer(tmp_path):
    db = tmp_path / "catalog.db"
    with Catalog(db) as c:
        f1 = c.add_file(str(tmp_path / "p1_a.jpg"), mtime=1.0)
        f2 = c.add_file(str(tmp_path / "p1_b.jpg"), mtime=2.0)
        f3 = c.add_file(str(tmp_path / "p2_a.jpg"), mtime=3.0)
        f4 = c.add_file(str(tmp_path / "p1_rech.jpg"), mtime=4.0)
        p1 = c.create_person("Ana")
        p2 = c.create_person("Luis")
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'accepted')",
            (f1, p1),
        )
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'auto')",
            (f2, p1),
        )
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'accepted')",
            (f3, p2),
        )
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'rejected')",
            (f4, p1),
        )
        c.con.commit()

    api = _api(tmp_path, db)
    r = api.blur18_marcar_personas([p1], True)
    assert r["ok"] is True
    assert r["n"] == 2
    assert r["personas"] == 1

    # Solo f1 y f2 (no rechazados de p1) se marcan; f3 (p2) y f4 (rechazado) siguen sin blur.
    with Catalog(db) as c:
        vals = {
            int(row["id"]): bool(row["blur18"])
            for row in c.con.execute("SELECT id, blur18 FROM files").fetchall()
        }
    assert vals == {f1: True, f2: True, f3: False, f4: False}

    # personas_lista refleja blur18=True en p1, False en p2.
    pers = {p["id"]: p for p in api.personas_lista()}
    assert pers[p1]["blur18"] is True
    assert pers[p1]["blur18_n"] == 2
    assert pers[p2]["blur18"] is False

    # Un solo Ctrl+Z (deshacer) revierte toda la persona.
    u = api.deshacer()
    assert u["ok"] is True
    pers_des = {p["id"]: p for p in api.personas_lista()}
    assert pers_des[p1]["blur18"] is False
    assert pers_des[p1]["blur18_n"] == 0


def test_blur18_marcar_carpetas_recursivo_y_deshacer(tmp_path):
    raiz = tmp_path / "biblioteca"
    sub_a = raiz / "privado"
    sub_a_nested = sub_a / "sub"
    sub_b = raiz / "publico"
    sub_a_nested.mkdir(parents=True)
    sub_b.mkdir(parents=True)

    fa1 = sub_a / "1.jpg"
    fa2 = sub_a_nested / "2.jpg"
    fb1 = sub_b / "3.jpg"
    for p in (fa1, fa2, fb1):
        p.write_bytes(b"\xff\xd8fake-jpeg")

    db = tmp_path / "catalog.db"
    with Catalog(db) as c:
        id_a1 = c.add_file(str(fa1), mtime=1.0)
        id_a2 = c.add_file(str(fa2), mtime=2.0)
        id_b1 = c.add_file(str(fb1), mtime=3.0)
        c.register_linked_folder(str(raiz))

    api = _api(tmp_path, db)
    r = api.blur18_marcar_carpetas([str(sub_a)], [], True)
    assert r["ok"] is True
    assert r["n"] == 2

    with Catalog(db) as c:
        vals = {
            int(row["id"]): bool(row["blur18"])
            for row in c.con.execute("SELECT id, blur18 FROM files").fetchall()
        }
    assert vals == {id_a1: True, id_a2: True, id_b1: False}

    # gestor_listar expone blur18 en la carpeta sub_a y en los archivos dentro de ella.
    lst_raiz = api.gestor_listar(str(raiz))
    por_nom = {d["nombre"]: d for d in lst_raiz["carpetas"]}
    assert por_nom["privado"]["blur18"] is True
    assert por_nom["privado"]["blur18_n"] == 2
    assert por_nom["publico"]["blur18"] is False

    lst_sub = api.gestor_listar(str(sub_a))
    assert lst_sub["blur18"] is True
    assert all(a["blur18"] is True for a in lst_sub["archivos"])

    # Ctrl+Z (deshacer) revierte toda la carpeta en un paso.
    u = api.deshacer()
    assert u["ok"] is True
    lst_post = api.gestor_listar(str(raiz))
    por_nom_post = {d["nombre"]: d for d in lst_post["carpetas"]}
    assert por_nom_post["privado"]["blur18"] is False
    assert por_nom_post["privado"]["blur18_n"] == 0


# ------------------------------------------------- Modo «Ocultar +18»

def test_blur18_modo_ocultar_filtra_vistas_y_persiste(tmp_path):
    raiz = tmp_path / "biblioteca"
    carp_priv = raiz / "privada"
    carp_mix = raiz / "mixta"
    carp_priv.mkdir(parents=True)
    carp_mix.mkdir(parents=True)

    f_priv = carp_priv / "p1.jpg"
    f_mix_b18 = carp_mix / "m1_18.jpg"
    f_mix_ok = carp_mix / "m2_ok.jpg"
    for p in (f_priv, f_mix_b18, f_mix_ok):
        p.write_bytes(b"\xff\xd8fake-jpeg")

    db = tmp_path / "catalog.db"
    with Catalog(db) as c:
        id_priv = c.add_file(str(f_priv), mtime=1.0)
        id_m18 = c.add_file(str(f_mix_b18), mtime=2.0)
        id_mok = c.add_file(str(f_mix_ok), mtime=3.0)
        c.register_linked_folder(str(raiz))
        p_priv = c.create_person("SoloPrivada")
        p_mix = c.create_person("Mixta")
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'accepted')",
            (id_priv, p_priv),
        )
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'accepted')",
            (id_m18, p_mix),
        )
        c.con.execute(
            "INSERT INTO face_links(file_id, person_id, bbox, state) VALUES (?, ?, '[0,0,10,10]', 'accepted')",
            (id_mok, p_mix),
        )
        alb_id = c.create_album("Viaje")
        c.add_to_album(alb_id, id_m18)
        c.add_to_album(alb_id, id_mok)
        c.set_blur18([id_priv, id_m18], True)
        c.con.commit()

    api = _api(tmp_path, db)
    aj0 = api._ajustes_web()
    assert aj0["blur18_activo"] is False
    assert aj0["blur18_ocultar"] is False
    assert aj0["blur18_modo"] == "apagado"
    assert api.listar()["total"] == 3

    # Activar modo «Ocultar +18»
    r_save = api.guardar_ajustes(aj0["tema"], aj0["modo"], None, True, True)
    assert r_save["ok"] is True
    assert r_save["blur18_activo"] is True
    assert r_save["blur18_ocultar"] is True
    assert r_save["blur18_modo"] == "ocultar"

    # Persiste al reconstruir Api desde gui_settings.json
    api2 = _api(tmp_path, db)
    aj1 = api2._ajustes_web()
    assert aj1["blur18_ocultar"] is True
    assert aj1["blur18_activo"] is True
    assert aj1["blur18_modo"] == "ocultar"

    # Galería: solo muestra el archivo no marcado
    lst = api2.listar()
    assert lst["total"] == 1
    assert [it["id"] for it in lst["items"]] == [id_mok]

    # Estado: refleja 1 foto visible y 2 archivos marcados +18
    est = api2.estado()
    assert est["fotos"] == 1
    assert est["blur18_marcados"] == 2
    assert est["personas"] == 1

    # Personas: desaparece «SoloPrivada» y «Mixta» queda con 1 archivo visible
    pers = {p["id"]: p for p in api2.personas_lista()}
    assert p_priv not in pers
    assert p_mix in pers and pers[p_mix]["archivos"] == 1

    # Álbumes: el álbum «Viaje» solo cuenta el archivo visible
    albs = {a["id"]: a for a in api2.albums_lista()}
    assert albs[alb_id]["n"] == 1
    assert api2.album_ids(alb_id)["ids"] == [id_mok]

    # Carpetas: oculta la carpeta totalmente +18 y filtra archivos +18 dentro de la mixta
    fm_root = api2.gestor_listar(str(raiz))
    nombres_dirs = [d["nombre"] for d in fm_root["carpetas"]]
    assert "privada" not in nombres_dirs
    assert "mixta" in nombres_dirs
    fm_mix = api2.gestor_listar(str(carp_mix))
    assert [a["nombre"] for a in fm_mix["archivos"]] == ["m2_ok.jpg"]

    # Volver a modo «Difuminar (+18)» restaura todos los archivos, personas y carpetas
    api2.guardar_ajustes(aj1["tema"], aj1["modo"], None, True, False)
    assert api2._ajustes_web()["blur18_modo"] == "blur"
    assert api2.listar()["total"] == 3
    assert len(api2.personas_lista()) == 2
    fm_root_back = api2.gestor_listar(str(raiz))
    assert {d["nombre"] for d in fm_root_back["carpetas"]} == {"privada", "mixta"}
    # Y apagar Blur +18 también desactiva blur18_ocultar si estaba activo
    api2.guardar_ajustes(aj1["tema"], aj1["modo"], None, True, True)
    api2.guardar_ajustes(aj1["tema"], aj1["modo"], None, False)
    aj_off = api2._ajustes_web()
    assert aj_off["blur18_activo"] is False
    assert aj_off["blur18_ocultar"] is False
    assert aj_off["blur18_modo"] == "apagado"
