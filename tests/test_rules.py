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


def test_spec_gate_new_round_then_escalate() -> None:
    assert rules.spec_gate(OK, review(False), round=1).action == "respecify"
    assert (
        rules.spec_gate(OK, review(False), round=3).action == "arbitrate"
    )  # antes de una persona, el Architect
    assert rules.spec_gate(OK, review(False), round=4, arbitrated=True).action == "escalate"
    assert rules.spec_gate(BAD, None, round=2).action == "respecify"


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
        (True, "ESCALATE", None, "escalate"),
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
    assert (
        step(attempt=1, model_tier=0, has_design=False, root_causes=none, repeated_finding=False).action
        == "remediate"
    )
    assert (
        step(attempt=2, model_tier=0, has_design=False, root_causes=none, repeated_finding=False).action
        == "upgrade_model"
    )
    assert (
        step(attempt=1, model_tier=0, has_design=False, root_causes=none, repeated_finding=True).action
        == "upgrade_model"
    )
    assert (
        step(attempt=2, model_tier=2, has_design=False, root_causes=none, repeated_finding=False).action
        == "activate_architect"
    )
    assert (
        step(attempt=2, model_tier=2, has_design=True, root_causes=none, repeated_finding=False).action
        == "escalate"
    )
    assert (
        step(
            attempt=1,
            model_tier=0,
            has_design=False,
            root_causes=frozenset({"specification"}),
            repeated_finding=False,
        ).action
        == "back_to_spec"
    )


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
    assert exception_handler.handle({"false_claims": 2}).action == "escalate"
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


def test_spec_tie_break_only_removes_what_has_no_source() -> None:
    from factory.contracts.models import ReviewFinding, Unsupported

    def rev(comp: Comparison, findings: list[ReviewFinding] | None = None) -> ReviewReport:
        r = review()
        return r.model_copy(
            update={"payload": r.payload.model_copy(update={"comparison": comp, "findings": findings or []})}
        )

    only = Comparison(unsupported_in_spec=[Unsupported(refs=["AC-X-1-2"], reason="no lo pide")])
    covered = ReviewFinding(id="F1", severity="blocker", refs=["AC-X-1-2"], description="sin fuente")
    assert (
        rules.spec_gate(OK, rev(only), round=2).rule_id == "SPEC-4"
    )  # antes de la última ronda, se reescribe
    d = rules.spec_gate(OK, rev(only, [covered]), round=3)
    assert (d.outcome, d.action, d.rule_id) == ("allow", "strip_unsupported", "SPEC-5")
    with_missing = only.model_copy(update={"missing_in_spec": ["BD-1"]})
    assert rules.spec_gate(OK, rev(with_missing), round=3).rule_id == "SPEC-8"
    assert rules.spec_gate(OK, rev(with_missing), round=3, arbitrated=True).rule_id == "SPEC-4"
    other = ReviewFinding(id="F2", severity="blocker", refs=["REQ-X-9"], description="otra cosa")
    assert rules.spec_gate(OK, rev(only, [other]), round=3, arbitrated=True).outcome == "escalate"


def test_inferred_gaps_do_not_block_on_the_last_round() -> None:
    from factory.contracts.models import ReviewFinding, Unsupported

    def rev(comp: Comparison, findings: list[ReviewFinding] | None = None) -> ReviewReport:
        r = review()
        return r.model_copy(
            update={"payload": r.payload.model_copy(update={"comparison": comp, "findings": findings or []})}
        )

    inferred = Comparison(missing_inferred=["BD-7: caso negativo deducido"])
    assert not inferred.matches
    assert rules.spec_gate(OK, rev(inferred), round=2).action == "respecify"  # el PO aún puede recogerlo
    d = rules.spec_gate(OK, rev(inferred), round=3)
    assert (d.outcome, d.action, d.rule_id) == ("allow", "strategy", "SPEC-7")
    assert any(r.startswith("falta_deducido:BD-7") for r in d.reasons)
    # con algo sin fuente, además se quita (SPEC-5)
    both = inferred.model_copy(update={"unsupported_in_spec": [Unsupported(refs=["AC-X-1-2"], reason="x")]})
    assert rules.spec_gate(OK, rev(both), round=3).rule_id == "SPEC-5"
    # lo que la fuente pide tal cual sigue bloqueando
    literal = inferred.model_copy(update={"missing_in_spec": ["BD-1"]})
    assert rules.spec_gate(OK, rev(literal), round=3, arbitrated=True).rule_id == "SPEC-4"
    blocker = ReviewFinding(id="F9", severity="blocker", refs=["REQ-X-9"], description="otra cosa")
    assert rules.spec_gate(OK, rev(inferred, [blocker]), round=3, arbitrated=True).rule_id == "SPEC-4"


def test_architect_arbitration_dismisses_points() -> None:
    from factory.contracts.models import Divergence, ReviewFinding

    def rev(comp: Comparison, findings: list[ReviewFinding] | None = None) -> ReviewReport:
        r = review()
        return r.model_copy(
            update={"payload": r.payload.model_copy(update={"comparison": comp, "findings": findings or []})}
        )

    comp = Comparison(
        missing_in_spec=["BD-11 (parte funciones): falta"],
        divergent=[
            Divergence(expectation_id="BD-7", requirement_id="AC-PORT-4-2", difference="más estricta")
        ],
    )
    r = rev(comp, [ReviewFinding(id="F1", severity="blocker", refs=["AC-PORT-4-2"], description="x")])
    assert rules.dispute_refs(r) == ["BD-11", "AC-PORT-4-2"]
    assert rules.spec_gate(OK, r, round=3).action == "arbitrate"
    all_dismissed = frozenset({"BD-11", "AC-PORT-4-2"})
    d = rules.spec_gate(OK, r, round=3, arbitrated=True, dismissed=all_dismissed)
    assert (d.outcome, d.action, d.rule_id) == ("allow", "strategy", "SPEC-8")
    d = rules.spec_gate(OK, r, round=4, arbitrated=True, dismissed=frozenset({"BD-11"}))
    assert d.rule_id == "SPEC-4" and d.outcome == "escalate"  # lo que el Architect no descartó sigue
