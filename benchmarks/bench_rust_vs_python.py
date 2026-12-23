"""Benchmark reproducible Python vs Rust (Fase 6).

Uso:
    python benchmarks/bench_rust_vs_python.py
"""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from visionai.engines import rust_bridge


def _medir(fn):
    t0 = time.perf_counter()
    res = fn()
    return time.perf_counter() - t0, res


def main() -> None:
    print(f"Rust compilado y activo: {rust_bridge.rust_disponible()}")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        rutas = []
        for i in range(200):
            p = root / f"img_{i:04d}.jpg"
            Image.new("RGB", (320, 240), ((i * 7) % 255, (i * 13) % 255, 120)).save(p)
            rutas.append(p)

        t_py, _ = _medir(lambda: [rust_bridge._sha256_one_python(p) for p in rutas])
        t_cur, _ = _medir(lambda: rust_bridge.sha256_batch(rutas))
        print(f"SHA-256 (200 fotos): Python={t_py*1000:.1f} ms | Activo={t_cur*1000:.1f} ms")

        items = [(i, (i * 2654435761) & 0xFFFFFFFFFFFFFFFF) for i in range(1500)]
        t_py_p, _ = _medir(lambda: rust_bridge._find_phash_pairs_python(items, 6))
        t_cur_p, _ = _medir(lambda: rust_bridge.find_phash_pairs(items, 6))
        print(f"pHash pairs (1500):  Python={t_py_p*1000:.1f} ms | Activo={t_cur_p*1000:.1f} ms")

        rng = np.random.default_rng(7)
        ids = list(range(600))
        embs = {i: rng.normal(size=384).astype(np.float32) for i in ids}
        t_py_s, _ = _medir(lambda: rust_bridge.order_by_similarity_python(ids, embs))
        t_cur_s, _ = _medir(lambda: rust_bridge.order_by_similarity(ids, embs))
        print(f"Similitud (600x384): Python={t_py_s*1000:.1f} ms | Activo={t_cur_s*1000:.1f} ms")


if __name__ == "__main__":
    main()
