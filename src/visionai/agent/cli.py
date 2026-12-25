"""CLI JSON determinista para que cualquier agente controle VisionAI Studio 3."""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from typing import Any

from .mcp_server import run_stdio_server
from .tools import TOOL_SPECS, dispatch_tool


def main(argv: list[str] | None = None) -> int:
    # Salida JSON siempre UTF-8: en Windows el pipe puede heredar la code page
    # ANSI (cp1252 en locales españoles) y un carácter ajeno a ella (nombres de
    # archivo cirílicos/CJK) reventaba el print con UnicodeEncodeError.
    for _s in (sys.stdin, sys.stdout, sys.stderr):
        _reconf = getattr(_s, "reconfigure", None)
        if callable(_reconf):
            try:
                _reconf(encoding="utf-8")
            except (ValueError, OSError, AttributeError):
                pass
    parser = argparse.ArgumentParser(
        prog="python -m visionai.agent",
        description="Interfaz JSON y servidor MCP local para controlar VisionAI Studio 3 desde agentes.",
    )
    parser.add_argument("--catalogo", default=None, help="Ruta opcional a catalog.db")
    parser.add_argument("--salida", default=None, help="Directorio de salida opcional")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("capabilities", help="Muestra el esquema JSON completo de todas las herramientas disponibles")
    p_call = sub.add_parser("call", help="Ejecuta una herramienta por nombre con argumentos JSON")
    p_call.add_argument("tool", help="Nombre de la herramienta (p. ej. visionai_status)")
    p_call.add_argument("--args", default="{}", help="Objeto JSON con argumentos de la herramienta")
    p_call.add_argument("--args-stdin", action="store_true", help="Leer argumentos JSON desde stdin")

    sub.add_parser("mcp", help="Inicia el servidor MCP local (JSON-RPC 2.0 sobre stdio)")

    ns = parser.parse_args(argv)
    if ns.cmd == "capabilities" or not ns.cmd:
        print(json.dumps({"ok": True, "server": "visionai-studio-3", "tools": TOOL_SPECS}, ensure_ascii=False, indent=2))
        return 0

    if ns.cmd == "mcp":
        return run_stdio_server(catalogo=ns.catalogo, salida=ns.salida)

    if ns.cmd == "call":
        try:
            raw_args = sys.stdin.read() if ns.args_stdin else ns.args
            args_dict: dict[str, Any] = json.loads(raw_args or "{}")
        except json.JSONDecodeError as exc:
            print(json.dumps({"ok": False, "error": f"JSON inválido en --args: {exc}"}, ensure_ascii=False))
            return 2

        kwargs: dict[str, Any] = {}
        if ns.catalogo:
            kwargs["catalogo"] = ns.catalogo
        if ns.salida:
            kwargs["salida"] = ns.salida
        from ..gui_web.api import Api
        api = Api(**kwargs)
        try:
            try:
                res = dispatch_tool(api, ns.tool, args_dict)
            except Exception as exc:  # noqa: BLE001 — el contrato de salida es JSON también en fallo
                print(json.dumps({
                    "ok": False,
                    "tool": ns.tool,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                }, ensure_ascii=False))
                return 1
            ok = not (isinstance(res, dict) and res.get("ok") is False)
            print(json.dumps({"ok": ok, "tool": ns.tool, "result": res}, ensure_ascii=False))
            return 0 if ok else 1
        finally:
            api.cerrar()

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
