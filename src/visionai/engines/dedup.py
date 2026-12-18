"""Dedup en dos etapas (DEC-2, DD-4, T13): prefiltro phash (imagehash) y
confirmación por coseno de embeddings. Agrupa casi-idénticos; la elección del
mejor (por calidad) la hace el pipeline con `quality`.

BK-tree sobre distancias Hamming para escalar el prefiltro (NFR-1, ≥10k archivos).
`engines/` no depende de `core/` ni `gui/`.
"""
from __future__ import annotations

import imagehash
import numpy as np

from .faces import load_image_oriented


def phash(ruta) -> imagehash.ImageHash:
    return imagehash.phash(load_image_oriented(ruta))


def _hamming(a, b) -> int:
    return int(a - b)


class _BKNode:
    __slots__ = ("h", "gid", "children")

    def __init__(self, h, gid):
        self.h = h
        self.gid = gid
        self.children: dict[int, "_BKNode"] = {}


def _bk_add(root, h, gid):
    if root is None:
        return _BKNode(h, gid)
    node = root
    while True:
        d = _hamming(node.h, h)
        child = node.children.get(d)
        if child is None:
            node.children[d] = _BKNode(h, gid)
            return root
        node = child


def _bk_find(root, h, t):
    """gid del primer vecino con Hamming <= t (consulta exacta por desigualdad triangular)."""
    if root is None:
        return None
    stack = [root]
    while stack:
        node = stack.pop()
        d = _hamming(node.h, h)
        if d <= t:
            return node.gid
        lo, hi = d - t, d + t
        for cd, child in node.children.items():
            if lo <= cd <= hi:
                stack.append(child)
    return None


def group_by_phash(paths, threshold: int = 10) -> list[list]:
    """Agrupa rutas cuyo phash dista <= `threshold` bits. Solo grupos con >=2 miembros."""
    root = None
    grupos: dict[int, list] = {}
    siguiente_gid = 0
    for p in paths:
        h = phash(p)
        gid = _bk_find(root, h, threshold)
        if gid is None:
            gid = siguiente_gid
            siguiente_gid += 1
        grupos.setdefault(gid, []).append(p)
        root = _bk_add(root, h, gid)
    return [g for g in grupos.values() if len(g) >= 2]


def _cos(a, b) -> float:
    if a is None or b is None:
        return 1.0
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def find_duplicates(paths, embeddings=None, phash_threshold: int = 10,
                    cosine_threshold: float = 0.9) -> list[list]:
    """Pipeline de dedup: phash (prefiltro) + coseno (confirmación opcional).
    `embeddings`: dict {str(ruta): vector} para la segunda etapa."""
    grupos = group_by_phash(paths, phash_threshold)
    if embeddings:
        out = []
        for g in grupos:
            base = embeddings.get(str(g[0]))
            keep = [p for p in g if _cos(embeddings.get(str(p)), base) >= cosine_threshold]
            if len(keep) >= 2:
                out.append(keep)
        grupos = out
    return grupos