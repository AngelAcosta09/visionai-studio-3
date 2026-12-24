"""«No son personas» debe persistir como anti-rescan (FAC-6): tras marcar los
rostros de una persona, reagrupar/re-indexar NO debe volver a proponerlos, y
un solo «Deshacer» los devuelve a su estado anterior (re-proponibles).
Datos sintéticos en tmp_path; el catálogo real nunca se toca."""
from __future__ import annotations

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gallery import FaceGallery
from visionai.gui_web.api import Api


def _biblioteca(tmp_path):
    db = tmp_path / 'catalog.sqlite'
    f1 = tmp_path / 'a.jpg'
    f2 = tmp_path / 'b.jpg'
    Image.new('RGB', (8, 8), 'red').save(f1)
    Image.new('RGB', (8, 8), 'blue').save(f2)
    vec = np.ones(16, dtype=np.float32) / 4.0  # embeddings idénticos → mismo clúster
    with Catalog(db) as cat:
        id1 = cat.add_file(f1)
        id2 = cat.add_file(f2)
        l1 = cat.add_face_link(id1, (0, 0, 10, 10))
        l2 = cat.add_face_link(id2, (20, 20, 30, 30))
        cat.store_embedding(id1, f'face:{l1}', vec)
        cat.store_embedding(id2, f'face:{l2}', vec)
    return db, {'l1': l1, 'l2': l2}


def _links(db, lids):
    with Catalog(db) as cat:
        return {lid: cat.con.execute(
            'SELECT person_id, state FROM face_links WHERE id=?', (lid,)).fetchone()
            for lid in lids}


def test_rechazo_evita_repropuesta_tras_reagrupar(tmp_path):
    db, ids = _biblioteca(tmp_path)
    # primer clustering: los dos rostros forman UNA persona anónima
    with Catalog(db) as cat:
        pid = next(iter(FaceGallery(cat, umbral=0.9).cluster().values()))
    rows = _links(db, (ids['l1'], ids['l2']))
    assert rows[ids['l1']]['person_id'] == pid == rows[ids['l2']]['person_id']
    assert rows[ids['l1']]['state'] == rows[ids['l2']]['state'] == 'auto'

    api = Api(catalogo=db, salida=tmp_path / 'salida')
    r = api.personas_rechazar([pid])
    assert r['ok'] and r['n'] == 2
    rows = _links(db, (ids['l1'], ids['l2']))
    assert all(row['person_id'] is None and row['state'] == 'rejected' for row in rows.values())

    # reagrupar (simula re-indexar / «Agrupar rostros detectados» otra vez):
    # los rostros rechazados NO se vuelven a proponer ni a asignar y la persona vaciada se poda
    with Catalog(db) as cat:
        assert FaceGallery(cat, umbral=0.9).cluster() == {}
        assert cat.con.execute('SELECT COUNT(*) FROM persons').fetchone()[0] == 0
    rows = _links(db, (ids['l1'], ids['l2']))
    assert all(row['person_id'] is None and row['state'] == 'rejected' for row in rows.values())

    # un único «Deshacer» restaura la persona podada y los estados previos
    assert api.deshacer()['ok']
    with Catalog(db) as cat:
        assert cat.con.execute('SELECT COUNT(*) FROM persons').fetchone()[0] == 1
    rows = _links(db, (ids['l1'], ids['l2']))
    assert rows[ids['l1']]['person_id'] == pid and rows[ids['l1']]['state'] == 'auto'
    assert rows[ids['l2']]['person_id'] == pid and rows[ids['l2']]['state'] == 'auto'
    api.cerrar()