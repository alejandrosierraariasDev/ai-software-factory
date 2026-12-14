"""SIZE-1 (0.68.0): tamaño del producto (S, M, L, XL) y duración de sus pruebas de rendimiento.

El Arquitecto y el QE proponen cada uno un tamaño; si no coinciden, el orquestador toma el mayor. La tabla
viaja al producto como `qa/sizes.json` (fichero de la fábrica) y `qa/run-phases.sh` exporta sus variables
para que F6 las use. Los umbrales de calidad no cambian con el tamaño: solo duración e intensidad.
"""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

SIZES = ("S", "M", "L", "XL")
SIZE_FILE = "qa/size.json"
ENV_IN_F6 = "QA_SOAK_DURATION"  # un F6 que no la lee tiene sus duraciones fijas


def table() -> dict[str, Any]:
    text = resources.files("factory.templates").joinpath("product/qa/sizes.json").read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def bigger(a: str, b: str) -> str:
    """El mayor de los dos: más seguro ante la duda."""
    return a if SIZES.index(a) >= SIZES.index(b) else b
