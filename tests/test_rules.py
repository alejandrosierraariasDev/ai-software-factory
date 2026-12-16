from __future__ import annotations

from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from factory.contracts.models import (
    Behavior,
    BlindDerivation,
    Canaries,
    Comparison,
    EvidenceFinding,
    QualityEvidenceReport,
    QualityEvidenceReportPayload,
    RequirementResult,
    RequirementsSpecification,
    ReviewReport,
    ReviewReportPayload,
    SpecTrace,
    TestCase,
    TestResult,
)
from factory.control_plane import exception_handler, gitflow, rules
from factory.control_plane.verifiers.common import VerificationResult, Violation
from factory.control_plane.verifiers.evidence import requirement_status
from tests.conftest import env

NOW = datetime(2026, 12, 8, tzinfo=UTC)
OK = VerificationResult()
BAD = VerificationResult((Violation("false_claim", "x", "m"),))


def review(matches: bool = True) -> ReviewReport:
    comp = Comparison() if matches else Comparison(missing_in_spec=["BD-1"])
    return ReviewReport(
        envelope=env("C06", "C06-X"),
        payload=ReviewReportPayload(
            subject="spec",
            reviewed_ref="C04-X@1",
            blind_derivation=BlindDerivation(published_at=NOW, expected=[]),
            comparison=comp,
            recommendation="PASS" if matches else "FAIL",
        ),
    )


def evidence(*, passed: bool, qe: str, canaries: tuple[int, int] = (0, 0)) -> QualityEvidenceReport:
    status = "VERIFIED_PASSED" if passed else "VERIFIED_FAILED"
    findings = (
        []
        if passed
        else [
            EvidenceFinding(
                id="FIND-1",
                test_id="TC-1",
                severity="high",
                root_cause_phase="implementation",
                behavior=Behavior(requirement_id="REQ-1", input="x", expected="1", actual="2"),
            )
        ]
    )
    return QualityEvidenceReport(
        envelope=env("C10", "C10-X"),
        payload=QualityEvidenceReportPayload(
            commit_sha="abc",
            test_results=[TestResult(test_id="TC-1", outcome="passed" if passed else "failed")],
            requirement_results=[RequirementResult(requirement_id="REQ-1", status=status)],
            harness_completed_at=NOW,
            findings=findings,
            recommendation=qe,  # type: ignore[arg-type]
            canaries=Canaries(injected=canaries[0], detected=canaries[1]),
        ),
    )


# ------------------------------------------------------------------ spec
def test_spec_gate_allows_when_checks_and_blind_review_match() -> None:
    assert rules.spec_gate(OK, review(True), round=1).action == "strategy"


def test_spec_gate_one_correction_then_build_with_warnings() -> None:
    assert rules.spec_gate(OK, review(False), round=1).action == "respecify"  # el PO corrige una vez
    d = rules.spec_gate(OK, review(False), round=2)  # la corrección pasa sin otra revisión
    assert (d.outcome, d.action, d.rule_id) == ("allow", "strategy", "SPEC-10")
    assert d.reasons  # lo que señaló el QE queda como aviso
    assert rules.spec_gate(BAD, None, round=1).action == "respecify"
    d = rules.spec_gate(BAD, None, round=2)  # en la ronda final se quita lo que no pasa la verificación
    assert (d.outcome, d.action, d.rule_id) == ("allow", "strip_invalid", "SPEC-9")


# ------------------------------------------------------------------ merge: QE y reglas deben coincidir
@pytest.mark.parametrize(
    ("passed", "qe", "second", "action"),
    [
        (True, "PASS", None, "merge"),
        (False, "FAIL", None, "remediate"),
        (True, "FAIL", None, "second_verification"),
        (False, "PASS", None, "second_verification"),
        (True, "FAIL", "PASS", "merge"),
        (False, "PASS", "FAIL", "remediate"),
        (True, "FAIL", "FAIL", "escalate"),
        (True, "ESCALATE", None, "remediate"),  # el QE no para la historia: vuelve al Developer
        (False, "PASS", "ESCALATE", "remediate"),  # FACT-10 (0.44.0): el segundo QE tampoco la para
    ],
)
def test_merge_gate_matrix(passed: bool, qe: str, second: str | None, action: str) -> None:
    assert rules.merge_gate(evidence(passed=passed, qe=qe), OK, second_opinion=second).action == action  # type: ignore[arg-type]


