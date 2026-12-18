"""Tests del informe (T17) a partir de un manifest sintético."""
from __future__ import annotations

from visionai.core.report import build, render_text

MANIFEST = {
    "folder": "/fotos", "total": 4, "organized": 2, "revision": 2,
    "duplicate_groups": 1, "errors": 0, "duration_s": 1.5,
    "files": [
        {"path": "/fotos/a.jpg", "decision": "organize", "category": "gato", "reasons": [],
         "top3": [["gato", 0.5, 0.3]], "error": None, "duplicate_group": 0, "is_best_of_group": True},
        {"path": "/fotos/b.jpg", "decision": "organize", "category": "gato", "reasons": [],
         "top3": [], "error": None, "duplicate_group": 0, "is_best_of_group": False},
        {"path": "/fotos/c.jpg", "decision": "revision", "category": None,
         "reasons": ["imagen borrosa"], "top3": [], "error": None,
         "duplicate_group": None, "is_best_of_group": False},
        {"path": "/fotos/d.jpg", "decision": "revision", "category": None,
         "reasons": ["margen bajo"], "top3": [], "error": "x",
         "duplicate_group": None, "is_best_of_group": False},
    ],
}


def test_resumen():
    rep = build(MANIFEST)
    assert rep.resumen["total"] == 4
    assert rep.resumen["organizadas"] == 2
    assert rep.resumen["revision"] == 2
    assert rep.resumen["grupos_duplicados"] == 1
    assert rep.resumen["errores"] == 0


def test_por_categoria():
    assert build(MANIFEST).por_categoria == {"gato": 2}


def test_cola_revision_con_motivo():
    rep = build(MANIFEST)
    assert len(rep.cola_revision) == 2
    assert {i["path"] for i in rep.cola_revision} == {"/fotos/c.jpg", "/fotos/d.jpg"}
    assert all(i["reasons"] for i in rep.cola_revision)


def test_duplicados_senalizan_conservar():
    rep = build(MANIFEST)
    assert len(rep.duplicados) == 1
    d = rep.duplicados[0]
    assert d["conservar"] == "/fotos/a.jpg"
    assert len(d["archivos"]) == 2


def test_render_text():
    txt = render_text(build(MANIFEST))
    assert "Informe de organización" in txt
    assert "gato: 2" in txt
    assert "imagen borrosa" in txt
    assert "conservar /fotos/a.jpg" in txt


def test_manifest_vacio():
    rep = build({"files": [], "total": 0})
    assert rep.resumen["total"] == 0
    assert rep.por_categoria == {}
    assert render_text(rep)