"""El detalle nunca proyecta sobre una foto cajas de una versión anterior."""
from __future__ import annotations

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.library_analysis import analizar
from visionai.engines.faces import Face
from visionai.gui_web.api import Api


class Detector:
    def rostros(self, path):
        return [Face((1, 2, 20, 22), .9, np.array([1., 0.], dtype=np.float32))]


def _analizar(cat):
    return analizar(cat, labels=[], prompts=[], classifier=None, face_engine=Detector(),
                    reportar=lambda *args: None, cancelar=lambda: False)


def test_detalle_oculta_cajas_de_foto_cambiada_sin_borrar_decisiones(tmp_path):
    original = tmp_path / 'foto.png'
    Image.new('RGB', (32, 32), 'red').save(original)
    db = tmp_path / 'catalog.sqlite'
    with Catalog(db) as cat:
        fid = cat.add_file(original)
        assert _analizar(cat)['rostros'] == 1
        link = cat.links_for_file(fid)[0]
        cat.set_link_person(link['id'], link['person_id'], 'accepted')
        cat.record_correction('face_assign', payload={'cambios': [{'link_id': link['id'],
                              'prev_person_id': None, 'prev_state': 'auto'}]})
        before_links = [tuple(row) for row in cat.links_for_file(fid)]
        before_corrections = [tuple(row) for row in cat.con.execute('SELECT * FROM corrections')]

    api = Api(catalogo=db, salida=tmp_path / 'salida')
    current = api.detalle(fid)
    assert current['caras'][0]['bbox'] == [1, 2, 20, 22]
    assert current['caras'][0]['state'] == 'accepted'
    Image.new('RGB', (48, 48), 'blue').save(original)
    stale = api.detalle(fid)
    assert stale['ok'] and stale['caras'] == []
    assert stale['rostros_estado'] == {'vigentes': False, 'requiere_revision': True,
                                       'motivo': 'archivo_modificado'}
    with Catalog(db) as cat:
        assert [tuple(row) for row in cat.links_for_file(fid)] == before_links
        assert [tuple(row) for row in cat.con.execute('SELECT * FROM corrections')] == before_corrections
    # Aunque las cajas viejas se ocultan por seguridad, `personas_asociadas` sigue
    # mostrando quién está asociado a la foto y permite trazar un rostro manual nuevo.
    assert len(stale['personas_asociadas']) == 1
    pid = stale['personas_asociadas'][0]['persona_id']
    r_man = api.cara_manual_asociar(fid, [4, 4, 24, 24], person_id=pid)
    assert r_man['ok'] is True
    actualizado = api.detalle(fid)
    assert actualizado['rostros_estado']['vigentes'] is True
    assert any(c['bbox'] == [4, 4, 24, 24] and c['persona_id'] == pid for c in actualizado['caras'])
    assert actualizado['item']['ancho'] == 48 and actualizado['item']['alto'] == 48
    api.cerrar()


def test_detalle_rellena_dimensiones_imagen_nueva_sin_dims(tmp_path):
    img = tmp_path / 'nueva.png'
    Image.new('RGB', (120, 80), 'green').save(img)
    db = tmp_path / 'catalog.sqlite'
    with Catalog(db) as cat:
        fid = cat.add_file(img)  # width/height quedan en None
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    try:
        det = api.detalle(fid)
        assert det['ok'] is True
        assert det['item']['ancho'] == 120 and det['item']['alto'] == 80
    finally:
        api.cerrar()
