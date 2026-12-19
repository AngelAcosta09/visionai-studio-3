"""Regresiones faciales aisladas: jamás usar el catálogo del usuario."""
from __future__ import annotations

import numpy as np

from visionai.core.catalog import Catalog
from visionai.core import library_analysis as analysis
from visionai.engines.faces import Face


def run(cat, detector):
    return analysis.analizar(cat, labels=[], prompts=[], classifier=None,
                             face_engine=detector, reportar=lambda *a: None,
                             cancelar=lambda: False)


class Detector:
    def rostros(self, path):
        return [Face((0, 0, 10, 10), .9, np.array([1., 0.], dtype=np.float32))]


def test_referencias_no_se_vuelven_a_normalizar_por_cada_foto(tmp_path, monkeypatch):
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        for i in range(40):
            p = tmp_path / f'{i}.jpg'
            p.write_bytes(b'prueba')
            cat.add_file(p)
        n = 0
        original = analysis._unit
        def counted(value):
            nonlocal n
            n += 1
            return original(value)
        monkeypatch.setattr(analysis, '_unit', counted)
        result = run(cat, Detector())
        assert result['rostros'] == 40 and result['errores'] == 0
        assert n <= 120, f'{n} normalizaciones para 40 rostros'
        assert len(cat.list_persons()) == 1


def test_rostros_y_etiquetas_no_invalidan_cache_en_cada_archivo(tmp_path, monkeypatch):
    class Classifier:
        def text_embeddings(self, prompts):
            return np.array([[1., 0.]], dtype=np.float32)
        def embed_media(self, path):
            return np.array([1., 0.], dtype=np.float32)
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        for i in range(30):
            p = tmp_path / f'{i}.jpg'
            p.write_bytes(b'prueba')
            cat.add_file(p)
        calls = 0
        original = analysis._unit
        def counted(value):
            nonlocal calls
            calls += 1
            return original(value)
        monkeypatch.setattr(analysis, '_unit', counted)
        result = analysis.analizar(cat, labels=['x'], prompts=['x'], classifier=Classifier(),
                                  face_engine=Detector(), reportar=lambda *a: None, cancelar=lambda: False)
        assert result['rostros'] == 30 and result['sugeridos'] == 30
        assert calls <= 120, f'{calls} normalizaciones para 30 fotos'


def test_agrupacion_no_asigna_rostro_pendiente_de_foto_cambiada(tmp_path):
    p = tmp_path / 'foto.jpg'
    p.write_bytes(b'antes')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        fid = cat.add_file(p)
        run(cat, Detector())
        lid = cat.links_for_file(fid)[0]['id']
        cat.set_link_person(lid, None, 'auto')
        p.write_bytes(b'cambiada')
        result = analysis.agrupar_pendientes(cat, lambda *a: None, lambda: False)
        assert result['agrupados'] == 0 and result['errores'] == 1
        assert cat.links_for_file(fid)[0]['person_id'] is None


def test_foto_cambiada_reanaliza_auto_sin_reusar_identidad_obsoleta(tmp_path):
    p = tmp_path / 'foto.jpg'
    p.write_bytes(b'antes')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        fid = cat.add_file(p)
        assert run(cat, Detector())['rostros'] == 1
        anterior = cat.links_for_file(fid)[0]
        old_pid = anterior['person_id']
        p.write_bytes(b'despues y distinto')
        class Otro:
            def rostros(self, path):
                return [Face((20, 20, 30, 30), .9, np.array([1., 0.]))]
        result = run(cat, Otro())
        links = cat.links_for_file(fid)
        assert result['rostros'] == 1
        assert len(links) == 1 and links[0]['bbox'] == '[20, 20, 30, 30]'
        assert links[0]['person_id'] != old_pid
        assert cat.con.execute('SELECT COUNT(*) FROM embeddings WHERE file_id=?', (fid,)).fetchone()[0] == 1
        assert cat.con.execute('SELECT 1 FROM persons WHERE id=?', (old_pid,)).fetchone()


def test_fallo_al_reemplazar_rostros_revierte_todo_y_permite_retry(tmp_path):
    p = tmp_path / 'foto.jpg'
    p.write_bytes(b'antes')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        fid = cat.add_file(p)
        run(cat, Detector())
        previous = tuple(cat.links_for_file(fid)[0])
        old_blob = cat.con.execute('SELECT blob FROM embeddings WHERE file_id=? AND kind=?', (fid, f'face:{previous[0]}')).fetchone()[0]
        p.write_bytes(b'despues')
        cat.con.execute("CREATE TRIGGER rompe_rostros BEFORE INSERT ON face_links BEGIN SELECT RAISE(ABORT, 'fallo'); END")
        cat.con.commit()
        assert run(cat, Detector())['errores'] == 1
        assert tuple(cat.links_for_file(fid)[0]) == previous
        assert cat.con.execute('SELECT blob FROM embeddings WHERE file_id=? AND kind=?', (fid, f'face:{previous[0]}')).fetchone()[0] == old_blob
        cat.con.execute('DROP TRIGGER rompe_rostros')
        cat.con.commit()
        assert run(cat, Detector())['rostros'] == 1


