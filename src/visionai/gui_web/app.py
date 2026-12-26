"""Ventana nativa y modo servidor remoto de Saturn (pywebview/WebView2 en Windows).

Renderiza `web/index.html` y expone la API real del catálogo a JavaScript (`api.py`).
También puede operar como servidor remoto en red local/VPN para acceder a la
conectar otros dispositivos y aprovechar la GPU y almacenamiento de este equipo.

Uso:
  python -m visionai.gui_web                          (ventana normal)
  python -m visionai.gui_web --debug                  (con DevTools)
  python -m visionai.gui_web --server [--port 8765]   (servidor headless sin ventana)
  python -m visionai.gui_web --connect http://IP:8765 (conectar directo a servidor remoto)
"""
from __future__ import annotations

import argparse
import signal
import sys
import threading
import urllib.parse
from pathlib import Path

from .api import Api
from .themes_registry import fondo_tema

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX = WEB_DIR / "index.html"
ICONO_ICO = WEB_DIR / "assets" / "visionai.ico"
APP_USER_MODEL_ID = "Saturn.App"


def _fijar_app_user_model_id() -> None:
    """Registra un AppUserModelID propio en Windows para que la barra de tareas
    muestre el icono de Saturn en lugar del icono genérico de Python."""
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


def _parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="saturn", add_help=True)
    ap.add_argument("--debug", action="store_true", help="Abre WebView2 con DevTools")
    ap.add_argument("--server", action="store_true", help="Ejecuta Saturn en modo servidor sin ventana (headless)")
    ap.add_argument("--port", type=int, default=None, help="Puerto TCP del servidor (por defecto 8765)")
    ap.add_argument("--bind", type=str, default=None, help="Interfaz de escucha (p. ej. 127.0.0.1 o IP de Tailscale/LAN)")
    ap.add_argument("--pin", type=str, default=None, help="Clave/PIN de acceso temporal (no se guarda en ajustes)")
    ap.add_argument("--read-only", action="store_true", help="Fuerza modo solo lectura temporal para esta sesión")
    ap.add_argument("--connect", type=str, default=None, help="Conecta directamente a otro servidor Saturn (URL)")
    args, _unknown = ap.parse_known_args(argv)
    return args


def _ejecutar_servidor_headless(args: argparse.Namespace) -> int:
    api = Api()
    res = api.servidor_iniciar(
        puerto=args.port,
        bind_host=args.bind,
        clave_temporal=(str(args.pin).strip() if args.pin else None),
        solo_lectura_temporal=(True if args.read_only else None),
        persistir_puerto=False,
    )
    if not res.get("ok"):
        print(f"No se pudo iniciar el servidor Saturn: {res.get('mensaje')}", file=sys.stderr)
        api.cerrar()
        return 1

    print("=" * 60)
    print(f"  Saturn Server activo — {res['nombre']}")
    print("=" * 60)
    for u in (res.get("urls") or []):
        print(f"  [{u['tipo']}]  {u['url']}")
    print(f"  [Local]              {res['url_local']}")
    print(f"  Clave / PIN:         {res['clave']}")
    modo_txt = "Solo lectura" if res["solo_lectura"] else "Completo (edición + GPU/IA remota)"
    print(f"  Permisos:            {modo_txt}")
    print("  Pulsa Ctrl+C para detener el servidor.")
    print("=" * 60, flush=True)

    parar = threading.Event()

    def _sig(_signum, _frame):
        parar.set()

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _sig)
            except Exception:
                pass

    try:
        while not parar.is_set():
            parar.wait(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        print("\nDeteniendo servidor Saturn…", flush=True)
        api.cerrar()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    if args.server:
        return _ejecutar_servidor_headless(args)

    import webview

    _fijar_app_user_model_id()
    api = Api()
    bg_inicial = _color_fondo_inicial(api)
    try:
        _aj_ini = api._ajustes_web()
        tema_inicial = _aj_ini.get("tema", "aurora")
        modo_inicial = _aj_ini.get("modo", "oscuro")
    except Exception:
        tema_inicial = "aurora"
        modo_inicial = "oscuro"

    url_inicial = str(INDEX)
    if args.connect:
        qs = urllib.parse.urlencode({"connect": str(args.connect).strip()})
        url_inicial = f"{INDEX.as_uri()}?{qs}"

    win = webview.create_window(
        "Saturn",
        url_inicial,
        js_api=api,
        width=1360,
        height=860,
        min_size=(1100, 700),
        background_color=bg_inicial,
        text_select=True,
        frameless=False,
        easy_drag=False,
        shadow=True,
    )
    api._window = win

    def _al_mostrar():
        try:
            if ICONO_ICO.is_file():
                api.aplicar_icono(str(ICONO_ICO))
            if tema_inicial == "hyperglass":
                api.hyperglass_activar(True, modo_inicial != "claro")
            else:
                api.pintar_titulo(_hex_a_colorref(bg_inicial), modo_inicial != "claro")
        except Exception:
            pass

    def _al_cerrar():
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
        pass

    # Precalentar el servidor loopback de miniaturas (y auto-iniciar servidor LAN si está activado)
    def _prewarm_y_servidor():
        api._servidor_media()
        try:
            if api._cfg_servidor().get("auto_iniciar"):
                api.servidor_iniciar()
        except Exception:
            pass

    threading.Thread(target=_prewarm_y_servidor, daemon=True, name="media-prewarm").start()

    try:
        start_kw: dict = {"debug": bool(args.debug)}
        if ICONO_ICO.is_file():
            start_kw["icon"] = str(ICONO_ICO)
        webview.start(**start_kw)
    except Exception as exc:
        print(f"No se pudo abrir la ventana: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
