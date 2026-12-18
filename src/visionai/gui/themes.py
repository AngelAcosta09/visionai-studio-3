"""Paletas de tema (DD-14): Aurora (primario) + Vaporwave, Neumorphism y Horror Neo.

Cada tema es un dict de colores con variante oscuro/claro (D-3, persistido). La
GUI las aplica sobre los widgets de customtkinter; cero red (const. #5).
"""
from __future__ import annotations

TEMAS: dict[str, dict[str, dict[str, str]]] = {
    "Aurora": {
        "oscuro": {"bg": "#0b1020", "sidebar": "#111a33", "card": "#16213e",
                   "accent": "#4f8cff", "accent2": "#7c5cff", "text": "#e8ecf7",
                   "muted": "#9aa7c7", "border": "#24304d", "peligro": "#ff5c7a"},
        "claro": {"bg": "#f4f7ff", "sidebar": "#e8eeff", "card": "#ffffff",
                  "accent": "#3b6fe0", "accent2": "#6a4fe0", "text": "#1a2233",
                  "muted": "#5b6784", "border": "#d4dcf0", "peligro": "#d23b58"},
    },
    "Vaporwave": {
        "oscuro": {"bg": "#1a0b2e", "sidebar": "#241242", "card": "#2d1b52",
                   "accent": "#ff6ad5", "accent2": "#00e5ff", "text": "#fdf0ff",
                   "muted": "#b8a6d9", "border": "#3d2a6b", "peligro": "#ff3864"},
        "claro": {"bg": "#fdf2ff", "sidebar": "#f3e2ff", "card": "#ffffff",
                  "accent": "#e04fc0", "accent2": "#00b8d4", "text": "#2a1440",
                  "muted": "#6b5a8a", "border": "#e6d4f5", "peligro": "#d4235a"},
    },
    "Neumorphism": {
        "oscuro": {"bg": "#1e2128", "sidebar": "#232730", "card": "#2a2f3a",
                   "accent": "#5c8cff", "accent2": "#8a7cff", "text": "#e6e9f0",
                   "muted": "#8b93a5", "border": "#343a47", "peligro": "#ff6b6b"},
        "claro": {"bg": "#eef1f6", "sidebar": "#e4e8ef", "card": "#f7f9fc",
                  "accent": "#4a6fd0", "accent2": "#6a5ad0", "text": "#232838",
                  "muted": "#5c6478", "border": "#d8dde8", "peligro": "#c0392b"},
    },
    "Horror Neo": {
        "oscuro": {"bg": "#0a0a0c", "sidebar": "#121014", "card": "#1a151c",
                   "accent": "#c1121f", "accent2": "#7a0bc0", "text": "#f2e9e4",
                   "muted": "#8a7f8a", "border": "#2a2028", "peligro": "#ff2e4d"},
        "claro": {"bg": "#f5efe9", "sidebar": "#e9ded6", "card": "#fffaf5",
                  "accent": "#9d0208", "accent2": "#5a0a8a", "text": "#1c1414",
                  "muted": "#5f5454", "border": "#ddd0c6", "peligro": "#b00020"},
    },
}

TEMPORADA = ("oscuro", "claro")
DEFAULT_TEMA = "Aurora"


def paleta(nombre: str, modo: str) -> dict[str, str]:
    """Colores del tema `nombre` en modo `modo`; cae a Aurora/oscuro si falta."""
    tema = TEMAS.get(nombre) or TEMAS[DEFAULT_TEMA]
    return tema.get(modo) or tema["oscuro"]


def temas_disponibles() -> list[str]:
    return list(TEMAS.keys())