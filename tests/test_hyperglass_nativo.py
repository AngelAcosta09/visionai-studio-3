"""Pruebas de contrato del motor nativo HyperGlass GPU (`rf-glass` en `visionai_rust`)."""
from __future__ import annotations

import sys
from pathlib import Path

from visionai.gui_web.api import Api
from visionai.gui_web.hyperglass_win import disponible as hg_disponible

WEB_DIR = Path(__file__).resolve().parents[1] / "src" / "visionai" / "gui_web" / "web"


def test_rust_hyperglass_bindings():
    if sys.platform != "win32":
        return
    import visionai_rust  # type: ignore[import-not-found]

    assert visionai_rust.hyperglass_available() is True
    assert hasattr(visionai_rust, "hyperglass_set_borderless")
    assert hg_disponible() is True
    assert visionai_rust.hyperglass_state(0) == "off"
    assert visionai_rust.hyperglass_capture_mode() in ("off", "session", "affinity")
    visionai_rust.hyperglass_set_look(52.0, 50.0, 67.0, 62.0)


def test_api_hyperglass_contrato_sin_ventana(tmp_path):
    api = Api(catalogo=tmp_path / "catalog.db", salida=tmp_path / "salida")
    try:
        est = api.estado()
        assert "hyperglass_nativo" in est
        assert any(t["id"] == "hyperglass" for t in est["temas"])

        hg_est = api.hyperglass_estado()
        assert hg_est["ok"] is True
        assert hg_est["activo"] is False

        look = api.hyperglass_look(40, 55, 80, 70)
        assert look["frost"] == 40.0
        assert look["refraction"] == 80.0

        act = api.hyperglass_activar(True, True)
        assert act["activo"] is False  # sin ventana nativa no revienta

        des = api.hyperglass_activar(False, True)
        assert des["ok"] is True
        assert des["activo"] is False
    finally:
        api.cerrar()


def test_frontend_hyperglass_live_y_puente_remoto():
    css = (WEB_DIR / "app.css").read_text(encoding="utf-8") + "\n" + (WEB_DIR / "css" / "themes.css").read_text(encoding="utf-8")
    js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    bridge = (WEB_DIR / "js" / "remote_bridge.js").read_text(encoding="utf-8")

    assert "body[data-th=hyperglass].hg-live" in css
    assert "body[data-th=hyperglass].hg-live.hg-gpu-lens nav a.on" in css
    assert "sincronizarHyperGlassNativo" in js
    assert "sincronizarLensHyperGlass" in js
    assert "_hgGlassWashes" in js
    for fn in ("hyperglass_activar", "hyperglass_look", "hyperglass_lens", "hyperglass_estado"):
        assert f'"{fn}"' in bridge
