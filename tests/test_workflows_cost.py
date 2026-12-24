"""COST-1 (0.147.0): una máquina de GitHub esperando dormida se cobra como si trabajara. El despertador dormía
hasta 5 h 40 min por vuelta (~4 100 min en diciembre). Ningún flujo puede esperar con `sleep` más de un
minuto: para volver más tarde, el cron."""

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
SLEEP = re.compile(r"\bsleep\s+(\S+)")


def test_no_workflow_keeps_a_machine_asleep() -> None:
    files = sorted(WORKFLOWS.glob("*.yml"))
    assert files
    for f in files:
        for arg in SLEEP.findall(f.read_text(encoding="utf-8")):
            assert arg.isdigit() and int(arg) <= 60, f"{f.name}: sleep {arg}"
