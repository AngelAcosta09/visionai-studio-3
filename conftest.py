"""Hace importable el paquete src/visionai desde tests/ (F0/T03)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
