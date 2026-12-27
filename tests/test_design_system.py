"""Guardia automática del Sistema de Diseño de Saturn (docs/DESIGN_SYSTEM.md).

Verifica contratos de calidad visual en todos los temas y hojas CSS:
1. Cero variables CSS indefinidas sin fallback en app.css / themes.css / apariencia.css.
2. Cero selectores muertos `[data-mode=...]`.
3. Contraste WCAG 2.1 AA (>= 4.5:1) en texto principal, secundario y botón primario
   para los temas con tokens hexadecimales explícitos (claro y oscuro).
4. Tokens oficiales de tipografía, espaciado, radios, controles y z-index presentes.
5. Anillo global `:focus-visible`, `prefers-reduced-motion` y 4 breakpoints oficiales.
"""
from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "src" / "visionai" / "gui_web" / "web"
APP_CSS = WEB / "app.css"
THEMES_CSS = WEB / "css" / "themes.css"
APAR_CSS = WEB / "css" / "apariencia.css"
MOBILE_CSS = WEB / "css" / "mobile.css"


def _sin_comentarios(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _hex_a_rgb(h: str) -> tuple[int, int, int]:
    s = h.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _lum_relativa(rgb: tuple[int, int, int]) -> float:
    def _lin(c: int) -> float:
        x = c / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    r, g, b = map(_lin, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contraste(c1: str, c2: str) -> float:
    l1 = _lum_relativa(_hex_a_rgb(c1))
    l2 = _lum_relativa(_hex_a_rgb(c2))
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def test_cero_variables_css_indefinidas_sin_fallback():
    full = "\n".join(p.read_text(encoding="utf-8") for p in (APP_CSS, THEMES_CSS, APAR_CSS))
    clean = _sin_comentarios(full)
    definidas = set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", clean))
    # Buscar var(--nombre) SIN coma de respaldo
    usadas_sin_fb = set(re.findall(r"var\(\s*(--[a-zA-Z0-9_-]+)\s*\)", clean))
    faltantes = sorted(usadas_sin_fb - definidas)
    assert not faltantes, f"Variables CSS usadas sin definir ni fallback: {faltantes}"


def test_cero_selectores_muertos_data_mode():
    for p in (APP_CSS, THEMES_CSS, APAR_CSS, MOBILE_CSS):
        txt = p.read_text(encoding="utf-8")
        assert "data-mode" not in txt, f"Selector muerto [data-mode=...] detectado en {p.name}"


def test_contraste_wcag_aa_en_todos_los_temas():
    clean = _sin_comentarios(
        APP_CSS.read_text(encoding="utf-8") + "\n" + THEMES_CSS.read_text(encoding="utf-8")
    )
    bloques = [(s.strip(), c) for s, c in re.findall(r"([^{}]+)\{([^{}]*)\}", clean)]

    def _tokens(pred) -> dict[str, str]:
        out: dict[str, str] = {}
        for sel, body in bloques:
            if pred(sel):
                for m in re.finditer(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);", body):
                    out[m.group(1)] = m.group(2).strip()
        return out

    temas = [
        ("aurora oscuro", lambda s: s == "body"),
        ("aurora claro", lambda s: s == "body.light"),
        ("vaporwave oscuro", lambda s: s == "body[data-th=vaporwave]"),
        ("vaporwave claro", lambda s: s == "body[data-th=vaporwave].light"),
        ("neu oscuro", lambda s: s == "body[data-th=neu]"),
        ("hneu oscuro", lambda s: s == "body[data-th=hneu]"),
        ("hneu claro", lambda s: s == "body[data-th=hneu].light"),
        ("hyperglass oscuro", lambda s: s == "body[data-th=hyperglass]"),
        ("hyperglass claro", lambda s: s == "body[data-th=hyperglass].light"),
    ]
    es_hex = re.compile(r"^#[0-9a-fA-F]{3,6}$")
    for nombre, pred in temas:
        t = _tokens(pred)
        bg = t.get("--app-bg", "")
        tx = t.get("--tx", "")
        mu = t.get("--mu", "")
        acc1 = t.get("--acc1", "")
        acc2 = t.get("--acc2", "")
        ink = t.get("--acc-ink", "")
        if es_hex.match(bg) and es_hex.match(tx):
            ratio = _contraste(tx, bg)
            assert ratio >= 4.5, f"{nombre}: --tx/--app-bg = {ratio:.2f} (< 4.5)"
        if es_hex.match(bg) and es_hex.match(mu):
            ratio = _contraste(mu, bg)
            assert ratio >= 4.5, f"{nombre}: --mu/--app-bg = {ratio:.2f} (< 4.5)"
        if es_hex.match(acc1) and es_hex.match(ink):
            ratio = _contraste(ink, acc1)
            assert ratio >= 4.5, f"{nombre}: --acc-ink/--acc1 = {ratio:.2f} (< 4.5)"
        if es_hex.match(acc2) and es_hex.match(ink):
            ratio = _contraste(ink, acc2)
            assert ratio >= 4.5, f"{nombre}: --acc-ink/--acc2 = {ratio:.2f} (< 4.5)"


def test_tokens_oficiales_foco_y_breakpoints():
    css = APP_CSS.read_text(encoding="utf-8")
    for tok in (
        "--fs-2xs", "--fs-xs", "--fs-sm", "--fs-md", "--fs-lg", "--fs-xl", "--fs-2xl",
        "--sp-1", "--sp-2", "--sp-3", "--sp-4", "--sp-5", "--sp-6",
        "--r-xs", "--r-sm", "--r-md", "--r-lg", "--r-pill",
        "--ctl-h-xs", "--ctl-h-sm", "--ctl-h-md",
        "--z-base", "--z-sticky", "--z-topbar", "--z-floating",
        "--z-popover", "--z-modal", "--z-toast", "--z-critical",
    ):
        assert f"{tok}:" in css, f"Falta token oficial del sistema de diseño: {tok}"

    assert ":focus-visible" in css, "Falta anillo global de foco :focus-visible"
    assert "prefers-reduced-motion" in css, "Falta soporte prefers-reduced-motion"

    # Solo los 4 breakpoints oficiales en app.css
    anchos = {int(x) for x in re.findall(r"@media\s*\(\s*max-width\s*:\s*(\d+)px\s*\)", css)}
    assert anchos <= {640, 768, 1080}, f"Breakpoints fuera de la escala oficial (640/768/1080): {sorted(anchos)}"
