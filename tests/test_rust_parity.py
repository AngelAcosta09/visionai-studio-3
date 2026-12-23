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
