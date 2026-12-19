"""Línea base de rendimiento de la GUI web sobre datos SINTÉTICOS aislados.

No toca el catálogo real (salida/catalog.db) ni los medios del usuario:
construye catálogo + imágenes de prueba en un directorio temporal que se
elimina al terminar (--conservar para inspeccionarlo). Determinista (semilla
fija) para poder comparar antes/después de cualquier optimización.

Propósito: established una línea base MEDIBLE antes de optimizar (identificar
cuellos de botella con evidencia, no suposiciones). El informe se escribe en
benchmarks/gui_web_baseline.json y se imprime en pantalla.

Uso:
    PYTHONPATH= .venv/Scripts/python.exe scripts/benchmark_gui_web.py
    PYTHONPATH= .venv/Scripts/python.exe scripts/benchmark_gui_web.py --fotos 10000 --reps 7
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from visionai.core.catalog import Catalog      # noqa: E402
from visionai.gui_web.api import Api           # noqa: E402

SEMILLA = 7
ETIQUETAS = ["captura de pantalla", "retrato", "retrato en espejo", "selfie", "memes",
             "interfaz de usuario", "interfaz de videojuego", "personaje animado",
             "patrones abstractos", "texto superpuesto", "bailando", "paisaje",
             "comida", "animales", "documento", "noche", "deporte", "viaje"]
CATEGORIAS = ["persona", "paisaje", "comida", "animales", "documento", "captura",
              "noche", "deporte"]


def generar_jpeg(ruta: Path, semilla: int, ancho: int = 2400) -> None:
    """JPEG de prueba de ~4 MP: tamaño suficiente para ejercitar el draft de PIL."""
    from PIL import Image, ImageDraw
    rng = random.Random(semilla)
    alto = int(ancho * 0.66)
    img = Image.new("RGB", (ancho, alto))
    d = ImageDraw.Draw(img)
    for _ in range(60):
        x0, y0 = rng.randrange(ancho), rng.randrange(alto)
        d.ellipse([x0, y0, x0 + rng.randrange(80, 500), y0 + rng.randrange(80, 500)],
                  fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    img.save(ruta, "JPEG", quality=88)


def poblar(base: Path, n_fotos: int, n_videos: int, n_reales: int, rng) -> dict:
    """Catálogo sintético: archivos, etiquetas, personas/rostros, álbumes,
    análisis y favoritos/papelera. add_file no toca disco, así que la mayoría
    de filas apontan a rutas inexistentes a propósito (solo se mide la BD)."""
    db = base / "catalog.db"
    medios = base / "medios"
    medios.mkdir(parents=True)
    cat = Catalog(db)
    t0 = time.perf_counter()
    rutas_reales = []
    for i in range(n_reales):
        p = medios / f"real_{i:04d}.jpg"
        generar_jpeg(p, SEMILLA * 1000 + i)
        rutas_reales.append(p)
    t_jpegs = time.perf_counter() - t0

    t0 = time.perf_counter()
    ids_fotos, ids_reales = [], []
    with cat.transaccion_indexado():
        for i in range(n_fotos):
            if i < len(rutas_reales):
                p = rutas_reales[i]
                st = p.stat()
                mtime, tam = st.st_mtime, st.st_size
            else:
                p = medios / f"foto_{i:05d}.jpg"   # fila sin fichero: solo BD
                mtime, tam = 1_700_000_000.0 + i, 3_000_000 + i * 17
            fid = cat.add_file(p, width=4000, height=2640, mtime=mtime,
                               hash=f"hash-{i}", size=tam)
            ids_fotos.append(fid)
            if i < len(rutas_reales):
                ids_reales.append(fid)
        for i in range(n_videos):
            cat.add_file(medios / f"video_{i:04d}.mp4", is_video=True,
                         width=1920, height=1080, mtime=1_700_000_000.0 + i,
                         hash=f"vhash-{i}", size=50_000_000 + i, duration=120.0 + i)
    t_files = time.perf_counter() - t0

    t0 = time.perf_counter()
    etiqueta_ids = [cat.get_or_create_tag(n, "auto") for n in ETIQUETAS]
    filas_ft = []
    for fid in ids_fotos[:n_fotos]:
        for tid in rng.sample(etiqueta_ids, rng.randrange(1, 4)):
            filas_ft.append((fid, tid))
    cat.con.executemany("INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES(?, ?)", filas_ft)

    personas = [cat.create_person("Ángel")]
    personas += [cat.create_person(f"Persona {i}") for i in range(2, 26)]
    filas_fl = []
    for fid in ids_fotos[:2000]:
        for _ in range(rng.randrange(1, 3)):
            bbox = json.dumps([rng.randrange(500), rng.randrange(300), 220, 220])
            filas_fl.append((fid, bbox, -1, rng.choice(personas), "auto", time.time()))
    cat.con.executemany(
        "INSERT OR IGNORE INTO face_links(file_id, bbox, time_ms, person_id, state, created_at) "
        "VALUES(?,?,?,?,?,?)", filas_fl)

    albums = [cat.create_album(f"Álbum {i}") for i in range(1, 13)]
    filas_af = []
    for a in albums:
        for fid in rng.sample(ids_fotos, 120):
            filas_af.append((a, fid))
    cat.con.executemany("INSERT OR IGNORE INTO album_files(album_id, file_id) VALUES(?, ?)", filas_af)

    filas_an = []
    for i, fid in enumerate(ids_fotos[:n_fotos]):
        if i % 2:
            continue
        c = CATEGORIAS[i % len(CATEGORIAS)]
        filas_an.append((fid, f"hash-{i}", c, json.dumps([c, "retrato", "otro"]),
                         json.dumps(["auto tag", "sin rostro"]), "ok", json.dumps([]),
                         json.dumps({"score": 0.62}), i % 6, json.dumps([]), time.time()))
    cat.con.executemany(
        "INSERT OR REPLACE INTO analyses(file_id, hash, category, top3, auto_tags, decision, "
        "reasons, quality, n_faces, face_labels, analyzed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)", filas_an)

    cat.con.executemany("UPDATE files SET favorite=1 WHERE id=?",
                        [(f,) for f in rng.sample(ids_fotos, 300)])
    cat.con.executemany("UPDATE files SET in_trash=1, trash_at=? WHERE id=?",
                        [(time.time() - k, t) for k, t in enumerate(rng.sample(ids_fotos, 100))])
    cat.con.commit()
    cat.close()
    t_anota = time.perf_counter() - t0
    return {"ids_reales": ids_reales, "album_demo": albums[0],
            "t_jpegs": t_jpegs, "t_files": t_files, "t_anota": t_anota}


def medir(nombre: str, fn, reps: int, notas: str = "") -> dict:
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000.0)
    orden = sorted(ts)
    return {"operacion": nombre, "reps": reps, "notas": notas,
            "min_ms": round(orden[0], 2),
            "mediana_ms": round(statistics.median(ts), 2),
            "p95_ms": round(orden[min(len(orden) - 1, int(len(orden) * 0.95))], 2),
            "max_ms": round(orden[-1], 2)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fotos", type=int, default=5000)
    ap.add_argument("--videos", type=int, default=200)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--fotos-reales", type=int, default=150)
    ap.add_argument("--conservar", action="store_true")
    args = ap.parse_args()

    rng = random.Random(SEMILLA)
    base = Path(tempfile.mkdtemp(prefix="visionai_bench_"))
    print(f"Datos sintéticos en: {base}", flush=True)
    datos = poblar(base, args.fotos, args.videos, args.fotos_reales, rng)
    print(f"Montaje: JPEGs {datos['t_jpegs']:.1f} s · filas {datos['t_files']:.1f} s · "
          f"anotaciones {datos['t_anota']:.1f} s", flush=True)

    api = Api(catalogo=base / "catalog.db", salida=base)
    reps = args.reps
    ops = []

    # --- carga (estado): una muestra fría (cachés vacías) + reps calientes ---
    t0 = time.perf_counter()
    api.estado()
    ops.append({"operacion": "estado (fría)", "reps": 1, "notas": "cachés de bytes/dups frías",
                "min_ms": round((time.perf_counter() - t0) * 1000, 2),
                "mediana_ms": None, "p95_ms": None, "max_ms": None})
    ops.append(medir("estado (caliente)", api.estado, reps))

    # --- búsqueda y listas grandes ---
    L = api.listar
    album_demo = datos["album_demo"]
    casos = [
        ("galería pág.1 (240)", lambda: L({}), "orden recientes + JOIN análisis"),
        ("galería offset 2160", lambda: L({"offset": 2160}), "paginación media"),
        ("galería offset 4560", lambda: L({"offset": 4560}), "offset profundo"),
        ("galería límite 1000", lambda: L({"limite": 1000}), "anotación de lote grande"),
        ("búsqueda q=real_00", lambda: L({"q": "real_00"}), "LIKE en path"),
        ("búsqueda q=captura", lambda: L({"q": "captura"}), "LIKE + EXISTS etiquetas"),
        ("búsqueda q=Ángel", lambda: L({"q": "Ángel"}), "LIKE + EXISTS personas"),
        ("búsqueda q=paisaje", lambda: L({"q": "paisaje"}), "LIKE + EXISTS análisis"),
        ("filtro etiqueta=retrato", lambda: L({"etiqueta": "retrato"}), ""),
        ("filtro álbum", lambda: L({"album_id": album_demo}), ""),
        ("filtro favoritos", lambda: L({"favorito": True}), ""),
        ("filtro vídeos", lambda: L({"video": True}), ""),
        ("papelera", lambda: L({"papelera": True}), ""),
    ]
    for nombre, fn, notas in casos:
        ops.append(medir(nombre, fn, reps, notas))
    if hasattr(api, "facetas"):
        ops.append(medir("facetas", api.facetas, reps))
    if hasattr(api, "personas_lista"):
        ops.append(medir("personas_lista", api.personas_lista, reps,
                         "lo que pinta el diálogo de fusión"))

    # --- miniaturas: fría (sin caché) y caliente ---
    ids_reales = datos["ids_reales"]
    t0 = time.perf_counter()
    r = api.miniaturas(ids_reales)
    t_fria = (time.perf_counter() - t0) * 1000
    ok = sum(1 for v in r.values() if v)
    ops.append({"operacion": f"miniaturas (fría, {len(ids_reales)} imgs)", "reps": 1,
                "notas": f"{ok} generadas; {len(ids_reales) / (t_fria / 1000):.1f} img/s",
                "min_ms": round(t_fria, 2), "mediana_ms": None, "p95_ms": None, "max_ms": None})
    ops.append(medir(f"miniaturas (caliente, {len(ids_reales)} imgs)",
                     lambda: api.miniaturas(ids_reales), reps, "caché de disco + verificación"))

    api.cerrar() if hasattr(api, "cerrar") else None
    informe = {
        "fecha": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "semilla": SEMILLA,
        "entorno": {"python": sys.version.split()[0], "plataforma": sys.platform,
                    "cpus": os.cpu_count(), "fotos": args.fotos, "videos": args.videos,
                    "fotos_reales": args.fotos_reales},
        "montaje_seg": {"jpegs": round(datos["t_jpegs"], 1), "filas": round(datos["t_files"], 1),
                        "anotaciones": round(datos["t_anota"], 1)},
        "operaciones": ops,
    }
    ruta_informe = RAIZ / "benchmarks" / "gui_web_baseline.json"
    ruta_informe.parent.mkdir(exist_ok=True)
    ruta_informe.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{'operación':38} {'reps':>4} {'min':>9} {'mediana':>9} {'p95':>9} {'max':>9}")
    for o in ops:
        fmt = lambda k: f"{o[k]:.2f}" if o[k] is not None else "—"
        print(f"{o['operacion']:38} {o['reps']:>4} {fmt('min_ms'):>9} "
              f"{fmt('mediana_ms'):>9} {fmt('p95_ms'):>9} {fmt('max_ms'):>9}  {o['notas']}")
    print(f"\nInforme: {ruta_informe}")
    if not args.conservar:
        shutil.rmtree(base, ignore_errors=True)
        print("Datos sintéticos eliminados.")


if __name__ == "__main__":
    main()