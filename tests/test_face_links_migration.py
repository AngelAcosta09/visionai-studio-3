"""FAC-7/FAC-8: la migración del esquema antiguo (face_links SIN time_ms)
conserva ids, embeddings, correcciones, índices e integridad referencial, y
los enlaces heredados (time_ms=-1) siguen siendo utilizables."""
from __future__ import annotations

import json
import sqlite3

import numpy as np

from visionai.core import library_analysis as analysis
from visionai.core.catalog import Catalog

# Esquema v3 tal como existía antes de FAC-8: face_links sin time_ms y con la
# unicidad antigua (file_id, bbox). El resto de tablas reproduce el v3 mínimo.
_OLD_SCHEMA = """
CREATE TABLE files (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    hash TEXT,
    width INTEGER,
    height INTEGER,
    mtime REAL,
    added_at REAL,
    is_video INTEGER NOT NULL DEFAULT 0,
    in_trash INTEGER NOT NULL DEFAULT 0,
    trash_at REAL,
    favorite INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE persons (
    id INTEGER PRIMARY KEY,
    name TEXT,
    created_at REAL
);
CREATE TABLE face_links (
    id INTEGER PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id),
    bbox TEXT NOT NULL,
    person_id INTEGER REFERENCES persons(id),
    state TEXT NOT NULL DEFAULT 'auto',
    created_at REAL,
    UNIQUE(file_id, bbox)
);
CREATE TABLE corrections (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    file_id INTEGER,
    person_id INTEGER,
    payload TEXT,
    created_at REAL
);
CREATE TABLE embeddings (
    file_id INTEGER NOT NULL REFERENCES files(id),
    kind TEXT NOT NULL,
    blob BLOB,
    PRIMARY KEY (file_id, kind)
);
"""

_BBOX_A = json.dumps([1, 2, 20, 22])   # mismo formato que produce add_face_link
_BBOX_B = json.dumps([30, 30, 60, 60])


def _crear_db_antigua(ruta) -> None:
    """Catálogo con el esquema v3 (face_links SIN time_ms) y datos de prueba.

    ids explícitos de face_links: la migración debe conservarlos porque los
    embeddings («face:<id>») y las correcciones los referencian.
    """
    con = sqlite3.connect(str(ruta))
    con.executescript(_OLD_SCHEMA)
    con.execute("INSERT INTO files(id, path, is_video) VALUES(1, 'foto.jpg', 0)")
    con.execute("INSERT INTO files(id, path, is_video) VALUES(2, 'clip.mp4', 1)")
    con.execute("INSERT INTO persons(id, name) VALUES(1, 'Ana')")
    con.execute("INSERT INTO persons(id, name) VALUES(2, '')")
    con.execute("INSERT INTO face_links(id, file_id, bbox, person_id, state) "
                "VALUES(10, 1, ?, 1, 'accepted')", (_BBOX_A,))
    # enlace heredado sin persona asignada (auto): agrupable tras migrar
    con.execute("INSERT INTO face_links(id, file_id, bbox, person_id, state) "
                "VALUES(11, 1, ?, NULL, 'auto')", (_BBOX_B,))
    con.execute("INSERT INTO face_links(id, file_id, bbox, person_id, state) "
                "VALUES(12, 2, ?, 1, 'rejected')", (_BBOX_A,))
    blob = np.array([1., 0.], dtype=np.float32).tobytes()
    con.execute("INSERT INTO embeddings(file_id, kind, blob) VALUES(1, 'face:10', ?)", (blob,))
    con.execute("INSERT INTO embeddings(file_id, kind, blob) VALUES(1, 'face:11', ?)", (blob,))
    con.execute("INSERT INTO embeddings(file_id, kind, blob) VALUES(2, 'face:12', ?)", (blob,))
    con.execute("INSERT INTO corrections(kind, file_id, person_id, payload) "
                "VALUES('face_assign', 1, 1, '{\"cambios\": []}')")
    con.commit()
    con.close()


