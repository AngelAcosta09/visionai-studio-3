"""Synthetic regression tests; never use the installed catalog or model weights."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline


class NoFaces:
    def rostros(self, path):
        return []


def test_cancel_stops_submitting_and_drains_running_index_workers(tmp_path, monkeypatch):
    root = tmp_path / 'photos'
    root.mkdir()
    for i in range(40):
        Image.new('RGB', (12, 12), 'red').save(root / f'{i:02}.png')
    submitted = []
    second_started = threading.Event()
    cancel_reported = threading.Event()
    closing_workers = threading.Event()
    release = threading.Event()
    returned = threading.Event()
    output = []

    class TrackingExecutor(ThreadPoolExecutor):
        def submit(self, fn, *args, **kwargs):
            submitted.append(args)
            return super().submit(fn, *args, **kwargs)

        def shutdown(self, wait=True, *, cancel_futures=False):
            closing_workers.set()
            return super().shutdown(wait, cancel_futures=cancel_futures)

    class Classifier:
        def embed_media(self, path):
            if Path(path).name == '00.png':
                assert second_started.wait(5)
            else:
                second_started.set()
                assert release.wait(5)
            return [1.0, 0.0]

    monkeypatch.setattr('visionai.engines.work_queue.ThreadPoolExecutor', TrackingExecutor)
    manifest_path = tmp_path / 'manifest.json'
    manifest_path.write_text('previous', encoding='utf-8')

    def run():
        with Catalog(tmp_path / 'scratch.db') as cat:
            def progress(done, total):
                cancel_reported.set()
                return False

            pipe = Pipeline(cat, classifier=Classifier(), face_engine=NoFaces())
            output.append(pipe.run(root, on_progress=progress, workers=2,
                                   manifest_path=manifest_path))
        returned.set()

    job = threading.Thread(target=run)
    job.start()
    try:
        assert cancel_reported.wait(5)
        assert closing_workers.wait(5)
        assert not returned.wait(0.1), 'returned while inference was still active'
        assert len(submitted) == 2, 'submitted more than one job per worker'
    finally:
        release.set()
        job.join(5)
    assert output[0]['cancelado'] is True
    assert manifest_path.read_text(encoding='utf-8') == 'previous'
    with Catalog(tmp_path / 'scratch.db') as cat:
        assert [Path(r['path']).name for r in cat.list_files()] == ['00.png']


def test_index_uses_one_short_transaction_for_multiple_files(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    path_db = tmp_path / 'scratch.db'
    for i in range(3):
        Image.new('RGB', (12, 12), 'red').save(root / f'{i}.png')
    writer_available = []

    class Classifier:
        def embed_media(self, path):
            import sqlite3

            with sqlite3.connect(path_db, timeout=0) as other:
                other.execute('BEGIN IMMEDIATE')
                writer_available.append(path)
            return [1.0, 0.0]

    with Catalog(path_db) as cat:
        statements = []
        cat.con.set_trace_callback(statements.append)
        pipe = Pipeline(cat, classifier=Classifier(), face_engine=NoFaces())
        manifest = pipe.run(root, workers=1)
        for item in manifest['files']:
            assert cat.get_analysis(item['file_id'])['hash'] == item['hash']
            assert list(cat.get_embedding(item['file_id'], 'clip')) == [1, 0]
        commits_before_dedup = statements[:next(i for i, sql in enumerate(statements)
                                                if 'FROM dup_keeps' in sql)]
    assert len(writer_available) == 3
    assert commits_before_dedup.count('COMMIT') == 1


def test_index_batch_rolls_back_without_partial_rows(tmp_path, monkeypatch):
    root = tmp_path / 'photos'
    root.mkdir()
    for i in range(3):
        Image.new('RGB', (12, 12), 'red').save(root / f'{i}.png')

    class Classifier:
        def embed_media(self, path):
            return [1.0, 0.0]

    with Catalog(tmp_path / 'scratch.db') as cat:
        original = cat.store_analysis
        calls = []

        def fail_second(file_id, **kwargs):
            calls.append(file_id)
            if len(calls) == 2:
                raise RuntimeError('simulated database failure')
            return original(file_id, **kwargs)

        monkeypatch.setattr(cat, 'store_analysis', fail_second)
        import pytest
        with pytest.raises(RuntimeError, match='simulated database failure'):
            Pipeline(cat, classifier=Classifier(), face_engine=NoFaces()).run(root, workers=1)
        assert len(calls) == 2
        assert cat.list_files() == []
        assert cat.con.execute('SELECT COUNT(*) FROM embeddings').fetchone()[0] == 0
        assert cat.con.execute('SELECT COUNT(*) FROM analyses').fetchone()[0] == 0
        assert not cat.con.in_transaction


def test_close_requests_cancellation_of_active_background_work(tmp_path):
    from visionai.gui_web.api import Api

    started = threading.Event()
    cancelled = threading.Event()
    finished = threading.Event()
    api = Api(tmp_path / 'scratch.db', tmp_path / 'internal')

    def work(report, cancel):
        started.set()
        for _ in range(100):
            if cancel():
                cancelled.set()
                break
            threading.Event().wait(0.01)
        finished.set()
        return {'cancelado': cancelled.is_set()}

    assert api._lanzar('test', work)['ok']
    assert started.wait(2)
    assert api.cerrar()['ok']
    assert cancelled.wait(2), 'closing left the background operation running'
    assert finished.wait(2)

