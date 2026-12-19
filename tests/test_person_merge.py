"""FAC-8: fusionar personas (el mismo individuo fragmentado en varias tarjetas)
mueve sus rostros preservando estados y nombres, es deshacible, y un fallo a
mitad no deja el catálogo a medias."""
from __future__ import annotations

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def _biblioteca(tmp_path):
    db = tmp_path / 'catalog.sqlite'
    f1 = tmp_path / 'a.jpg'
    f2 = tmp_path / 'b.jpg'
    Image.new('RGB', (8, 8), 'red').save(f1)
    Image.new('RGB', (8, 8), 'blue').save(f2)
    with Catalog(db) as cat:
        id1 = cat.add_file(f1)
        id2 = cat.add_file(f2)
        ana = cat.create_person('Ana')     # persona con nombre
        vacia = cat.create_person('')      # persona anónima
        # rostros de Ana en varios estados: la fusión debe conservarlos todos
        l1 = cat.add_face_link(id1, (0, 0, 10, 10), ana, 'auto')
        l2 = cat.add_face_link(id1, (20, 20, 30, 30), ana, 'accepted')
        l3 = cat.add_face_link(id2, (0, 0, 10, 10), ana, 'rejected')
        l4 = cat.add_face_link(id2, (20, 20, 30, 30), vacia, 'auto')
        ids = {'ana': ana, 'vacia': vacia, 'l1': l1, 'l2': l2, 'l3': l3, 'l4': l4}
        return db, ids


def _links(db):
    with Catalog(db) as cat:
        return {r['id']: r for r in cat.con.execute('SELECT * FROM face_links')}


def test_fusion_mueve_rostros_preserva_estados_y_es_deshacible(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.persona_fusionar(ids['ana'], ids['vacia'])
    assert r['ok'] and r['n'] == 3

    rows = _links(db)
    # los 3 rostros de Ana pasan a la destino conservando su estado (auto/accepted/rejected)
    assert rows[ids['l1']]['person_id'] == ids['vacia'] and rows[ids['l1']]['state'] == 'auto'
    assert rows[ids['l2']]['person_id'] == ids['vacia'] and rows[ids['l2']]['state'] == 'accepted'
    assert rows[ids['l3']]['person_id'] == ids['vacia'] and rows[ids['l3']]['state'] == 'rejected'
    # el rostro que ya era de la destino no se toca
    assert rows[ids['l4']]['person_id'] == ids['vacia']
    with Catalog(db) as cat:
        # Ana desaparece; la destino anónima hereda su nombre
        assert cat.con.execute('SELECT COUNT(*) FROM persons WHERE id=?', (ids['ana'],)).fetchone()[0] == 0
        nombre = cat.con.execute('SELECT name FROM persons WHERE id=?', (ids['vacia'],)).fetchone()[0]
        assert nombre == 'Ana'
        # queda registrada la corrección deshacible
        kind = cat.con.execute('SELECT kind FROM corrections ORDER BY id DESC LIMIT 1').fetchone()[0]
        assert kind == 'person_merge'

    # deshacer devuelve todo exactamente como estaba
    assert api.deshacer()['ok']
    rows = _links(db)
    assert rows[ids['l1']]['person_id'] == ids['ana'] and rows[ids['l1']]['state'] == 'auto'
    assert rows[ids['l2']]['person_id'] == ids['ana'] and rows[ids['l2']]['state'] == 'accepted'
    assert rows[ids['l3']]['person_id'] == ids['ana'] and rows[ids['l3']]['state'] == 'rejected'
    assert rows[ids['l4']]['person_id'] == ids['vacia']
    with Catalog(db) as cat:
        p_ana = cat.con.execute('SELECT name FROM persons WHERE id=?', (ids['ana'],)).fetchone()
        assert p_ana is not None and p_ana['name'] == 'Ana'      # Ana revive con su nombre
        p_vacia = cat.con.execute('SELECT name FROM persons WHERE id=?', (ids['vacia'],)).fetchone()
        assert p_vacia['name'] in ('', None)                     # la destino vuelve a ser anónima
    api.cerrar()


def test_fusion_falla_rollback_no_deja_medios_estados(tmp_path):
    db, ids = _biblioteca(tmp_path)
    # trigger que aborta el DELETE de la persona origen: fallo a mitad de fusión
    with Catalog(db) as cat:
        cat.con.execute("CREATE TRIGGER fail_delete_person BEFORE DELETE ON persons "
                        "BEGIN SELECT RAISE(ABORT, 'fallo de prueba'); END")
        cat.con.commit()
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.persona_fusionar(ids['ana'], ids['vacia'])
    assert not r['ok']

    rows = _links(db)
    # nada cambió: los rostros siguen con Ana y Ana existe
    assert rows[ids['l1']]['person_id'] == ids['ana']
    assert rows[ids['l2']]['person_id'] == ids['ana']
    assert rows[ids['l3']]['person_id'] == ids['ana']
    with Catalog(db) as cat:
        assert cat.con.execute('SELECT COUNT(*) FROM persons WHERE id=?', (ids['ana'],)).fetchone()[0] == 1
        nombre = cat.con.execute('SELECT name FROM persons WHERE id=?', (ids['vacia'],)).fetchone()[0]
        assert nombre in ('', None)                              # la destino no heredó el nombre
        n = cat.con.execute("SELECT COUNT(*) FROM corrections WHERE kind='person_merge'").fetchone()[0]
        assert n == 0                                            # no se registró fusión
    api.cerrar()


def test_fusion_valida_entradas(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    assert not api.persona_fusionar(ids['ana'], ids['ana'])['ok']          # consigo misma
    assert not api.persona_fusionar(ids['ana'], 99999)['ok']               # destino inexistente
    assert not api.persona_fusionar('abc', ids['vacia'])['ok']             # id no numérico
    api.cerrar()


def test_deshacer_desahace_en_orden_inverso(tmp_path):
    """Tras fusionar, un cambio posterior se deshace primero y la fusión después."""
    db, ids = _biblioteca(tmp_path)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    api.persona_fusionar(ids['ana'], ids['vacia'])            # corrección 1: fusión
    # cambio posterior: rechazar un rostro que ahora está en la destino
    with Catalog(db) as cat:
        cat.set_link_person(ids['l1'], ids['vacia'], 'rejected')
        cat.record_correction('face_reject', person_id=ids['vacia'],
                              payload={'cambios': [{'link_id': ids['l1'],
                                                    'prev_person_id': ids['vacia'],
                                                    'prev_state': 'auto'}]})
    # el primer deshacer revierte el rechazo (lo último), no la fusión
    assert api.deshacer()['ok']
    row = _links(db)[ids['l1']]
    assert row['state'] == 'auto' and row['person_id'] == ids['vacia']
    # el segundo deshacer revierte la fusión
    assert api.deshacer()['ok']
    row = _links(db)[ids['l1']]
    assert row['person_id'] == ids['ana'] and row['state'] == 'auto'
    api.cerrar()