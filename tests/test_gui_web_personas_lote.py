"""Operaciones en lote de la pestaña Personas (dic 2026): seleccionar varias
tarjetas y a) fusionarlas en una sola identidad o b) marcar sus rostros «no
son personas». Ambas son transaccionales, deshacibles con un solo «Deshacer»
y nunca tocan los archivos originales."""
from __future__ import annotations

import json

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _biblioteca(tmp_path):
    db = tmp_path / 'catalog.sqlite'
    rutas = []
    for nombre, color in (('a.jpg', 'red'), ('b.jpg', 'blue'), ('c.jpg', 'green')):
        f = tmp_path / nombre
        Image.new('RGB', (8, 8), color).save(f)
        rutas.append(f)
    with Catalog(db) as cat:
        id1, id2, id3 = (cat.add_file(f) for f in rutas)
        ana = cat.create_person('Ana')     # persona con nombre
        bea = cat.create_person('Bea')     # persona con nombre (destino candidate)
        anon = cat.create_person(None)     # persona anónima
        # estados mixtos: el lote debe conservarlos todos
        l1 = cat.add_face_link(id1, (0, 0, 10, 10), ana, 'auto')
        l2 = cat.add_face_link(id1, (20, 20, 30, 30), ana, 'accepted')
        l3 = cat.add_face_link(id2, (0, 0, 10, 10), bea, 'auto')
        l4 = cat.add_face_link(id2, (20, 20, 30, 30), anon, 'rejected')
        l5 = cat.add_face_link(id3, (0, 0, 10, 10), anon, 'auto')
        ids = {'ana': ana, 'bea': bea, 'anon': anon, 'f1': id1, 'f2': id2, 'f3': id3,
               'l1': l1, 'l2': l2, 'l3': l3, 'l4': l4, 'l5': l5}
        return db, ids


def _links(db):
    with Catalog(db) as cat:
        return {r['id']: r for r in cat.con.execute('SELECT * FROM face_links')}


