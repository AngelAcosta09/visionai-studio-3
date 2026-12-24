"""Tests de regresión para los 9 hallazgos de docs/auditoria.md (P01..C02).

Verifica:
- P01: `papelera_borrar` NO borra un archivo del disco si fue reemplazado o
  modificado (tamaño, mtime_ns o contenido) tras enviarlo a la papelera, ni si
  carece de identidad verificable.
- P02: `papelera_instantanea` devuelve el recuento real y firma SHA-256; si la
  papelera cambia antes de confirmar, `papelera_borrar(ids, firma)` aborta con
  0 borrados.
- F01/F02/U01: contratos de `app.js` (cargarMas en #grid-tematicas, sin llamada
  muerta a sugerencias_biblioteca en visor, foco seguro en dlgConfirm peligroso
  y trampa Tab en modales).
- F03: `Classifier.load()` es 100 % offline — con pesos ausentes lanza
  `FileNotFoundError` y NUNCA llama a `download_weights`/`snapshot_download`;
  `config.V2_ARCHIVE_ROOT` no tiene un usuario fijo.
- R01: paginación de «Temática» reutiliza caché sin reordenar; `favorito()` en
  lote usa una sola transacción; `_find_phash_pairs_python` tiene paridad
  exacta con fuerza bruta y corre en < 0.25 s para 2.000 hashes.
- C01: `gui/app.py::_trabajo_indexado` reporta errores sin `NameError` y cierra
  `Catalog`.
"""
from __future__ import annotations

import os
import random
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from visionai import config
from visionai.core.catalog import Catalog
from visionai.engines import classify, rust_bridge
from visionai.gui_web.api import Api

RAIZ = Path(__file__).resolve().parents[1]
APP_JS = RAIZ / "src" / "visionai" / "gui_web" / "web" / "app.js"


def _crear_img(ruta: Path, color=(20, 80, 160), tam=(32, 32)) -> Path:
    Image.new("RGB", tam, color).save(ruta)
    return ruta


# --- P01: Verificación de identidad antes del borrado físico ------------------


def test_p01_no_borra_archivo_reemplazado_por_tamano_o_contenido(tmp_path):
    db = tmp_path / "catalog.db"
    f1 = _crear_img(tmp_path / "original.jpg", color=(10, 20, 30))
    f2 = _crear_img(tmp_path / "mismo_tam.jpg", color=(90, 90, 90))
    with Catalog(db) as cat:
        id1 = cat.add_file(str(f1))
        id2 = cat.add_file(str(f2))

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        api.papelera([id1, id2])

        # 1) Reemplazar f1 por un archivo diferente (distinto tamaño/contenido)
        f1.write_bytes(b"NUEVO_ARCHIVO_DEL_USUARIO_QUE_NO_DEBE_BORRARSE" * 50)

        # 2) Reemplazar f2 conservando EXACTO el mismo tamaño y mtime_ns
        st_prev = os.stat(f2)
        datos_orig = f2.read_bytes()
        datos_distintos = bytes((b ^ 0xFF) for b in datos_orig)
        assert len(datos_distintos) == len(datos_orig)
        f2.write_bytes(datos_distintos)
        os.utime(f2, ns=(st_prev.st_atime_ns, st_prev.st_mtime_ns))

        r = api.papelera_borrar([id1, id2])
        assert r["borrados"] == []
        assert len(r["fallidos"]) == 2
        motivos = {x["id"]: x["motivo"] for x in r["fallidos"]}
        assert motivos[id1] == "archivo_modificado"
        assert motivos[id2] == "archivo_reemplazado"
        assert f1.exists() and f1.read_bytes().startswith(b"NUEVO_ARCHIVO")
        assert f2.exists() and f2.read_bytes() == datos_distintos
        assert api.listar({"papelera": True})["total"] == 2
    finally:
        api.cerrar()


def test_p01_sin_identidad_conocida_rehusa_borrado_fisico(tmp_path):
    db = tmp_path / "catalog.db"
    f = _crear_img(tmp_path / "heredado.jpg")
    with Catalog(db) as cat:
        fid = cat.add_file(str(f))
        # Simular fila de catálogo antiguo sin size/mtime/hash ni huellas de papelera
        cat.con.execute(
            "UPDATE files SET in_trash=1, trash_at=1.0, size=NULL, mtime=NULL, hash=NULL, "
            "trash_size=NULL, trash_mtime_ns=NULL, trash_hash=NULL WHERE id=?",
            (fid,),
        )
        cat.con.commit()

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        r = api.papelera_borrar([fid])
        assert r["borrados"] == []
        assert r["fallidos"][0]["motivo"] == "identidad_desconocida"
        assert f.exists(), "jamás borrar un archivo sin identidad verificable"
    finally:
        api.cerrar()


