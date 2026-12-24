"""Tests de paridad Python vs Rust y funcionamiento del fallback (Fase 6).

Valida:
- límites AST de `rust_bridge.py` (engines/ no importa core/gui/gui_web);
- funcionamiento completo del fallback Python simulando `_rs = None`;
- paridad exacta Python vs Rust cuando la extensión compilada está presente;
- presencia del crate `rust/visionai_rust/` listo para `maturin develop --release`.
"""
from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from visionai.engines import rust_bridge


def test_rust_bridge_respeta_limites_ast():
    src = Path(rust_bridge.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    prohibidos = ("visionai.core", "visionai.gui", "visionai.gui_web")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith(prohibidos)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.startswith(prohibidos)
            assert node.level <= 1 or mod not in ("core", "gui", "gui_web")


def test_estructura_crate_rust_completa():
    raiz = Path(__file__).resolve().parents[1] / "rust" / "visionai_rust"
    for rel in ("Cargo.toml", "pyproject.toml", "src/lib.rs", "src/scanner.rs",
                "src/thumbs.rs", "src/similarity.rs"):
        assert (raiz / rel).is_file(), f"falta {rel} en el crate Rust"


def test_fallback_python_simulado(tmp_path, monkeypatch):
    monkeypatch.setattr(rust_bridge, "_rs", None)
    assert rust_bridge.rust_disponible() is False

    # 6.1: scan_media_fast + sha256_batch
    sub = tmp_path / "sub"
    sub.mkdir()
    p1 = tmp_path / "a.jpg"
    p2 = sub / "b.png"
    p3 = tmp_path / "nota.txt"
    Image.new("RGB", (64, 48), (200, 50, 50)).save(p1)
    Image.new("RGB", (48, 64), (50, 200, 50)).save(p2)
    p3.write_text("ignorar", encoding="utf-8")

    esc = rust_bridge.scan_media_fast(tmp_path, {".jpg", ".png"})
    assert [Path(r[0]).name for r in esc] == ["a.jpg", "b.png"]
    assert all(r[3] is False and r[1] > 0 for r in esc)

    hashes = rust_bridge.sha256_batch([p1, p2, tmp_path / "no_existe.jpg"])
    assert hashes[0] == hashlib.sha256(p1.read_bytes()).hexdigest()
    assert hashes[1] == hashlib.sha256(p2.read_bytes()).hexdigest()
    assert hashes[2] is None

    # 6.2: generate_thumbs_batch + phash_batch
    out1 = tmp_path / "thumbs" / "a.jpg"
    res_t = rust_bridge.generate_thumbs_batch([(p1, out1, 32, 80)])
    assert res_t == ["ok"]
    assert out1.is_file()
    with Image.open(out1) as im:
        assert max(im.size) <= 32

    phashes = rust_bridge.phash_batch([p1, p2])
    assert all(isinstance(h, int) for h in phashes)

    # 6.3: find_phash_pairs + order_by_similarity
    pairs = rust_bridge.find_phash_pairs([(1, 0b1111), (2, 0b1110), (3, 0xFFFF0000)], max_dist=2)
    assert pairs == [(1, 2, 1)]

    embs = {
        1: np.array([1.0, 0.0, 0.0], dtype=np.float32),
        2: np.array([0.0, 1.0, 0.0], dtype=np.float32),
        3: np.array([0.99, 0.05, 0.0], dtype=np.float32),
        4: np.array([0.05, 0.99, 0.0], dtype=np.float32),
    }
    assert rust_bridge.order_by_similarity([1, 2, 3, 4, 5], embs) == [1, 3, 4, 2, 5]


@pytest.mark.skipif(not rust_bridge.rust_disponible(), reason="visionai_rust no compilado aún")
def test_paridad_exacta_rust_vs_python(tmp_path):
    p1 = tmp_path / "a.jpg"
    p2 = tmp_path / "b.png"
    Image.new("RGB", (64, 48), (120, 40, 80)).save(p1)
    Image.new("RGB", (64, 48), (120, 40, 80)).save(p2)

    rs_scan = rust_bridge.scan_media_fast(tmp_path, {".jpg", ".png"})
    py_scan = rust_bridge._scan_media_python(tmp_path, {".jpg", ".png"})
    assert [r[0] for r in rs_scan] == [r[0] for r in py_scan]
    assert [r[1] for r in rs_scan] == [r[1] for r in py_scan]

    rs_sha = rust_bridge.sha256_batch([p1, p2])
    py_sha = [rust_bridge._sha256_one_python(p1), rust_bridge._sha256_one_python(p2)]
    assert rs_sha == py_sha

    items = [(i, (i * 0x10101) & 0xFFFFFFFFFFFFFFFF) for i in range(40)]
    assert rust_bridge.find_phash_pairs(items, 4) == rust_bridge._find_phash_pairs_python(items, 4)

    rng = np.random.default_rng(42)
    embs = {i: rng.normal(size=384).astype(np.float32) for i in range(25)}
    ids = list(range(25))
    assert rust_bridge.order_by_similarity(ids, embs) == rust_bridge.order_by_similarity_python(ids, embs)


@pytest.mark.skipif(not rust_bridge.rust_disponible(), reason="visionai_rust no compilado aún")
def test_paridad_extensiones_p1_p2(tmp_path):
    """Paridad exacta Rust vs Python para las optimizaciones P1 y P2."""
    from visionai.engines import file_fingerprint as fp

    sub_ok = tmp_path / "ok"
    sub_excl = tmp_path / "omitir"
    sub_ign = tmp_path / ".git"
    for d in (sub_ok, sub_excl, sub_ign):
        d.mkdir()

    f_jpg = sub_ok / "foto.jpg"
    f_png = sub_ok / "cuadro.png"
    f_ex = sub_excl / "fuera.jpg"
    f_ig = sub_ign / "interno.jpg"
    Image.new("RGB", (320, 180), (180, 90, 40)).save(f_jpg, quality=92)
    Image.new("RGB", (120, 240), (40, 120, 190)).save(f_png)
    Image.new("RGB", (64, 64), (10, 10, 10)).save(f_ex)
    Image.new("RGB", (64, 64), (20, 20, 20)).save(f_ig)

    # 1) scan_media_filtered con poda de excluidas e ignoradas + probe_dims
    rs_flt = rust_bridge.scan_media_filtered(
        tmp_path, {".jpg", ".png"},
        excluded_dirs=[str(sub_excl)], ignore_names=[".git"], probe_dims=True,
    )
    assert [Path(r[0]).name for r in rs_flt] == ["cuadro.png", "foto.jpg"]
    por_nom = {Path(r[0]).name: (r[4], r[5]) for r in rs_flt}
    assert por_nom["foto.jpg"] == (320, 180)
    assert por_nom["cuadro.png"] == (120, 240)

    # 2) probe_image_dims_batch
    assert rust_bridge.probe_image_dims_batch([f_jpg, f_png, tmp_path / "missing.jpg"]) == [
        (320, 180), (120, 240), (None, None)
    ]

    # 3) fingerprint_batch (parcial y completo) idéntico a file_fingerprint.digest
    f_big = tmp_path / "big.bin"
    f_big.write_bytes(b"A" * 80_000 + b"M" * 90_000 + b"Z" * 80_000)
    st_b = f_big.stat()
    sig_b = fp.signature(st_b)
    py_part, py_r1 = fp.digest(f_big, sig_b, partial=True)
    py_full, py_r2 = fp.digest(f_big, sig_b, partial=False)
    rs_part = rust_bridge.fingerprint_batch([(f_big, st_b.st_size, st_b.st_mtime_ns)], partial=True)[0]
    rs_full = rust_bridge.fingerprint_batch([(f_big, st_b.st_size, st_b.st_mtime_ns)], partial=False)[0]
    assert rs_part == (py_part, py_r1)
    assert rs_full == (py_full, py_r2)

    # 4) thumb_bytes_fast en memoria (JPEG válido + proporción conservada)
    raw_th = rust_bridge.thumb_bytes_fast(f_jpg, 120, 78)
    assert raw_th is not None and raw_th[:2] == b"\xff\xd8"
    import io
    with Image.open(io.BytesIO(raw_th)) as im_th:
        assert im_th.size == (120, 68)

    # 5) find_phash_pairs con bandas disjuntas (N >= 64) y duplicados exactos
    rng = np.random.default_rng(123)
    base_hashes = rng.integers(0, 1 << 63, size=180, dtype=np.uint64).tolist()
    # Inyectar pares exactos y cercanos (1..4 bits)
    items = [(i, int(h)) for i, h in enumerate(base_hashes)]
    items.append((1000, int(base_hashes[0])))
    items.append((1001, int(base_hashes[1] ^ 0b1011)))
    items.append((1002, int(base_hashes[2] ^ 0b1010101)))
    assert rust_bridge.find_phash_pairs(items, 5) == rust_bridge._find_phash_pairs_python(items, 5)

    # 6) order_by_similarity paralelo (m >= 384) determinista e idéntico a Python
    embs_g = {i: rng.normal(size=128).astype(np.float32) for i in range(420)}
    ids_g = list(range(420))
    assert rust_bridge.order_by_similarity(ids_g, embs_g) == rust_bridge.order_by_similarity_python(ids_g, embs_g)
