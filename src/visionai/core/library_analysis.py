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
    # Centroides por persona (evita el encadenamiento / efecto bola de nieve
    # que metía desconocidos dentro de personas grandes en single-linkage).
    sums: dict[int, np.ndarray] = field(default_factory=dict)
    counts: dict[int, int] = field(default_factory=dict)
    named: dict[int, bool] = field(default_factory=dict)
    sources: dict[int, list] = field(default_factory=dict)
    vectors: dict[int, list[np.ndarray]] = field(default_factory=dict)
    dirty: bool = True
    pids_arr: np.ndarray | None = None
    centroids: np.ndarray | None = None
    counts_arr: np.ndarray | None = None


class _FaceReferences:
    """Referencias por centroide de persona; invalida ante escrituras ajenas."""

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
            for row in self.cat.con.execute("""SELECT fl.person_id, p.name AS person_name, e.blob,
                f.id AS file_id, f.path, s.mtime_ns, s.size FROM face_links fl
                JOIN persons p ON p.id=fl.person_id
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
                    self.add(int(row['person_id']), emb, source, named=(row['person_name'] is not None))
                except (TypeError, ValueError):
                    continue
        self.version = version
        self.changes = self.cat.con.total_changes

    def add(self, pid, emb, source=None, *, named: bool = False):
        pid = int(pid)
        dimension = len(emb)
        group = self.groups.get(dimension)
        if group is None:
            group = _FaceGroup()
            self.groups[dimension] = group
        if pid in group.sums:
            group.sums[pid] = group.sums[pid] + emb
            group.counts[pid] += 1
            if named:
                group.named[pid] = True
        else:
            group.sums[pid] = emb.astype(np.float32, copy=True)
            group.counts[pid] = 1
            group.named[pid] = bool(named)
            group.sources[pid] = []
            group.vectors[pid] = []
        # Guardar hasta 3 fuentes/vectores recientes para verificación de vigencia en disco
        if len(group.sources[pid]) < 3:
            group.sources[pid].append(source)
            group.vectors[pid].append(emb)
        group.dirty = True

    def _asegurar_centroides(self, group: _FaceGroup) -> None:
        if not group.dirty:
            return
        if not group.sums:
            group.pids_arr = np.empty(0, dtype=np.int64)
            group.centroids = np.empty((0, 0), dtype=np.float32)
            group.counts_arr = np.empty(0, dtype=np.int64)
            group.dirty = False
            return
        pids = list(group.sums.keys())
        mat = np.stack([group.sums[p] for p in pids]).astype(np.float32, copy=False)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms = np.where(norms > 1e-8, norms, 1.0)
        group.centroids = mat / norms
        group.pids_arr = np.asarray(pids, dtype=np.int64)
        group.counts_arr = np.asarray([group.counts[p] for p in pids], dtype=np.int64)
        group.dirty = False

    def match(self, emb, threshold, *, excluir_pids: set[int] | None = None):
        group = self.groups.get(len(emb))
        if group is None or not group.sums:
            return None
        self._asegurar_centroides(group)
        if group.centroids is None or len(group.pids_arr) == 0:
            return None
        scores = group.centroids @ emb
        checked = {}

        def _persona_vigente(pid: int) -> bool:
            srcs = group.sources.get(pid) or []
            if not srcs:
                return True
            for source in srcs:
                if source is None:
                    return True
                if source not in checked:
                    try:
                        st = Path(source[1]).stat()
                        checked[source] = (st.st_mtime_ns, st.st_size) == (source[2], source[3])
                    except OSError:
                        checked[source] = False
                if checked[source]:
                    return True
            return False

        order = np.argsort(-scores, kind='stable')
        winner = None
        winner_idx = -1
        best = -1.0
        for idx in order:
            sim = float(scores[idx])
            if sim < threshold:
                return None
            pid = int(group.pids_arr[idx])
            if excluir_pids and pid in excluir_pids:
                continue
            # Personas consolidadas (>= 3 rostros) exigen similitud más estricta
            # contra su centroide para impedir el efecto bola de nieve.
            cnt = int(group.counts_arr[idx])
            umbral_ef = max(float(threshold), 0.45) if cnt >= 3 else float(threshold)
            if sim < umbral_ef:
                continue
            if _persona_vigente(pid):
                winner = pid
                winner_idx = int(idx)
                best = sim
                break
        if winner is None:
            return None
        # Comprobar ambigüedad frente a rivales cercanos (< 0.05):
        # - Si cualquiera de los dos tiene nombre humano, respetar siempre la ambigüedad.
        # - Solo cuando AMBOS son anónimos con centroides casi idénticos (>= 0.55)
        #   se elige al ganador para cortar la fragmentación en espiral.
        rivals = np.flatnonzero((group.pids_arr != winner) &
                                ((best - scores.astype(np.float64)) < .05))
        if len(rivals):
            w_cent = group.centroids[winner_idx]
            w_named = bool(group.named.get(winner))
            for r_idx in rivals:
                r_pid = int(group.pids_arr[r_idx])
                if excluir_pids and r_pid in excluir_pids:
                    continue
                ambos_anonimos = (not w_named) and (not bool(group.named.get(r_pid)))
                if ambos_anonimos and float(w_cent @ group.centroids[r_idx]) >= 0.55:
                    continue
                if _persona_vigente(r_pid):
                    return None
        return winner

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
                            pids_en_foto: set[int] = set()
                            for t_ms, box, emb in detected:
                                # Ambigüedad entre identidades: no fusionar automáticamente.
                                pid = references.match(emb, umbral, excluir_pids=pids_en_foto if t_ms < 0 else None)
                                if pid is None:
                                    pid = cat.con.execute('INSERT INTO persons(name,created_at) VALUES(NULL,?)', (time.time(),)).lastrowid
                                if t_ms < 0:
                                    pids_en_foto.add(int(pid))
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
    if not ids:
        # E05/E07: sin vínculos pendientes NO se emite ningún evento (el reportar(0, 0) de antes
        # pintaba un «4 %» falso); la UI tiene su propio aviso para este caso.
        stats['duracion_s'] = round(time.monotonic() - start, 3)
        return stats
    reportar(0, max(len(ids), 1), 'Preparando agrupación de rostros…')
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


def detectar_y_agrupar_rostros(cat, face_engine, reportar, cancelar,
                               *, incluir_videos: bool = False):
    """Detecta rostros en fotos activas y los agrupa en personas en una sola pasada.

    Optimizado para catálogos grandes:
    - Prioriza fotos donde `analyses.n_faces > 0` (ya sabemos que contienen rostros)
      y fotos sin analizar todavía (`analyses.file_id IS NULL`), omitiendo archivos
      que ya tienen `library_analysis_state(kind='faces')` vigente.
    - Precarga/decodifica imágenes en paralelo (ThreadPoolExecutor) para alimentar
      el motor facial sin esperas de disco.
    - Crea/asocia personas en vivo conforme detecta, así incluso si el usuario
      cancela a mitad de camino ya aparecen las personas encontradas.
    - Al finalizar agrupa cualquier rostro pendiente (`person_id IS NULL`).
    """
    start = time.monotonic()
    cfg = config.load_config()
    umbral = cfg.similitud_facal
    cat.con.execute('''CREATE TABLE IF NOT EXISTS library_analysis_state (
        file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        kind TEXT NOT NULL, signature TEXT NOT NULL, mtime_ns INTEGER NOT NULL,
        size INTEGER NOT NULL, PRIMARY KEY(file_id, kind))''')
    cat.con.commit()

    # Seleccionar candidatos pendientes priorizando:
    #   0) fotos con analyses.n_faces > 0 sin estado facial vigente
    #   1) fotos sin analizar (añadidas sin análisis)
    #   2) (si incluir_videos) vídeos sin estado facial vigente
    filtro_tipo = "" if incluir_videos else "AND f.is_video = 0"
    candidatos = cat.con.execute(
        f"""SELECT f.id, f.path, f.is_video,
                   CASE
                     WHEN a.n_faces > 0 THEN 0
                     WHEN a.file_id IS NULL THEN 1
                     ELSE 2
                   END AS prio
            FROM files f
            LEFT JOIN analyses a ON a.file_id = f.id
            LEFT JOIN library_analysis_state s
              ON s.file_id = f.id AND s.kind = 'faces' AND s.signature = 'buffalo_l-v2'
            WHERE f.in_trash = 0 {filtro_tipo}
              AND s.file_id IS NULL
              AND (a.file_id IS NULL OR a.n_faces > 0 OR f.is_video = 1)
            ORDER BY prio ASC, f.mtime DESC"""
    ).fetchall()

    # Si no hay candidatos priorizados pero tampoco hay ningún estado facial aún
    # (p. ej. todas las fotos se analizaron antes con un stub sin buffalo_l),
    # incluir las fotos restantes sin estado facial.
    if not candidatos:
        candidatos = cat.con.execute(
            f"""SELECT f.id, f.path, f.is_video, 2 AS prio
                FROM files f
                LEFT JOIN library_analysis_state s
                  ON s.file_id = f.id AND s.kind = 'faces' AND s.signature = 'buffalo_l-v2'
                WHERE f.in_trash = 0 {filtro_tipo} AND s.file_id IS NULL
                ORDER BY f.mtime DESC"""
        ).fetchall()

    total = len(candidatos)
    stats = {
        'total': total,
        'procesados': 0,
        'rostros': 0,
        'personas_creadas': 0,
        'agrupados': 0,
        'errores': 0,
        'detalle_errores': [],
        'cancelado': False,
    }
    references = _FaceReferences(cat)
    historial = _HistorialFacial(cat)
    fn_rostros_img = getattr(face_engine, 'rostros_img', None)
    fn_rostros_video = getattr(face_engine, 'rostros_video', None)
    from ..engines.faces import load_image_oriented as _load_img

    total_seguro = max(total, 1)            # E05: denominador seguro para toda la tarea
    reservado = max(1, total_seguro // 10)  # el último ~10 % queda reservado a la agrupación…
    det_span = total_seguro - reservado     # …y la detección ocupa [0 .. det_span]
    reportar(0, total_seguro, f"Buscando rostros en {total} archivo(s)…")
    workers = max(2, min(6, (os.cpu_count() or 4) // 2))
    lote_sz = 24

    def _cargar(row):
        fid = int(row['id'])
        p = Path(row['path'])
        is_vid = bool(row['is_video'])
        try:
            st = p.stat()
        except OSError as exc:
            return (fid, p, is_vid, None, None, exc)
        if is_vid or not callable(fn_rostros_img):
            return (fid, p, is_vid, st, None, None)
        try:
            img = _load_img(p)
            return (fid, p, is_vid, st, img, None)
        except Exception as exc:
            return (fid, p, is_vid, st, None, exc)

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='face-io') as pool:
        for i0 in range(0, total, lote_sz):
            if cancelar():
                stats['cancelado'] = True
                break
            sub = candidatos[i0:i0 + lote_sz]
            cargados = list(pool.map(_cargar, sub))
            for fid, path, is_vid, st, img, err in cargados:
                if cancelar():
                    stats['cancelado'] = True
                    break
                if err is not None or st is None:
                    stats['errores'] += 1
                    if len(stats['detalle_errores']) < 20:
                        stats['detalle_errores'].append({'id': fid, 'error': str(err or 'archivo no disponible')})
                    stats['procesados'] += 1
                    continue
                links = [tuple(r) for r in cat.con.execute(
                    'SELECT id, bbox, time_ms, person_id, state FROM face_links WHERE file_id=? ORDER BY id',
                    (fid,))]
                if links and (any(link[4] != 'auto' for link in links) or historial.tiene(fid, links)):
                    stats['procesados'] += 1
                    continue
                try:
                    detected = []
                    if is_vid:
                        if callable(fn_rostros_video):
                            for t_ms, box, emb in fn_rostros_video(
                                    path, umbral_dedup=max(umbral, 0.50),
                                    conf_min=cfg.rostro_confianza, lado_min=cfg.rostro_min_px):
                                box = tuple(int(v) for v in box)
                                if len(box) == 4 and box[2] > box[0] and box[3] > box[1]:
                                    detected.append((int(t_ms), box, _unit(emb)))
                    else:
                        rs = fn_rostros_img(img) if (img is not None and callable(fn_rostros_img)) else face_engine.rostros(path)
                        for face in rs:
                            box = tuple(int(v) for v in face.bbox)
                            if len(box) != 4 or box[2] <= box[0] or box[3] <= box[1]:
                                continue
                            if not any(_overlap(box, b) >= 0.7 for _t, b, _e in detected):
                                detected.append((-1, box, _unit(face.embedding)))
                    if cancelar():
                        stats['cancelado'] = True
                        break
                    now = time.time()
                    creadas_aqui = 0
                    with cat.transaccion_indexado():
                        if links:
                            cat.con.execute(
                                "DELETE FROM embeddings WHERE file_id=? AND kind IN "
                                "(SELECT 'face:' || id FROM face_links WHERE file_id=?)", (fid, fid))
                            cat.con.execute("DELETE FROM face_links WHERE file_id=?", (fid,))
                        references.prepare()
                        pids_en_foto: set[int] = set()
                        for t_ms, box, emb in detected:
                            pid = references.match(emb, umbral, excluir_pids=pids_en_foto if t_ms < 0 else None)
                            if pid is None:
                                pid = cat.con.execute(
                                    'INSERT INTO persons(name,created_at) VALUES(NULL,?)', (now,)
                                ).lastrowid
                                creadas_aqui += 1
                            if t_ms < 0:
                                pids_en_foto.add(int(pid))
                            lid = cat.con.execute(
                                "INSERT INTO face_links(file_id,bbox,time_ms,person_id,state,created_at) "
                                "VALUES(?,?,?,?,'auto',?)",
                                (fid, json.dumps(list(box)), int(t_ms), pid, now),
                            ).lastrowid
                            cat.con.execute(
                                'INSERT OR REPLACE INTO embeddings(file_id,kind,blob) VALUES(?,?,?)',
                                (fid, f'face:{lid}', emb.astype(np.float32).tobytes()),
                            )
                            references.add(pid, emb, (fid, str(path), st.st_mtime_ns, st.st_size))
                            stats['rostros'] += 1
                            stats['agrupados'] += 1
                        cat.con.execute(
                            'INSERT OR REPLACE INTO library_analysis_state VALUES(?,?,?,?,?)',
                            (fid, 'faces', 'buffalo_l-v2', st.st_mtime_ns, st.st_size),
                        )
                    if references.version is not None:
                        references.committed()
                    historial.committed()
                    stats['personas_creadas'] += creadas_aqui
                except Exception as exc:
                    references.version = None
                    stats['errores'] += 1
                    if len(stats['detalle_errores']) < 20:
                        stats['detalle_errores'].append({'id': fid, 'error': f'{type(exc).__name__}: {exc}'})
                stats['procesados'] += 1
                if stats['procesados'] % 5 == 0 or stats['procesados'] == total:
                    reportar(
                        int(stats['procesados'] * det_span / total_seguro), total_seguro,
                        f"{stats['procesados']} de {total} · {stats['rostros']} rostro(s) · {stats['personas_creadas']} persona(s)",
                    )

    if not stats['cancelado']:
        # Agrupar también cualquier vínculo previo con person_id IS NULL
        # E05: la agrupación ya NO reutiliza la escala de detección (reiniciaba la barra a 0 en
        # medio del tarea): se reserva el último tramo (~10 %) para ella y el cierre llega al 100 %.
        base_ros = max(0, total_seguro - reservado)
        span_ros = max(total_seguro - base_ros, 1)

        def _rep_agrupar(h, t, m=''):
            try:
                frac = min(max(float(int(h)) / max(int(t), 1), 0.0), 1.0)
            except (TypeError, ValueError):
                frac = 0.0
            reportar(base_ros + int(span_ros * frac), total_seguro, m or 'Agrupando rostros…')

        pend = agrupar_pendientes(cat, _rep_agrupar, cancelar)
        stats['agrupados'] += int(pend.get('agrupados') or 0)
        stats['personas_creadas'] += int(pend.get('personas_creadas') or 0)
        if not (stats['cancelado'] or pend.get('cancelado')):
            reportar(total_seguro, total_seguro, 'Detección y agrupación de rostros completadas')
    stats['duracion_s'] = round(time.monotonic() - start, 3)
    return stats


def reorganizar_rostros(cat, reportar, cancelar, *, umbral_outlier: float = 0.36,
                        umbral_fusion: float = 0.52) -> dict:
    """Limpia y consolida agrupaciones faciales existentes sin re-ejecutar buffalo_l.

    Respeta al 100 % todas las decisiones humanas (`state='accepted'` / `'rejected'`)
    y los nombres asignados por el usuario:
      1) Expulsa intrusos (`state='auto'`) metidos por encadenamiento en personas
         con >= 4 rostros cuya similitud con el centroide de su persona sea < umbral_outlier.
      2) Fusiona personas anónimas duplicadas cuyos centroides tengan similitud >= umbral_fusion.
      3) Reagrupa los rostros sueltos usando el nuevo algoritmo por centroides sin drift.
    """
    start = time.monotonic()
    stats = {
        'expulsados': 0,
        'fusionadas': 0,
        'agrupados': 0,
        'personas_creadas': 0,
        'cancelado': False,
        'duracion_s': 0.0,
    }
    reportar(0, 3, 'Analizando calidad de agrupaciones faciales…')
    filas = cat.con.execute(
        """SELECT fl.id AS link_id, fl.person_id, fl.state, p.name AS person_name, e.blob
           FROM face_links fl
           JOIN persons p ON p.id = fl.person_id
           JOIN files f ON f.id = fl.file_id
           JOIN embeddings e ON e.file_id = fl.file_id AND e.kind = 'face:' || fl.id
           WHERE f.in_trash = 0 AND fl.person_id IS NOT NULL AND fl.state IN ('auto','accepted')"""
    ).fetchall()
    por_persona: dict[int, list[tuple[int, str, np.ndarray]]] = {}
    nombres: dict[int, str | None] = {}
    for r in filas:
        try:
            emb = _unit(np.frombuffer(r['blob'], dtype=np.float32))
        except (TypeError, ValueError):
            continue
        pid = int(r['person_id'])
        nombres[pid] = r['person_name']
        por_persona.setdefault(pid, []).append((int(r['link_id']), str(r['state']), emb))

    if cancelar():
        stats['cancelado'] = True
        return stats

    # Fase 1: expulsar outliers en personas con >= 4 rostros (solo links 'auto')
    expulsar_ids: list[int] = []
    for pid, items in list(por_persona.items()):
        if len(items) < 4:
            continue
        embs = np.stack([it[2] for it in items])
        # Centroide robusto (media inicial; si hay aceptados humanos, ponderar 2×)
        pesos = np.asarray([2.0 if it[1] == 'accepted' else 1.0 for it in items], dtype=np.float32)[:, None]
        cent = (embs * pesos).sum(axis=0)
        nrm = float(np.linalg.norm(cent))
        if nrm <= 1e-8:
            continue
        cent = cent / nrm
        sims = embs @ cent
        restantes = []
        for idx_i, it in enumerate(items):
            if it[1] == 'auto' and float(sims[idx_i]) < umbral_outlier:
                expulsar_ids.append(it[0])
            else:
                restantes.append(it)
        if restantes:
            por_persona[pid] = restantes
        else:
            por_persona.pop(pid, None)

    if expulsar_ids:
        with cat.transaccion_indexado():
            for i0 in range(0, len(expulsar_ids), 400):
                lote = expulsar_ids[i0:i0 + 400]
                ph = ','.join('?' * len(lote))
                cat.con.execute(
                    f"UPDATE face_links SET person_id = NULL WHERE id IN ({ph}) AND state = 'auto'",
                    lote,
                )
        stats['expulsados'] = len(expulsar_ids)

    if cancelar():
        stats['cancelado'] = True
        stats['duracion_s'] = round(time.monotonic() - start, 3)
        return stats

    # Fase 2: fusionar personas anónimas duplicadas con centroides muy similares
    reportar(1, 3, f"Consolidando personas duplicadas ({stats['expulsados']} intruso(s) separados)…")
    # Agrupar por dimensión de embedding
    por_dim: dict[int, list[tuple[int, np.ndarray, int, bool]]] = {}
    for pid, items in por_persona.items():
        if not items:
            continue
        embs = np.stack([it[2] for it in items])
        cent = embs.mean(axis=0)
        nrm = float(np.linalg.norm(cent))
        if nrm <= 1e-8:
            continue
        cent = (cent / nrm).astype(np.float32)
        por_dim.setdefault(len(cent), []).append((pid, cent, len(items), nombres.get(pid) is not None))

    fusiones: list[tuple[int, int]] = []  # (origen_anonimo, destino)
    for dim, lista in por_dim.items():
        if len(lista) < 2:
            continue
        # Ordenar: primero personas con nombre y luego más grandes (son destinos preferentes)
        lista.sort(key=lambda x: (not x[3], -x[2], x[0]))
        mat = np.stack([x[1] for x in lista])
        absorbido = [False] * len(lista)
        for i in range(len(lista)):
            if absorbido[i]:
                continue
            dest_pid = lista[i][0]
            sims = mat[i + 1:] @ mat[i]
            for off in np.flatnonzero(sims >= umbral_fusion):
                j = i + 1 + int(off)
                if absorbido[j]:
                    continue
                orig_pid, _, _, orig_nombrada = lista[j]
                if orig_nombrada:
                    continue  # nunca fusionar automáticamente una persona nombrada por el usuario
                fusiones.append((orig_pid, dest_pid))
                absorbido[j] = True

    if fusiones:
        with cat.transaccion_indexado():
            for orig_pid, dest_pid in fusiones:
                cat.con.execute(
                    "UPDATE face_links SET person_id = ? WHERE person_id = ? AND state = 'auto'",
                    (dest_pid, orig_pid),
                )
        stats['fusionadas'] = len(fusiones)

    if cancelar():
        stats['cancelado'] = True
        stats['duracion_s'] = round(time.monotonic() - start, 3)
        return stats

    # Fase 3: reagrupar rostros sueltos (expulsados + pendientes previos) con el matcher por centroides
    reportar(2, 3, f"Reagrupando rostros sueltos ({stats['fusionadas']} persona(s) fusionadas)…")

    def _rep_agrupar_reorg(h, t, m=''):
        # E05: la escala propia de agrupar_pendientes se proyecta al último tercio (2/3 → 3/3)
        # en vez de reiniciar la barra a 0 dentro de la fase.
        try:
            frac = min(max(float(int(h)) / max(int(t), 1), 0.0), 1.0)
        except (TypeError, ValueError):
            frac = 0.0
        reportar(2 + int(frac), 3, m or 'Reagrupando rostros…')

    pend = agrupar_pendientes(cat, _rep_agrupar_reorg, cancelar)
    stats['agrupados'] = int(pend.get('agrupados') or 0)
    stats['personas_creadas'] = int(pend.get('personas_creadas') or 0)
    stats['cancelado'] = bool(pend.get('cancelado'))
    if not stats['cancelado']:
        reportar(3, 3, 'Reorganización completa')  # E05: el último evento llega al 100 % de verdad
    stats['duracion_s'] = round(time.monotonic() - start, 3)
    return stats
