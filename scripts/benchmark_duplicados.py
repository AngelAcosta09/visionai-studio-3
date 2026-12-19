"""A/B de duplicados en Windows. Sólo crea datos de prueba en una carpeta temporal.

Ejemplo: python scripts/benchmark_duplicados.py --before C:/ruta/al/src/anterior
Cada brazo corre en su propio proceso; «frío» se refiere a caché interna vacía.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time


def vincular(kernel, name, args, restype):
    method = getattr(kernel, name)
    method.argtypes, method.restype = args, restype
    return method


class Memory(c.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
        (k, c.c_size_t) for k in ("peak", "working", "peak_pool", "pool", "peak_np", "np", "page", "peak_page")]


class IO(c.Structure):
    _fields_ = [(n, c.c_uint64) for n in ("reads", "writes", "other", "read_bytes", "write_bytes", "other_bytes")]


def counters():
    process = vincular(c.windll.kernel32, "GetCurrentProcess", [], w.HANDLE)()
    m, io = Memory(c.sizeof(Memory)), IO()
    assert vincular(c.windll.psapi, "GetProcessMemoryInfo", [w.HANDLE, c.POINTER(Memory), w.DWORD], w.BOOL)(process, c.byref(m), m.cb)
    assert vincular(c.windll.kernel32, "GetProcessIoCounters", [w.HANDLE, c.POINTER(IO)], w.BOOL)(process, c.byref(io))
    return m.peak, io.read_bytes, io.write_bytes


def snapshot(folder):
    out = {}
    for path in folder.iterdir():
        with path.open("rb") as f:
            h = hashlib.file_digest(f, "sha256").hexdigest()
        st = path.stat()
        out[path.name] = (st.st_size, st.st_mtime_ns, h)
    return out


def child(src, originals, output):
    started = time.perf_counter()
    sys.path.insert(0, src)
    from visionai.gui_web.api import Api
    from visionai.core.catalog import Catalog
    db = output / "test.db"
    with Catalog(db) as cat:
        for path in sorted(originals.iterdir()):
            cat.add_file(path, is_video=(path.suffix == ".mp4"))
    api = Api(db, output)
    ready = time.perf_counter() - started
    records = []
    try:
        for mode in ("frio", "incremental"):
            rss0, read0, write0 = counters()
            t, cpu = time.perf_counter(), time.process_time()
            assert api.duplicados_analizar()["ok"]
            while (state := api.progreso())["activa"]:
                time.sleep(.01)
            wall = time.perf_counter() - t
            core_seconds = time.process_time() - cpu
            assert not state["error"], state
            peak, read, write = counters()
            result = api.duplicados()
            groups = sorted(sorted(m["nombre"] for m in g["miembros"]) for g in result["grupos"])
            records.append(dict(mode=mode, seconds=round(wall, 3), cpu_seconds=round(core_seconds, 3),
                                cpu_host_avg_pct=round(100*core_seconds/wall/(os.cpu_count() or 1), 2),
                                peak_rss_mib=round(peak/(1 << 20), 2),
                                rss_before_mib=round(rss0/(1 << 20), 2),
                                process_read_bytes=read-read0, process_write_bytes=write-write0,
                                groups=len(groups), membership=groups,
                                engine=state["resultado"].get("medicion")))
    finally:
        api.cerrar()
    print(json.dumps(dict(startup_db_seconds=round(ready, 3), logical_cpus=os.cpu_count(), scans=records)))


def fixture(folder, count):
    import cv2
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(42)
    for i in range(count):
        image = Image.fromarray(rng.integers(0, 256, (540, 960, 3), dtype=np.uint8))
        path = folder / f"{i:04}.jpg"
        image.save(path, quality=82)
        if i % 4 == 0:
            (folder / f"{i:04}-copy.jpg").write_bytes(path.read_bytes())
    # Vídeo real para ejercitar decodificación con contenedores repetidos.
    pattern = rng.integers(0, 256, (240, 320, 3), dtype=np.uint8)
    for j in range(4):
        path = folder / f"video-{j:02}.mp4"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 20, (320, 240))
        assert writer.isOpened()
        try:
            for k in range(32):
                writer.write(np.roll(pattern, j*77 + k, axis=1))
        finally:
            writer.release()
        for i in range(4):
            (folder / f"video-{j:02}-copy-{i}.mp4").write_bytes(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--images", type=int, default=128)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    current = Path(__file__).resolve().parents[1] / "src"
    with tempfile.TemporaryDirectory(prefix="visionai-bench-") as temp:
        base = Path(temp)
        originals = base / "originales"
        originals.mkdir()
        fixture(originals, args.images)
        expected = snapshot(originals)
        variants = dict(after=current)
        if args.before:
            variants["before"] = args.before.resolve()
        result = dict(files=len(expected), corpus_bytes=sum(v[0] for v in expected.values()), runs=[])
        for i in range(args.repeats):
            keys = list(variants)
            if i % 2:
                keys.reverse()
            membership = None
            for key in keys:
                out = base / f"{key}-{i}"
                out.mkdir()
                command = [sys.executable, __file__, "_child", str(variants[key]), str(originals), str(out)]
                record = json.loads(subprocess.check_output(command, text=True, timeout=180))
                for scan in record["scans"]:
                    groups = scan.pop("membership")
                    if membership is None:
                        membership = groups
                    assert groups == membership, "Diferencia de agrupación en el corpus A/B"
                assert snapshot(originals) == expected, "Cambió un original"
                result["runs"].append(dict(variant=key, repeat=i+1, **record))
        result["source_manifest_unchanged"] = True
    payload = json.dumps(result, indent=2)
    if args.output:
        args.output.write_text(payload + "\n", encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "_child":
        child(sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        main()
