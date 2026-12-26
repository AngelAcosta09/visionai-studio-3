"""Registro único y extensible de temas visuales para VisionAI Studio 3.

Fuente única de verdad compartida entre:
- `gui_web/app.py` (color de fondo inicial de la ventana nativa WebView2),
- `gui_web/api.py` (validación y persistencia en `gui_settings.json` + API `temas_lista`),
- `gui_web/web/js/themes.js` (inyección automática de CSS, puntos de la barra superior y tarjetas de Ajustes).

Para añadir un tema nuevo (p. ej. estilo Vaporwave, Horror Neo, Cyberpunk, etc.)
basta con colocar un archivo `.json` en `web/themes/custom/` siguiendo la
plantilla `_plantilla_tema.json.example`, sin editar Python, HTML ni JS.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

WEB_THEMES_DIR = Path(__file__).resolve().parent / "web" / "themes"
REGISTRY_PATH = WEB_THEMES_DIR / "registry.json"
CUSTOM_THEMES_DIR = WEB_THEMES_DIR / "custom"

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TOKEN_RE = re.compile(r"^--[a-zA-Z0-9_-]{1,48}$")

# Fallback mínimo en memoria si faltara registry.json en un entorno sintético
_FALLBACK_TEMAS: list[dict] = [
    {"id": "aurora", "nombre": "Aurora", "descripcion": "Cristal suave y lavanda",
     "muestra": "linear-gradient(135deg,#8F86B8,#B4A6D6)",
     "fondos": {"oscuro": "#1A1626", "claro": "#F4F0E7"}},
    {"id": "vaporwave", "nombre": "Vaporwave", "descripcion": "Neón rosa y cian retro 80s",
     "muestra": "linear-gradient(135deg,#FF00FF,#00F3FF)",
     "fondos": {"oscuro": "#0d0221", "claro": "#F7F2FB"}},
    {"id": "neu", "nombre": "Neumorphism", "descripcion": "Relieve táctil minimalista",
     "muestra": "linear-gradient(135deg,#cfd8e6,#e6ecf5)",
     "fondos": {"oscuro": "#26292F", "claro": "#e0e5ec"}},
    {"id": "hneu", "nombre": "Horror Neo", "descripcion": "Obsidiana y carmesí visceral",
     "muestra": "linear-gradient(135deg,#2a0505,#DC143C)",
     "fondos": {"oscuro": "#1A0000", "claro": "#E4DCD2"}},
    {"id": "hyperglass", "nombre": "HyperGlass", "descripcion": "Cristal óptico GPU en vivo, refracción real y lentes claras",
     "muestra": "linear-gradient(135deg,#101014 0%,#24252C 34%,#B49BFF 52%,#E4E6EC 76%,#FFFFFF 100%)",
     "fondos": {"oscuro": "#16161A", "claro": "#F0F0F3"}},
]


def _sanear_tokens(raw) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in raw.items():
        ks = str(k).strip()
        vs = str(v).strip()
        if _TOKEN_RE.fullmatch(ks) and vs and len(vs) <= 400 and "}" not in vs and "</style" not in vs.lower():
            out[ks] = vs
    return out


def _normalizar_tema(raw: dict, *, personalizado: bool = False) -> dict | None:
    if not isinstance(raw, dict):
        return None
    tid = str(raw.get("id") or "").strip().lower()
    if not _ID_RE.fullmatch(tid):
        return None
    nombre = str(raw.get("nombre") or tid).strip()[:48]
    desc = str(raw.get("descripcion") or "").strip()[:120]
    muestra = str(raw.get("muestra") or "").strip()[:160]
    fondos_raw = raw.get("fondos") if isinstance(raw.get("fondos"), dict) else {}
    f_osc = str(fondos_raw.get("oscuro") or "#1A1626").strip()
    f_cla = str(fondos_raw.get("claro") or "#F4F0E7").strip()
    if not _HEX_RE.fullmatch(f_osc):
        f_osc = "#1A1626"
    if not _HEX_RE.fullmatch(f_cla):
        f_cla = "#F4F0E7"
    tok_raw = raw.get("tokens") if isinstance(raw.get("tokens"), dict) else {}
    tok_osc = _sanear_tokens(tok_raw.get("oscuro"))
    tok_cla = _sanear_tokens(tok_raw.get("claro"))
    css_extra = str(raw.get("css_extra") or "").strip()
    if "</style" in css_extra.lower() or len(css_extra) > 16000:
        css_extra = ""
    return {
        "id": tid,
        "nombre": nombre,
        "descripcion": desc,
        "muestra": muestra or f"linear-gradient(135deg,{f_osc},{f_cla})",
        "fondos": {"oscuro": f_osc, "claro": f_cla},
        "tokens": {"oscuro": tok_osc, "claro": tok_cla},
        "css_extra": css_extra,
        "personalizado": bool(personalizado),
    }


def cargar_temas_base() -> list[dict]:
    """Temas integrados desde `web/themes/registry.json`."""
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        lista = data.get("temas") if isinstance(data, dict) else None
        if isinstance(lista, list):
            out = [t for raw in lista if (t := _normalizar_tema(raw, personalizado=False))]
            if out:
                return out
    except (OSError, ValueError):
        pass
    return [_normalizar_tema(t, personalizado=False) for t in _FALLBACK_TEMAS if _normalizar_tema(t)]


def cargar_temas(custom_dir: Path | None = None) -> list[dict]:
    """Devuelve temas integrados + todos los temas `.json` de `custom/`."""
    base = cargar_temas_base()
    por_id = {t["id"]: t for t in base}
    orden = [t["id"] for t in base]

    carp = custom_dir if custom_dir is not None else CUSTOM_THEMES_DIR
    if carp.is_dir():
        for ruta in sorted(carp.glob("*.json")):
            if ruta.name.startswith("_"):
                continue
            try:
                raw = json.loads(ruta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            tema = _normalizar_tema(raw, personalizado=True)
            if tema is None:
                continue
            if tema["id"] not in por_id:
                orden.append(tema["id"])
            por_id[tema["id"]] = tema
    return [por_id[k] for k in orden]


def mapa_temas(custom_dir: Path | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """Devuelve `(id -> nombre, nombre -> id)` incluyendo temas personalizados."""
    temas = cargar_temas(custom_dir=custom_dir)
    por_id = {t["id"]: t["nombre"] for t in temas}
    por_nom = {t["nombre"]: t["id"] for t in temas}
    return por_id, por_nom


def resolver_tema_id(valor, custom_dir: Path | None = None) -> str:
    """Acepta tanto un id (`'vaporwave'`) como un nombre (`'Vaporwave'`).
    Migra el tema retirado `'glass'` / `'Liquid Glass'` a `'hyperglass'`."""
    s = str(valor or "").strip()
    if not s:
        return "aurora"
    s_low = s.lower()
    if s_low in ("glass", "liquid glass"):
        return "hyperglass"
    por_id, por_nom = mapa_temas(custom_dir=custom_dir)
    if s in por_id:
        return s
    if s in por_nom:
        return por_nom[s]
    if s_low in por_id:
        return s_low
    return "aurora"


def fondo_tema(tema: str, modo: str = "oscuro", custom_dir: Path | None = None) -> str:
    """Color hex exacto de fondo (`--app-bg`) para arranque sin destellos y barra DWM."""
    tid = resolver_tema_id(tema, custom_dir=custom_dir)
    md = "claro" if str(modo) == "claro" else "oscuro"
    for t in cargar_temas(custom_dir=custom_dir):
        if t["id"] == tid:
            return t["fondos"].get(md, "#F4F0E7" if md == "claro" else "#1A1626")
    return "#F4F0E7" if md == "claro" else "#1A1626"


# Mapas estáticos de los 5 temas integrados (compatibilidad con contratos existentes)
_BASE = cargar_temas_base()
TEMAS_WEB: dict[str, str] = {t["id"]: t["nombre"] for t in _BASE}
TEMAS_WEB_INV: dict[str, str] = {t["nombre"]: t["id"] for t in _BASE}
