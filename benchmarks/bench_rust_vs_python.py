"""Benchmark reproducible Python vs Rust (Fase 6 + optimizaciones P1/P2).

Uso:
    python benchmarks/bench_rust_vs_python.py
"""
from __future__ import annotations

import io
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from visionai.engines import rust_bridge


def _medir(fn):
    t0 = time.perf_counter()
    res = fn()
    return time.perf_counter() - t0, res


def _thumb_py(path: Path, tam: int = 320) -> bytes:
    with Image.open(path) as im:
        if hasattr(im, "draft"):
            try:
                im.draft("YCbCr", (tam * 4, tam * 4))
            except Exception:
                pass
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((tam, tam))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=78)
        return buf.getvalue()


def main() -> None:
    print(f"Rust compilado y activo: {rust_bridge.rust_disponible()}")
    # Calentar el pool de hilos de Rayon antes de medir (una sola vez por proceso)
    if rust_bridge.rust_disponible():
        rust_bridge.sha256_batch([])
        rust_bridge.find_phash_pairs([(0, 1), (1, 2)], 1)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        rutas = []
        for sub_i in range(16):
            sub = root / f"carp_{sub_i:02d}"
            sub.mkdir()
            for j in range(25):
                p = sub / f"img_{sub_i:02d}_{j:03d}.jpg"
                Image.new("RGB", (1280, 720), ((sub_i * 15) % 255, (j * 9) % 255, 120)).save(p, quality=88)
                rutas.append(p)

        t_py_sc, _ = _medir(lambda: rust_bridge._scan_media_python(root, {".jpg"}))
        t_rs_sc, _ = _medir(lambda: rust_bridge.scan_media_fast(root, {".jpg"}))
        print(f"Escaneo (400 fotos/16 dirs): Python={t_py_sc*1000:6.1f} ms | Rust={t_rs_sc*1000:6.1f} ms ({t_py_sc/max(t_rs_sc,1e-9):.1f}x)")

        t_py_dm, _ = _medir(lambda: [rust_bridge._probe_image_dims_one_python(p) for p in rutas[:200]])
        t_rs_dm, _ = _medir(lambda: rust_bridge.probe_image_dims_batch(rutas[:200]))
        print(f"Dims EXIF (200 fotos):       Python={t_py_dm*1000:6.1f} ms | Rust={t_rs_dm*1000:6.1f} ms ({t_py_dm/max(t_rs_dm,1e-9):.1f}x)")

        t_py_th, _ = _medir(lambda: [_thumb_py(p, 320) for p in rutas[:40]])
        t_rs_th, _ = _medir(lambda: [rust_bridge.thumb_bytes_fast(p, 320, 78) for p in rutas[:40]])
        print(f"Miniatura mem (40x720p):     Python={t_py_th*1000:6.1f} ms | Rust={t_rs_th*1000:6.1f} ms ({t_py_th/max(t_rs_th,1e-9):.1f}x)")

        # Archivos realistas de 2 MB para SHA-256 en lote (64 MB totales)
        blobs = []
        payload = bytes(range(256)) * 8192  # 2 MB
        for k in range(32):
            bp = root / f"vid_{k:02d}.bin"
            bp.write_bytes(payload)
            blobs.append(bp)
        t_py, _ = _medir(lambda: [rust_bridge._sha256_one_python(p) for p in blobs])
        t_cur, _ = _medir(lambda: rust_bridge.sha256_batch(blobs))
        print(f"SHA-256 (32x2MB = 64 MB):    Python={t_py*1000:6.1f} ms | Rust={t_cur*1000:6.1f} ms ({t_py/max(t_cur,1e-9):.1f}x)")

        rng = np.random.default_rng(7)
        items = [(i, int(v)) for i, v in enumerate(rng.integers(0, 1 << 63, size=10000, dtype=np.uint64))]
        t_py_p, _ = _medir(lambda: rust_bridge._find_phash_pairs_python(items, 6))
        t_cur_p, _ = _medir(lambda: rust_bridge.find_phash_pairs(items, 6))
        print(f"pHash pairs (10 000):        Python={t_py_p*1000:6.1f} ms | Rust={t_cur_p*1000:6.1f} ms ({t_py_p/max(t_cur_p,1e-9):.1f}x)")

        ids = list(range(800))
        embs = {i: rng.normal(size=384).astype(np.float32) for i in ids}
        t_py_s, _ = _medir(lambda: rust_bridge.order_by_similarity_python(ids, embs))
        t_cur_s, _ = _medir(lambda: rust_bridge.order_by_similarity(ids, embs))
        print(f"Similitud (800x384):         Python={t_py_s*1000:6.1f} ms | Rust={t_cur_s*1000:6.1f} ms ({t_py_s/max(t_cur_s,1e-9):.1f}x)")


if __name__ == "__main__":
    main()
