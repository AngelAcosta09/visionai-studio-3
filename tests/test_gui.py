"""Tests de la GUI (T22/T22b): paletas de tema (DD-14) e importabilidad.

No crean ventanas (evita dependencias de display y efectos sobre `salida/`);
la construcción real de las vistas se verificó con un smoke manual.
"""
from __future__ import annotations

import importlib

from visionai.gui import themes

_CLAVES = {"bg", "sidebar", "card", "accent", "accent2", "text", "muted", "border", "peligro"}


def test_cuatro_temas_duales():
    # DD-14: Aurora primario + Vaporwave, Neumorphism y Horror Neo; ninguno se descarta.
    assert set(themes.TEMAS) == {"Aurora", "Vaporwave", "Neumorphism", "Horror Neo"}
    for nombre, modos in themes.TEMAS.items():
        assert set(modos) == {"oscuro", "claro"}, f"{nombre} sin variantes"
        for modo, colores in modos.items():
            assert _CLAVES <= set(colores), f"{nombre}/{modo} incompleto"


def test_paleta_desconocida_cae_a_aurora():
    assert themes.paleta("NoExiste", "raro") == themes.TEMAS["Aurora"]["oscuro"]
    assert themes.paleta("Aurora", "claro") == themes.TEMAS["Aurora"]["claro"]


def test_modulos_gui_importan():
    importlib.import_module("visionai.gui")
    importlib.import_module("visionai.gui.app")
    importlib.import_module("visionai.gui.views")
    importlib.import_module("visionai.gui.views_galeria")
    importlib.import_module("visionai.gui.ajustes")