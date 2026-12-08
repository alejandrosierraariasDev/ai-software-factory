from __future__ import annotations

from typing import Any

from factory.agents.outputs import GateProposalOutput
from factory.agents.runner import FakeRunner
from factory.control_plane.gate_planning import change_policy, plan_gates
from factory.quality.gates import (
    DEFAULT_GATES,
    FLOOR,
    Gate,
    GatePlan,
    below_floor,
    classify_change,
    evaluate,
    floor_plan,
    merge_proposals,
    needs_human_approval,
)
from factory.quality.metrics import factory_metrics
from factory.quality.presets import PRESETS, missing_test_types, uncovered_metrics, validate_stacks


def gate(
    name: str, threshold: float, direction: str = "min", stage: str = "dev", category: str = "business"
) -> Gate:
    return Gate(
        name=name,
        threshold=threshold,
        direction=direction,
        description=name,
        stage=stage,  # type: ignore[arg-type]
        category=category,
    )  # type: ignore[arg-type]


def all_green(stage: str = "main") -> dict[str, float]:
    return {g.name: g.threshold for g in floor_plan("p").gate_set(stage).values()}  # type: ignore[arg-type]


def test_floor_covers_business_technical_and_integrity() -> None:
    cats = {g.category for g in FLOOR}
    assert cats == {"business", "technical", "integrity"}
    names = {g.name for g in FLOOR}
    for required in (
        "mutation_score_new_code",
        "max_cyclomatic_complexity",
        "po_blind_acceptance",
        "acceptance_criteria_verified_on_app_ratio",
        "load_p95_ms",
        "accessibility_serious_violations",
    ):
        assert required in names


def test_floor_values_match_decision() -> None:
    f = {g.name: g for g in FLOOR}
    assert f["line_coverage_new_code"].threshold == 0.90
    assert f["mutation_score_new_code"].threshold == 0.80
    assert f["max_cyclomatic_complexity"].threshold == 10
    assert f["load_p95_ms"].threshold == 2000


def test_main_includes_dev_gates() -> None:
    plan = floor_plan("p")
    assert set(plan.gate_set("dev")) < set(plan.gate_set("main"))
    assert "po_blind_acceptance" not in plan.gate_set("dev")


def test_missing_metric_is_failure() -> None:
    metrics = all_green("dev")
    del metrics["mutation_score_new_code"]
    report = evaluate(floor_plan("p"), "dev", metrics)
    assert not report.passed
    assert [r.reason for r in report.failures()] == ["sin evidencia"]


def test_all_green_passes_and_one_red_fails() -> None:
    assert evaluate(floor_plan("p"), "main", all_green()).passed
    bad = {**all_green(), "max_cyclomatic_complexity": 11}
    assert not evaluate(floor_plan("p"), "main", bad).passed


def test_architect_can_only_tighten() -> None:
    base = floor_plan("p")
    qe = [gate("ine_data_matches_source_ratio", 1.0)]
    arch = [
        gate("mutation_score_new_code", 0.95, category="technical"),
        gate("max_cyclomatic_complexity", 20, "max", category="technical"),  # más laxa → se ignora
        gate("regression_failures", 0, "max", stage="dev", category="technical"),
    ]  # se adelanta a dev
    out = merge_proposals(base, qe, arch)
    g = {x.name: x for x in out.plan.gates}
    assert g["ine_data_matches_source_ratio"].proposed_by == "qe"
    assert g["mutation_score_new_code"].threshold == 0.95
    assert g["max_cyclomatic_complexity"].threshold == 10
    assert g["regression_failures"].stage == "dev"
    assert any("max_cyclomatic_complexity" in i for i in out.ignored)


def test_qe_cannot_go_below_floor() -> None:
    out = merge_proposals(floor_plan("p"), [gate("line_coverage_new_code", 0.5, category="technical")], [])
    assert {x.name: x for x in out.plan.gates}["line_coverage_new_code"].threshold == 0.90


def test_loosening_needs_a_person() -> None:
    old = floor_plan("p")
    tighter = merge_proposals(old, [gate("mutation_score_new_code", 0.9, category="technical")], []).plan
    assert change_policy(old, tighter, actor="qe_gates").outcome == "allow"
    assert change_policy(tighter, old, actor="qe_gates").outcome == "escalate"
    assert change_policy(tighter, old, actor="human").outcome == "allow"
    no_floor = GatePlan(product="p", gates=[g for g in old.gates if g.name != "secrets_found"])
    assert change_policy(old, no_floor, actor="human").rule_id == "GATES-3"  # ni una persona baja del suelo


def test_classify_change_legacy() -> None:
    stricter = {**DEFAULT_GATES, "new": gate("new", 1)}
    looser = {**DEFAULT_GATES, "blocking_findings": gate("blocking_findings", 2, "max")}
    assert classify_change(DEFAULT_GATES, stricter) == "stricter"
    assert not needs_human_approval(DEFAULT_GATES, stricter)
    assert classify_change(DEFAULT_GATES, looser) == "looser"


