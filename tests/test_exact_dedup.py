"""El dedup sólo lee los originales; el estado incremental vive en SQLite."""
import hashlib
import os
from pathlib import Path

import pytest
from visionai.core.catalog import Catalog


def snap(root):
    with_bytes = {}
    for path in root.iterdir():
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        st = path.stat()
        with_bytes[path.name] = (st.st_size, st.st_mtime_ns, digest)
    return with_bytes


def test_funnel_incremental_and_sources_unchanged(tmp_path):
    from visionai.core.duplicates import exact_groups
    root = tmp_path / "originales"
    root.mkdir()
    payload = b"h" * 131072 + b"a" * 131072 + b"t" * 131072
    for name, data in [("a", payload), ("b", payload),
                       ("near", payload.replace(b"a", b"b")),
                       ("head", b"x" + payload[1:]),
                       ("tail", payload[:-1] + b"x"),
                       ("unique", b"z")]:
        (root / name).write_bytes(data)  # sólo se escribe al crear la fixture
    before = snap(root)
    with Catalog(tmp_path / "interno.db") as cat:
        for path in sorted(root.iterdir()):
            cat.add_file(path)
        rows = list(cat.con.execute("SELECT id, path FROM files"))
        groups, stats, _ = exact_groups(cat, rows, workers=2)
        assert [[p.name for p in group] for group in groups] == [["a", "b"]]
        assert stats["partial_files"] == 5
        assert stats["full_files"] == 3  # same head/tail ≠ equal bytes
        _, hot, _ = exact_groups(cat, rows, workers=1)
        assert hot["read_bytes"] == hot["partial_files"] == hot["full_files"] == 0
        assert snap(root) == before
        (root / "b").write_bytes(payload.replace(b"a", b"c"))  # cambio externo simulado
        st = (root / "b").stat()
        os.utime(root / "b", ns=(st.st_atime_ns, before["b"][1] + 1_000_000_000))
        after_edit = snap(root)
        groups, changed, _ = exact_groups(cat, rows, workers=2)
        assert not groups and changed["partial_files"] == changed["full_files"] == 1
    assert snap(root) == after_edit


def test_cancel_stops_hash_in_middle_without_leaking_workers(tmp_path, monkeypatch):
    from visionai.engines import file_fingerprint as fingerprints
    from visionai.engines.work_queue import Cancelada
    import threading

    p = tmp_path / "example.bin"
    p.write_bytes(b"!" * (4 << 20))
    signature = fingerprints.signature(p.stat())
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        return calls >= 3
    with pytest.raises(Cancelada):
        fingerprints.digest(p, signature, partial=False, cancelar=cancel)
    assert p.stat().st_size == 4 << 20
    assert not [t for t in threading.enumerate() if t.name.startswith("visionai-hash")]


def test_catalog_scan_preserves_perceptual_groups_and_skips_exact_decodes(tmp_path):
    from PIL import Image, PngImagePlugin
    from visionai.core.duplicates import catalog_groups, catalog_groups_typed

    sources = tmp_path / "media"
    sources.mkdir()
    image = Image.new("RGB", (40, 40), "black")
    for i in range(10, 25):
        image.putpixel((i, i), (255, 255, 255))
    image.save(sources / "a.png")
    (sources / "b.png").write_bytes((sources / "a.png").read_bytes())
    info = PngImagePlugin.PngInfo()
    info.add_text("extra", "misma imagen, otro tamaño")
    image.save(sources / "c.png", pnginfo=info)
    before = snap(sources)
    with Catalog(tmp_path / "cache.db") as cat:
        for path in sorted(sources.iterdir()):
            cat.add_file(path)
        rows = list(cat.con.execute("SELECT id, path FROM files"))
        typed, stats, _ = catalog_groups_typed(cat, rows, workers=2)
        # Fase 5.4: copias exactas (SHA-256) y similares visuales van separadas
        exactos = [g["paths"] for g in typed if g["tipo"] == "exacto"]
        similares = [g["paths"] for g in typed if g["tipo"] == "similar"]
        assert len(exactos) == 1 and {p.name for p in exactos[0]} == {"a.png", "b.png"}
        assert len(similares) == 1 and {p.name for p in similares[0]} == {"a.png", "c.png"}
        assert stats["exact_groups"] == 1 and stats["visual_files"] == 2
        assert catalog_groups(cat, rows, workers=1)[1]["visual_files"] == 0
    assert snap(sources) == before


