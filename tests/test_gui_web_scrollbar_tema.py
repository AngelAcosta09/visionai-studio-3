"""La barra de desplazamiento debe estar tematizada en todos los temas.

Regresión de la regla universal (app.css, dic 2026): la scrollbar usa
var(--sb)/var(--sb-hi), definidos en los 8 bloques de tokens (4 temas × modo
claro/oscuro). Si un bloque de tema olvida esos tokens, su scrollbar caería al
gris por defecto de Windows y desentonaría. Además se fija la existencia de la
regla universal que cubre TODOS los contenedores desplazables (antes sólo
.mid-scroll/.col-right/nav/html; el visor y los diálogos quedaban fuera).
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CSS = RAIZ / "src" / "visionai" / "gui_web" / "web" / "app.css"
CSS_THEMES = RAIZ / "src" / "visionai" / "gui_web" / "web" / "css" / "themes.css"
JS = RAIZ / "src" / "visionai" / "gui_web" / "web" / "app.js"


def _leer_css_completo() -> str:
    return CSS.read_text(encoding="utf-8") + "\n" + CSS_THEMES.read_text(encoding="utf-8")


def _bloques(css: str):
    """[(selector, cuerpo), …] tras quitar comentarios (los bloques CSS no anidan)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(s.strip(), c) for s, c in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def _temas_declarados():
    js = JS.read_text(encoding="utf-8")
    m = re.search(r"TEMAS_INFO\s*=\s*\[(.*?)\];", js, re.S)
    assert m, "no se encontró TEMAS_INFO en app.js"
    return re.findall(r'\["([a-z0-9_-]+)"', m.group(1))


def test_regla_universal_de_scrollbar():
    css = CSS.read_text(encoding="utf-8")
    assert re.search(
        r"\*\s*\{[^}]*scrollbar-color:\s*var\(--sb\)\s+transparent", css,
    ), "falta la regla universal de scrollbar tematizada (*{scrollbar-color:var(--sb)…})"


def test_cada_tema_define_los_tokens_de_scrollbar():
    bl = _bloques(_leer_css_completo())
    temas = _temas_declarados()
    assert temas, "TEMAS_INFO no declaró ningún tema"

    def define_sb(cuerpos):
        return any("--sb:" in c and "--sb-hi:" in c for c in cuerpos)

    # Cada tema declarado: bloque oscuro y bloque claro con sus tokens.
    # El primer tema de TEMAS_INFO es el base: sus tokens viven en body{…} y
    # body.light{…} (no existe body[data-th=<base>]).
    for i, k in enumerate(temas):
        base = (i == 0)
        oscuros = [c for s, c in bl
                   if s == f"body[data-th={k}]" or (base and s == "body")]
        claros = [c for s, c in bl
                  if (".light" in s and f"data-th={k}" in s) or (base and s == "body.light")]
        assert oscuros, f"falta el bloque oscuro para el tema {k}"
        assert claros, f"falta el bloque claro para el tema {k}"
        assert define_sb(oscuros), f"el tema {k} (oscuro) olvida --sb/--sb-hi"
        assert define_sb(claros), f"el tema {k} (claro) olvida --sb/--sb-hi"