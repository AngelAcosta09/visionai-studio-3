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
    api.cerrar()
