"""Análisis de biblioteca: siempre con catálogos y originales temporales."""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api


class Clasificador:
    def __init__(self):
        self.text_calls = 0
        self.media_calls = 0

    def text_embeddings(self, prompts):
        self.text_calls += 1
        return np.eye(len(prompts), dtype=np.float32)

    def embed_media(self, path):
        self.media_calls += 1
        return np.array([[1., 0.]], dtype=np.float32)


def esperar(api):
    limite = time.monotonic() + 10
    while time.monotonic() < limite:
        t = api.progreso()
        if not t['activa']:
            assert t['error'] is None, t
            return t
        time.sleep(0.01)
    raise AssertionError('tarea no terminó')


def test_analiza_archivo_ya_indexado_y_preserva_anotaciones(tmp_path):
    foto = tmp_path / 'foto.png'
    Image.new('RGB', (32, 32)).save(foto)
    original = foto.read_bytes()
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fid = cat.add_file(foto, width=32, height=32, hash='original')
        tag = cat.get_or_create_tag('manual', 'manual')
        cat.tag_file(fid, tag)
        cat.store_analysis(fid, hash='original', category='categoría anterior',
                           top3=[['anterior', .8, .2]], auto_tags=['antigua'],
                           decision='revision', reasons=['motivo'], quality={'score': .2},
                           n_faces=0, face_labels=[])
    cls = Clasificador()
    api = Api(catalogo=db, salida=tmp_path / 'salida', classifier=cls)
    assert api.analizar_biblioteca(etiquetas='gato,perro', tax='personal', rostros=False)['ok']
    t = esperar(api)
    assert t['resultado']['sugeridos'] == 1
    assert t['hecho'] == t['total'] == 1
    with Catalog(db) as cat:
        row = cat.get_analysis(fid)
        assert row['category'] == 'categoría anterior'
        assert json.loads(row['top3']) == [['anterior', .8, .2]]
        assert row['decision'] == 'revision' and json.loads(row['reasons']) == ['motivo']
        assert {t['name'] for t in cat.tags_for_file(fid)} == {'manual'}
        assert [x['nombre'] for x in api.sugerencias_biblioteca(fid)['sugerencias']] == ['gato', 'perro']
        assert cat.get_file(fid)['hash'] == 'original'
    assert foto.read_bytes() == original


def test_video_etiquetas_visibles_colision_y_reanudacion(tmp_path):
    video = tmp_path / 'clip.mp4'
    video.write_bytes(b'video de prueba')
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fid = cat.add_file(video, is_video=True)
        manual = cat.get_or_create_tag('gato', 'manual')
        cat.tag_file(fid, manual)
        previa = cat.get_or_create_tag('antigua', 'auto')
        cat.tag_file(fid, previa)
    cls = Clasificador()
    api = Api(catalogo=db, salida=tmp_path / 'out', classifier=cls)
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    t = esperar(api)
    assert t['resultado']['sugeridos'] == 1
    assert cls.media_calls == 1 and cls.text_calls == 1
    items = api.listar({'etiqueta': 'gato'})['items']
    assert [x['id'] for x in items] == [fid]
    with Catalog(db) as cat:
        tags = {(x['name'], x['kind']) for x in cat.tags_for_file(fid)}
        assert tags == {('gato', 'manual'), ('antigua', 'auto')}
    assert [s['nombre'] for s in api.sugerencias_biblioteca(fid)['sugerencias']] == ['gato', 'perro']
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    assert esperar(api)['resultado']['omitidos'] == 1
    assert cls.media_calls == 1
    assert {x['nombre'] for x in api.etiquetas_lista()} >= {'gato', 'antigua'}


def test_quitar_etiqueta_manual_no_borra_coincidente_automatica(tmp_path):
    p = tmp_path / 'imagen.png'
    Image.new('RGB', (16, 16)).save(p)
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fid = cat.add_file(p)
        tid = cat.get_or_create_tag('gato', kind='auto')
        cat.tag_file(fid, tid)
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    assert api.etiquetar([fid], 'gato')['n'] == 1
    assert api.etiquetar([fid], 'gato', quitar=True)['n'] == 1
    with Catalog(db) as cat:
        assert {(r['name'], r['kind']) for r in cat.tags_for_file(fid)} == {('gato', 'auto')}


