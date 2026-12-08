from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from factory.contracts.base import Envelope, Producer
from factory.contracts.models import (
    AcceptanceCriterion,
    QualityStrategy,
    QualityStrategyPayload,
    Requirement,
    RequirementsSpecification,
    RequirementsSpecificationPayload,
    Scenario,
    Slice,
    SourceRef,
    SpecTrace,
    TestCase,
)

TICKET = "ticket://CALC-1"
SOURCES = {
    TICKET: (
        "Necesitamos una función add(a, b) que devuelva la suma de dos enteros. "
        "Si alguno no es entero debe lanzar TypeError."
    )
}

HIDDEN_TESTS = """import pytest
from calc import add


def test_tc_calc_1_suma():
    assert add(2, 3) == 5


def test_tc_calc_2_tipo():
    with pytest.raises(TypeError):
        add(2.5, 1)
"""

GOOD_CODE = """def add(a, b):
    if not isinstance(a, int) or not isinstance(b, int):
        raise TypeError("add solo acepta enteros")
    return a + b
"""
BUGGY_CODE = "def add(a, b):\n    return a + b\n"
DEV_TEST = "from calc import add\n\n\ndef test_add():\n    assert add(1, 1) == 2\n"


def env(ctype: str, cid: str, agent: str = "test", version: int = 1) -> Envelope:
    return Envelope(
        contract_type=ctype,
        contract_id=cid,
        version=version,
        work_item="CALC-1",
        produced_by=Producer(agent=agent),
    )


def spec_payload(**over: Any) -> RequirementsSpecificationPayload:
    data: dict[str, Any] = {
        "requirements": [
            Requirement(
                id="REQ-CALC-1",
                statement="add suma dos enteros",
                source_ref=SourceRef(
                    uri=TICKET, quote="una función add(a, b) que devuelva la suma de dos enteros"
                ),
                acceptance_criteria=[
                    AcceptanceCriterion(
                        id="AC-CALC-1-1",
                        statement="add devuelve la suma exacta de dos enteros",
                        scenarios=[
                            Scenario(
                                id="SC-CALC-1-1-1",
                                given="a=2 y b=3",
                                when="se llama a add(a, b)",
                                then="devuelve 5",
                            )
                        ],
                    )
                ],
            ),
            Requirement(
                id="REQ-CALC-2",
                statement="add rechaza valores no enteros",
                source_ref=SourceRef(uri=TICKET, quote="Si alguno no es entero debe lanzar TypeError"),
                acceptance_criteria=[
                    AcceptanceCriterion(
                        id="AC-CALC-2-1",
                        statement="add lanza TypeError si un argumento no es entero",
                        scenarios=[
                            Scenario(
                                id="SC-CALC-2-1-1",
                                given="a=2.5 y b=1",
                                when="se llama a add(a, b)",
                                then="lanza TypeError",
                            )
                        ],
                    )
                ],
            ),
        ],
        "slices": [Slice(id="SL-1", acceptance_criteria=["AC-CALC-1-1", "AC-CALC-2-1"])],
        "rationale": "argumento del PO que nunca debe ver el QE",
    }
    data.update(over)
    return RequirementsSpecificationPayload(**data)


def strategy_payload() -> QualityStrategyPayload:
    return QualityStrategyPayload(
        test_cases=[
            TestCase(
                id="TC-CALC-1",
                requirement_ids=["REQ-CALC-1"],
                path="test_calc_hidden.py",
                spec_trace=SpecTrace(
                    acceptance_criterion="AC-CALC-1-1",
                    scenario="SC-CALC-1-1-1",
                    expected_from_spec="devuelve 5",
                ),
            ),
            TestCase(
                id="TC-CALC-2",
                requirement_ids=["REQ-CALC-2"],
                path="test_calc_hidden.py",
                spec_trace=SpecTrace(
                    acceptance_criterion="AC-CALC-2-1",
                    scenario="SC-CALC-2-1-1",
                    expected_from_spec="lanza TypeError",
                ),
            ),
        ]
    )


@pytest.fixture
def spec() -> RequirementsSpecification:
    return RequirementsSpecification(envelope=env("C04", "C04-CALC-1"), payload=spec_payload())


@pytest.fixture
def strategy() -> QualityStrategy:
    return QualityStrategy(envelope=env("C08", "C08-CALC-1"), payload=strategy_payload())


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "product"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "README.md").write_text("# Producto\n")
    (r / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n")
    (r / "src").mkdir()
    (r / "src" / "__init__.py").write_text("")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "inicio")
    git(r, "branch", "dev")
    git(r, "checkout", "-q", "dev")
    return r
