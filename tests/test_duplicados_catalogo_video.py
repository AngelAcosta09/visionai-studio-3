"""E2E de la ruta REAL de duplicados del catálogo con vídeos:
`duplicados_analizar()` -> fin de la tarea en background -> `duplicados()`
devuelve los grupos con los datos de vídeo que consume la UI
(video / duración / resolución / mejor copia).

Incluye una copia exacta (mismos fotogramas), un vídeo similar (11/12
fotogramas iguales) y un vídeo ajeno (gradiente, fuera del umbral phash).
Usa catálogos temporales: nunca toca el catálogo real."""
from __future__ import annotations

import time

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2", reason="OpenCV no disponible")

from visionai.core.catalog import Catalog  # noqa: E402
from visionai.gui_web.api import Api  # noqa: E402


def _escribe_video(ruta, frames, w=64, h=48, fps=10):
    writer = cv2.VideoWriter(str(ruta), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    assert writer.isOpened(), "VideoWriter no disponible en este entorno"
    for f in frames:
        writer.write(f)
    writer.release()


def _frames(n=12, semilla=0):
    rng = np.random.default_rng(semilla)
    return [rng.integers(0, 255, (48, 64, 3), dtype=np.uint8) for _ in range(n)]


def _gradiente_frames(n=12):
    """Fotogramas deterministas y muy distintos de ruido: para el vídeo «ajeno»."""
    out = []
    for i in range(n):
        x = np.linspace(0, 255, 64)[None, :]
        y = np.linspace(0, 255, 48)[:, None]
        arr = (x * y).astype(np.uint8)
        arr = np.dstack([arr, arr, arr])
        arr[i % 48, :, 0] = 255  # línea que se desplaza: contenido único
        out.append(arr)
    return out


def test_duplicados_analizar_agrupa_videos_y_devuelve_datos_ui(tmp_path):
    carp = tmp_path / "media"
    carp.mkdir()
    (tmp_path / "salida").mkdir()

    base = _frames(semilla=11)
    _escribe_video(carp / "v1.mp4", base)
    _escribe_video(carp / "v2.mp4", base)                       # copia exacta
    similar = list(base)
    similar[-1] = _frames(n=1, semilla=99)[0]                   # 11/12 fotogramas iguales
    _escribe_video(carp / "v_similar.mp4", similar)
    _escribe_video(carp / "v_ajeno.mp4", _gradiente_frames())   # ajeno (>10 bits)

    db = tmp_path / "catalog.db"
    with Catalog(db) as cat:
        for nombre in ("v1.mp4", "v2.mp4", "v_similar.mp4", "v_ajeno.mp4"):
            cat.add_file(str(carp / nombre), is_video=True, width=64, height=48,
                         duration=1.2)

    api = Api(catalogo=str(db), salida=str(tmp_path / "salida"))
    try:
        assert api.duplicados_analizar()["ok"]
        deadline = time.monotonic() + 60
        while api.progreso()["activa"] and time.monotonic() < deadline:
            time.sleep(.05)
        status = api.progreso()
        assert not status["activa"] and not status["error"], status

        result = api.duplicados()
        assert result["fuente"] == "catalogo", result
        grupos = result["grupos"]
        assert grupos, "debe detectarse al menos un grupo de vídeos duplicados"

        nombres = [{m["nombre"] for m in g["miembros"]} for g in grupos]
        # la copia exacta (v1, v2) comparte grupo (el similar puede unirse)
        assert any({"v1.mp4", "v2.mp4"} <= ng for ng in nombres), nombres
        # el ajeno nunca se cuela en el grupo de la copia exacta
        for ng in nombres:
            if {"v1.mp4", "v2.mp4"} <= ng:
                assert "v_ajeno.mp4" not in ng

        # datos que consume la UI en todos los miembros devueltos
        for g in grupos:
            for m in g["miembros"]:
                assert m["video"] is True
                assert m["duracion"] and m["duracion"] > 0
                assert m["ancho"] == 64 and m["alto"] == 48
            # exactamente una «mejor copia» por grupo
            assert sum(1 for m in g["miembros"] if m["mejor"]) == 1
    finally:
        api.cerrar()