def test_missed_canary_invalidates_qe() -> None:
    d = rules.merge_gate(evidence(passed=True, qe="PASS", canaries=(1, 0)), OK)
    assert (d.action, d.rule_id) == ("escalate", "MERGE-1")


def test_false_claim_blocks_even_if_qe_passes() -> None:
    assert rules.merge_gate(evidence(passed=True, qe="PASS"), BAD).action == "second_verification"


@given(st.lists(st.sampled_from(["passed", "failed", "error", "skipped", None]), max_size=6))
def test_absence_of_evidence_is_never_success(outcomes: list[str | None]) -> None:
    ids = [f"TC-{i}" for i in range(len(outcomes))]
    results = {t: o for t, o in zip(ids, outcomes, strict=True) if o is not None}
    status = requirement_status(ids, results)
    if status == "VERIFIED_PASSED":
        assert ids and all(results.get(t) == "passed" for t in ids)


# ------------------------------------------------------------------ escalera de arreglos
def test_remediation_ladder() -> None:
    step = rules.remediation_step
    none: frozenset = frozenset()  # type: ignore[type-arg]
    assert step(attempt=1, model_tier=0, root_causes=none).action == "remediate"
    assert step(attempt=2, model_tier=0, root_causes=none).action == "upgrade_model"  # último, más potente
    assert step(attempt=3, model_tier=1, root_causes=none).action == "escalate"
    # un fallo de especificación o de diseño también lo arregla el Developer, sin volver a discutir la spec
    assert step(attempt=1, model_tier=0, root_causes=frozenset({"specification"})).action == "remediate"
    assert step(attempt=1, model_tier=0, root_causes=frozenset({"test"})).action == "fix_test"


def test_progress_earns_extra_rounds_up_to_a_cap() -> None:
    step = rules.remediation_step
    none: frozenset = frozenset()  # type: ignore[type-arg]
    # intentos agotados pero la última entrega arregló requisitos: otra vuelta (FIX-8)
    assert step(attempt=3, model_tier=1, root_causes=none, improved=True).rule_id == "FIX-8"
    assert step(attempt=4, model_tier=1, root_causes=none, improved=True, extra_used=1).rule_id == "FIX-8"
    # con el tope gastado o sin progreso, se escala
    assert step(attempt=5, model_tier=1, root_causes=none, improved=True, extra_used=2).rule_id == "FIX-7"
    assert step(attempt=3, model_tier=1, root_causes=none, improved=False).rule_id == "FIX-7"


# ------------------------------------------------------------------ disputas: la spec manda
def test_dispute_resolution(spec: RequirementsSpecification) -> None:
    good = TestCase(
        id="TC-CALC-1",
        requirement_ids=["REQ-CALC-1"],
        path="t.py",
        spec_trace=SpecTrace(
            acceptance_criterion="AC-CALC-1-1", scenario="SC-CALC-1-1-1", expected_from_spec="devuelve 5"
        ),
    )
    assert rules.resolve_dispute(good, spec).action == "code_must_change"
    wrong = good.model_copy(
        update={"spec_trace": good.spec_trace.model_copy(update={"expected_from_spec": "6"})}
    )
    assert rules.resolve_dispute(wrong, spec).action == "fix_test"
    missing = good.model_copy(update={"spec_trace": good.spec_trace.model_copy(update={"scenario": "SC-NO"})})
    assert rules.resolve_dispute(missing, spec).action == "back_to_spec"


# ------------------------------------------------------------------ excepciones
def test_exception_table() -> None:
    assert exception_handler.handle({"false_claims": 1}).action == "retry_new_session"
    assert exception_handler.handle({"false_claims": 2}).action == "retry_new_session"
    assert exception_handler.handle({"false_claims": 3}).action == "escalate"
    assert exception_handler.handle({"algo": "nuevo"}).row_id == "EX-UNCLASSIFIED"


