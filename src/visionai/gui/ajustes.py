"""Ajustes persistentes de la GUI: tema, modo claro/oscuro, catálogo y última
carpeta/vista (D-3). Se guardan en `salida/gui_settings.json`."""
from __future__ import annotations

import json

from .. import config

DEFECTO = {"tema": "Aurora", "modo": "oscuro", "catalogo": None,
           "ultima_carpeta": None, "ultima_vista": "indexar", "etiquetas": ""}


def ruta() -> "config.Path":
    return config.SALIDA_DIR / "gui_settings.json"


def cargar() -> dict:
    try:
        data = json.loads(ruta().read_text(encoding="utf-8"))
    except Exception:
        data = {}
    return {**DEFECTO, **data}


def guardar(ajustes: dict) -> None:
    config.SALIDA_DIR.mkdir(parents=True, exist_ok=True)
    ruta().write_text(json.dumps(ajustes, ensure_ascii=False, indent=2), encoding="utf-8")