def test_rostros_incrementales_preservan_identidades_y_rechazos(tmp_path):
    from visionai.engines.faces import Face
    class Detector:
        calls = 0
        def rostros(self, path):
            self.calls += 1
            return [Face((0, 0, 10, 10), .9, np.array([1., 0.])),
                    Face((0, 0, 10, 10), .8, np.array([1., 0.]))]
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        ids = []
        for name in ('existente', 'nuevo', 'rechazado'):
            p = tmp_path / f'{name}.png'
            Image.new('RGB', (32, 32)).save(p)
            ids.append(cat.add_file(p))
        pid = cat.create_person('Ana')
        lid = cat.add_face_link(ids[0], (0, 0, 10, 10), pid, 'accepted')
        cat.store_embedding(ids[0], f'face:{lid}', [1., 0.])
        rejected = cat.add_face_link(ids[2], (0, 0, 10, 10), None, 'rejected')
    detector = Detector()
    api = Api(catalogo=db, salida=tmp_path / 'salida', face_engine=detector)
    assert api.analizar_biblioteca(tax='ninguna', rostros=True)['ok']
    stats = esperar(api)['resultado']
    assert stats['rostros'] == 1 and detector.calls == 1
    with Catalog(db) as cat:
        assert len(cat.links_for_file(ids[1])) == 1
        assert cat.links_for_file(ids[1])[0]['person_id'] == pid
        assert cat.links_for_file(ids[0])[0]['state'] == 'accepted'
        assert cat.links_for_file(ids[2])[0]['id'] == rejected
        assert cat.links_for_file(ids[2])[0]['state'] == 'rejected'
    assert api.agrupar_rostros()['ok']
    esperar(api)
    with Catalog(db) as cat:
        assert cat.links_for_file(ids[1])[0]['person_id'] == pid
        assert len(cat.list_persons()) == 1
    assert api.analizar_biblioteca(tax='ninguna', rostros=True)['ok']
    esperar(api)
    assert detector.calls == 1


def test_agrupar_solo_pendientes_preserva_correcciones_y_es_idempotente(tmp_path):
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fids = [cat.add_file(tmp_path / f'{i}.png') for i in range(5)]
        ana = cat.create_person('Ana')
        assigned = cat.add_face_link(fids[0], (0, 0, 10, 10), ana, 'accepted')
        pending = cat.add_face_link(fids[1], (0, 0, 10, 10))
        second = cat.add_face_link(fids[2], (0, 0, 10, 10))
        rejected = cat.add_face_link(fids[3], (0, 0, 10, 10), None, 'rejected')
        corrupted = cat.add_face_link(fids[4], (0, 0, 10, 10))
        for fid, lid in zip(fids[:4], (assigned, pending, second, rejected)):
            cat.store_embedding(fid, f'face:{lid}', [1., 0.])
        cat.store_embedding_blob(fids[4], f'face:{corrupted}', b'bad')
    api = Api(catalogo=db, salida=tmp_path / 'salida')
    assert api.agrupar_rostros()['ok']
    stats = esperar(api)['resultado']
    assert stats['agrupados'] == 2
    assert stats['errores'] == 1
    with Catalog(db) as cat:
        links = [cat.links_for_file(fid)[0] for fid in fids]
        assert [x['person_id'] for x in links] == [ana, ana, ana, None, None]
        assert [x['state'] for x in links] == ['accepted', 'auto', 'auto', 'rejected', 'auto']
        assert len(cat.list_persons()) == 1
    assert api.agrupar_rostros()['ok']
    stats = esperar(api)['resultado']
    assert stats['agrupados'] == 0
    with Catalog(db) as cat:
        assert len(cat.list_persons()) == 1


def test_modelos_ausentes_no_inician_tarea_ni_crean_catalogo(tmp_path, monkeypatch):
    monkeypatch.setattr('visionai.config.find_model', lambda name: None)
    api = Api(catalogo=tmp_path / 'no-existe.db', salida=tmp_path / 'salida')
    respuesta = api.analizar_biblioteca('gato,perro', 'personal', True)
    assert respuesta['ok'] is False
    assert respuesta['modelos_faltantes'] == ['SigLIP 2', 'buffalo_l']
    assert not api.ruta_catalogo.exists()
    assert not api.progreso()['activa']