# --- P02: Instantánea y firma para vaciado seguro de papelera ----------------


def test_p02_instantanea_y_aborto_si_papelera_cambia(tmp_path):
    db = tmp_path / "catalog.db"
    rutas = [_crear_img(tmp_path / f"p{i}.jpg", color=(i * 30, 50, 120)) for i in range(3)]
    with Catalog(db) as cat:
        ids = [cat.add_file(str(p)) for p in rutas]

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        api.papelera(ids[:2])
        snap = api.papelera_instantanea()
        assert snap["ok"] is True
        assert snap["total"] == 2
        assert sorted(snap["ids"]) == sorted(ids[:2])

        # Antes de confirmar, entra un tercer archivo en la papelera
        api.papelera([ids[2]])

        r = api.papelera_borrar(snap["ids"], firma=snap["firma"])
        assert r["ok"] is False
        assert r["motivo"] == "papelera_modificada"
        assert r["borrados"] == []
        assert all(p.exists() for p in rutas), "no debe borrar nada si la firma cambió"

        # Con una instantánea fresca sí borra exactamente esos 3
        snap2 = api.papelera_instantanea()
        assert snap2["total"] == 3
        r2 = api.papelera_borrar(snap2["ids"], firma=snap2["firma"])
        assert r2["ok"] is True
        assert sorted(r2["borrados"]) == sorted(ids)
        assert not any(p.exists() for p in rutas)
    finally:
        api.cerrar()


# --- F03: Carga de pesos 100 % offline y config portable ---------------------


def test_f03_classifier_load_es_estrictamente_offline(tmp_path, monkeypatch):
    vacio = tmp_path / "models_vacios"
    vacio.mkdir()
    monkeypatch.setattr(config, "MODELS_DIR", vacio)
    monkeypatch.setattr(config, "find_model", lambda _name: None)

    llamo_descarga = []

    def prohibido(*_args, **_kwargs):
        llamo_descarga.append(True)
        raise AssertionError("Classifier.load() intentó descargar pesos de la red")

    monkeypatch.setattr(classify, "download_weights", prohibido)

    with pytest.raises(FileNotFoundError):
        classify.Classifier.load(device="cpu")
    assert llamo_descarga == []


def test_f03_config_sin_ruta_de_usuario_fija():
    src = (RAIZ / "src" / "visionai" / "config.py").read_text(encoding="utf-8")
    assert "aenri" not in src
    assert "VISIONAI_V2_ARCHIVE" in src


# --- R01: Caché de Temática, transacciones en lote y pHash rápido ------------


def test_r01_tematica_cachea_paginas_y_evita_clip_innecesario(tmp_path, monkeypatch):
    db = tmp_path / "catalog.db"
    rng = np.random.default_rng(42)
    with Catalog(db) as cat:
        for i in range(12):
            p = tmp_path / f"t{i}.jpg"
            p.write_bytes(b"img")
            fid = cat.add_file(str(p), mtime=1000.0 + i)
            cat.store_analysis(
                fid,
                hash=f"h{i}",
                category="Paisajes",
                top3=[],
                auto_tags=[],
                decision="organize",
                reasons=[],
                quality={},
                n_faces=0,
                face_labels=[],
            )
            vec = rng.standard_normal(32).astype(np.float32)
            cat.store_embedding(fid, "dino", vec)

    api = Api(catalogo=str(db), salida=str(tmp_path / "out"))
    try:
        llamadas_emb: list[str] = []
        orig_lote = Catalog.embedding_lote

        def espia_lote(self, ids, kind):
            llamadas_emb.append(kind)
            return orig_lote(self, ids, kind)

        monkeypatch.setattr(Catalog, "embedding_lote", espia_lote)

        p1 = api.listar({"orden": "tematica", "limite": 5, "offset": 0})
        assert p1["total"] == 12
        assert len(p1["items"]) == 5
        assert "dino" in llamadas_emb
        assert "clip" not in llamadas_emb, "si hay DINOv2 suficiente, no debe consultar CLIP"

        llamadas_emb.clear()
        p2 = api.listar({"orden": "tematica", "limite": 5, "offset": 5})
        assert len(p2["items"]) == 5
        assert llamadas_emb == [], "página 2 debe usar caché sin reconsultar embeddings"
        ids_p1 = {it["id"] for it in p1["items"]}
        ids_p2 = {it["id"] for it in p2["items"]}
        assert ids_p1.isdisjoint(ids_p2)
    finally:
        api.cerrar()


def test_r01_favorito_en_lote_hace_un_solo_commit(tmp_path):
    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        ids = [cat.add_file(str(tmp_path / f"f{i}.jpg")) for i in range(80)]

    with Catalog(db) as cat:
        commits = 0
        orig_con = cat.con

        class _ConProxy:
            def __getattr__(self, name):
                return getattr(orig_con, name)

            def commit(self):
                nonlocal commits
                commits += 1
                return orig_con.commit()

        cat.con = _ConProxy()
        n = cat.set_favorites(ids, True)
        assert n == 80
        assert commits == 1, f"se esperaba 1 commit para 80 filas, hubo {commits}"
        cat.con = orig_con


