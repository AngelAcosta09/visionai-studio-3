"""«Temas» (dic 2026): categoría puramente manual, separada de álbumes y
etiquetas. Cubre creación (duplicados/vacío), asignación masiva con imágenes
y vídeos, retirada, navegación (filtro `tema_id` en listar), contador de
estado, disolución sin tocar archivos, limpieza de membresías al purgar
(FK), persistencia tras «reiniciar» y migración de catálogos existentes
(sin las tablas: se recrean al abrir). Datos sintéticos en tmp_path; el
catálogo real nunca se toca."""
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
    vid = tmp_path / 'c.mp4'
    vid.write_bytes(b'\x00' * 16)  # vídeo sintético: el contenido no importa aquí
    with Catalog(db) as cat:
        ids = {'a': cat.add_file(f1), 'b': cat.add_file(f2),
               'v': cat.add_file(vid, is_video=True)}
    return db, ids


def _api(db, tmp_path):
    return Api(catalogo=db, salida=tmp_path / 'salida')


def test_crear_duplicado_y_vacio(tmp_path):
    db, _ = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    r = api.tema_crear('Verano')
    assert r['ok'] and r['id'] == 1
    assert not api.tema_crear('')['ok']        # vacío
    assert not api.tema_crear('  ')['ok']      # solo espacios → vacío
    assert not api.tema_crear('Verano')['ok']  # duplicado exacto (UNIQUE)
    api.cerrar()


def test_asignar_masivo_imagenes_y_videos(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    tid = api.tema_crear('Favoritos')['id']
    r = api.tema_anadir([ids['a'], ids['v']], tid)
    assert r['ok'] and r['n'] == 2 and r['nuevos'] == 2
    r2 = api.tema_anadir([ids['a'], ids['b']], tid)
    assert r2['n'] == 2 and r2['nuevos'] == 1        # 'a' ya estaba: sin duplicar
    assert not api.tema_anadir([], tid)['ok']        # sin selección
    assert not api.tema_anadir([ids['a']], 'abc')['ok']   # tema no numérico
    assert not api.tema_anadir([ids['a']], None)['ok']
    # el listado refleja las pertenencias y la portada (primer archivo)
    t = {x['nombre']: x for x in api.temas_lista()}['Favoritos']
    assert t['n'] == 3 and t['portada_id'] == ids['a']
    api.cerrar()


def test_quitar_y_disolver_no_toca_archivos(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    tid = api.tema_crear('Temporal')['id']
    api.tema_anadir([ids['a'], ids['b']], tid)
    assert api.tema_quitar([ids['a'], ids['b']], tid)['n'] == 2
    assert api.tema_quitar([ids['a']], tid)['n'] == 0   # ya no pertenecía
    api.tema_anadir([ids['v']], tid)
    assert api.tema_borrar(tid)['ok']
    with Catalog(db) as cat:
        assert cat.con.execute('SELECT COUNT(*) FROM temas').fetchone()[0] == 0
        assert cat.con.execute('SELECT COUNT(*) FROM tema_files').fetchone()[0] == 0
        assert cat.con.execute('SELECT COUNT(*) FROM files').fetchone()[0] == 3  # intactos
    api.cerrar()


def test_listar_filtro_tema_id_y_anotacion(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    t1 = api.tema_crear('Playa')['id']
    t2 = api.tema_crear('Montaña')['id']
    api.tema_anadir([ids['a'], ids['v']], t1)
    api.tema_anadir([ids['b']], t2)
    r1 = api.listar({'tema_id': t1})
    assert {it['id'] for it in r1['items']} == {ids['a'], ids['v']} and r1['total'] == 2
    r2 = api.listar({'tema_id': t2})
    assert {it['id'] for it in r2['items']} == {ids['b']}
    # los ítems llevan sus temas anotados (para chips del visor/ficha)
    assert any(t['nombre'] == 'Playa' for t in r1['items'][0]['temas'])
    # en papelera el filtro los excluye (la membresía se limpia al purgar)
    with Catalog(db) as cat:
        cat.trash_file(ids['a'])
    r1b = api.listar({'tema_id': t1})
    assert {it['id'] for it in r1b['items']} == {ids['v']} and r1b['total'] == 1
    api.cerrar()


def test_estado_contador_y_renombrar(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    tid = api.tema_crear('Verano')['id']
    assert api.estado()['temas'] == 1
    assert api.tema_renombrar(tid, 'Invierno')['ok']
    assert api.temas_lista()[0]['nombre'] == 'Invierno'
    assert not api.tema_renombrar(tid, '')['ok']
    api.tema_crear('Otoño')
    assert not api.tema_renombrar(tid, 'Otoño')['ok']   # duplicado al renombrar
    assert api.estado()['temas'] == 2
    api.cerrar()


def test_purge_limpia_membresias(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    tid = api.tema_crear('Purgar')['id']
    api.tema_anadir([ids['a']], tid)
    with Catalog(db) as cat:
        assert cat.in_tema(tid, ids['a'])
        cat.purge_file(ids['a'])   # con FK activas, esto fallaría sin la limpieza
        assert not cat.in_tema(tid, ids['a'])
        assert cat.con.execute('SELECT COUNT(*) FROM tema_files').fetchone()[0] == 0
    api.cerrar()


def test_persistencia_y_migracion_catalogo_existente(tmp_path):
    db, ids = _biblioteca(tmp_path)
    api = _api(db, tmp_path)
    tid = api.tema_crear('Persistente')['id']
    api.tema_anadir([ids['a']], tid)
    api.cerrar()
    # «reiniciar»: al reabrir, todo sigue ahí
    with Catalog(db) as cat:
        assert [r['name'] for r in cat.list_temas()] == ['Persistente']
        assert cat.tema_file_ids(tid) == [ids['a']]
    # catálogo HEREDADO (esquema anterior a dic 2026, sin las tablas de temas):
    # al abrirlo se recrean solas (executescript IF NOT EXISTS) y son usables
    with Catalog(db) as cat:
        cat.con.execute('DROP TABLE tema_files')
        cat.con.execute('DROP TABLE temas')
        cat.con.commit()
    with Catalog(db) as cat:
        n = cat.con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name IN ('temas','tema_files')"
        ).fetchone()[0]
        assert n == 2
        assert cat.create_tema('Post-migración') > 0
    api2 = _api(db, tmp_path)
    assert [t['nombre'] for t in api2.temas_lista()] == ['Post-migración']
    api2.cerrar()