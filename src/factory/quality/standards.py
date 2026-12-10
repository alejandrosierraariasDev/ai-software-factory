"""Mínimos de calidad que el Developer cumple desde la primera entrega (0.28.0).

Los mínimos no son deuda que se paga después a base de intentos: el Developer recibe el plan de gates
del producto (los mismos umbrales que aplicará la CI) y los comandos para medirse antes de entregar.
"""

from __future__ import annotations

import json
from pathlib import Path

SELF_CHECK_PHASES = ("F1", "F2", "F3")  # las que no necesitan la app arrancada
SCRATCH = ("metrics", "reports", "coverage", ".stryker-tmp", "reports-mutation")  # lo que dejan las fases


def _sign(direction: str) -> str:
    return "≥" if direction == "min" else "≤"


def developer_standards(repo: Path) -> str:
    """Sección del encargo del Developer: umbrales técnicos de dev, construcción y cómo comprobarlo.
    Vacía si el producto aún no tiene plan de gates."""
    plan_file = repo / "qa" / "gates.json"
    if not plan_file.is_file():
        return ""
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    skip = set(plan.get("exemptions", []))
    gates = [
        g for g in plan.get("gates", [])
        if g.get("stage", "dev") == "dev" and g.get("category") == "technical" and g["name"] not in skip
    ]  # fmt: skip
    lines = [
        "# Mínimos de calidad (obligatorios desde la primera entrega, no son deuda para después)",
        "La CI rechaza la entrega si cualquiera falla. Escribe el código ya dentro de estos umbrales:",
        *(f"- {g['name']} {_sign(g['direction'])} {g['threshold']:g}: {g['description']}" for g in gates),
    ]
    publish = repo / "qa" / "publish.json"
    if publish.is_file():
        p = json.loads(publish.read_text(encoding="utf-8"))
        lines += [
            "",
            f"La web se construye con `{p.get('build', '')}` y queda en `{p.get('dir', '')}`: ese comando "
            "tiene que funcionar en un repositorio recién clonado (p. ej. con `npm ci`).",
        ]
    stacks_file = repo / "qa" / "stack.json"
    stacks = (
        json.loads(stacks_file.read_text(encoding="utf-8")).get("stacks", []) if stacks_file.is_file() else []
    )
    scripts = [
        f"STAGE=dev ITEM=local bash qa/phases/{s}/{ph}.sh"
        for s in stacks for ph in SELF_CHECK_PHASES if (repo / "qa" / "phases" / s / f"{ph}.sh").is_file()
    ]  # fmt: skip
    if scripts:
        lines += [
            "",
            "## Compruébalo tú antes de entregar (las mismas herramientas que la CI)",
            "```", *scripts,
            "python3 qa/evaluate_gates.py --plan qa/gates.json --stage dev --metrics metrics/*.json",
            "```",
            "Lo que necesita la app arrancada (fases F4–F8) sale aquí «sin evidencia»: se mide después. "
            "Todo lo demás tiene que salir OK. Si algo sale MAL, arréglalo y vuelve a medir "
            "antes de terminar. "
            "Lo que dejan estas fases (metrics/, reports/, coverage/…) lo borra la fábrica; no lo declares.",
        ]  # fmt: skip
    return "\n".join(lines) + "\n"
