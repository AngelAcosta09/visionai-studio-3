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

# Color exacto de fondo (--app-bg) por (tema, modo) para que la ventana nativa
# arranque desde el primer milisegundo con el color del tema guardado, evitando
# cualquier destello blanco o del tema Aurora antes de que cargue JS.
_FONDOS_TEMA = {
    ("aurora", "oscuro"): "#1A1626",
    ("aurora", "claro"): "#F4F0E7",
    ("vaporwave", "oscuro"): "#0d0221",
    ("vaporwave", "claro"): "#F7F2FB",
    ("neu", "oscuro"): "#26292F",
    ("neu", "claro"): "#e0e5ec",
    ("hneu", "oscuro"): "#1A0000",
    ("hneu", "claro"): "#E4DCD2",
    ("glass", "oscuro"): "#080B12",
    ("glass", "claro"): "#EEF2F7",
}


def _hex_a_colorref(hex_rgb: str) -> int:
    s = hex_rgb.lstrip("#")
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return (b << 16) | (g << 8) | r


def _color_fondo_inicial(api: Api) -> str:
    try:
        aj = api._ajustes_web()
        return _FONDOS_TEMA.get((aj.get("tema", "aurora"), aj.get("modo", "oscuro")), "#1A1626")
    except Exception:
        return "#1A1626"


def main() -> int:
    api = Api()
    bg_inicial = _color_fondo_inicial(api)
    try:
        modo_inicial = api._ajustes_web().get("modo", "oscuro")
    except Exception:
        modo_inicial = "oscuro"
    win = webview.create_window(
        "VisionAI",
        str(INDEX),
        js_api=api,
        width=1360,
        height=860,
        min_size=(1100, 700),
        background_color=bg_inicial,
        text_select=True,
        # Chrome nativo del SO (Snap Layouts, Aero Snap, redimensionado y
        # animaciones nativas en Windows 11). `api.pintar_titulo()` tiñe la
        # barra nativa vía DWM para seguir el tema y modo activos.
        frameless=False,
        easy_drag=False,
        shadow=True,
    )
    api._window = win  # diálogos nativos de carpeta/archivo desde la API
                   # (atributo privado: pywebview no debe introspeccionarlo)

    def _al_mostrar():
        try:
            api.pintar_titulo(_hex_a_colorref(bg_inicial), modo_inicial != "claro")
        except Exception:
            pass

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
            if hasattr(eventos, "shown"):
                eventos.shown += _al_mostrar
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