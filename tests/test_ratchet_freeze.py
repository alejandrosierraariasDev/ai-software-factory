from __future__ import annotations

from pathlib import Path
from typing import Any

from factory.control_plane import gitflow, pipeline_gate
from factory.control_plane.registry import Registry
from factory.quality import ratchet
from factory.quality.gates import floor_plan
from tests.test_workflow_e2e import GOOD_CODE, PASS, base_script, build, developer


def green(stage: str = "dev") -> dict[str, float]:
    return {g.name: g.threshold for g in floor_plan("p").gate_set(stage).values()}  # type: ignore[arg-type]


BASE = {
    "mutation_score_global": 0.85,
    "line_coverage_global": 0.92,
    "branch_coverage_global": 0.91,
    "load_p95_ms": 1000,
    "load_error_rate": 0.001,
}


def test_mutation_never_decreases() -> None:
    res = {r.metric: r for r in ratchet.check(BASE, {**BASE, "mutation_score_global": 0.849})}
    assert not res["mutation_score_global"].passed
    assert not res["mutation_score_global"].stops_the_line


def test_performance_tolerance_is_five_percent() -> None:
    ok = {r.metric: r for r in ratchet.check(BASE, {**BASE, "load_p95_ms": 1050})}
    assert ok["load_p95_ms"].passed
    bad = {r.metric: r for r in ratchet.check(BASE, {**BASE, "load_p95_ms": 1051})}
    assert bad["load_p95_ms"].stops_the_line


def test_baseline_keeps_the_best() -> None:
    b = ratchet.updated_baseline(BASE, {**BASE, "load_p95_ms": 1040, "mutation_score_global": 0.9})
    assert b["load_p95_ms"] == 1000 and b["mutation_score_global"] == 0.9


def test_missing_ratchet_metric_fails() -> None:
    res = ratchet.check(BASE, {})
    assert not any(r.passed for r in res)


def test_perf_regression_stops_the_line_and_only_the_fix_reopens_it() -> None:
    reg = Registry()
    reg.save_baseline("ine", BASE)
    metrics = {**green(), **BASE, "load_p95_ms": 1300}
    d, _, _ = pipeline_gate.decide(
        reg, product="ine", item="INE-7", plan=floor_plan("ine"), stage="dev", metrics=metrics
    )
    assert d.action == "stop_the_line"
    freeze = reg.active_freeze("ine")
    assert freeze and freeze["fix_item"] == "INE-7-perf-fix"
    kinds = [e["kind"] for e in reg.events("INE-7")]
    assert "architect_notified" in kinds
    # otro item no entra en dev
    ctx = gitflow.MergeContext(ci_green=True, gate_allows=True, target_frozen=True)
    assert gitflow.merge_policy("feature/INE-8", "dev", "orchestrator", ctx).rule_id == "GIT-12"
    # el arreglo sí, y reabre la línea
    fix = gitflow.MergeContext(ci_green=True, gate_allows=True, target_frozen=True, fixes_freeze=True)
    assert gitflow.merge_policy("feature/INE-7-perf-fix", "dev", "orchestrator", fix).outcome == "allow"
    pipeline_gate.after_merge(reg, product="ine", item="INE-7-perf-fix", metrics={**BASE, "load_p95_ms": 950})
    assert reg.active_freeze("ine") is None
    assert reg.baseline("ine")["load_p95_ms"] == 950


def test_green_pipeline_allows_merge() -> None:
    reg = Registry()
    d, report, _ = pipeline_gate.decide(
        reg, product="ine", item="INE-1", plan=floor_plan("ine"), stage="dev", metrics={**green(), **BASE}
    )
    assert report.passed and d.action == "merge"


def test_workflow_respects_frozen_dev(repo: Path, tmp_path: Path) -> None:
    f, _ = build(repo, tmp_path, base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]})
    f.registry.open_freeze("product", rule_id="RATCHET-1", reason="p95", fix_item="OTRO-perf-fix")
    final: Any = f.run()
    assert final["status"] == "escalated"
    assert any(e["rule_id"] == "GIT-12" for e in f.registry.events("CALC-1"))


def test_missing_perf_metric_fails_but_does_not_stop_the_line() -> None:
    res = {r.metric: r for r in ratchet.check(BASE, {k: v for k, v in BASE.items() if k != "load_p95_ms"})}
    assert not res["load_p95_ms"].passed and not res["load_p95_ms"].stops_the_line
