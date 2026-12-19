"""Regresión de la taxonomía de etiquetas (CLS-1/ETQ-1).

El mapa ES→EN es la parte frágil: si se invierte la dirección, el fallo es
silencioso — el resolver cae al nombre de display y SigLIP 2 embebería
«perro» en vez de «dog» (peor precisión, sin error visible).
"""
from __future__ import annotations

from visionai import labels as L
from visionai.gui_web.api import Api


def test_taxonomia_integra():
    assert len(L.LISTA_ES) == len(L.LISTA_PROMPTS) == L.TOTAL
    assert len(set(L.LISTA_ES)) == L.TOTAL, "nombres en español duplicados"
    assert len(set(L.LISTA_PROMPTS)) == L.TOTAL, "prompts en inglés duplicados"
    for es, en in zip(L.LISTA_ES, L.LISTA_PROMPTS):
        assert L.MAP_ES_EN[es] == en, f"dirección ES→EN rota para {es!r}"
        assert L.MAP_EN_ES[en] == es, f"dirección EN→ES rota para {en!r}"


def test_taxonomia_incluye_contenidos_visuales_de_la_biblioteca():
    # Vocabulary observed in a random visual sample, not labels assigned blindly.
    for nombre in ("ilustración", "dibujo a lápiz", "patrones abstractos",
                   "interfaz de videojuego", "robot aspirador", "retrato en espejo"):
        assert nombre in L.MAP_ES_EN
        assert L.MAP_ES_EN[nombre] != nombre


def test_resolver_modo_sel_traduce_a_ingles():
    a = Api(salida=".")
    lab, pro = a._resolver_etiquetas(["perro"], "sel")
    assert lab == ["perro"] and pro == ["dog"]
    # nombre fuera de la taxonomía: pasa tal cual a los dos lados
    lab, pro = a._resolver_etiquetas(["algo mío"], "sel")
    assert lab == ["algo mío"] and pro == ["algo mío"]


def test_resolver_modos():
    a = Api(salida=".")
    lab, pro = a._resolver_etiquetas([], "todas")
    assert len(lab) == L.TOTAL and pro == L.LISTA_PROMPTS
    lab, pro = a._resolver_etiquetas([], "ninguna")
    assert lab == [] and pro == []
    lab, pro = a._resolver_etiquetas(["x"], "personal")
    assert lab == ["x"] and pro == ["x"]
    # sin modo explícito: comportamiento histórico (texto libre; vacío = todas)
    lab, pro = a._resolver_etiquetas(["x"], None)
    assert lab == ["x"] and pro == ["x"]
    lab, pro = a._resolver_etiquetas([], None)
    assert len(lab) == L.TOTAL and pro == L.LISTA_PROMPTS


def test_etiquetas_sugeridas_expone_espanol():
    a = Api(salida=".")
    r = a.etiquetas_sugeridas()
    assert r["ok"] and r["total"] == L.TOTAL
    todas_ui = [n for noms in r["categorias"].values() for n in noms]
    assert set(todas_ui) == set(L.LISTA_ES)  # la UI nunca ve los prompts EN