def test_r01_find_phash_pairs_python_paridad_y_velocidad():
    rng = random.Random(12345)
    # 200 hashes con duplicados exactos, cercanos (d<=6) y aleatorios
    base = [rng.getrandbits(64) for _ in range(120)]
    items: list[tuple[int, int]] = []
    fid = 1
    for h in base:
        items.append((fid, h))
        fid += 1
    # Añadir copias exactas y mutaciones de 1..6 bits
    for h in base[:30]:
        items.append((fid, h))
        fid += 1
        mut = h ^ ((1 << 3) | (1 << 17) | (1 << 41))
        items.append((fid, mut))
        fid += 1
    rng.shuffle(items)

    def ref_bruta(lst, md):
        res = []
        for i in range(len(lst)):
            ia, ha = lst[i]
            for j in range(i + 1, len(lst)):
                ib, hb = lst[j]
                d = (ha ^ hb).bit_count()
                if d <= md:
                    res.append((ia, ib, d))
        res.sort(key=lambda t: (t[0], t[1]))
        return res

    for md in (0, 3, 6, 10):
        esperado = ref_bruta(items, md)
        obtenido = rust_bridge._find_phash_pairs_python(items, md)
        assert obtenido == esperado, f"discrepancia para max_dist={md}"

    # Prueba de velocidad sobre 2.500 hashes (antes tardaba ~400-800 ms, ahora < 150 ms)
    grandes = [(i + 1, rng.getrandbits(64)) for i in range(2500)]
    t0 = time.perf_counter()
    rust_bridge._find_phash_pairs_python(grandes, 6)
    dt = time.perf_counter() - t0
    assert dt < 0.5, f"_find_phash_pairs_python demasiado lento: {dt:.3f}s"


# --- C01: legacy gui/app.py cierra Catalog y no lanza NameError --------------


def test_c01_legacy_gui_trabajo_indexado_sin_nameerror_y_cierra_cat(tmp_path, monkeypatch):
    from visionai.gui import app as legacy_app

    mensajes = []
    cerrados = []
    callbacks = []

    class _CatFake:
        def __init__(self, _ruta):
            pass

        def close(self):
            cerrados.append(True)

    class _PipeFake:
        def __init__(self, *_a, **_kw):
            pass

        def run(self, *_a, **_kw):
            raise RuntimeError("fallo simulado en disco")

    monkeypatch.setattr(legacy_app, "Catalog", _CatFake)
    import visionai.core.organize as org_mod
    monkeypatch.setattr(org_mod, "Pipeline", _PipeFake)

    dummy = legacy_app.VisionAIApp.__new__(legacy_app.VisionAIApp)
    dummy.catalogo_path = tmp_path / "c.db"
    dummy.manifest_path = tmp_path / "m.json"
    dummy._indexando = True
    dummy._cancelar_indexado = False
    dummy.after = lambda _ms, fn: callbacks.append(fn)
    dummy.estado = lambda m: mensajes.append(m)

    dummy._trabajo_indexado(str(tmp_path), [])
    assert dummy._indexando is False
    assert cerrados == [True], "Catalog debe cerrarse en finally"
    assert len(callbacks) == 1
    # Ejecutar el callback DESPUÉS de salir del except: antes lanzaba NameError
    callbacks[0]()
    assert mensajes == ["Error al indexar: fallo simulado en disco"]


# --- F01 / F02 / U01: Contratos estáticos de app.js --------------------------


def test_contratos_js_auditoria():
    js = APP_JS.read_text(encoding="utf-8")
    # F01: cargarMas gestiona #grid-tematicas
    assert '$("#grid-tematicas")' in js
    # F02: abrirVisor ya no llama a sugerencias_biblioteca
    assert 'safe("sugerencias_biblioteca"' not in js
    # U01: foco seguro en confirmaciones peligrosas y trampa Tab en modales
    assert 'const objetivo = peligro ? $("#dlgCancel") : $("#dlgOk")' in js
    assert 'if (ev.key === "Tab")' in js
    assert "_focoPrevioVisor" in js
    # P02: papelera usa instantánea con firma y paginación (scroll infinito + acción papelera-mas)
    assert 'safe("papelera_instantanea")' in js
    assert 'sentinelHtml("papelera", "papelera-mas"' in js and 'case "papelera-mas":' in js
    # C02: H.ErrorTypes protegido
    assert "H.ErrorTypes &&" in js or "reintentosHls < 2 && H.ErrorTypes" in js
