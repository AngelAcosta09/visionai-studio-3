"""Lanzador sin consola de VisionAI Studio 3 (para pythonw.exe).

Elimina la ventana/rectángulo negro que aparecía al abrir desde el acceso
directo: el .bat lanzaba `python.exe` (de consola), y la consola se quedaba
detrás de la ventana de la app. Este lanzador se ejecuta con `pythonw.exe`
(sin consola), configura sys.path y, si el arranque falla, registra el error
en `salida/error.log` Y muestra un diálogo con el motivo — nunca "no pasa
nada" en silencio.

Uso:  .venv\\Scripts\\pythonw.exe launcher.pyw
      (o doble clic en el acceso directo del escritorio)
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
SRC = RAIZ / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _log_error(texto: str) -> None:
    try:
        salida = RAIZ / "salida"
        salida.mkdir(parents=True, exist_ok=True)
        with open(salida / "error.log", "a", encoding="utf-8") as fh:
            fh.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n{texto}\n")
    except OSError:
        pass


def main() -> int:
    try:
        from visionai.gui_web import app
        return app.main()
    except SystemExit:
        raise
    except BaseException:
        texto = traceback.format_exc()
        _log_error(texto)
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(  # noqa: SLF001 — solo Windows
                0,
                "VisionAI Studio 3 no pudo arrancar.\n\n" + texto[-1400:],
                "VisionAI Studio 3 — error de arranque",
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())