def test_purging_cataloged_duplicate_removes_fingerprint_cache(tmp_path):
    from visionai.core.duplicates import exact_groups

    sources = tmp_path / 'sources'
    sources.mkdir()
    for name in ('a', 'b'):
        (sources / name).write_bytes(b'test data')
    before = snap(sources)
    with Catalog(tmp_path / 'cache.db') as cat:
        ids = [cat.add_file(p) for p in sorted(sources.iterdir())]
        exact_groups(cat, list(cat.con.execute('SELECT id, path FROM files')))
        cat.trash_file(ids[0])
        assert cat.purge_trashed() == [ids[0]]
        assert cat.get_file(ids[0]) is None
        assert cat.con.execute('SELECT COUNT(*) FROM duplicate_fingerprints WHERE file_id=?',
                               (ids[0],)).fetchone()[0] == 0
    assert snap(sources) == before


def test_cancelled_scan_drains_bounded_pool(tmp_path, monkeypatch):
    from threading import Event, enumerate as threads
    from visionai.engines.work_queue import Cancelada
    from visionai.engines import file_fingerprint as fingerprints
    from visionai.core.duplicates import exact_groups

    stop = Event()
    original = fingerprints.digest
    started = []
    def cancel_during_digest(*args, **kwargs):
        started.append(args[0])
        stop.set()
        return original(*args, **kwargs)

    monkeypatch.setattr(fingerprints, "digest", cancel_during_digest)
    with Catalog(tmp_path / "cache.db") as cat:
        for i in range(50):
            path = tmp_path / f"{i}.bin"
            path.write_bytes(b"abc")
            cat.add_file(path)
        with pytest.raises(Cancelada):
            exact_groups(cat, list(cat.con.execute("select id,path from files")),
                         workers=2, cancelar=stop.is_set)
    assert 1 <= len(started) <= 2
    assert not any(t.name.startswith("visionai-hash") for t in threads())


def test_api_uses_new_scan_instead_of_old_manifest(tmp_path):
    import json
    import time
    from PIL import Image
    from visionai.gui_web.api import Api

    root = tmp_path / "source"
    root.mkdir()
    Image.new("RGB", (40, 40), "red").save(root / "a.png")
    (root / "b.png").write_bytes((root / "a.png").read_bytes())
    before = snap(root)
    out = tmp_path / "internal"
    out.mkdir()
    db = out / "catalog.db"
    with Catalog(db) as cat:
        for path in root.iterdir():
            cat.add_file(path)
    api = Api(db, out)
    with api._ruta_manifiesto().open("w", encoding="utf-8") as f:
        json.dump({"files": [{"path": "old", "file_id": 9000, "duplicate_group": 0},
                             {"path": "old2", "file_id": 9001, "duplicate_group": 0}]}, f)
    try:
        assert api.duplicados()["fuente"] == "manifest"
        assert api.duplicados_analizar()["ok"]
        deadline = time.monotonic() + 10
        while api.progreso()["activa"] and time.monotonic() < deadline:
            time.sleep(.02)
        status = api.progreso()
        assert not status["activa"] and not status["error"], status
        result = api.duplicados()
        assert result["fuente"] == "catalogo"
        assert result["grupos"][0]["tipo"] == "exacto"
        assert {m["nombre"] for m in result["grupos"][0]["miembros"]} == set(before)
        assert status["resultado"]["medicion"]["exact_groups"] == 1
    finally:
        api.cerrar()
    assert snap(root) == before
