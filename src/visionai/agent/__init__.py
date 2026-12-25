"""Interfaz oficial para agentes (CLI JSON + servidor MCP local stdio) de VisionAI Studio 3."""
from __future__ import annotations

from .tools import TOOL_SPECS, dispatch_tool

__all__ = ["TOOL_SPECS", "dispatch_tool"]