BACKENDS = ("python", "typescript", "dotnet", "java", "kotlin")


def test_every_backend_preset_covers_the_greenfield_standard() -> None:
    for stack in BACKENDS:
        plan = floor_plan("p", [stack])
        assert uncovered_metrics([stack], [g.name for g in plan.gates]) == [], stack  # type: ignore[list-item]
        assert missing_test_types([stack]) == {}, stack  # type: ignore[list-item]


def test_mobile_needs_its_backend() -> None:
    assert validate_stacks(["android"])
    assert not validate_stacks(["android", "kotlin"])
    assert missing_test_types(["android", "kotlin"]) == {}


def test_approved_tool_choices() -> None:
    names = {t.name for s in PRESETS.values() for t in s}
    for t in (
        "mutmut 3.x",
        "stryker",
        "stryker.net",
        "pit (stronger)",
        "betterleaks",
        "opengrep",
        "schemathesis 4.x",
        "matriz idor completa",
        "k6 v2 (regresión)",
        "appium",
        "konsist",
        "kover + delta-coverage",
        "sonarqube / sonarcloud",
    ):
        assert t in names, t
    pit_all = next(t for t in PRESETS["java"] if t.name == "pit (all, nocturno)")
    assert not pit_all.blocking
    banned = next(t for t in PRESETS["dotnet"] if t.name == "paquetes prohibidos")
    assert "Moq" in banned.settings["banned"]


def test_kotlin_mutation_is_an_approved_exception() -> None:
    kotlin = floor_plan("p", ["kotlin"])
    assert "mutation_score_new_code" not in kotlin.gate_set("dev")
    assert below_floor(kotlin) == []
    assert "mutation_score_new_code" in floor_plan("p", ["java"]).gate_set("dev")
    assert below_floor(GatePlan(product="p", stacks=["java"], gates=kotlin.gates))


def test_main_is_more_exhaustive_on_security_user_and_performance() -> None:
    main_only = {g.name for g in FLOOR if g.stage == "main"}
    for name in (
        "dast_full_high_findings",
        "idor_full_failures",
        "ui_smoke_failures",
        "perf_regression_ratio",
        "stress_error_rate",
        "spike_p95_ms",
        "soak_degradation_ratio",
        "po_blind_acceptance",
    ):
        assert name in main_only


def test_plan_gates_flow() -> None:
    qe = GateProposalOutput(
        gates=[gate("mutation_score_new_code", 0.85, category="technical"), gate("unmeasurable_magic", 1)]
    )
    arch = GateProposalOutput(gates=[gate("load_p95_ms", 800, "max", category="technical")])
    runner = FakeRunner({"qe_gates": [qe], "architect_gates": [arch]})
    events: list[Any] = []
    out, decision = plan_gates(
        runner, floor_plan("ine-explorer"), stacks=["python"], spec_facts={}, log=lambda *a: events.append(a)
    )
    g = {x.name: x for x in out.plan.gates}
    assert decision.outcome == "allow"
    assert g["load_p95_ms"].threshold == 800
    assert "unmeasurable_magic" not in g
    assert [c.role for c in runner.calls] == ["qe_gates", "architect_gates"]
    assert "0.85" in runner.calls[1].prompt  # el Architect ve el plan del QE (hechos)
    assert events and events[0][0] == "gate_plan"


def test_factory_metrics_from_facts() -> None:
    from factory.contracts.models import (
        Canaries,
        QualityEvidenceReport,
        QualityEvidenceReportPayload,
        RequirementResult,
    )
    from factory.control_plane.verifiers.common import VerificationResult, Violation
    from tests.conftest import env

    ev = QualityEvidenceReport(
        envelope=env("C10", "C10-X"),
        payload=QualityEvidenceReportPayload(
            commit_sha="a",
            test_results=[],
            harness_completed_at="2026-12-08T00:00:00Z",  # type: ignore[arg-type]
            requirement_results=[
                RequirementResult(requirement_id="R-1", status="VERIFIED_PASSED"),
                RequirementResult(requirement_id="R-2", status="VERIFIED_FAILED"),
            ],
            recommendation="FAIL",
            canaries=Canaries(injected=2, detected=1),
        ),
    )
    sub = VerificationResult((Violation("outside_task", "x", "m"), Violation("forbidden_path", "y", "m")))
    m = factory_metrics(
        evidence=ev, submission_check=sub, strategy_check=VerificationResult(), po_acceptance=False
    )
    assert m["verified_requirements_ratio"] == 0.5
    assert m["canary_detection_ratio"] == 0.5
    assert m["untraced_changes"] == 1 and m["forbidden_path_touches"] == 1
    assert m["po_blind_acceptance"] == 0