def test_fallo_por_archivo_reintentable_y_video_no_detecta_rostros(tmp_path):
    class ClasificadorIntermitente(Clasificador):
        def embed_media(self, path):
            if path.name == 'mala.png' and not getattr(self, 'recuperado', False):
                raise ValueError('imagen corrupta')
            return super().embed_media(path)

    class Detector:
        def __init__(self):
            self.calls = []
        def rostros(self, path):
            self.calls.append(path.name)
            return []

    db = tmp_path / 'test.db'
    for nombre in ('mala.png', 'buena.png', 'clip.mp4'):
        (tmp_path / nombre).write_bytes(b'datos')
    with Catalog(db) as cat:
        for nombre in ('mala.png', 'buena.png', 'clip.mp4'):
            cat.add_file(tmp_path / nombre, is_video=nombre.endswith('.mp4'))
    cls, detector = ClasificadorIntermitente(), Detector()
    api = Api(catalogo=db, salida=tmp_path / 'out', classifier=cls, face_engine=detector)
    assert api.analizar_biblioteca('gato,perro', 'personal', True)['ok']
    resultado = esperar(api)['resultado']
    assert (resultado['total'], resultado['errores'], resultado['sugeridos']) == (3, 1, 2)
    assert resultado['detalle_errores'][0]['modalidad'] == 'tags'
    assert detector.calls == ['mala.png', 'buena.png']
    cls.recuperado = True
    assert api.analizar_biblioteca('gato,perro', 'personal', True)['ok']
    resultado = esperar(api)['resultado']
    assert resultado['sugeridos'] == 1 and resultado['errores'] == 0
    assert detector.calls == ['mala.png', 'buena.png']


def test_cancelacion_durante_inferencia_no_publica_y_permanece_reanudable(tmp_path):
    from visionai.core.library_analysis import analizar
    db = tmp_path / 'test.db'
    foto = tmp_path / 'foto.png'
    foto.write_bytes(b'datos')
    class Cancelable(Clasificador):
        cancelado = False
        def embed_media(self, path):
            self.cancelado = True
            return super().embed_media(path)
    cls = Cancelable()
    with Catalog(db) as cat:
        fid = cat.add_file(foto)
        opts = dict(labels=['gato', 'perro'], prompts=['cat', 'dog'], classifier=cls,
                    face_engine=None, reportar=lambda *a: None, cancelar=lambda: cls.cancelado)
        resultado = analizar(cat, **opts)
        assert resultado['cancelado'] and not cat.tags_for_file(fid)
        assert cat.con.execute('SELECT COUNT(*) FROM library_analysis_state').fetchone()[0] == 0
        cls.cancelado = False
        opts['cancelar'] = lambda: False
        resultado = analizar(cat, **opts)
        assert resultado['sugeridos'] == 1 and not cat.tags_for_file(fid)
        assert len(cat.con.execute('SELECT * FROM library_analysis_suggestions WHERE file_id=?', (fid,)).fetchall()) == 2


def test_cambio_archivo_durante_inferencia_no_guarda_resultados(tmp_path):
    from visionai.core.library_analysis import analizar
    db = tmp_path / 'test.db'
    foto = tmp_path / 'foto.png'
    foto.write_bytes(b'datos')
    class CambiaArchivo(Clasificador):
        def embed_media(self, path):
            path.write_bytes(b'otros datos')
            return super().embed_media(path)
    with Catalog(db) as cat:
        fid = cat.add_file(foto)
        resultado = analizar(cat, labels=['gato', 'perro'], prompts=['cat', 'dog'],
                            classifier=CambiaArchivo(), face_engine=None,
                            reportar=lambda *a: None, cancelar=lambda: False)
        assert resultado['errores'] == 1
        assert 'cambió' in resultado['detalle_errores'][0]['error']
        assert not cat.tags_for_file(fid)
        assert cat.con.execute('SELECT COUNT(*) FROM library_analysis_state').fetchone()[0] == 0


