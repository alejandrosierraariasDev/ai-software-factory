"""Mínimos de calidad que el Developer cumple desde la primera entrega (0.28.0).

Los mínimos no son deuda que se paga después a base de intentos: el Developer recibe el plan de gates
del producto (los mismos umbrales que aplicará la CI) y los comandos para medirse antes de entregar.
"""

from __future__ import annotations

import json
from pathlib import Path

SELF_CHECK_PHASES = ("F1", "F2", "F3")  # obligatorias antes de entregar (no necesitan la app arrancada)
ALL_PHASES = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8")
HEADER_LINES = 14
# lo que dejan las fases (.qa-tools: las herramientas que instalan los scripts de fase en local, 0.42.5)
SCRATCH = ("metrics", "reports", "coverage", ".stryker-tmp", "reports-mutation", ".qa-tools")
BUILD_LEFTOVERS = (":(glob)**/*.egg-info/**",)  # lo que deja instalar el paquete en local


def _sign(direction: str) -> str:
    return "≥" if direction == "min" else "≤"


def scratch_paths(repo: Path) -> tuple[str, ...]:
    """Lo que no es parte de una entrega: restos de las fases y la web construida (qa/publish.json)."""
    publish = repo / "qa" / "publish.json"
    built = json.loads(publish.read_text(encoding="utf-8")).get("dir", "") if publish.is_file() else ""
    built = str(built).strip("./")
    own = built and not built.startswith(("qa", "src", ".git"))
    return SCRATCH + BUILD_LEFTOVERS + ((built,) if own else ())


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
    headers = []
    for s in stacks:
        for ph in ALL_PHASES:
            f = repo / "qa" / "phases" / s / f"{ph}.sh"
            if f.is_file():
                head = [ln[1:].strip() for ln in f.read_text(encoding="utf-8").splitlines()[:40]
                        if ln.startswith("#") and not ln.startswith("#!")][:HEADER_LINES]  # fmt: skip
                if head:
                    headers.append(f"### {s} {ph}\n" + "\n".join(head))
    if headers:
        lines += [
            "",
            "## Qué mide cada fase y qué espera de tu código (si falta, la gate falla «sin evidencia»)",
            *headers,
        ]
    if scripts:
        lines += [
            "",
            "## Compruébalo tú antes de entregar (las mismas herramientas que la CI)",
            "```", *scripts,
            "python3 qa/evaluate_gates.py --plan qa/gates.json --stage dev --metrics metrics/*.json",
            "```",
            "Puedes ejecutar también F4–F8 (construyen la web y la sirven): un «sin evidencia» por algo que "
            "debes aportar tú (p. ej. «no hay tests de interfaz») hay que arreglarlo; si es por falta "
            "de Docker o navegador aquí, se mide después. "
            "Todo lo demás tiene que salir OK. Si algo sale MAL, arréglalo y vuelve a medir "
            "antes de terminar. "
            "Lo que dejan estas fases (metrics/, reports/, coverage/…) lo borra la fábrica; no lo declares.",
        ]  # fmt: skip
    return "\n".join(lines) + "\n"


LESSONS_FILE = "qa/lecciones-developer.md"  # 0.48.0 (ARCH-2): lo que el Arquitecto enseña al Developer
LESSONS_LIMIT = 8000


def add_lesson(repo: Path, item: str, lesson: str) -> None:
    """Apunta la lección del Arquitecto en el producto (viaja con la entrega)."""
    f = repo / LESSONS_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    head = f.read_text(encoding="utf-8") if f.is_file() else (
        "# Lecciones del Arquitecto para el Developer\n\n"
        "Cada una salió de un problema que el Developer no resolvió y el Arquitecto sí.\n"
    )  # fmt: skip
    f.write_text(f"{head.rstrip()}\n\n## {item}\n{lesson.strip()}\n", encoding="utf-8")


def developer_lessons(repo: Path) -> str:
    """Sección del encargo del Developer con las lecciones del Arquitecto (las últimas)."""
    f = repo / LESSONS_FILE
    if not f.is_file():
        return ""
    text = f.read_text(encoding="utf-8").strip()
    if len(text) > LESSONS_LIMIT:
        text = "…\n" + text[-LESSONS_LIMIT:]
    return (
        "# Lecciones del Arquitecto (obligatorio): problemas que ya se resolvieron así; "
        "si reconoces uno, aplícalo desde el primer intento\n" + text + "\n"
    )
