"""TEMP-1 (0.142.0): borrar una carpeta temporal nunca bloquea una parte."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "factory"


def test_every_temporary_folder_tolerates_cleanup_errors() -> None:
    """En FACT-62 la prueba previa no pudo borrar su copia del repositorio («Directory not empty»: un proceso
    de las fases seguía escribiendo) y la parte se bloqueó por «error interno», con QE y PO de acuerdo. El
    QE ya lo tenía resuelto con `ignore_cleanup_errors`; aquí se comprueban todas las carpetas temporales."""
    missing = [
        f"{path.relative_to(SRC)}:{n}"
        for path in sorted(SRC.rglob("*.py"))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"TemporaryDirectory\(", line) and "ignore_cleanup_errors=True" not in line
    ]
    assert not missing, f"carpetas temporales que pueden bloquear una parte al borrarse: {missing}"
