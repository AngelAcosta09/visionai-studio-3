"""El buscador de la galería también encuentra archivos por el nombre de la
persona de sus rostros (la queja: «el buscador no encuentra personas»), y los
rostros rechazados no contaminan el resultado."""
from __future__ import annotations

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


def test_busqueda_por_nombre_de_persona(tmp_path):
    db = tmp_path / 'catalog.sqlite'
    for nombre, color in (('a.jpg', 'red'), ('b.jpg', 'blue'), ('c.jpg', 'green')):
        Image.new('RGB', (8, 8), color).save(tmp_path / nombre)
    with Catalog(db) as cat:
        ia = cat.add_file(tmp_path / 'a.jpg')
        ib = cat.add_file(tmp_path / 'b.jpg')
        ic = cat.add_file(tmp_path / 'c.jpg')
        ana = cat.create_person('Ñuxa')
        luis = cat.create_person('Luis')
        cat.add_face_link(ia, (0, 0, 10, 10), ana, 'auto')
        cat.add_face_link(ib, (0, 0, 10, 10), luis, 'auto')
        # el único vínculo de c.jpg con Ñuxa está RECHAZADO: no debe aparecer
        cat.add_face_link(ic, (0, 0, 10, 10), ana, 'rejected')

    api = Api(catalogo=db, salida=tmp_path / 'salida')
    try:
        r = api.listar({'q': 'Ñuxa'})
        assert {it['nombre'] for it in r['items']} == {'a.jpg'}   # solo el rostro aceptado de Ñuxa
        r2 = api.listar({'q': 'Luis'})
        assert {it['nombre'] for it in r2['items']} == {'b.jpg'}
        # un nombre inexistente no devuelve nada
        assert api.listar({'q': 'Zxzq'})['total'] == 0
        # búsqueda parcial (nombre con Ñ: no puede coincidir con la ruta de tmp_path) también funciona (LIKE %...%)
        assert {it['nombre'] for it in api.listar({'q': 'Ñu'})['items']} == {'a.jpg'}
    finally:
        api.cerrar()