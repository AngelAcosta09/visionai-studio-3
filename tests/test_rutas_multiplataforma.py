"""Las rutas del gestor respetan el separador de cada plataforma (regresión macOS/Linux)."""
from __future__ import annotations

import os

import pytest

from visionai.gui_web.api_gestor import _esta_dentro, _limpiar_ruta, _norm_ruta


def test_rutas_windows_conservan_su_formato():
    assert _limpiar_ruta('"F:/Fotos/2026/"') == "F:\\Fotos\\2026"
    assert _limpiar_ruta("F:") == "F:\\"
    assert _limpiar_ruta("\\\\NAS\\Fotos\\") == "\\\\NAS\\Fotos"


@pytest.mark.skipif(os.name == "nt", reason="rutas POSIX")
def test_rutas_posix_no_se_convierten_a_barra_invertida():
    assert _limpiar_ruta("/Users/ana/Fotos/") == "/Users/ana/Fotos"
    assert _limpiar_ruta("/") == "/"
    assert _esta_dentro(_norm_ruta("/Users/ana/Fotos/x.jpg"), _norm_ruta("/Users/ana/Fotos"))
    assert not _esta_dentro(_norm_ruta("/Users/ana/Fotos2"), _norm_ruta("/Users/ana/Fotos"))
    assert _esta_dentro("/Users", "/")
