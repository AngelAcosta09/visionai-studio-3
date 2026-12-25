"""Servidor MCP local (Model Context Protocol, JSON-RPC 2.0 sobre stdio) sin dependencias externas.

Permite que cualquier agente compatible con MCP (Antigravity, Claude Code, Cursor,
Codex, Hermes, etc.) utilice VisionAI Studio 3 de forma tipada, local y segura.

Características clave:
- Arranque instantáneo: `initialize`, `ping` y `tools/list` responden en milisegundos
  sin importar ni instanciar `Api` hasta el primer `tools/call`.
- Transporte UTF-8 estricto en stdin/stdout/stderr (evita `UnicodeEncodeError` en
  Windows con code page cp1252 ante nombres cirílicos/CJK).
- Errores JSON estructurados con `traceback` completo para depuración determinista.
"""
from __future__ import annotations

import json
import sys
import traceback
from typing import Any, TextIO

from .tools import TOOL_SPECS, dispatch_tool

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "visionai-studio-3", "version": "3.1.0"}


def _forzar_utf8(*streams: Any) -> None:
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError, AttributeError):
                pass


def handle_jsonrpc_message(api_or_factory: Any, msg: dict[str, Any]) -> dict[str, Any] | None:
    """Procesa un mensaje JSON-RPC 2.0 MCP y devuelve la respuesta (o None si es notificación).

    `api_or_factory` puede ser una instancia ya abierta de `Api` o un callable sin
    argumentos que la crea de forma perezosa solo al llegar un `tools/call`.
    """
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # Notificaciones sin `id` no esperan respuesta
    if req_id is None and isinstance(method, str) and method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOL_SPECS},
        }

    if method == "tools/call":
        t_name = str(params.get("name") or "")
        t_args = params.get("arguments") or {}
        try:
            api = api_or_factory() if callable(api_or_factory) else api_or_factory
            res = dispatch_tool(api, t_name, t_args)
            is_err = isinstance(res, dict) and res.get("ok") is False
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                    "isError": is_err,
                },
            }
        except Exception as exc:
            err_payload = {
                "ok": False,
                "tool": t_name,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Método MCP no soportado: {method}"},
    }


def run_stdio_server(catalogo: str | None = None, salida: str | None = None,
                     inp: TextIO | None = None, out: TextIO | None = None) -> int:
    """Ejecuta el bucle JSON-RPC 2.0 línea a línea sobre stdin/stdout con carga perezosa de Api."""
    src = inp or sys.stdin
    dst = out or sys.stdout
    _forzar_utf8(src, dst, sys.stderr)

    kwargs: dict[str, Any] = {}
    if catalogo:
        kwargs["catalogo"] = catalogo
    if salida:
        kwargs["salida"] = salida

    estado_api: dict[str, Any] = {"inst": None}

    def _get_api() -> Any:
        if estado_api["inst"] is None:
            from ..gui_web.api import Api
            estado_api["inst"] = Api(**kwargs)
        return estado_api["inst"]

    try:
        for line in src:
            raw = line.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError as exc:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
                dst.write(json.dumps(err, ensure_ascii=False) + "\n")
                dst.flush()
                continue
            resp = handle_jsonrpc_message(_get_api, msg)
            if resp is not None:
                dst.write(json.dumps(resp, ensure_ascii=False) + "\n")
                dst.flush()
    finally:
        if estado_api["inst"] is not None:
            estado_api["inst"].cerrar()
    return 0


if __name__ == "__main__":
    raise SystemExit(run_stdio_server())
