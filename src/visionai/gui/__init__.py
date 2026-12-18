"""Paquete GUI de VisionAI Studio 3 (customtkinter).

GUI fina sobre la API del core (T22): indexado, galería con selección, etiquetado
por lotes (T22d), correcciones faciales (T22c), álbumes, etiquetas, personas y
papelera reversible. Tema Aurora + duales (T22b) y modo claro/oscuro persistido
(D-3). Cero red en ejecución (const. #5).

Punto de entrada: `python -m visionai.gui`.
"""
from __future__ import annotations


def main() -> None:
    from .app import VisionAIApp
    app = VisionAIApp()
    app.mainloop()


__all__ = ["main"]