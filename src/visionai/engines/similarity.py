"""Ordenación por similitud visual dentro de cada temática (Fase 5.3 / Fase 6.3).

Regla de capas AST: `engines/` nunca importa `core/`, `gui/` ni `gui_web/`.
Delega en `rust_bridge.order_by_similarity` (Rust cuando está compilado;
fallback determinista en Python puro en caso contrario).
"""
from __future__ import annotations

import numpy as np

from . import rust_bridge


def order_by_similarity(ids: list[int], embeddings: dict[int, np.ndarray]) -> list[int]:
    """Ordena `ids` de forma determinista encadenando vecinos más similares por coseno."""
    return rust_bridge.order_by_similarity(ids, embeddings)
