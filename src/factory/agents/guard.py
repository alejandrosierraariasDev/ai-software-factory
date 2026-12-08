"""Hook PreToolUse de Claude Code: bloquea escrituras fuera de los ficheros permitidos.

Uso (lo instala ClaudeCodeRunner):  python -m factory.agents.guard --allow 'src/app/*' --allow 'tests/unit/*'
Lee el JSON del hook por stdin. Código de salida 2 = bloquear (el motivo va a stderr y lo ve el agente).
No es la única defensa: el Contract Verifier compara después la entrega con `git diff`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from fnmatch import fnmatchcase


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
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("Entrada del hook no válida", file=sys.stderr)
        return 2
    cwd = str(payload.get("cwd") or os.getcwd())
    ok, reason = decide(payload, args.allow, cwd)
    if ok:
        return 0
    print(reason, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
