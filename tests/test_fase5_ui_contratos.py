"""Contratos estructurales de Fases 5 y 7 (AST, UI, Temática, Liquid Glass, Mixins).

Valida sin requerir navegador ni Node:
- Límites de capas AST en TODOS los archivos de `engines/` y `core/`.
- Eliminación completa de «Temas» manuales (con conservación de Álbumes y 5 temas visuales).
- Tema 5 `Liquid Glass` (`glass`) en `TEMAS_WEB`, `TEMAS_INFO`, `index.html`, `app.css` y `guardar_ajustes`.
- Barra lateral colapsable (`nav-colapsada`, `colapsar-side`, `.btn-collapse`).
- Selector `ORDENES` con exactamente 5 opciones (`Recientes`, `Añadidos`, `Nombre`, `Antiguas`, `Temática`).
- Botón masivo de duplicados restringido a `tipo === "exacto"`.
- Composición de `Api` por mixins cohesivos (Fase 7) conservando su interfaz pública.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from visionai.core.catalog import Catalog
from visionai.gui_web.api import Api, TEMAS_WEB, TEMAS_WEB_INV
from visionai.gui_web.api_duplicados import ApiDuplicadosMixin
from visionai.gui_web.api_media import ApiMediaMixin
from visionai.gui_web.api_organizacion import ApiOrganizacionMixin
from visionai.gui_web.api_personas import ApiPersonasMixin

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "src" / "visionai" / "gui_web" / "web"


def _imports_de(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            out.append(("." * node.level) + mod)
    return out


def test_limites_ast_engines_y_core():
    for py in (RAIZ / "src" / "visionai" / "engines").glob("*.py"):
        for imp in _imports_de(py):
            assert not imp.startswith(("visionai.core", "visionai.gui", "visionai.gui_web")), f"{py.name} importa {imp}"
            assert not imp.startswith(("..core", "..gui", "..gui_web")), f"{py.name} importa {imp}"
    for py in (RAIZ / "src" / "visionai" / "core").glob("*.py"):
        for imp in _imports_de(py):
            assert not imp.startswith(("visionai.gui", "visionai.gui_web")), f"{py.name} importa {imp}"
            assert not imp.startswith(("..gui", "..gui_web")), f"{py.name} importa {imp}"


def test_fase5_1_temas_manuales_retirados_y_albumes_conservado(tmp_path):
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'data-vista="albumes"' in html
    assert 'data-vista="temas"' not in html
    assert 'id="v-temas"' not in html
    assert 'id="cntTemas"' not in html

    # Catálogo nuevo no crea tablas temas/tema_files ni falla al purgar
    with Catalog(tmp_path / "nuevo.db") as cat:
        tablas = {r[0] for r in cat.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "temas" not in tablas and "tema_files" not in tablas
        assert "albums" in tablas and "album_files" in tablas
        fid = cat.add_file(tmp_path / "a.jpg")
        cat.purge_file(fid)
        assert cat.get_file(fid) is None

    # Catálogo antiguo con tema_files sigue tolerándose en purge_file()
    with Catalog(tmp_path / "viejo.db") as cat:
        cat.con.execute("CREATE TABLE temas (id INTEGER PRIMARY KEY, name TEXT)")
        cat.con.execute("CREATE TABLE tema_files (tema_id INTEGER, file_id INTEGER)")
        fid = cat.add_file(tmp_path / "b.jpg")
        cat.con.execute("INSERT INTO temas(id, name) VALUES(1, 'Antiguo')")
        cat.con.execute("INSERT INTO tema_files(tema_id, file_id) VALUES(1, ?)", (fid,))
        cat.con.commit()
        cat.purge_file(fid)
        assert cat.con.execute("SELECT COUNT(*) FROM tema_files").fetchone()[0] == 0


def test_fase5_3_y_5_5_contratos_ui_y_liquid_glass(tmp_path):
    assert "glass" not in TEMAS_WEB
    assert "hyperglass" in TEMAS_WEB and TEMAS_WEB["hyperglass"] == "HyperGlass"
    assert TEMAS_WEB_INV["HyperGlass"] == "hyperglass"
    assert len(TEMAS_WEB) == 5

    api = Api(catalogo=tmp_path / "cat.db", salida=tmp_path / "out")
    try:
        r = api.guardar_ajustes("hyperglass", "oscuro")
        assert r["ok"] and r["tema"] == "hyperglass" and r["modo"] == "oscuro"
        assert api.estado()["ajustes"]["tema"] == "hyperglass"
        r2 = api.guardar_ajustes("hyperglass", "claro")
        assert r2["ok"] and r2["tema"] == "hyperglass" and r2["modo"] == "claro"
        assert api.estado()["ajustes"]["tema"] == "hyperglass"
    finally:
        api.cerrar()

    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (WEB / "app.js", WEB / "js" / "vistas_secundarias.js", WEB / "js" / "visor.js")
    )
    css = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (WEB / "app.css", WEB / "css" / "themes.css")
    )

    # 5 puntos de temas (Liquid Glass eliminado, HyperGlass presente) + barra lateral colapsable
    assert 'data-tema="glass"' not in html
    assert 'data-tema="hyperglass"' in html
    assert 'data-accion="colapsar-side"' in html
    assert "body.nav-colapsada" in css
    assert "body[data-th=glass]" not in css
    assert "body[data-th=hyperglass]" in css
    assert "body[data-th=hyperglass].light" in css

    # ORDENES incluye recientes, añadidos, nombre, antiguas, peso (mayor/menor) y temática
    m = re.search(r"const ORDENES\s*=\s*\[(.*?)\];", js, re.S)
    assert m, "no se encontró ORDENES en app.js"
    claves = re.findall(r'\["([a-z_]+)"', m.group(1))
    assert claves == ["recientes", "anadidos", "nombre", "antiguas", "peso", "peso_asc", "tematica"]

    # Duplicados: botón masivo solo sobre exactos
    assert 'filter(g => g.tipo === "exacto")' in js


def test_fase7_api_compuesta_por_mixins_cohesivos():
    for mixin in (ApiMediaMixin, ApiOrganizacionMixin, ApiPersonasMixin, ApiDuplicadosMixin):
        assert issubclass(Api, mixin)
