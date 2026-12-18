"""Ventana nativa de VisionAI Studio 3 (pywebview/WebView2 en Windows).

Renderiza `web/index.html` — la interfaz fiel a los mockups acordados (R8,
DD-8/DD-14: Aurora como base + Vaporwave/Neumorphism/Horror Neo, modo dual) —
y expone la API real del catálogo a JavaScript (`api.py`).

Cero red en ejecución (const. #5): fuentes empaquetadas en `web/fonts/`,
miniaturas generadas localmente. Los originales nunca se mueven ni borran
(const. #3); la papelera es del catálogo y es reversible (DEC-5).

Uso:  python -m visionai.gui_web            (ventana normal)
      python -m visionai.gui_web --debug    (con DevTools)
"""
from __future__ import annotations

import sys
from pathlib import Path

import webview

from .api import Api

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX = WEB_DIR / "index.html"


def main() -> int:
    api = Api()
    win = webview.create_window(
        "VisionAI Studio 3",
        str(INDEX),
        js_api=api,
        width=1360,
        height=860,
        min_size=(1100, 700),
        text_select=True,
    )
    api._window = win  # diálogos nativos de carpeta/archivo desde la API
                   # (atributo privado: pywebview no debe introspeccionarlo)
    try:
        webview.start(debug="--debug" in sys.argv)
    except Exception as exc:  # p. ej. runtime WebView2 ausente
        print(f"No se pudo abrir la ventana: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())