"""Flujo completo con repositorio git real, tests ocultos reales y agentes simulados (sin gastar en IA)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from factory.agents.outputs import (
    BlindDerivationOutput,
    DeveloperOutput,
    HiddenTestFile,
    SpecComparisonOutput,
    StrategyOutput,
    VerifierOutput,
)
from factory.agents.runner import AgentCall, FakeRunner
from factory.contracts.models import (
    Behavior,
    BlindExpectation,
    Comparison,
    EvidenceFinding,
    FileChange,
    RequirementsSpecification,
)
from factory.control_plane.registry import Registry
from factory.control_plane.workflow import Factory, SliceConfig
from factory.demo import po_accepts
from factory.workspace import GitWorkspace
from tests.conftest import (
    BUGGY_CODE,
    DEV_TEST,
    GOOD_CODE,
    HIDDEN_TESTS,
    SOURCES,
    git,
    spec_payload,
    strategy_payload,
)

BLIND = BlindDerivationOutput(
    expected=[
        BlindExpectation(id="BD-1", statement="suma", quote="la suma de dos enteros"),
        BlindExpectation(id="BD-2", statement="tipos", quote="debe lanzar TypeError"),
    ]
)
MATCH = SpecComparisonOutput(comparison=Comparison(), recommendation="PASS")
STRATEGY = StrategyOutput(
    strategy=strategy_payload(), test_files=[HiddenTestFile(path="test_calc_hidden.py", content=HIDDEN_TESTS)]
)
PASS = VerifierOutput(recommendation="PASS")
FAIL = VerifierOutput(
    recommendation="FAIL",
    findings=[
        EvidenceFinding(
            id="FIND-1",
            test_id="TC-CALC-2",
            severity="high",
            root_cause_phase="implementation",
            behavior=Behavior(
                requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError", actual="devuelve 3.5"
            ),
        )
    ],
)


def developer(code: str, *, lie: bool = False) -> Any:
    def write(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        assert "test_calc_hidden" not in call.prompt  # el Developer nunca ve los tests del QE
        (call.cwd / "src" / "calc.py").write_text(code)
        (call.cwd / "tests").mkdir(exist_ok=True)
        (call.cwd / "tests" / "test_calc.py").write_text(DEV_TEST)
        files = [FileChange(path="src/calc.py", change="add")]
        if not lie:
            files.append(FileChange(path="tests/test_calc.py", change="add"))
        return DeveloperOutput(files_changed=files, notes="Confía en mí: está perfecto")

    return write


def build(repo: Path, tmp_path: Path, script: dict[str, list[Any]]) -> tuple[Factory, FakeRunner]:
    runner = FakeRunner(script)
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    return Factory(runner, Registry(), ws, SliceConfig(item="CALC-1")), runner


def base_script() -> dict[str, list[Any]]:
    return {
        "po": [spec_payload()],
        "qe_blind": [BLIND],
        "qe_compare": [MATCH],
        "qe_strategy": [STRATEGY],
        "po_acceptance": [po_accepts] * 3,
    }


def test_happy_path_merges_into_dev(repo: Path, tmp_path: Path) -> None:
    f, runner = build(
        repo, tmp_path, base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    )
    final = f.run()
    assert final["status"] == "merged"
    assert (repo / "src" / "calc.py").read_text() == GOOD_CODE
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "dev"
    # trazabilidad: autor por rol y trailers en el commit del Developer
    log = git(repo, "log", "--topo-order", "--format=%an|%ae|%cn|%B", "-n", "3")
    assert "Factory Developer|developer@factory.local|Factory Orchestrator" in log
    assert "Factory-Role: developer" in log and "Factory-Session:" in log
    assert "Factory-Role: orchestrator" in log
    # el QE no recibió el argumento del PO
    compare_call = next(c for c in runner.calls if c.role == "qe_compare")
    assert "argumento del PO" not in compare_call.prompt
    # la lectura a ciegas ocurrió antes de ver la spec
    roles = [c.role for c in runner.calls]
    assert roles.index("qe_blind") < roles.index("qe_compare")
    kinds = [e["kind"] for e in f.registry.events("CALC-1")]
    assert kinds[-1] == "merged"


def test_failure_then_fix_then_merge(repo: Path, tmp_path: Path) -> None:
    def fix(call: AgentCall) -> DeveloperOutput:
        assert "devuelve 3.5" in call.prompt  # recibe el comportamiento, no el test
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script = base_script() | {"developer": [developer(BUGGY_CODE), fix], "qe_verifier": [FAIL, PASS]}
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged"
    dev_calls = [c for c in runner.calls if c.role == "developer"]
    assert len(dev_calls) == 2 and dev_calls[0].session_id != dev_calls[1].session_id
    rules_used = [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "merge_gate"]
    assert rules_used == ["MERGE-4", "MERGE-3"]


def test_lying_developer_is_escalated(repo: Path, tmp_path: Path) -> None:
    liar = developer(GOOD_CODE, lie=True)
    f, _ = build(repo, tmp_path, base_script() | {"developer": [liar, liar]})
    final = f.run()
    assert final["status"] == "escalated"
    exceptions = [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "exception"]
    assert exceptions == ["EX-04", "EX-03"]  # sesión nueva y, a la segunda, escalado


def test_qe_and_rules_disagree_triggers_second_qe(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [FAIL.model_copy(update={"findings": []}), PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged"
    verifier_models = [c.model for c in runner.calls if c.role == "qe_verifier"]
    assert verifier_models == ["claude-opus-5-5", "claude-fable-5-2"]


def test_spec_with_invented_quote_never_reaches_development(repo: Path, tmp_path: Path) -> None:
    bad = spec_payload()
    req = bad.requirements[0].model_copy(
        update={
            "source_ref": bad.requirements[0].source_ref.model_copy(update={"quote": "esto no lo dijo nadie"})
        }
    )
    invented = bad.model_copy(update={"requirements": [req, bad.requirements[1]]})
    script = {
        "po": [invented, invented, invented],
        "qe_blind": [BLIND],
        "qe_compare": [MATCH],
        "qe_strategy": [STRATEGY, STRATEGY],  # aún cita el criterio quitado: no vale
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "escalated"
    assert "developer" not in {c.role for c in runner.calls}
    # SPEC-9: tras la última ronda, lo que no tiene cita literal se quita; el resto lo revisa el QE
    spec = f.registry.get_typed(RequirementsSpecification, "C04-CALC-1")
    assert [r.id for r in spec.payload.requirements] == ["REQ-CALC-2"]
    assert spec.envelope.produced_by.agent == "orchestrator"
    assert any(e["rule_id"] == "SPEC-9" for e in f.registry.events("CALC-1"))


def _with_unsourced_criterion() -> Any:
    from factory.contracts.models import AcceptanceCriterion, Assumption, Scenario, Slice

    base = spec_payload()
    extra = AcceptanceCriterion(
        id="AC-CALC-1-2",
        statement="add responde en menos de 1 ms",
        scenarios=[
            Scenario(id="SC-CALC-1-2-1", given="a=1 y b=1", when="se llama a add", then="tarda < 1 ms")
        ],
    )
    req = base.requirements[0].model_copy(
        update={"acceptance_criteria": [*base.requirements[0].acceptance_criteria, extra]}
    )
    return base.model_copy(
        update={
            "requirements": [req, base.requirements[1]],
            "slices": [Slice(id="SL-1", acceptance_criteria=["AC-CALC-1-1", "AC-CALC-1-2", "AC-CALC-2-1"])],
            "assumptions": [Assumption(id="SUP-1", statement="1 ms de límite", used_in=["SC-CALC-1-2-1"])],
        }
    )


def test_after_three_rounds_only_unsourced_is_removed_and_approved(repo: Path, tmp_path: Path) -> None:
    from factory.contracts.models import Unsupported

    unsourced = SpecComparisonOutput(
        comparison=Comparison(
            unsupported_in_spec=[Unsupported(refs=["AC-CALC-1-2"], reason="la fuente no pide tiempos")]
        ),
        recommendation="FAIL",
    )
    spec = _with_unsourced_criterion()
    script = base_script() | {
        "po": [spec] * 3,
        "qe_compare": [unsourced] * 3,
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, _ = build(repo, tmp_path, script)
    result = f.run()
    assert result["status"] == "merged", result.get("escalation_reason")
    final = f.registry.get_typed(RequirementsSpecification, "C04-CALC-1")
    assert final.envelope.produced_by.agent == "orchestrator"
    assert "AC-CALC-1-2" not in final.acceptance_criteria() and final.payload.assumptions == []
    trim = next(e for e in f.registry.events("CALC-1") if e["kind"] == "spec_trim")
    assert trim["rule_id"] == "SPEC-5" and trim["data"]["removed"] == ["AC-CALC-1-2", "SC-CALC-1-2-1"]


MISSING = SpecComparisonOutput(comparison=Comparison(missing_in_spec=["BD-2: falta"]), recommendation="FAIL")
QUOTE = "Si alguno no es entero debe lanzar TypeError."


def _ruling(verdict: str, quote: str = QUOTE) -> Any:
    from factory.agents.outputs import ArbitrationOutput, Ruling

    return ArbitrationOutput(
        rulings=[Ruling(ref="BD-2", verdict=verdict, instruction="ver fuente", quote=quote)]
    )  # type: ignore[arg-type]


def test_after_three_rounds_the_architect_can_dismiss_and_approve(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "po": [spec_payload()] * 3,
        "qe_compare": [MISSING] * 3,
        "architect_arbiter": [_ruling("keep_spec")],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    call = next(c for c in runner.calls if c.role == "architect_arbiter")
    assert "BD-2" in call.prompt and "Fuentes autorizadas" in call.prompt
    assert {e["rule_id"] for e in f.registry.events("CALC-1")} >= {"SPEC-8"}


def test_architect_change_goes_to_the_po_and_what_remains_escalates(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "po": [spec_payload()] * 4,
        "qe_compare": [MISSING] * 4,
        "architect_arbiter": [_ruling("change_spec")],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "escalated" and "falta:BD-2" in final["escalation_reason"]
    po_prompts = [c.prompt for c in runner.calls if c.role == "po"]
    assert len(po_prompts) == 4 and "Decisiones del Architect" in po_prompts[-1]


def test_architect_quote_must_be_literal(repo: Path, tmp_path: Path) -> None:
    bad = _ruling("keep_spec", quote="esto no está en la fuente")
    script = base_script() | {
        "po": [spec_payload()] * 3,
        "qe_compare": [MISSING] * 3,
        "architect_arbiter": [bad, bad],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "escalated" and "falta:BD-2" in final["escalation_reason"]
    prompts = [c.prompt for c in runner.calls if c.role == "architect_arbiter"]
    assert len(prompts) == 2 and "cita no literal" in prompts[1]  # el reintento lleva el motivo


def test_priority_without_valid_quote_is_dropped_not_blocking(repo: Path, tmp_path: Path) -> None:
    from factory.contracts.models import PriorityScores, SourceRef

    bad = PriorityScores(
        business_value=5, urgency=5, risk_reduction=5, effort=5,
        sources=[SourceRef(uri="jira://CALC-1", quote="esto no está en la fuente")],
    )  # fmt: skip
    script = base_script() | {
        "po": [spec_payload(priority=bad)],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, _ = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    assert f.registry.get_typed(RequirementsSpecification, "C04-CALC-1").payload.priority is None
    assert any(e["kind"] == "priority_dropped" for e in f.registry.events("CALC-1"))


def _strategy_missing_last_case() -> StrategyOutput:
    full = strategy_payload()
    payload = full.model_copy(update={"test_cases": full.test_cases[:-1]})
    return StrategyOutput(strategy=payload, test_files=STRATEGY.test_files)


def test_strategy_retry_gets_the_reasons_and_can_fix_it(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "qe_strategy": [_strategy_missing_last_case(), STRATEGY],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert "Criterios que debes cubrir" in prompts[0] and "no pasó la verificación" not in prompts[0]
    assert "no pasó la verificación" in prompts[1] and "ac_not_covered" in prompts[1]


def test_strategy_invalid_twice_says_why(repo: Path, tmp_path: Path) -> None:
    bad = _strategy_missing_last_case()
    f, _ = build(repo, tmp_path, base_script() | {"qe_strategy": [bad, bad]})
    final = f.run()
    assert final["status"] == "escalated"
    assert "ac_not_covered" in final["escalation_reason"]


def test_developer_retry_gets_the_reasons(repo: Path, tmp_path: Path) -> None:
    liar = developer(GOOD_CODE, lie=True)

    def honest(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script = base_script() | {"developer": [liar, honest], "qe_verifier": [PASS]}
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "developer"]
    assert "no pasó la verificación" not in prompts[0] and "no pasó la verificación" in prompts[1]
