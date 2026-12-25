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
from .themes_registry import fondo_tema

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX = WEB_DIR / "index.html"
ICONO_ICO = WEB_DIR / "assets" / "visionai.ico"
APP_USER_MODEL_ID = "VisionAI.Studio.3"


def _fijar_app_user_model_id() -> None:
    """Registra un AppUserModelID propio en Windows para que la barra de tareas
    muestre el icono de VisionAI en lugar del icono genérico de Python."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _hex_a_colorref(hex_rgb: str) -> int:
    s = hex_rgb.lstrip("#")
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return (b << 16) | (g << 8) | r


def _color_fondo_inicial(api: Api) -> str:
    try:
        aj = api._ajustes_web()
        return fondo_tema(aj.get("tema", "aurora"), aj.get("modo", "oscuro"))
    except Exception:
        return "#1A1626"


def main() -> int:
    _fijar_app_user_model_id()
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
            if ICONO_ICO.is_file():
                api.aplicar_icono(str(ICONO_ICO))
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
        start_kw: dict = {"debug": "--debug" in sys.argv}
        if ICONO_ICO.is_file():
            start_kw["icon"] = str(ICONO_ICO)
        webview.start(**start_kw)
    except Exception as exc:  # p. ej. runtime WebView2 ausente
        print(f"No se pudo abrir la ventana: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())