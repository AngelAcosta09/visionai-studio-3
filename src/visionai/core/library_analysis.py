"""Análisis incremental no destructivo de archivos ya presentes en el catálogo.

No escanea carpetas ni toca originales; añade sugerencias revisables y rostros.
No se presentan similitudes sin calibrar como etiquetas confirmadas.
La caché separada por modalidad no presupone que analyses antiguo se ejecutó
con modelos disponibles. Cada archivo se confirma en una transacción corta.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .. import config


def _array(value):
    if hasattr(value, 'detach'):
        value = value.detach().cpu().numpy()
    return np.asarray(value, dtype=np.float32)


def _unit(value):
    v = _array(value).reshape(-1)
    n = float(np.linalg.norm(v))
    if not n or not np.isfinite(n):
        raise ValueError('embedding vacío o no finito')
    return v / n


def _overlap(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    intersection = max(0, x2-x1) * max(0, y2-y1)
    area_a = max(0, a[2]-a[0]) * max(0, a[3]-a[1])
    area_b = max(0, b[2]-b[0]) * max(0, b[3]-b[1])
    return intersection / max(1, area_a + area_b - intersection)


class _HistorialFacial:
    """Historial de decisiones faciales precargado por ejecución (Fase 1).

    Lee una sola vez los `file_id` con correcciones y los `link_id` de
    `payload.cambios` (en vez de re-escanear `corrections` por cada archivo).
    Se invalida con `PRAGMA data_version` + `total_changes`, igual que
    `_FaceReferences`: `committed()` resincroniza las escrituras propias.
    """

    def __init__(self, cat):
        self.cat = cat
        self.version = None
        self.changes = None
        self.file_ids: set = set()
        self.link_ids: set = set()
        self.corrupto = False

    def prepare(self):
        version = self.cat.con.execute('PRAGMA data_version').fetchone()[0]
        if self.version != version or self.changes != self.cat.con.total_changes:
            self.file_ids = set()
            self.link_ids = set()
            self.corrupto = False
            for row in self.cat.con.execute(
                    "SELECT file_id, payload FROM corrections "
                    "WHERE kind IN ('face_assign','face_reject')"):
                if row['file_id'] is not None:
                    self.file_ids.add(int(row['file_id']))
                try:
                    payload = json.loads(row['payload'] or '{}')
                    for item in payload.get('cambios', []):
                        link_id = item.get('link_id')
                        if link_id is not None:
                            self.link_ids.add(link_id)
                except (ValueError, TypeError, AttributeError):
                    # Historial ilegible: no arriesgar la posibilidad de deshacer.
                    self.corrupto = True
        self.version = version
        self.changes = self.cat.con.total_changes

    def tiene(self, fid, links):
        self.prepare()
        if self.corrupto:
            return True
        ids = {link[0] for link in links}
        return fid in self.file_ids or bool(ids & self.link_ids)

    def committed(self):
        # Resincronizar tras un commit propio: evita reconstruir la caché por
        # nuestras escrituras; una conexión ajena invalida vía data_version.
        self.changes = self.cat.con.total_changes


@dataclass
class _FaceGroup:
    vectors: np.ndarray
    persons: np.ndarray
    count: int = 0
    sources: list = field(default_factory=list)


class _FaceReferences:
    """Referencias normalizadas por ejecución; invalida ante escrituras ajenas."""

    def __init__(self, cat):
        self.cat = cat
        self.version = None
        self.changes = None
        self.groups: dict[int, _FaceGroup] = {}

    def prepare(self):
        version = self.cat.con.execute('PRAGMA data_version').fetchone()[0]
        if self.version != version or self.changes != self.cat.con.total_changes:
            self.groups = {}
            validity = {}
            for row in self.cat.con.execute("""SELECT fl.person_id, e.blob, f.id AS file_id, f.path,
                s.mtime_ns, s.size FROM face_links fl
                JOIN embeddings e ON e.file_id=fl.file_id AND e.kind='face:' || fl.id
                JOIN files f ON f.id=fl.file_id
                LEFT JOIN library_analysis_state s ON s.file_id=f.id AND s.kind='faces'
                WHERE f.in_trash=0 AND fl.person_id IS NOT NULL AND fl.state IN ('auto','accepted')"""):
                try:
                    fid = row['file_id']
                    if fid not in validity:
                        if row['mtime_ns'] is None:
                            validity[fid] = True  # anterior al análisis incremental; procedencia desconocida
                        else:
                            try:
                                st = Path(row['path']).stat()
                                validity[fid] = (st.st_mtime_ns, st.st_size) == (row['mtime_ns'], row['size'])
                            except OSError:
                                validity[fid] = False
                    if not validity[fid]:
                        continue
                    emb = _unit(np.frombuffer(row['blob'], dtype=np.float32))
                    source = None if row['mtime_ns'] is None else (
                        fid, row['path'], row['mtime_ns'], row['size'])
                    self.add(int(row['person_id']), emb, source)
                except (TypeError, ValueError):
                    continue
        self.version = version
        self.changes = self.cat.con.total_changes

    def add(self, pid, emb, source=None):
        dimension = len(emb)
        group = self.groups.get(dimension)
        if group is None:
            group = _FaceGroup(np.empty((16, dimension), dtype=np.float32),
                               np.empty(16, dtype=np.int64))
            self.groups[dimension] = group
        vectors, persons, count = group.vectors, group.persons, group.count
        if count == len(persons):
            vectors = np.concatenate((vectors, np.empty_like(vectors)))
            persons = np.concatenate((persons, np.empty_like(persons)))
            group.vectors, group.persons = vectors, persons
        vectors[count], persons[count] = emb, pid
        group.count += 1
        group.sources.append(source)

    def match(self, emb, threshold):
        group = self.groups.get(len(emb))
        if group is None:
            return None
        vectors, persons, count, sources = group.vectors, group.persons, group.count, group.sources
        scores = vectors[:count] @ emb
        # Comprobar solo referencias que pueden decidir el resultado.
        checked = {}
        def vigente(i):
            source = sources[int(i)]
            if source is not None:
                if source not in checked:
                    try:
                        st = Path(source[1]).stat()
                        checked[source] = (st.st_mtime_ns, st.st_size) == (source[2], source[3])
                    except OSError:
                        checked[source] = False
                return checked[source]
            return True

        order = np.argsort(-scores, kind='stable')
        for i in order:
            best = float(scores[i])
            if best < threshold:
                return None
            if vigente(i):
                winner = int(persons[i])
                break
        else:
            return None
        # Filtrar en NumPy evita recorrer en Python todas las referencias de
        # la misma persona para cada rostro de una biblioteca grande.
        rivals = np.flatnonzero((persons[:count] != winner) &
                               ((best - scores.astype(np.float64)) < .05))
        return None if any(vigente(i) for i in rivals) else winner

    def committed(self):
        # Mantener la versión tomada dentro de la transacción: si otra conexión
        # escribió entretanto se invalidará en prepare() de la siguiente foto.
        self.changes = self.cat.con.total_changes


def analizar(cat, *, labels, prompts, classifier, face_engine, reportar, cancelar):
    start = time.monotonic()
    stats = {'total': 0, 'procesados': 0, 'etiquetados': 0, 'sugeridos': 0, 'rostros': 0,
             'omitidos': 0, 'errores': 0, 'detalle_errores': [], 'cancelado': False}
    # Esta tabla se añade sin alterar tablas de anotaciones existentes.
    cat.con.execute('''CREATE TABLE IF NOT EXISTS library_analysis_state (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        kind TEXT NOT NULL, signature TEXT NOT NULL, mtime_ns INTEGER NOT NULL,
        size INTEGER NOT NULL, PRIMARY KEY(file_id, kind))''')
    cat.con.commit()
    signature = hashlib.sha256(json.dumps(['sugerencias-v1', labels, prompts], ensure_ascii=False).encode()).hexdigest()
    txt = None
    if classifier is not None:
        txt = _array(classifier.text_embeddings(prompts))
        if txt.ndim != 2 or len(txt) != len(labels):
            raise ValueError('embeddings de texto incompatibles con etiquetas')
        norms = np.linalg.norm(txt, axis=1, keepdims=True)
        if not np.all(np.isfinite(txt)) or np.any(norms == 0):
            raise ValueError('embeddings de texto inválidos')
        txt = txt / norms

    cfg = config.load_config()
    umbral = cfg.similitud_facal
    stats['total'] = int(cat.con.execute('SELECT COUNT(*) FROM files WHERE in_trash=0').fetchone()[0])
    references = _FaceReferences(cat)
    historial = _HistorialFacial(cat)
    reportar(0, stats['total'], 'Preparando análisis de biblioteca…')
    # Keyset pagination evita cargar el catálogo entero y permite escrituras.
    puede_lote_gpu = (
        classifier is not None
        and callable(getattr(classifier, '_encode_images', None))
        and callable(getattr(classifier, 'preprocess', None))
    )
    img_workers = max(4, min(12, (os.cpu_count() or 8) // 2))
    batch_gpu = 32
    last = 0
    while True:
        rows = cat.con.execute('SELECT * FROM files WHERE in_trash=0 AND id>? ORDER BY id LIMIT 128', (last,)).fetchall()
        if not rows:
            break
        # Precarga por lote de estado + stat() e inferencia SigLIP 2 por lotes
        # en GPU (batch=32) cuando el clasificador real lo soporta.
        row_ids = [int(r['id']) for r in rows]
        ph_ids = ','.join('?' * len(row_ids))
        states_chunk: dict[int, dict] = {}
        for sr in cat.con.execute(
                f'SELECT * FROM library_analysis_state WHERE file_id IN ({ph_ids})', row_ids):
            states_chunk.setdefault(int(sr['file_id']), {})[sr['kind']] = sr

        precomputed_emb: dict[int, np.ndarray] = {}
        precomputed_err: dict[int, Exception] = {}
        if puede_lote_gpu:
            from ..engines.classify import load_image as _load_img
            pendientes_tags = []
            for r in rows:
                if r['is_video']:
                    continue
                rfid = int(r['id'])
                rpath = Path(r['path'])
                try:
                    rst = rpath.stat()
                except OSError:
                    continue
                s = states_chunk.get(rfid, {}).get('tags')
                if s and s['signature'] == signature and s['mtime_ns'] == rst.st_mtime_ns and s['size'] == rst.st_size:
                    continue
                pendientes_tags.append((rfid, rpath))
            if len(pendientes_tags) >= 2:
                def _prep(par):
                    pfid, ppath = par
                    try:
                        return (pfid, classifier.preprocess(_load_img(ppath)), None)
                    except Exception as exc:
                        return (pfid, None, exc)
                with ThreadPoolExecutor(max_workers=img_workers, thread_name_prefix='la-img') as pool:
                    for b0 in range(0, len(pendientes_tags), batch_gpu):
                        if cancelar():
                            stats['cancelado'] = True
                            break
                        sub = pendientes_tags[b0:b0 + batch_gpu]
                        cargados = list(pool.map(_prep, sub))
                        if cancelar():
                            stats['cancelado'] = True
                            break
                        ok_fids, ok_tensors = [], []
                        for pfid, tensor, err in cargados:
                            if err is not None:
                                precomputed_err[pfid] = err
                            else:
                                ok_fids.append(pfid)
                                ok_tensors.append(tensor)
                        if ok_tensors:
                            try:
                                embs = classifier._encode_images(ok_tensors)
                                arr = _array(embs)
                                for idx_e, pfid in enumerate(ok_fids):
                                    precomputed_emb[pfid] = _unit(arr[idx_e])
                            except Exception as exc:
                                for pfid in ok_fids:
                                    precomputed_err[pfid] = exc
            if stats['cancelado']:
                break

        for row in rows:
            if cancelar():
                stats['cancelado'] = True
                break
            fid, path = int(row['id']), Path(row['path'])
            last = fid
            try:
                st = path.stat()
            except OSError as exc:
                stats['errores'] += 1
                if len(stats['detalle_errores']) < 20:
                    stats['detalle_errores'].append({'id': fid, 'modalidad': 'archivo', 'error': f'{type(exc).__name__}: {exc}'})
                stats['procesados'] += 1
                reportar(stats['procesados'], stats['total'], f"{stats['procesados']} de {stats['total']} archivos")
                continue
            states = states_chunk.get(fid, {})
            def vigente(kind, sig):
                s = states.get(kind)
                return bool(s and s['signature'] == sig and s['mtime_ns'] == st.st_mtime_ns and s['size'] == st.st_size)
            any_work = False
            for kind in ('tags', 'faces'):
                if cancelar():
                    stats['cancelado'] = True
                    break
                if kind == 'tags':
                    if classifier is None or vigente(kind, signature):
                        continue
                    sig = signature
                else:
                    if face_engine is None or vigente(kind, 'buffalo_l-v2'):
                        continue
                    links = [tuple(r) for r in cat.con.execute(
                        'SELECT id, bbox, time_ms, person_id, state FROM face_links WHERE file_id=? ORDER BY id', (fid,))]
                    # Sin metadatos de origen no es seguro atribuir vínculos históricos a esta ejecución.
                    if links and not states.get('faces'):
                        continue
                    if links and (any(link[4] != 'auto' for link in links) or historial.tiene(fid, links)):
                        stats['errores'] += 1
                        if len(stats['detalle_errores']) < 20:
                            stats['detalle_errores'].append({'id': fid, 'modalidad': 'faces', 'error':
                                'archivo modificado con decisiones faciales humanas; requiere revisión'})
                        continue
                    # v2: umbral de confianza FAC-7 + soporte de vídeo (time_ms)
                    sig = 'buffalo_l-v2'
                try:
                    if kind == 'tags':
                        if fid in precomputed_err:
                            raise precomputed_err[fid]
                        if fid in precomputed_emb:
                            emb = precomputed_emb[fid]
                        else:
                            emb = _unit(classifier.embed_media(path))
                        if txt.shape[1] != len(emb):
                            raise ValueError('dimensión de imagen y texto incompatible')
                        scores = txt @ emb
                        indices = np.argsort(-scores, kind='stable')[:min(3, len(labels))]
                        suggestions = []
                        seen = set()
                        for i in indices:
                            name = labels[int(i)]
                            if name not in seen:
                                suggestions.append((name, float(scores[int(i)])))
                                seen.add(name)
                    else:
                        detected = []
                        if row['is_video']:
                            # FAC-7: muestreo temporal + dedup entre fotogramas
                            rostros_video = getattr(face_engine, 'rostros_video', None)
                            if rostros_video is None:
                                continue  # motor sin soporte de vídeo: se omite la modalidad
                            for t_ms, box, emb in rostros_video(
                                    path, umbral_dedup=max(umbral, 0.50),
                                    conf_min=cfg.rostro_confianza, lado_min=cfg.rostro_min_px):
                                box = tuple(int(v) for v in box)
                                if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                                    raise ValueError('caja facial inválida')
                                detected.append((int(t_ms), box, _unit(emb)))
                        else:
                            # El motor ya aplica el filtro FAC-7 (confianza y
                            # tamaño mínimo); aquí solo se valida la caja y se
                            # deduplican detecciones que se solapan (misma cara).
                            for face in face_engine.rostros(path):
                                box = tuple(int(v) for v in face.bbox)
                                if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                                    raise ValueError('caja facial inválida')
                                if not any(_overlap(box, b) >= .7 for _t, b, _e in detected):
                                    detected.append((-1, box, _unit(face.embedding)))
                    # No publicar resultados si se pidió cancelar durante inferencia.
                    if cancelar():
                        stats['cancelado'] = True
                        break
                    # Detectar cambios concurrentes o alteraciones del original.
                    after = path.stat()
                    if (st.st_mtime_ns, st.st_size) != (after.st_mtime_ns, after.st_size):
                        raise RuntimeError('archivo cambió durante el análisis')
                    count_faces = 0
                    if kind == 'tags' and references.changes != cat.con.total_changes:
                        references.version = None
                    with cat.transaccion_indexado():
                        if not cat.con.execute('SELECT 1 FROM files WHERE id=? AND in_trash=0 AND path=?', (fid, str(path))).fetchone():
                            raise RuntimeError('archivo retirado del catálogo durante el análisis')
                        if kind == 'tags':
                            cat.con.execute('DELETE FROM library_analysis_suggestions WHERE file_id=?', (fid,))
                            cat.con.executemany('INSERT INTO library_analysis_suggestions(file_id,label,score,rank) VALUES(?,?,?,?)',
                                                [(fid, name, score, rank) for rank, (name, score) in enumerate(suggestions)])
                        else:
                            current = [tuple(r) for r in cat.con.execute(
                                'SELECT id, bbox, time_ms, person_id, state FROM face_links WHERE file_id=? ORDER BY id', (fid,))]
                            if current != links:
                                raise RuntimeError('vínculos faciales cambiaron durante el análisis; reintentar')
                            if current and historial.tiene(fid, current):
                                raise RuntimeError('el historial facial cambió durante el análisis; requiere revisión')
                            if current:
                                cat.con.execute("DELETE FROM embeddings WHERE file_id=? AND kind IN "
                                                "(SELECT 'face:' || id FROM face_links WHERE file_id=?)", (fid, fid))
                                # Liberar UNIQUE(file_id,bbox) sin liberar los IDs
                                # antes de insertar las detecciones sustitutas.
                                cat.con.executemany('UPDATE face_links SET bbox=? WHERE id=?',
                                    [(f'__analisis_temporal__{link[0]}', link[0]) for link in current])
                            references.prepare()
                            for t_ms, box, emb in detected:
                                # Ambigüedad entre identidades: no fusionar automáticamente.
                                pid = references.match(emb, umbral)
                                if pid is None:
                                    pid = cat.con.execute('INSERT INTO persons(name,created_at) VALUES(NULL,?)', (time.time(),)).lastrowid
                                link = cat.con.execute("INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) VALUES(?,?,?,?,'auto',?)", (fid, json.dumps(list(box)), int(t_ms), pid, time.time())).lastrowid
                                cat.con.execute('INSERT INTO embeddings(file_id,kind,blob) VALUES(?,?,?)', (fid, f'face:{link}', emb.astype(np.float32).tobytes()))
                                references.add(pid, emb, (fid, str(path), st.st_mtime_ns, st.st_size))
                                count_faces += 1
                            if current:
                                cat.con.executemany('DELETE FROM face_links WHERE id=?', [(link[0],) for link in current])
                        cat.con.execute('INSERT OR REPLACE INTO library_analysis_state VALUES(?,?,?,?,?)', (fid, kind, sig, st.st_mtime_ns, st.st_size))
                    if references.version is not None:
                        references.committed()
                    historial.committed()
                    any_work = True
                    if kind == 'tags':
                        stats['sugeridos'] += 1
                    else:
                        stats['rostros'] += count_faces
                except Exception as exc:
                    references.version = None
                    stats['errores'] += 1
                    if len(stats['detalle_errores']) < 20:
                        stats['detalle_errores'].append({'id': fid, 'modalidad': kind, 'error': f'{type(exc).__name__}: {exc}'})
            if stats['cancelado']:
                break
            if not any_work:
                stats['omitidos'] += 1
            stats['procesados'] += 1
            reportar(stats['procesados'], stats['total'], f"{stats['procesados']} de {stats['total']} archivos")
        if stats['cancelado']:
            break
    stats['duracion_s'] = round(time.monotonic() - start, 3)
    return stats


def agrupar_pendientes(cat, reportar, cancelar):
    """Agrupa exclusivamente vínculos auto sin asignar; respeta correcciones.

    Cada asignación se confirma independientemente y puede reanudarse. Los
    embeddings ausentes o inválidos quedan pendientes y se notifican.
    """
    start = time.monotonic()
    ids = [r[0] for r in cat.con.execute("""SELECT fl.id FROM face_links fl
        JOIN files f ON f.id=fl.file_id WHERE f.in_trash=0
        AND fl.state='auto' AND fl.person_id IS NULL ORDER BY fl.id""")]
    stats = {'total': len(ids), 'procesados': 0, 'agrupados': 0,
             'personas_creadas': 0, 'errores': 0, 'detalle_errores': [],
             'cancelado': False}
    umbral = config.load_config().similitud_facal
    cat.con.execute('''CREATE TABLE IF NOT EXISTS library_analysis_state (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        kind TEXT NOT NULL, signature TEXT NOT NULL, mtime_ns INTEGER NOT NULL,
        size INTEGER NOT NULL, PRIMARY KEY(file_id, kind))''')
    cat.con.commit()
    references = _FaceReferences(cat)
    reportar(0, len(ids), 'Preparando agrupación de rostros…')
    for lid in ids:
        if cancelar():
            stats['cancelado'] = True
            break
        try:
            with cat.transaccion_indexado():
                row = cat.con.execute("""SELECT fl.file_id, e.blob, f.path, s.mtime_ns, s.size FROM face_links fl
                    JOIN files f ON f.id=fl.file_id
                    LEFT JOIN embeddings e ON e.file_id=fl.file_id AND e.kind='face:' || fl.id
                    LEFT JOIN library_analysis_state s ON s.file_id=fl.file_id AND s.kind='faces'
                    WHERE fl.id=? AND fl.state='auto' AND fl.person_id IS NULL
                    AND f.in_trash=0""", (lid,)).fetchone()
                if row is not None:
                    if row['mtime_ns'] is not None:
                        st = Path(row['path']).stat()
                        if (st.st_mtime_ns, st.st_size) != (row['mtime_ns'], row['size']):
                            raise RuntimeError('archivo cambió desde el análisis facial; reanalizar')
                    emb = _unit(np.frombuffer(row['blob'], dtype=np.float32))
                    references.prepare()
                    pid = references.match(emb, umbral)
                    created = pid is None
                    if created:
                        pid = cat.con.execute('INSERT INTO persons(name,created_at) VALUES(NULL,?)',
                                              (time.time(),)).lastrowid
                    cat.con.execute("UPDATE face_links SET person_id=? WHERE id=?", (pid, lid))
                    source = None if row['mtime_ns'] is None else (
                        row['file_id'], row['path'], row['mtime_ns'], row['size'])
                    references.add(pid, emb, source)
            if row is not None:
                references.committed()
            if row is not None:
                stats['agrupados'] += 1
                stats['personas_creadas'] += int(created)
        except Exception as exc:
            references.version = None
            stats['errores'] += 1
            if len(stats['detalle_errores']) < 20:
                stats['detalle_errores'].append({'link_id': lid, 'error': f'{type(exc).__name__}: {exc}'})
        stats['procesados'] += 1
        reportar(stats['procesados'], stats['total'],
                 f"{stats['procesados']} de {stats['total']} rostros")
    stats['duracion_s'] = round(time.monotonic() - start, 3)
    return stats
