"""Punto de entrada: ``python -m visionai.gui_web`` abre la app (R8, DD-8/DD-14)."""
import sys

from .app import main

if __name__ == "__main__":
    sys.exit(main())