def test_fusion_lote_mueve_todo_preserva_estados_y_un_solo_deshacer(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.personas_fusionar([ids['ana'], ids['bea'], ids['anon']], ids['bea'])
    assert r['ok'] and r['n'] == 4  # l1,l2 (ana) + l4,l5 (anon); l3 ya era de Bea

    rows = _links(db)
    for lid, estado in ((ids['l1'], 'auto'), (ids['l2'], 'accepted'),
                        (ids['l4'], 'rejected'), (ids['l5'], 'auto')):
        assert rows[lid]['person_id'] == ids['bea'] and rows[lid]['state'] == estado
    with Catalog(db) as cat:
        restantes = {r['id']: r['name'] for r in cat.con.execute('SELECT id, name FROM persons')}
        assert restantes == {ids['bea']: 'Bea'}               # ana y anon desaparecieron
        fusiones = [c for c in cat.con.execute("SELECT payload FROM corrections WHERE kind='person_merge'")]
        assert len(fusiones) == 1                             # un solo «Deshacer» lo revierte todo
        payload = json.loads(fusiones[0]['payload'])
        assert sorted(o['id'] for o in payload['origenes']) == sorted([ids['ana'], ids['anon']])
        assert payload['destino_id'] == ids['bea']

    # un único deshacer deja el catálogo exactamente como estaba
    assert api.deshacer()['ok']
    rows = _links(db)
    assert rows[ids['l1']]['person_id'] == ids['ana'] and rows[ids['l1']]['state'] == 'auto'
    assert rows[ids['l2']]['person_id'] == ids['ana'] and rows[ids['l2']]['state'] == 'accepted'
    assert rows[ids['l3']]['person_id'] == ids['bea']
    assert rows[ids['l4']]['person_id'] == ids['anon'] and rows[ids['l4']]['state'] == 'rejected'
    assert rows[ids['l5']]['person_id'] == ids['anon'] and rows[ids['l5']]['state'] == 'auto'
    with Catalog(db) as cat:
        personas = {r['id']: r['name'] for r in cat.con.execute('SELECT id, name FROM persons')}
        assert personas == {ids['ana']: 'Ana', ids['bea']: 'Bea', ids['anon']: None}
    api.cerrar()


def test_fusion_lote_destino_anonimo_hereda_nombre(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.personas_fusionar([ids['ana'], ids['anon']], ids['anon'])
    assert r['ok']
    with Catalog(db) as cat:
        nombre = cat.con.execute('SELECT name FROM persons WHERE id=?', (ids['anon'],)).fetchone()[0]
        assert nombre == 'Ana'
    api.cerrar()


def test_fusion_lote_rollback_no_deja_medios_estados(tmp_path):
    db, ids = _biblioteca(tmp_path)
    # trigger que aborta el DELETE de la persona: fallo a mitad de fusión
    with Catalog(db) as cat:
        cat.con.execute("CREATE TRIGGER fail_delete_person BEFORE DELETE ON persons "
                        "BEGIN SELECT RAISE(ABORT, 'fallo de prueba'); END")
        cat.con.commit()
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.personas_fusionar([ids['ana'], ids['bea'], ids['anon']], ids['bea'])
    assert not r['ok']
    rows = _links(db)
    assert rows[ids['l1']]['person_id'] == ids['ana']       # nada se movió
    assert rows[ids['l5']]['person_id'] == ids['anon']
    with Catalog(db) as cat:
        assert cat.con.execute('SELECT COUNT(*) FROM persons').fetchone()[0] == 3
        n = cat.con.execute("SELECT COUNT(*) FROM corrections WHERE kind='person_merge'").fetchone()[0]
        assert n == 0
    api.cerrar()


def test_fusion_lote_valida_entradas(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    assert not api.personas_fusionar([])['ok']                             # vacía
    assert not api.personas_fusionar([ids['ana']])['ok']                   # menos de dos
    assert not api.personas_fusionar([ids['ana'], ids['ana']])['ok']       # duplicadas → una
    assert not api.personas_fusionar([ids['ana'], 99999])['ok']            # inexistente
    assert not api.personas_fusionar([ids['ana'], ids['bea']], 99999)['ok']  # destino fuera
    assert not api.personas_fusionar(['abc', ids['bea']])['ok']            # id no numérico
    api.cerrar()


def test_rechazar_lote_marca_no_personas_y_un_solo_deshacer(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.personas_rechazar([ids['ana'], ids['anon']])
    # l1,l2 (ana) + l4 (ya «rejected» pero seguía colgado de anon) + l5 (anon)
    assert r['ok'] and r['n'] == 4

    rows = _links(db)
    for lid in (ids['l1'], ids['l2'], ids['l4'], ids['l5']):
        assert rows[lid]['person_id'] is None and rows[lid]['state'] == 'rejected'
    with Catalog(db) as cat:
        # los archivos originales siguen intactos y hay una sola corrección
        assert cat.con.execute('SELECT COUNT(*) FROM files').fetchone()[0] == 3
        kinds = [c['kind'] for c in cat.con.execute('SELECT kind FROM corrections')]
        assert kinds == ['face_reject']

    # segunda pasada: nada que marcar (idempotente)
    r2 = api.personas_rechazar([ids['ana'], ids['anon']])
    assert r2['ok'] and r2['n'] == 0

    # un único deshacer restaura personas y estados previos
    assert api.deshacer()['ok']
    rows = _links(db)
    assert rows[ids['l1']]['person_id'] == ids['ana'] and rows[ids['l1']]['state'] == 'auto'
    assert rows[ids['l2']]['person_id'] == ids['ana'] and rows[ids['l2']]['state'] == 'accepted'
    assert rows[ids['l4']]['person_id'] == ids['anon'] and rows[ids['l4']]['state'] == 'rejected'
    assert rows[ids['l5']]['person_id'] == ids['anon'] and rows[ids['l5']]['state'] == 'auto'
    api.cerrar()


def test_rechazar_lote_valida_entradas(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    assert not api.personas_rechazar([])['ok']
    assert not api.personas_rechazar(['x'])['ok']
    api.cerrar()


def test_caras_no_son_personas_descarta_todos_y_deshace(tmp_path):
    db, ids = _biblioteca(tmp_path)
    with Catalog(db) as cat:
        f1 = cat.con.execute("SELECT id FROM files ORDER BY id LIMIT 1").fetchone()["id"]
        # Añadimos también un rostro sin asignar (`person_id=NULL, state='auto'`) en f1
        l_libre = cat.add_face_link(f1, (5, 5, 25, 25), person_id=None, state='auto')
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    try:
        r = api.caras_no_son_personas([f1])
        assert r['ok'] is True
        assert r['cambios'] >= 2  # asignado + sin asignar

        rows = _links(db)
        assert rows[l_libre]['person_id'] is None and rows[l_libre]['state'] == 'rejected'
        for lid, st in rows.items():
            with Catalog(db) as cat:
                fid = cat.con.execute("SELECT file_id FROM face_links WHERE id=?", (lid,)).fetchone()["file_id"]
            if fid == f1:
                assert st['person_id'] is None and st['state'] == 'rejected'

        # Un solo Ctrl+Z restaura todos los rostros de f1 (incluidos los que eran sin asignar)
        assert api.deshacer()['ok'] is True
        rows_post = _links(db)
        assert rows_post[l_libre]['person_id'] is None and rows_post[l_libre]['state'] == 'auto'
    finally:
        api.cerrar()