def test_rechazo_concurrente_no_reusa_referencia_obsoleta(tmp_path):
    from visionai.core.library_analysis import analizar
    from visionai.engines.faces import Face
    db = tmp_path / 'test.db'
    viejo, nuevo = tmp_path / 'viejo.png', tmp_path / 'nuevo.png'
    viejo.write_bytes(b'1')
    nuevo.write_bytes(b'2')
    with Catalog(db) as cat:
        f1, f2 = cat.add_file(viejo), cat.add_file(nuevo)
        persona = cat.create_person('Ana')
        lid = cat.add_face_link(f1, (0, 0, 10, 10), persona, 'accepted')
        cat.store_embedding(f1, f'face:{lid}', [1., 0.])
        class Detector:
            def rostros(self, path):
                with Catalog(db) as otra:
                    otra.set_link_person(lid, None, 'rejected')
                return [Face((0, 0, 10, 10), .9, np.array([1., 0.]))]
        resultado = analizar(cat, labels=[], prompts=[], classifier=None, face_engine=Detector(),
                            reportar=lambda *a: None, cancelar=lambda: False)
        assert resultado['errores'] == 0
        assert cat.links_for_file(f1)[0]['state'] == 'rejected'
        assert cat.links_for_file(f2)[0]['person_id'] != persona


def test_clasificacion_guarda_sugerencias_revisables_no_etiquetas_infudadas(tmp_path):
    p = tmp_path / 'foto.png'
    p.write_bytes(b'datos')
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fid = cat.add_file(p)
        manual = cat.get_or_create_tag('manual', 'manual')
        cat.tag_file(fid, manual)
    api = Api(catalogo=db, salida=tmp_path / 'salida', classifier=Clasificador())
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    resultado = esperar(api)['resultado']
    assert resultado['sugeridos'] == 1 and resultado['etiquetados'] == 0
    with Catalog(db) as cat:
        assert {(r['name'], r['kind']) for r in cat.tags_for_file(fid)} == {('manual', 'manual')}
    sugerencias = api.sugerencias_biblioteca(fid)
    assert sugerencias['ok'] and sugerencias['revisables'] is True
    assert [r['nombre'] for r in sugerencias['sugerencias']] == ['gato', 'perro']
    assert sugerencias['sugerencias'][0]['similitud'] > sugerencias['sugerencias'][1]['similitud']
    assert api.etiquetar([fid], 'gato')['n'] == 1
    assert api.sugerencias_biblioteca(fid)['sugerencias'][0]['aceptada'] is True


def test_sugerencias_de_archivo_modificado_no_se_presentan_como_vigentes(tmp_path):
    p = tmp_path / 'foto.png'
    p.write_bytes(b'antes')
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fid = cat.add_file(p)
    api = Api(catalogo=db, salida=tmp_path / 'salida', classifier=Clasificador())
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    esperar(api)
    p.write_bytes(b'despues y distinto')
    respuesta = api.sugerencias_biblioteca(fid)
    assert respuesta['vigentes'] is False
    assert respuesta['sugerencias'] == []
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    esperar(api)
    assert api.sugerencias_biblioteca(fid)['vigentes'] is True


def test_detector_falla_por_archivo_y_sin_estado_se_reintenta(tmp_path):
    from visionai.engines.faces import Face
    p = tmp_path / 'foto.png'
    p.write_bytes(b'datos')
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fid = cat.add_file(p)
    class Detector:
        def __init__(self):
            self.roto = True
        def rostros(self, path):
            if self.roto:
                raise ValueError('rostro ilegible')
            return [Face((0, 0, 10, 10), .9, np.array([1., 0.]))]
    detector = Detector()
    api = Api(catalogo=db, salida=tmp_path / 'salida', face_engine=detector)
    assert api.analizar_biblioteca(tax='ninguna', rostros=True)['ok']
    resultado = esperar(api)['resultado']
    assert resultado['errores'] == 1 and resultado['detalle_errores'][0]['modalidad'] == 'faces'
    with Catalog(db) as cat:
        assert not cat.links_for_file(fid)
    detector.roto = False
    assert api.analizar_biblioteca(tax='ninguna', rostros=True)['ok']
    assert esperar(api)['resultado']['rostros'] == 1
    with Catalog(db) as cat:
        assert len(cat.links_for_file(fid)) == 1


def test_error_global_de_inferencia_texto_se_expone_en_progreso(tmp_path):
    class Roto(Clasificador):
        def text_embeddings(self, prompts):
            raise RuntimeError('falló modelo')
    api = Api(catalogo=tmp_path / 'test.db', salida=tmp_path / 'salida', classifier=Roto())
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    limite = time.monotonic() + 10
    while api.progreso()['activa'] and time.monotonic() < limite:
        time.sleep(.01)
    estado = api.progreso()
    assert estado['error'] == 'RuntimeError: falló modelo'
    assert estado['resultado'] is None


