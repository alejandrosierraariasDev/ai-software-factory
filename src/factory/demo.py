"""Demostración sin IA: flujo completo con agentes simulados sobre un repositorio git temporal.

Sirve para comprobar que la instalación funciona (reglas, git, tests ocultos, trazabilidad).
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from factory.agents.outputs import (
    AcceptanceCheck,
    AcceptanceOutput,
    BlindDerivationOutput,
    DeveloperOutput,
    HiddenTestFile,
    SpecComparisonOutput,
    StrategyOutput,
    VerifierOutput,
)
from factory.agents.runner import AgentCall, FakeRunner
from factory.contracts.models import (
    AcceptanceCriterion,
    Behavior,
    BlindExpectation,
    Comparison,
    EvidenceFinding,
    FileChange,
    QualityStrategyPayload,
    Requirement,
    RequirementsSpecificationPayload,
    Scenario,
    Slice,
    SourceRef,
    SpecTrace,
    TestCase,
)
from factory.control_plane.identity import audit_table
from factory.control_plane.registry import Registry
from factory.control_plane.workflow import Factory, SliceConfig
from factory.workspace import GitWorkspace

TICKET = "ticket://DEMO-1"
SOURCES = {
    TICKET: "La función add(a, b) devuelve la suma de dos enteros. Si alguno no es entero lanza TypeError."
}
HIDDEN = (
    "import pytest\nfrom calc import add\n\n\ndef test_tc_demo_1_suma():\n    assert add(2, 3) == 5\n\n\n"
    "def test_tc_demo_2_tipo():\n    with pytest.raises(TypeError):\n        add(2.5, 1)\n"
)
BUGGY = "def add(a, b):\n    return a + b\n"
GOOD = (
    "def add(a, b):\n    if not isinstance(a, int) or not isinstance(b, int):\n"
    "        raise TypeError('solo enteros')\n    return a + b\n"
)


def _spec() -> RequirementsSpecificationPayload:
    def req(n: int, statement: str, quote: str, ac: str, given: str, then: str) -> Requirement:
        return Requirement(
            id=f"REQ-DEMO-{n}",
            statement=statement,
            source_ref=SourceRef(uri=TICKET, quote=quote),
            acceptance_criteria=[
                AcceptanceCriterion(
                    id=f"AC-DEMO-{n}-1",
                    statement=ac,
                    scenarios=[
                        Scenario(id=f"SC-DEMO-{n}-1-1", given=given, when="se llama a add(a, b)", then=then)
                    ],
                )
            ],
        )

    return RequirementsSpecificationPayload(
        requirements=[
            req(
                1,
                "add suma enteros",
                "devuelve la suma de dos enteros",
                "add devuelve la suma exacta",
                "a=2 y b=3",
                "devuelve 5",
            ),
            req(
                2,
                "add rechaza no enteros",
                "Si alguno no es entero lanza TypeError",
                "add lanza TypeError con no enteros",
                "a=2.5 y b=1",
                "lanza TypeError",
            ),
        ],
        slices=[Slice(id="SL-1", acceptance_criteria=["AC-DEMO-1-1", "AC-DEMO-2-1"])],
    )


def _strategy() -> QualityStrategyPayload:
    def tc(n: int, expected: str) -> TestCase:
        return TestCase(
            id=f"TC-DEMO-{n}",
            requirement_ids=[f"REQ-DEMO-{n}"],
            path="test_hidden.py",
            spec_trace=SpecTrace(
                acceptance_criterion=f"AC-DEMO-{n}-1",
                scenario=f"SC-DEMO-{n}-1-1",
                expected_from_spec=expected,
            ),
        )

    return QualityStrategyPayload(test_cases=[tc(1, "devuelve 5"), tc(2, "lanza TypeError")])


def _developer(code: str) -> Any:
    def act(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        target = call.cwd / "src" / "calc.py"
        change = "modify" if target.exists() else "add"
        target.write_text(code)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change=change)])

    return act


def po_accepts(call: AgentCall) -> AcceptanceOutput:
    """PO simulado: acepta cada criterio citando su evidencia en verde (si no hay, rechaza)."""
    evidence = json.loads(call.prompt.split("# Evidencia de la app (IDs)\n", 1)[1].split("\n\n# ", 1)[0])
    criteria = json.loads(call.prompt.split("# Criterios de aceptación\n", 1)[1].split("\n\n# ", 1)[0])
    checks = []
    for ac in criteria:
        green = [e["id"] for e in evidence if e["criterio"] == ac["id"] and e["resultado"] == "passed"]
        checks.append(
            AcceptanceCheck(
                acceptance_criterion=ac["id"],
                evidence_ids=green or [e["id"] for e in evidence[:1]] or ["ninguna"],
                observed="la app responde como dice el escenario" if green else "no hay evidencia en verde",
                verdict="accept" if green else "reject",
            )
        )
    verdict = "accept" if all(c.verdict == "accept" for c in checks) else "reject"
    return AcceptanceOutput(checks=checks, verdict=verdict)


def run_demo(workdir: Path | None = None) -> tuple[str, str]:
    """Devuelve (estado final, tabla de historial)."""
    base = workdir or Path(tempfile.mkdtemp(prefix="factory-demo-"))
    repo = base / "producto"
    repo.mkdir(parents=True)

    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=Demo", "-c", "user.email=demo@factory.local", *args],
            check=True,
            capture_output=True,
        )

    git("init", "-q", "-b", "main")
    (repo / "src").mkdir()
    (repo / "src" / "__init__.py").write_text("")
    (repo / ".gitignore").write_text("__pycache__/\n")
    git("add", "-A")
    git("commit", "-q", "-m", "inicio")
    git("checkout", "-q", "-b", "dev")

    fail = VerifierOutput(
        recommendation="FAIL",
        findings=[
            EvidenceFinding(
                id="FIND-1",
                test_id="TC-DEMO-2",
                severity="high",
                root_cause_phase="implementation",
                behavior=Behavior(
                    requirement_id="REQ-DEMO-2",
                    input="add(2.5, 1)",
                    expected="TypeError",
                    actual="devuelve 3.5",
                ),
            )
        ],
    )
    runner = FakeRunner(
        {
            "po": [_spec()],
            "qe_blind": [
                BlindDerivationOutput(
                    expected=[
                        BlindExpectation(
                            id="BD-1", statement="suma", quote="devuelve la suma de dos enteros"
                        ),
                        BlindExpectation(id="BD-2", statement="tipos", quote="lanza TypeError"),
                    ]
                )
            ],
            "qe_compare": [SpecComparisonOutput(comparison=Comparison(), recommendation="PASS")],
            "qe_strategy": [
                StrategyOutput(
                    strategy=_strategy(), test_files=[HiddenTestFile(path="test_hidden.py", content=HIDDEN)]
                )
            ],
            "developer": [_developer(BUGGY), _developer(GOOD)],
            "qe_verifier": [fail, VerifierOutput(recommendation="PASS")],
            "po_acceptance": [po_accepts],
        }
    )
    registry = Registry()
    factory = Factory(
        runner, registry, GitWorkspace(repo, base / "qe-oculto", SOURCES), SliceConfig(item="DEMO-1")
    )
    final = factory.run()
    return final["status"], audit_table(registry.events("DEMO-1"))
