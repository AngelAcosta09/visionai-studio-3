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
        "VisionAI — Biblioteca de Alex",
        str(INDEX),
        js_api=api,
        width=1360,
        height=860,
        min_size=(1100, 700),
        text_select=True,
        # Barra de título integrada (mockup 5): sin chrome nativo. easy_drag=False
        # para que SOLO la región .pywebview-drag-region de la barra HTML arrastre
        # la ventana. WebView2 captura el puntero en los bordes y las esquinas.
        frameless=(sys.platform == "win32"),
        easy_drag=False,
        shadow=True,
    )
    api._window = win  # diálogos nativos de carpeta/archivo desde la API
                   # (atributo privado: pywebview no debe introspeccionarlo)

    def _al_cerrar():
        # apaga el servidor de medios loopback (reproductor de vídeo) al salir
        try:
            api.cerrar()
        except Exception:
            pass

    try:
        eventos = getattr(win, "events", None)
        if eventos is not None:
            eventos.closed += _al_cerrar
    except Exception:
        pass  # versiones antiguas sin EventContainer: el proceso muere igual

    try:
        webview.start(debug="--debug" in sys.argv)
    except Exception as exc:  # p. ej. runtime WebView2 ausente
        print(f"No se pudo abrir la ventana: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())