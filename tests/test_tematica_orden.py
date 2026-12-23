"""Tests de Fase 5.3: orden «Temática» editable estilo Google Fotos,
override persistente anti-rescan, deshacer y orden interno por similitud visual.
"""
from __future__ import annotations

import numpy as np

from visionai.core.catalog import Catalog
from visionai.engines.similarity import order_by_similarity
from visionai.gui_web.api import Api


def test_order_by_similarity_encadena_vecinos_y_deja_sin_emb_al_final():
    embs = {
        1: np.array([1.0, 0.0, 0.0], dtype=np.float32),
        2: np.array([0.0, 1.0, 0.0], dtype=np.float32),
        3: np.array([0.99, 0.1, 0.0], dtype=np.float32),
        4: np.array([0.1, 0.99, 0.0], dtype=np.float32),
    }
    # Semilla = 1 -> el más cercano es 3 -> luego 4 -> luego 2; 5 (sin emb) va al final
    assert order_by_similarity([1, 2, 3, 4, 5], embs) == [1, 3, 4, 2, 5]


def test_tematica_crud_override_anti_rescan_y_deshacer(tmp_path):
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        f1 = cat.add_file(tmp_path / "a.jpg", mtime=100.0)
        f2 = cat.add_file(tmp_path / "b.mp4", is_video=True, mtime=200.0)
        f3 = cat.add_file(tmp_path / "c.jpg", mtime=300.0)
        cat.store_analysis(f1, hash="h1", category="Playa", top3=[], auto_tags=[],
                           decision="organize", reasons=[], quality={}, n_faces=0, face_labels=[])
        cat.store_analysis(f2, hash="h2", category="Playa", top3=[], auto_tags=[],
                           decision="organize", reasons=[], quality={}, n_faces=0, face_labels=[])
        # f3 sin análisis -> Sin clasificar

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        # Crear temática vacía: aparece en el índice
        r_new = api.tematica_crear("Recetas")
        assert r_new["ok"]
        idx = api.galeria_indice_tematicas()
        assert idx["ok"]
        nombres = [(t["nombre"], t["n"], t["custom"]) for t in idx["tematicas"]]
        assert ("Playa", 2, False) in nombres
        assert ("Recetas", 0, True) in nombres
        assert nombres[-1] == ("", 1, False)  # Sin clasificar al final

        # Asignar f1 y f2 (foto + vídeo) a Recetas -> override anti-rescan
        assert api.tematica_asignar([f1, f2], "Recetas")["ok"]
        # Simular rescan de IA que reescribe analyses.category = 'Otro'
        with Catalog(db) as cat:
            cat.store_analysis(f1, hash="h1", category="Otro", top3=[], auto_tags=[],
                               decision="organize", reasons=[], quality={}, n_faces=0, face_labels=[])
        res = api.listar({"orden": "tematica"})
        por_id = {it["id"]: it for it in res["items"]}
        assert por_id[f1]["tematica"] == "Recetas"  # override gana al rescan
        assert por_id[f2]["tematica"] == "Recetas"

        # Deshacer devuelve f1 y f2 a su estado anterior (sin override)
        u = api.deshacer()
        assert u["ok"]
        res_u = api.listar({"orden": "tematica"})
        por_id_u = {it["id"]: it for it in res_u["items"]}
        assert por_id_u[f1]["tematica"] == "Otro"
        assert por_id_u[f2]["tematica"] == "Playa"

        # Renombrar y borrar temática nunca borran archivos
        assert api.tematica_asignar([f3], "Recetas")["ok"]
        assert api.tematica_renombrar("Recetas", "Cocina")["ok"]
        assert api.listar({"categoria": "Cocina"})["total"] == 1
        assert api.tematica_borrar("Cocina")["ok"]
        assert api.listar({})["total"] == 3  # los 3 archivos siguen intactos
        res_del = api.listar({"orden": "tematica"})
        por_id_del = {it["id"]: it for it in res_del["items"]}
        assert por_id_del[f3]["tematica"] is None

        # Quitar temática explícitamente + deshacer
        assert api.tematica_quitar([f2])["ok"]
        assert api.detalle(f2)["item"]["tematica"] is None
        assert api.deshacer()["ok"]
        assert api.detalle(f2)["item"]["tematica"] == "Playa"
    finally:
        api.cerrar()


def test_listar_orden_tematica_agrupa_y_ordena_por_dino_o_clip(tmp_path):
    db = tmp_path / "cat.db"
    with Catalog(db) as cat:
        ids = []
        # 4 elementos en "Viajes" (3 fotos + 1 vídeo) con mtime decreciente: 4, 3, 2, 1
        for i in range(4):
            fid = cat.add_file(tmp_path / f"v{i}.{'mp4' if i == 2 else 'jpg'}",
                               is_video=(i == 2), mtime=100.0 + (4 - i))
            cat.store_analysis(fid, hash=f"h{i}", category="Viajes", top3=[], auto_tags=[],
                               decision="organize", reasons=[], quality={}, n_faces=0, face_labels=[])
            ids.append(fid)
        # Embeddings DINOv2: ids[0] muy cercano a ids[2] (vídeo), ids[1] cercano a ids[3]
        cat.store_embedding(ids[0], "dino", np.array([1.0, 0.0, 0.0], dtype=np.float32))
        cat.store_embedding(ids[1], "dino", np.array([0.0, 1.0, 0.0], dtype=np.float32))
        cat.store_embedding(ids[2], "dino", np.array([0.98, 0.1, 0.0], dtype=np.float32))
        cat.store_embedding(ids[3], "dino", np.array([0.1, 0.98, 0.0], dtype=np.float32))
        # Un elemento sin temática
        f_sin = cat.add_file(tmp_path / "sin.jpg", mtime=999.0)

    api = Api(catalogo=db, salida=tmp_path / "out")
    try:
        items = api.listar({"orden": "tematica"})["items"]
        orden_ids = [it["id"] for it in items]
        # Viajes primero (ordenado por similitud: ids[0] -> ids[2] -> ids[3] -> ids[1]), Sin clasificar al final
        assert orden_ids == [ids[0], ids[2], ids[3], ids[1], f_sin]
    finally:
        api.cerrar()
