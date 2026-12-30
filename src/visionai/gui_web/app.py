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


def _limites_escritorio_virtual() -> tuple[int, int, int, int]:
    """Devuelve `(vx, vy, vw, vh)` del escritorio virtual (multi-monitor)."""
    if sys.platform == "win32":
        try:
            import ctypes
            u32 = ctypes.windll.user32
            vx = int(u32.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
            vy = int(u32.GetSystemMetrics(77))  # SM_YVIRTUALSCREEN
            vw = int(u32.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
            vh = int(u32.GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN
            if vw >= 800 and vh >= 600:
                return vx, vy, vw, vh
        except Exception:
            pass
    return 0, 0, 1920, 1080


def _leer_geometria_ventana(api: Api) -> tuple[int, int, int | None, int | None, bool]:
    """Restaura `(width, height, x, y, maximized)` desde `gui_settings.json`,
    acotado a los límites del escritorio virtual actual para nunca abrir fuera de pantalla."""
    vx, vy, vw, vh = _limites_escritorio_virtual()
    def_w, def_h = 1360, 860
    try:
        data = api._leer_ajustes()
    except Exception:
        return def_w, def_h, None, None, False
    try:
        w = int(data.get("win_w") or def_w)
        h = int(data.get("win_h") or def_h)
    except (TypeError, ValueError):
        w, h = def_w, def_h
    w = max(1100, min(w, max(1100, vw)))
    h = max(700, min(h, max(700, vh)))
    x: int | None = None
    y: int | None = None
    raw_x, raw_y = data.get("win_x"), data.get("win_y")
    if raw_x is not None and raw_y is not None:
        try:
            cx, cy = int(raw_x), int(raw_y)
            # Comprobar que al menos una zona útil de la ventana es visible en el escritorio actual
            if cx >= (vx - 60) and cy >= (vy - 10) and (cx + 220) <= (vx + vw) and (cy + 140) <= (vy + vh):
                x, y = cx, cy
        except (TypeError, ValueError):
            x, y = None, None
    maximizada = bool(data.get("win_max", False))
    return w, h, x, y, maximizada


def _capturar_geometria_ventana(api: Api, win) -> dict | None:
    """Lee el tamaño, posición normal y estado maximizado actual de la ventana."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class _WINDOWPLACEMENT(ctypes.Structure):
                _fields_ = [
                    ("length", wintypes.UINT),
                    ("flags", wintypes.UINT),
                    ("showCmd", wintypes.UINT),
                    ("ptMinPosition", wintypes.POINT),
                    ("ptMaxPosition", wintypes.POINT),
                    ("rcNormalPosition", wintypes.RECT),
                ]

            hwnd = api._hwnd() if hasattr(api, "_hwnd") else None
            if hwnd:
                wp = _WINDOWPLACEMENT()
                wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
                if ctypes.windll.user32.GetWindowPlacement(int(hwnd), ctypes.byref(wp)):
                    rc = wp.rcNormalPosition
                    w = int(rc.right - rc.left)
                    h = int(rc.bottom - rc.top)
                    if w >= 600 and h >= 400:
                        return {
                            "win_w": w,
                            "win_h": h,
                            "win_x": int(rc.left),
                            "win_y": int(rc.top),
                            "win_max": bool(wp.showCmd == 3),  # SW_SHOWMAXIMIZED
                        }
        except Exception:
            pass
    try:
        w = int(getattr(win, "width", 0) or 0)
        h = int(getattr(win, "height", 0) or 0)
        x = getattr(win, "x", None)
        y = getattr(win, "y", None)
        if w >= 600 and h >= 400:
            out = {"win_w": w, "win_h": h, "win_max": False}
            if x is not None and y is not None:
                out["win_x"] = int(x)
                out["win_y"] = int(y)
            return out
    except Exception:
        pass
    return None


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


class _JsApiBridge:
    """Expone a pywebview solo los métodos públicos invocables de Api.

    Evita que la introspección recursiva de pywebview registre cientos de
    métodos internos de atributos Path (`salida`, `ruta_catalogo`, etc.),
    reduciendo un ~70 % el payload JS inyectado al arrancar.
    """

    def __init__(self, api: Api) -> None:
        for nombre in dir(api):
            if nombre.startswith("_"):
                continue
            try:
                attr = getattr(api, nombre)
            except Exception:
                continue
            if callable(attr):
                setattr(self, nombre, attr)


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

    # Cargar index.html vía file:/// en lugar de ruta local evita arrancar el
    # servidor HTTP BottleServer en el puerto fijo 42001 (sin colisiones ni
    # cabeceras no-store); WebView2 lee CSS/JS/fuentes en paralelo desde disco.
    webview.settings["ALLOW_FILE_URLS"] = True
    url_inicial = INDEX.as_uri()
    if args.connect:
        qs = urllib.parse.urlencode({"connect": str(args.connect).strip()})
        url_inicial = f"{url_inicial}?{qs}"

    win_w, win_h, win_x, win_y, win_max = _leer_geometria_ventana(api)
    win = webview.create_window(
        "Saturn",
        url_inicial,
        js_api=_JsApiBridge(api),
        width=win_w,
        height=win_h,
        x=win_x,
        y=win_y,
        min_size=(1100, 700),
        background_color=bg_inicial,
        text_select=True,
        frameless=False,
        easy_drag=False,
        shadow=True,
        hidden=True,
    )
    api._window = win
    _revelada = threading.Event()
    _geom_guardada = threading.Event()

    def _guardar_geometria():
        if _geom_guardada.is_set():
            return
        geom = _capturar_geometria_ventana(api, win)
        if geom:
            _geom_guardada.set()
            try:
                api._escribir_ajustes(**geom)
            except Exception:
                pass

    def _preparar_chrome_ventana():
        try:
            if ICONO_ICO.is_file():
                api.aplicar_icono(str(ICONO_ICO))
            api._barra_integrada = bool(api._hg.activar_barra_integrada(win))
            if tema_inicial != "hyperglass":
                api.pintar_titulo(_hex_a_colorref(bg_inicial), modo_inicial != "claro")
        except Exception:
            pass

    def _revelar_ventana():
        if _revelada.is_set():
            return
        _revelada.set()
        try:
            win.show()
            if win_max and hasattr(win, "maximize"):
                win.maximize()
        except Exception:
            pass
        if tema_inicial == "hyperglass":
            threading.Thread(
                target=lambda: api.hyperglass_activar(True, modo_inicial != "claro"),
                daemon=True,
                name="hyperglass-init",
            ).start()

    def _al_mostrar():
        _preparar_chrome_ventana()
        # Respaldo seguro: si WebView2 tarda de más, mostrar la ventana tras 2,2 s
        threading.Timer(2.2, _revelar_ventana).start()

    def _al_cerrar():
        _guardar_geometria()
        try:
            api.cerrar()
        except Exception:
            pass

    try:
        eventos = getattr(win, "events", None)
        if eventos is not None:
            if hasattr(eventos, "closing"):
                eventos.closing += _guardar_geometria
            eventos.closed += _al_cerrar
            if hasattr(eventos, "shown"):
                eventos.shown += _al_mostrar
            if hasattr(eventos, "before_load"):
                eventos.before_load += _revelar_ventana
            elif hasattr(eventos, "loaded"):
                eventos.loaded += _revelar_ventana
    except Exception:
        _revelar_ventana()

    # Precalentar en paralelo mientras arranca WebView2: servidor loopback de miniaturas,
    # estado del catálogo y primera página de la galería (evita esperar a SQLite al pintar).
    # Después de revelar la ventana, precarga en segundo plano las demás pestañas para
    # que Personas, Duplicados, Carpetas, Mejorar IA y Ajustes abran al instante.
    def _prewarm_y_servidor():
        try:
            api._servidor_media()
        except Exception:
            pass
        try:
            api.estado()
        except Exception:
            pass
        try:
            api.listar({"orden": "recientes", "limite": 120, "offset": 0})
        except Exception:
            pass
        try:
            if api._cfg_servidor().get("auto_iniciar"):
                api.servidor_iniciar()
        except Exception:
            pass

        # Esperar a que la ventana esté visible y la galería inicial haya pintado
        _revelada.wait(timeout=3.0)
        import time as _time
        _time.sleep(0.35)
        for paso in (
            api.facetas,
            api.personas_lista,
            api.duplicados,
            api.carpetas_vinculadas,
            api.gestor_raices,
            lambda: api.gestor_listar("", "nombre", False, "todos", ""),
            lambda: api.galeria_indice_tematicas({}),
            api.caches_tamano,
            api.hardware_info,
        ):
            if getattr(api, "_cerrado", False):
                break
            try:
                paso()
            except Exception:
                pass

    threading.Thread(target=_prewarm_y_servidor, daemon=True, name="media-prewarm").start()

    try:
        # Perfil persistente de WebView2: evita recrear el perfil de Chromium, la caché
        # de shaders GPU y el bytecode V8 en %TEMP% en cada arranque (~1,5-2,5 s menos)
        # y conserva localStorage (tema, barra colapsada, parámetros HyperGlass) al instante.
        wv_cache = api.salida / "webview2_cache"
        try:
            wv_cache.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        start_kw: dict = {
            "debug": bool(args.debug),
            "private_mode": False,
            "storage_path": str(wv_cache),
        }
        if ICONO_ICO.is_file():
            start_kw["icon"] = str(ICONO_ICO)
        webview.start(**start_kw)
    except Exception as exc:
        print(f"No se pudo abrir la ventana: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
