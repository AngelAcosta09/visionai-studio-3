"""Regresión de indexado concurrente; todo se crea en tmp_path."""
from contextlib import contextmanager
from pathlib import Path
import threading

from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.organize import Pipeline


def test_concurrent_indexing_persists_every_file_under_snapshot_contention(tmp_path):
    root = tmp_path / 'photos'
    root.mkdir()
    for name in ('a.png', 'b.png'):
        Image.new('RGB', (12, 12), 'red').save(root / name)
    first_read = threading.Event()
    second_committed = threading.Event()

    class RacingCatalog(Catalog):
        def add_file(self, ruta, **kwargs):
            name = Path(ruta).name
            self._test_name = name
            # Materializa el snapshot antes de escribir, igual que add_file.
            self.con.execute('SELECT COUNT(*) FROM files').fetchone()
            if name == 'a.png':
                first_read.set()
                # Sin reserva de escritura, b confirma y vuelve obsoleto el snapshot.
                second_committed.wait(1)
            return super().add_file(ruta, **kwargs)

        @contextmanager
        def transaccion_indexado(self):
            with super().transaccion_indexado():
                yield
            if getattr(self, '_test_name', None) == 'b.png':
                second_committed.set()

    class Classifier:
        def embed_media(self, path):
            if Path(path).name == 'b.png':
                assert first_read.wait(5)
            return [1.0, 0.0]

    class NoFaces:
        def rostros(self, path):
            return []

    with RacingCatalog(tmp_path / 'catalog.db') as cat:
        manifest = Pipeline(cat, classifier=Classifier(), face_engine=NoFaces()).run(root, workers=2)
        assert manifest['cancelado'] is False
        assert manifest['total'] == 2
        assert manifest['errors'] == 0, manifest['files']
        assert {Path(row['path']).name for row in cat.list_files()} == {'a.png', 'b.png'}
        assert all(cat.get_analysis(item['file_id']) is not None for item in manifest['files'])
