"""Versión de la metodología (fichero VERSION de la fábrica)."""

from __future__ import annotations

from pathlib import Path


def methodology_version() -> str:
    for base in (Path.cwd(), *Path(__file__).resolve().parents):
        f = base / "VERSION"
        if f.is_file():
            return f.read_text().strip()
    return "desconocida"
