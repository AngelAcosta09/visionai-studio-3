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
import threading
from types import MethodType
from pathlib import Path

import webview

from .api import Api

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX = WEB_DIR / "index.html"


class VlcMixin:
    """Puente VLC privado del proceso GUI, sin modificar Api ni aceptar rutas JS."""

    def _iniciar_vlc(self):
        self._vlc = None
        self._vlc_lock = threading.RLock()
        self._vlc_closed = False

    def vlc_abrir(self, file_id):
        with self._vlc_lock:
            try:
                if self._vlc_closed:
                    raise RuntimeError('El reproductor está cerrado.')
                with self._cat() as cat:
                    row = cat.get_file(int(file_id))
                    if row is None or not row['is_video'] or row['in_trash']:
                        raise ValueError('Ese vídeo no está disponible en el catálogo.')
                    path = row['path']
                if not Path(path).is_file():
                    raise FileNotFoundError('El vídeo ya no existe en disco.')
                if self._vlc is None:
                    from .vlc_player import VlcPlayer
                    self._vlc = VlcPlayer()
                return self._vlc.open(path)
            except Exception as exc:
                return {'ok': False, 'mensaje': str(exc)}

    def _vlc_call(self, method, *args):
        with self._vlc_lock:
            try:
                if self._vlc is None or self._vlc_closed:
                    raise RuntimeError('No hay ningún vídeo abierto.')
                return getattr(self._vlc, method)(*args)
            except Exception as exc:
                return {'ok': False, 'mensaje': str(exc)}

    def vlc_play(self): return self._vlc_call('play')
    def vlc_pause(self): return self._vlc_call('pause')
    def vlc_seek(self, ms): return self._vlc_call('seek', ms)
    def vlc_volumen(self, value): return self._vlc_call('volume', value)
    def vlc_silencio(self, value): return self._vlc_call('mute', value)
    def vlc_estado(self): return self._vlc_call('status')
    def vlc_stop(self):
        with self._vlc_lock:
            return self._vlc_call('stop') if self._vlc else {'ok': True}

    def usar_catalogo(self, ruta):
        with self._vlc_lock:
            result = self._vlc_original_catalogo(ruta)
            if result.get('ok') and self._vlc:
                self._vlc.stop()
            return result

    def cerrar(self):
        with self._vlc_lock:
            self._vlc_closed = True
            player, self._vlc = self._vlc, None
            if player:
                player.close()
        return self._vlc_original_cerrar()


def instalar_vlc(api):
    """Acopla métodos antes de introspección, conservando la instancia Api."""
    if getattr(api, '_vlc_instalado', False):
        return api
    api._vlc_original_cerrar = api.cerrar
    api._vlc_original_catalogo = api.usar_catalogo
    for nombre in ('_iniciar_vlc', '_vlc_call', 'vlc_abrir', 'vlc_play',
                   'vlc_pause', 'vlc_seek', 'vlc_volumen', 'vlc_silencio',
                   'vlc_estado', 'vlc_stop', 'usar_catalogo', 'cerrar'):
        setattr(api, nombre, MethodType(getattr(VlcMixin, nombre), api))
    api._iniciar_vlc()
    api._vlc_instalado = True
    return api


def main() -> int:
    api = instalar_vlc(Api())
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