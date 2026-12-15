"""Cargar los módulos de audio igual que al invocar sus scripts desde el MCP."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "fl_club"))