def test_foto_obsoleta_no_sirve_de_referencia_para_otra(tmp_path):
    target, old = tmp_path / 'nuevo.jpg', tmp_path / 'viejo.jpg'
    target.write_bytes(b'nuevo')
    old.write_bytes(b'antes')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        f1, f2 = cat.add_file(target), cat.add_file(old)
        pid = cat.create_person('Ana')
        lid = cat.add_face_link(f2, (0, 0, 10, 10), pid, 'accepted')
        cat.store_embedding(f2, f'face:{lid}', [1., 0.])
        st = old.stat()
        cat.con.execute('CREATE TABLE library_analysis_state (file_id INTEGER, kind TEXT, signature TEXT, mtime_ns INTEGER, size INTEGER, PRIMARY KEY(file_id, kind))')
        cat.con.execute('INSERT INTO library_analysis_state VALUES(?,?,?,?,?)', (f2, 'faces', 'buffalo_l-v1', st.st_mtime_ns, st.st_size))
        cat.con.commit()
        old.write_bytes(b'reemplazada')
        result = run(cat, Detector())
        assert cat.links_for_file(f1)[0]['person_id'] != pid
        assert cat.links_for_file(f2)[0]['state'] == 'accepted'
        assert result['errores'] == 1


def test_foto_cambiada_con_correcciones_conserva_vinculos_y_avisa(tmp_path):
    p = tmp_path / 'foto.jpg'
    p.write_bytes(b'antes')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        fid = cat.add_file(p)
        run(cat, Detector())
        link = cat.links_for_file(fid)[0]
        cat.set_link_person(link['id'], link['person_id'], 'accepted')
        p.write_bytes(b'despues')
        result = run(cat, Detector())
        assert result['errores'] == 1
        assert cat.links_for_file(fid)[0]['state'] == 'accepted'
        assert len(cat.links_for_file(fid)) == 1


def test_reanalisis_preserva_links_con_historial_deshacible(tmp_path):
    p = tmp_path / 'foto.jpg'
    p.write_bytes(b'antes')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        fid = cat.add_file(p)
        run(cat, Detector())
        link = cat.links_for_file(fid)[0]
        cat.record_correction('face_reject', payload={'cambios': [{'link_id': link['id'], 'prev_person_id': link['person_id'], 'prev_state': 'auto'}]})
        p.write_bytes(b'despues')
        result = run(cat, Detector())
        assert result['errores'] == 1
        assert cat.links_for_file(fid)[0]['id'] == link['id']


def test_agrupacion_rostros_de_video_conserva_ids_y_tiempos(tmp_path):
    p = tmp_path / 'clip.mp4'
    p.write_bytes(b'video')
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        fid = cat.add_file(p, is_video=True)
        # la misma caja en dos instantes: dos enlaces independientes
        # (UNIQUE ahora incluye time_ms, así que no colisionan)
        lid1 = cat.add_face_link(fid, (0, 0, 10, 10), time_ms=0)
        lid2 = cat.add_face_link(fid, (0, 0, 10, 10), time_ms=5000)
        cat.store_embedding(fid, f'face:{lid1}', [1., 0.])
        cat.store_embedding(fid, f'face:{lid2}', [1., 0.])
        result = analysis.agrupar_pendientes(cat, lambda *a: None, lambda: False)
        # los rostros de vídeo SÍ participan en la agrupación (FAC-8)
        assert result['agrupados'] == 2
        links = cat.links_for_file(fid)
        assert {l['time_ms'] for l in links} == {0, 5000}   # tiempos intactos
        assert {l['id'] for l in links} == {lid1, lid2}     # ids no reutilizados
        assert all(l['person_id'] is not None for l in links)


def test_referencia_cambiada_durante_inferencia_no_asigna_identidad(tmp_path):
    paths = [tmp_path / f'{i}.jpg' for i in range(3)]
    for p in paths:
        p.write_bytes(b'original')
    class Cambio:
        def rostros(self, path):
            if path == paths[2]:
                paths[0].write_bytes(b'reemplazada')
            return [Face((0, 0, 10, 10), .9,
                         np.array([0., 1.] if path == paths[1] else [1., 0.]))]
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        ids = [cat.add_file(p) for p in paths]
        result = run(cat, Cambio())
        assert result['errores'] == 0
        assert cat.links_for_file(ids[2])[0]['person_id'] != cat.links_for_file(ids[0])[0]['person_id']


def test_agrupacion_no_normaliza_todas_las_referencias_cada_vez(tmp_path, monkeypatch):
    with Catalog(tmp_path / 'catalog.sqlite') as cat:
        for i in range(40):
            fid = cat.add_file(tmp_path / f'{i}.jpg')
            lid = cat.add_face_link(fid, (0, 0, 10, 10))
            cat.store_embedding(fid, f'face:{lid}', [1., 0.])
        n = 0
        original = analysis._unit
        def counted(value):
            nonlocal n
            n += 1
            return original(value)
        monkeypatch.setattr(analysis, '_unit', counted)
        stats = analysis.agrupar_pendientes(cat, lambda *a: None, lambda: False)
        assert stats['agrupados'] == 40 and stats['errores'] == 0
        assert n <= 120, f'{n} normalizaciones para 40 rostros'
        assert len(cat.list_persons()) == 1