def test_migracion_conserva_ids_embeddings_correcciones_y_fk(tmp_path):
    db = tmp_path / 'antiguo.sqlite'
    _crear_db_antigua(db)

    with Catalog(db) as cat:
        cols = {r[1] for r in cat.con.execute("PRAGMA table_info(face_links)")}
        assert 'time_ms' in cols                       # la columna nueva existe
        rows = {r['id']: r for r in cat.con.execute("SELECT * FROM face_links")}
        assert set(rows) == {10, 11, 12}               # ids conservados
        assert all(r['time_ms'] == -1 for r in rows.values())   # legado = -1
        assert rows[10]['state'] == 'accepted'         # estados intactos
        assert rows[11]['state'] == 'auto'
        assert rows[12]['state'] == 'rejected'
        assert rows[10]['person_id'] == 1              # vínculos intactos

        # embeddings y correcciones siguen referenciando «face:<id>»
        emb = cat.con.execute("SELECT blob FROM embeddings WHERE kind='face:10'").fetchone()
        assert np.frombuffer(emb['blob'], dtype=np.float32).tolist() == [1., 0.]
        kinds = [c['kind'] for c in cat.con.execute("SELECT kind FROM corrections")]
        assert kinds == ['face_assign']

        # integridad referencial completa (DROP TABLE + foreign_keys=ON)
        assert cat.con.execute("PRAGMA foreign_key_check").fetchall() == []

        # files gana size/duration (otras migraciones del mismo _migrar)
        fcols = {r[1] for r in cat.con.execute("PRAGMA table_info(files)")}
        assert {'size', 'duration'} <= fcols

        # la nueva unicidad incluye time_ms: misma caja, otro instante => OK
        nuevo = cat.add_face_link(1, (1, 2, 20, 22), time_ms=5000)
        assert nuevo not in (10, 11, 12) and nuevo != -1
        # misma caja e mismo instante => se deduplica (devuelve el id previo)
        assert cat.add_face_link(1, (1, 2, 20, 22), time_ms=-1) == 10

    # idempotencia: reabrir no vuelve a migrar ni altera nada
    with Catalog(db) as cat:
        rows = {r['id']: r for r in cat.con.execute("SELECT * FROM face_links")}
        assert set(rows) == {10, 11, 12, nuevo}
        assert rows[10]['time_ms'] == -1
        assert cat.con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_enlaces_herdados_time_ms_menos_uno_se_groupan(tmp_path):
    """Los enlaces que genera la migración (time_ms=-1) participan en la
    agrupación como las fotos y conservan su marca heredada."""
    db = tmp_path / 'antiguo.sqlite'
    _crear_db_antigua(db)

    with Catalog(db) as cat:
        result = analysis.agrupar_pendientes(cat, lambda *a: None, lambda: False)
        assert result['errores'] == 0
        rows = {r['id']: r for r in cat.con.execute("SELECT * FROM face_links")}
        # el auto sin persona (11) se agrupa; accepted (10) y rejected (12) no se tocan
        assert rows[11]['person_id'] is not None
        assert rows[11]['time_ms'] == -1               # marca heredada intacta
        assert rows[10]['person_id'] == 1 and rows[10]['state'] == 'accepted'
        assert rows[12]['person_id'] == 1 and rows[12]['state'] == 'rejected'
        assert cat.con.execute("PRAGMA foreign_key_check").fetchall() == []


def test_migracion_falla_rollback_conserva_esquema_original(tmp_path):
    """Si la reconstrucción falla a mitad, el esquema antiguo queda intacto
    (la transacción se revierte y no se pierde información)."""
    db = tmp_path / 'antiguo.sqlite'
    _crear_db_antigua(db)
    # obstaculiza la reconstrucción: face_links_v32 ya existe con otro esquema
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE face_links_v32 (x INTEGER)")
    con.commit()
    con.close()

    try:
        Catalog(db)
        raise AssertionError('la migración debería haber fallado')
    except sqlite3.Error:
        pass

    con = sqlite3.connect(str(db))
    cols = {r[1] for r in con.execute("PRAGMA table_info(face_links)")}
    assert 'time_ms' not in cols                       # no se migró
    assert con.execute("SELECT COUNT(*) FROM face_links").fetchone()[0] == 3
    con.close()