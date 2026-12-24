"""Tests de regresión y rendimiento para las optimizaciones de hot paths."""
from __future__ import annotations

import random
import time
from pathlib import Path

import numpy as np
from PIL import Image

from visionai.core.catalog import Catalog
from visionai.core.registrar import registrar_carpeta
from visionai.engines import dedup
from visionai.gui_web.api import Api
from visionai.gui_web.media_server import MediaServer


def test_group_by_phash_rapido_agrupa_y_escala():
    rng = random.Random(99)
    n = 1500
    paths = [Path(f"img_{i}.jpg") for i in range(n)]
    hashes = {str(p): rng.getrandbits(64).to_bytes(8, "big") for p in paths}
    # Inyectar 2 clusters reales (idéntico + 2 bits de diferencia)
    base_a = 0x0123456789ABCDEF
    hashes[str(paths[10])] = base_a.to_bytes(8, "big")
    hashes[str(paths[500])] = (base_a ^ 0b11).to_bytes(8, "big")
    hashes[str(paths[1200])] = (base_a ^ 0b101).to_bytes(8, "big")

    t0 = time.perf_counter()
    grupos = dedup.group_by_phash(paths, threshold=6, hashes=hashes)
    dt = time.perf_counter() - t0
    assert dt < 0.35, f"group_by_phash demasiado lento: {dt:.3f}s"
    assert any({paths[10], paths[500], paths[1200]}.issubset(set(g)) for g in grupos)


def test_estado_cachea_hardware_y_conteos_en_una_pasada(tmp_path, monkeypatch):
    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        f1 = tmp_path / "a.jpg"
        f2 = tmp_path / "b.mp4"
        f3 = tmp_path / "c.jpg"
        for p in (f1, f2, f3):
            p.write_bytes(b"12345678")
        cat.add_file(str(f1), is_video=False, size=8)
        id2 = cat.add_file(str(f2), is_video=True, size=8)
        id3 = cat.add_file(str(f3), is_video=False, size=8)
        cat.set_favorite(id2, True)
        cat.trash_file(id3)

    from visionai.engines import enhance
    llamadas_hw = []
    monkeypatch.setattr(enhance, "estado_hardware", lambda: (llamadas_hw.append(1) or {"cuda": False}))

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        e1 = api.estado()
        assert e1["fotos"] == 1
        assert e1["videos"] == 1
        assert e1["papelera"] == 1
        assert e1["favoritos"] == 1
        assert e1["bytes_total"] == 16
        assert len(llamadas_hw) == 0, "estado() al arrancar NO debe sondear GPU/torch"

        hw1 = api.hardware_info()
        hw2 = api.hardware_info()
        assert hw1["hardware"] == {"cuda": False}
        assert hw2["hardware"] == {"cuda": False}
        assert len(llamadas_hw) == 1, "hardware_info() debe cachearse en sesión"
        assert api.estado()["hardware"] == {"cuda": False}
    finally:
        api.cerrar()


def test_dups_cache_filtrado_e_invalidacion_al_papelar(tmp_path):
    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        ids = []
        for i in range(3):
            p = tmp_path / f"d{i}.jpg"
            p.write_bytes(b"abc")
            ids.append(cat.add_file(str(p), size=3))

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        api._dups = {
            "fuente": "catalogo",
            "grupos": [{
                "grupo": 0,
                "tipo": "exacto",
                "miembros": [
                    {"file_id": ids[0], "path": str(tmp_path / "d0.jpg"), "nombre": "d0.jpg", "score": 0.9, "hash": "h"},
                    {"file_id": ids[1], "path": str(tmp_path / "d1.jpg"), "nombre": "d1.jpg", "score": 0.5, "hash": "h"},
                    {"file_id": ids[2], "path": str(tmp_path / "d2.jpg"), "nombre": "d2.jpg", "score": 0.4, "hash": "h"},
                ],
            }],
        }
        d1 = api._dups_estado()
        d2 = api._dups_estado()
        assert d1 is d2, "segunda consulta sin cambios debe reutilizar la caché filtrada"
        mapa = api._dups_mapa()
        assert set(mapa.keys()) == set(ids)

        # Enviar 1 copia a papelera invalida automáticamente la caché
        api.papelera([ids[2]])
        d3 = api._dups_estado()
        assert len(d3["grupos"][0]["miembros"]) == 2
        assert ids[2] not in api._dups_mapa()
    finally:
        api.cerrar()


def test_similares_sin_copia_matriz_y_consulta_unica(tmp_path):
    db = tmp_path / "catalog.db"
    rng = np.random.default_rng(7)
    with Catalog(db) as cat:
        base = np.zeros(16, dtype=np.float32)
        base[0] = 1.0
        ids = []
        for i in range(25):
            p = tmp_path / f"s{i}.jpg"
            p.write_bytes(b"x")
            fid = cat.add_file(str(p))
            ids.append(fid)
            v = base.copy() if i in (0, 3, 7) else rng.standard_normal(16).astype(np.float32)
            v = v / np.linalg.norm(v)
            cat.store_embedding(fid, "clip", v)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        with api._cat() as cat:
            res = api._similares(cat, ids[0], k=5)
        res_ids = [r["id"] for r in res]
        assert ids[0] not in res_ids, "no debe incluirse a sí mismo"
        assert ids[3] in res_ids[:2] and ids[7] in res_ids[:2]
        assert len(res) == 5
    finally:
        api.cerrar()


def test_media_server_precalentar_filas_evita_sqlite(tmp_path, monkeypatch):
    db = tmp_path / "catalog.db"
    img = tmp_path / "foto.jpg"
    Image.new("RGB", (32, 32), (20, 120, 200)).save(img)
    with Catalog(db) as cat:
        fid = cat.add_file(str(img), size=img.stat().st_size, mtime=img.stat().st_mtime)
        rows = cat.con.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchall()

    srv = MediaServer(db, thumbs_dir=tmp_path / "thumbs")
    srv.start()
    try:
        srv.precalentar_filas(rows)
        cached = srv._srv.cache_filas.obtener(fid)
        assert cached is not None
        assert cached["path"] == str(img)
    finally:
        srv.stop()


def test_registrar_carpeta_pool_unico_e_insercion_masiva_idempotente(tmp_path):
    carp = tmp_path / "fotos"
    carp.mkdir()
    for i in range(24):
        Image.new("RGB", (40, 20), (i * 10 % 255, 60, 90)).save(carp / f"f{i:02d}.png")
    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        st1 = registrar_carpeta(cat, carp)
        assert st1["total"] == 24
        assert st1["registrados"] == 24
        assert st1["existentes"] == 0
        # Segunda pasada es 100 % idempotente
        st2 = registrar_carpeta(cat, carp)
        assert st2["registrados"] == 0
        assert st2["existentes"] == 24
        # Las dimensiones de cabecera quedaron guardadas
        row = cat.con.execute("SELECT width, height FROM files LIMIT 1").fetchone()
        assert (row["width"], row["height"]) == (40, 20)
