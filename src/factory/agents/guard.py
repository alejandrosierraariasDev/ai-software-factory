"""Hook PreToolUse de Claude Code: bloquea escrituras fuera de los ficheros permitidos.

Uso (lo instala ClaudeCodeRunner):  python -m factory.agents.guard --allow 'src/app/*' --allow 'tests/unit/*'
Lee el JSON del hook por stdin. Código de salida 2 = bloquear (el motivo va a stderr y lo ve el agente).
No es la única defensa: el Contract Verifier compara después la entrega con `git diff`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from fnmatch import fnmatchcase

# SLOW-1 (0.115.0): en FACT-56 el Developer lanzó Stryker y esperó a que acabara («until grep -qE "Final
# mutation" …»): agotó dos veces sus 30 minutos. La mutación y las fases de calidad las mide la fábrica en la
# prueba previa y le da la lista concreta (DETAIL-1); ningún agente las lanza.
SLOW_COMMANDS = re.compile(
    r"\b(?:npx\s+|pnpm\s+(?:exec\s+)?|yarn\s+)?stryker\s+run\b|\bmutmut\s+run\b|\bcosmic-ray\s+exec\b"
    r"|(?:^|[;&|(]\s*|\b(?:bash|sh)\s+|\./)qa/(?:run-phases|phases/)"  # ejecutarlas, no leerlas
    r"|\b(?:npm|pnpm|yarn|npx)\s+(?:run\s+)?[\w:.-]*mutat",
    re.IGNORECASE,
)
SLOW_REASON = (
    "No lances la prueba de mutación ni las fases de calidad: tardan más que tu tiempo (30 min). La fábrica "
    "las mide al entregar y te da la lista concreta de mutantes, ramas y avisos. Para comprobar tu trabajo, "
    "ejecuta solo las pruebas unitarias de lo que tocas "
    "(p. ej. `npx vitest run <fichero>` o `pytest <fichero>`)."
)


def decide_command(payload: dict[str, object]) -> tuple[bool, str]:
    """SLOW-1: órdenes que no caben en el tiempo de un agente."""
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if isinstance(command, str) and SLOW_COMMANDS.search(command):
        return False, SLOW_REASON
    return True, ""


def decide(payload: dict[str, object], allowed: list[str], cwd: str) -> tuple[bool, str]:
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return True, ""
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(raw, str):
        return True, ""
    path = os.path.relpath(os.path.abspath(os.path.join(cwd, raw)), cwd)
    if path.startswith(".."):
        return False, f"Escritura fuera del repositorio: {raw}"
    if any(fnmatchcase(path, p) for p in allowed):
        return True, ""
    return False, f"'{path}' no está entre los ficheros permitidos de tu tarea: {allowed}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow", action="append", default=[])
    parser.add_argument("--commands", action="store_true", help="SLOW-1: revisa órdenes de Bash")
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("Entrada del hook no válida", file=sys.stderr)
        return 2
    cwd = str(payload.get("cwd") or os.getcwd())
    ok, reason = decide_command(payload) if args.commands else decide(payload, args.allow, cwd)
    if ok:
        return 0
    print(reason, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
