"""Esqueleto del repositorio de un producto: ramas, pipeline con las gates del QE y evaluador.

El stack lo decide el Architect; hasta entonces el pipeline solo comprueba gitflow y que no haya
código sin stack declarado. En cuanto se declara (qa/stack.json), todas las gates son obligatorias.
"""

from __future__ import annotations

import json
import shutil
from importlib import resources
from pathlib import Path

from factory.quality.gates import export_plan, floor_plan

TEMPLATE_FILES = (
    "README.md",
    ".gitignore",
    ".github/workflows/pipeline.yml",
    "qa/README.md",
    "qa/run-phases.sh",
)


def write_skeleton(target: Path, product: str) -> list[Path]:
    """Crea el esqueleto (no sobrescribe ficheros existentes). Devuelve los ficheros creados."""
    created: list[Path] = []
    base = resources.files("factory.templates").joinpath("product")
    for rel in TEMPLATE_FILES:
        dest = target / rel
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(base.joinpath(rel).read_text(encoding="utf-8").replace("{{PRODUCT}}", product),
                        encoding="utf-8")  # fmt: skip
        if rel.endswith(".sh"):
            dest.chmod(0o755)
        created.append(dest)
    evaluator = target / "qa" / "evaluate_gates.py"
    if not evaluator.exists():
        src = resources.files("factory.quality").joinpath("standalone_evaluator.py")
        with resources.as_file(src) as p:
            shutil.copyfile(p, evaluator)
        created.append(evaluator)
    gates = target / "qa" / "gates.json"
    if not gates.exists():
        gates.write_text(json.dumps(export_plan(floor_plan(product)), ensure_ascii=False, indent=2) + "\n")
        created.append(gates)
    return created


MANAGED = (
    "qa/run-phases.sh",
    "qa/generate-pages.py",  # PUB-1 (0.54.0): la web publicada se genera con la app viva
    "qa/sizes.json",  # SIZE-1 (0.68.0): duración del rendimiento según el tamaño del producto
    ".github/workflows/pipeline.yml",
    ".github/workflows/pages.yml",
)


def refresh_managed_files(target: Path, product: str) -> None:
    """Ficheros que son de la fábrica, no del producto: se reescriben siempre con la versión vigente."""
    base = resources.files("factory.templates").joinpath("product")
    for rel in MANAGED:
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(base.joinpath(rel).read_text(encoding="utf-8").replace("{{PRODUCT}}", product),
                        encoding="utf-8")  # fmt: skip
        if rel.endswith(".sh"):
            dest.chmod(0o755)
    src = resources.files("factory.quality").joinpath("standalone_evaluator.py")
    with resources.as_file(src) as p:
        shutil.copyfile(p, target / "qa" / "evaluate_gates.py")
    current_ratchets(target / "qa" / "gates.json")


def current_ratchets(gates: Path) -> bool:
    """MUT-1 (0.111.0): los trinquetes son reglas de la fábrica, no del producto. gates.json se escribía al
    crear el producto y nunca se ponían al día (ine-explorer seguía con la mutación a tolerancia 0)."""
    from factory.quality.ratchet import RATCHETS

    if not gates.is_file():
        return False
    plan = json.loads(gates.read_text(encoding="utf-8"))
    fresh = [r.model_dump() for r in RATCHETS]
    if plan.get("ratchets") == fresh:
        return False
    plan["ratchets"] = fresh
    gates.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return True