def test_catalogo_con_pesos_siglip_vacios_no_intenta_descarga(tmp_path, monkeypatch):
    from visionai import config
    pesos = tmp_path / 'pesos'
    pesos.mkdir()
    monkeypatch.setattr(config, 'find_model', lambda name: pesos if name == config.SIGLIP2_ARCH else None)
    api = Api(catalogo=tmp_path / 'test.db', salida=tmp_path / 'salida')
    r = api.analizar_biblioteca('gato,perro', 'personal', False)
    assert r['ok'] is False and r['modelos_faltantes'] == ['SigLIP 2']
    assert not api.ruta_catalogo.exists()


def test_catalogo_con_buffalo_vacio_no_arranca(tmp_path, monkeypatch):
    from visionai import config
    pesos = tmp_path / 'buffalo_l'
    pesos.mkdir()
    monkeypatch.setattr(config, 'find_model', lambda name: pesos if name == config.BUFFALO_L else None)
    api = Api(catalogo=tmp_path / 'test.db', salida=tmp_path / 'salida')
    r = api.analizar_biblioteca(tax='ninguna', rostros=True)
    assert r['ok'] is False and r['modelos_faltantes'] == ['buffalo_l']
    assert not api.ruta_catalogo.exists()


def test_agrupacion_cancelada_se_reanuda_sin_duplicar_personas(tmp_path):
    from visionai.core.library_analysis import agrupar_pendientes
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fids = [cat.add_file(tmp_path / f'{i}.png') for i in range(2)]
        for fid in fids:
            lid = cat.add_face_link(fid, (0, 0, 10, 10))
            cat.store_embedding(fid, f'face:{lid}', [1., 0.])
        progreso = []
        def reportar(hecho, total, mensaje):
            progreso.append(hecho)
        stats = agrupar_pendientes(cat, reportar, lambda: progreso and progreso[-1] == 1)
        assert stats['cancelado'] and stats['agrupados'] == 1
        stats = agrupar_pendientes(cat, reportar, lambda: False)
        assert stats['agrupados'] == 1
        assert len(cat.list_persons()) == 1
        assert cat.links_for_file(fids[0])[0]['person_id'] == cat.links_for_file(fids[1])[0]['person_id']


def test_sugerencias_inexistentes_y_purga(tmp_path):
    db = tmp_path / 'test.db'
    p = tmp_path / 'foto.png'
    p.write_bytes(b'datos')
    with Catalog(db) as cat:
        fid = cat.add_file(p)
    api = Api(catalogo=db, salida=tmp_path / 'salida', classifier=Clasificador())
    assert api.sugerencias_biblioteca(fid) == {'ok': True, 'revisables': True, 'vigentes': False, 'sugerencias': []}
    assert api.sugerencias_biblioteca(999)['ok'] is False
    assert api.analizar_biblioteca('gato,perro', 'personal', False)['ok']
    esperar(api)
    with Catalog(db) as cat:
        cat.trash_file(fid)
        assert cat.purge_trashed() == [fid]
        assert cat.con.execute('SELECT COUNT(*) FROM library_analysis_suggestions').fetchone()[0] == 0
        assert cat.con.execute('SELECT COUNT(*) FROM library_analysis_state').fetchone()[0] == 0


def test_rostro_ambiguo_no_fusiona_personas_existentes(tmp_path):
    from visionai.core.library_analysis import agrupar_pendientes
    db = tmp_path / 'test.db'
    with Catalog(db) as cat:
        fids = [cat.add_file(tmp_path / f'{i}.png') for i in range(3)]
        a, b = cat.create_person('Ana'), cat.create_person('Beto')
        for fid, pid in zip(fids, (a, b, None)):
            lid = cat.add_face_link(fid, (0, 0, 10, 10), pid, 'auto')
            cat.store_embedding(fid, f'face:{lid}', [1., 0.])
        r = agrupar_pendientes(cat, lambda *args: None, lambda: False)
        assert r['agrupados'] == 1 and r['personas_creadas'] == 1
        assert cat.links_for_file(fids[2])[0]['person_id'] not in (a, b)
        assert cat.links_for_file(fids[0])[0]['person_id'] == a
        assert cat.links_for_file(fids[1])[0]['person_id'] == b