# ------------------------------------------------------------------ gitflow
def test_gitflow_rules() -> None:
    ok = gitflow.MergeContext(ci_green=True, gate_allows=True)
    assert gitflow.merge_policy("feature/CALC-1", "dev", "orchestrator", ok).outcome == "allow"
    assert gitflow.merge_policy("dev", "main", "orchestrator", ok).outcome == "allow"
    assert gitflow.merge_policy("hotfix/X", "main", "orchestrator", ok).rule_id == "GIT-1"
    assert gitflow.merge_policy("feature/CALC-1", "dev", "agent", ok).rule_id == "GIT-2"
    red = gitflow.MergeContext(ci_green=False, gate_allows=True)
    assert gitflow.merge_policy("feature/CALC-1", "dev", "orchestrator", red).rule_id == "GIT-3"
    assert gitflow.push_policy("main", "human").outcome == "deny"
    assert gitflow.push_policy("feature/CALC-1", "agent", own_item="CALC-1").outcome == "allow"
    assert gitflow.push_policy("feature/OTRO", "agent", own_item="CALC-1").outcome == "deny"
    assert gitflow.delete_policy("dev").outcome == "deny"


def test_rules_are_deterministic() -> None:
    e = evidence(passed=False, qe="FAIL")
    assert {rules.merge_gate(e, OK) for _ in range(20)} == {rules.merge_gate(e, OK)}


# ------------------------------------------------------------------ release (dev → main)
def test_release_gate() -> None:
    ok = {
        "slices_total": 2,
        "slices_in_dev": 2,
        "ci_green_dev": True,
        "main_gates_passed": True,
        "release_qe": "PASS",
    }
    assert rules.release_gate(**ok).action == "release"  # type: ignore[arg-type]
    assert rules.release_gate(**{**ok, "slices_in_dev": 1}).rule_id == "RELEASE-1"  # type: ignore[arg-type]
    assert rules.release_gate(**{**ok, "main_gates_passed": False}).action == "remediate"  # type: ignore[arg-type]
    assert rules.release_gate(**{**ok, "main_gates_passed": None}).rule_id == "RELEASE-4"  # type: ignore[arg-type]
    assert rules.release_gate(**{**ok, "open_incidents": 1}).rule_id == "RELEASE-3"  # type: ignore[arg-type]


def test_worse_delivery_goes_back_to_the_best_one() -> None:
    step = rules.remediation_step
    none: frozenset = frozenset()  # type: ignore[type-arg]
    assert step(attempt=2, model_tier=0, root_causes=none, regressed=True).rule_id == "FIX-9"
    assert step(attempt=4, model_tier=1, root_causes=none, regressed=True, extra_used=1).rule_id == "FIX-9"
    assert step(attempt=5, model_tier=1, root_causes=none, regressed=True, extra_used=2).rule_id == "FIX-7"


def test_failures_outside_the_code_never_go_to_the_developer() -> None:
    """0.82.0 (LEARN-2, puntos 105, 109, 113 y 116): un fallo de las pruebas del QE, solo o mezclado con el
    entorno, lo arregla el QE. En FACT-23 la mezcla «test» + «environment» iba al Developer y se bloqueó."""
    from itertools import combinations

    from factory.control_plane.rules import QE_CAUSES, remediation_step

    for n in range(1, len(QE_CAUSES) + 1):
        for causes in combinations(sorted(QE_CAUSES), n):
            if "test" not in causes:
                continue
            for attempt in range(4):
                d = remediation_step(attempt=attempt, model_tier=0, root_causes=frozenset(causes))  # type: ignore[arg-type]
                assert d.action == "fix_test", (causes, attempt)
    code = remediation_step(attempt=0, model_tier=0, root_causes=frozenset({"test", "implementation"}))
    assert code.action != "fix_test"  # si algo es del código, primero el código
