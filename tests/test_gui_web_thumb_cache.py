"""Thumbnail cache tests: every media and cache path is synthetic."""
import base64
import io
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from visionai.gui_web import thumbs


def _image(path, color="red"):
    Image.new("RGB", (44, 32), color).save(path)
    return path


def _jpeg(uri):
    with Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1]))) as image:
        image.load()
        return image.size


def _entries(cache):
    return list(cache.rglob("*.jpg"))


def test_expired_thumbnail_is_regenerated_without_touching_original(tmp_path, monkeypatch):
    source = _image(tmp_path / "source.png")
    original = source.read_bytes()
    modified = source.stat().st_mtime_ns
    cache = tmp_path / "thumbs"
    uri = thumbs.data_uri(source, 1, 123, 32, cache)
    (entry,) = _entries(cache)
    os.utime(entry, (1, 1))
    monkeypatch.setattr(thumbs, "generar_bytes", lambda *a, **k: None)
    assert thumbs.data_uri(source, 1, 123, 32, cache) is None
    assert not entry.exists()
    assert source.read_bytes() == original
    assert source.stat().st_mtime_ns == modified
    assert _jpeg(uri) == (32, 23)


def test_size_limit_evicts_older_owned_entries_only(tmp_path, monkeypatch):
    source = _image(tmp_path / "source.png")
    cache = tmp_path / "thumbs"
    uri = thumbs.data_uri(source, 1, 123, 32, cache)
    (first,) = _entries(cache)
    foreign = _image(first.parent / ("f" * 20 + ".jpg"))
    foreign_data = foreign.read_bytes()
    monkeypatch.setattr(thumbs, "CACHE_MAX_BYTES", first.stat().st_size * 2, raising=False)
    for i in range(2, 5):
        assert thumbs.data_uri(source, i, 123, 32, cache) == uri
    owned = [p for p in _entries(cache) if p != foreign]
    assert 1 <= len(owned) <= 2
    assert not first.exists()
    assert foreign.read_bytes() == foreign_data


def test_linked_cache_ancestor_is_read_only_for_thumbnails(tmp_path):
    source = _image(tmp_path / "source.png")
    media = tmp_path / "media"
    media.mkdir()
    original = _image(media / "picture.jpg")
    data = original.read_bytes()
    link = tmp_path / "link"
    if os.name == "nt":
        import subprocess
        result = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(link), str(media)],
                                capture_output=True)
        if result.returncode:
            pytest.skip(f"Windows junction not available: {result.stderr!r}")
    else:
        link.symlink_to(media, target_is_directory=True)
    try:
        assert _jpeg(thumbs.data_uri(source, 1, 123, 32, link / "cache")) == (32, 23)
        assert list(media.iterdir()) == [original]
        assert original.read_bytes() == data
    finally:
        if os.name == "nt":
            link.rmdir()  # remove only the junction; do not recurse into its target


def test_parallel_requests_return_complete_atomic_jpegs(tmp_path, monkeypatch):
    from threading import Barrier

    source = _image(tmp_path / "source.png")
    cache = tmp_path / "thumbs"
    original_generator = thumbs.generar_bytes
    gate = Barrier(8)

    def generate(*args, **kwargs):
        gate.wait(timeout=10)
        return original_generator(*args, **kwargs)

    monkeypatch.setattr(thumbs, "generar_bytes", generate)
    with ThreadPoolExecutor(max_workers=8) as pool:
        uris = list(pool.map(lambda _: thumbs.data_uri(source, 1, 123, 32, cache), range(8)))
    assert all(_jpeg(uri) == (32, 23) for uri in uris)
    (entry,) = _entries(cache)
    with Image.open(entry) as jpeg:
        assert jpeg.size == (32, 23)
        jpeg.load()
    assert list(entry.parent.iterdir()) == [entry]


def test_thumbnail_cache_no_comparte_entradas_entre_rutas_con_mayusculas(tmp_path):
    """(Tanda: rutas sensibles a mayúsculas) La clave del caché de miniaturas
    usa la ruta con su caja original: «A.png» y «a.png» no comparten entrada.
    En un filesystem sensible a mayúsculas son archivos DISTINTOS y
    compartir entrada serviría la miniatura de uno por el otro; en uno
    insensible esta prueba fija el coste aceptado: una caja distinta
    reextrae una vez (abspath sólo normaliza separadores y absolutos; ya no
    normcase, que en Windows pasa la ruta a minúsculas)."""
    source = _image(tmp_path / "A.png")
    cache = tmp_path / "thumbs"
    thumbs.data_uri(source, 1, 123, 32, cache)
    # Otra caja de la misma ruta (o archivo distinto si el fs distingue).
    # En un fs insensible es el mismo archivo: reescribir sus mismos bytes
    # es inocuo; lo que cambia es la caja con la que se referencia.
    other = tmp_path / "a.png"
    other.write_bytes(source.read_bytes())
    thumbs.data_uri(other, 1, 123, 32, cache)
    assert len(_entries(cache)) == 2, (
        "A.png y a.png compartieron una entrada de miniatura")
