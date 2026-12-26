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


def test_global_mutation_may_drop_at_most_one_percent_of_its_best() -> None:
    """MUT-1 (0.111.0, decisión de la persona): FACT-54 quedó en 0.994 frente a 1.0 por 8 mutantes sin
    importancia y se bloqueó (como FACT-43). Margen de un 1 %; la referencia sigue siendo la mejor marca."""
    best = {**BASE, "mutation_score_global": 1.0}

    def mutation(value: float) -> list[ratchet.RatchetResult]:  # FOUND-1: ahora son dos trinquetes
        found = ratchet.check(best, {**best, "mutation_score_global": value})
        return [r for r in found if r.metric == "mutation_score_global"]

    assert all(r.passed for r in mutation(0.994))
    bad = mutation(0.989)
    assert not all(r.passed for r in bad) and not any(r.stops_the_line for r in bad)
    assert (
        ratchet.updated_baseline(best, {**best, "mutation_score_global": 0.994})["mutation_score_global"]
        == 1.0
    )
    cov = {r.metric: r for r in ratchet.check(BASE, {**BASE, "branch_coverage_global": 0.909})}
    assert not cov["branch_coverage_global"].passed  # la cobertura sigue sin margen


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


def test_the_product_always_gets_the_current_ratchets(tmp_path: Path) -> None:
    """MUT-1: gates.json del producto se escribía al crearlo y sus trinquetes no se ponían al día nunca."""
    import json

    from factory.product_template import refresh_managed_files

    (tmp_path / "qa").mkdir()
    old = {"gates": [{"name": "x"}], "ratchets": [{"metric": "mutation_score_global", "direction": "min",
                                                   "tolerance": 0.0, "stops_the_line": False}]}  # fmt: skip
    (tmp_path / "qa" / "gates.json").write_text(json.dumps(old))
    refresh_managed_files(tmp_path, "p")
    plan = json.loads((tmp_path / "qa" / "gates.json").read_text())
    assert plan["gates"] == [{"name": "x"}]  # lo del producto no se toca
    mut = next(r for r in plan["ratchets"] if r["metric"] == "mutation_score_global")
    assert mut["tolerance"] == ratchet.MUTATION_TOLERANCE


def test_each_task_leaves_the_global_mutation_at_least_as_it_found_it() -> None:
    """FOUND-1 (0.169.0, decisión de la persona del 27-12): con solo el 1 % de la mejor marca, FACT-74 gastó
    toda la holgura (de 1,0 a 0,990) y FACT-70 y FACT-75 se bloquearon por rozar un borde que no habían
    movido. Ahora cada tarea se compara además con la nota que encontró: la referencia empieza en la primera
    entrega medida tras el cambio, solo sube, y el margen es el ruido de medida. Vale igual en la fábrica y
    en la CI del producto (evaluador y trinquetes sincronizados)."""
    from factory.quality import standalone_evaluator as sa
    from factory.quality.gates import export_plan, floor_plan

    plan_ratchets = export_plan(floor_plan("p"))["ratchets"]

    def passes(baseline: dict[str, float], value: float) -> bool:
        metrics = {"mutation_score_global": value}
        here = all(r.passed for r in ratchet.check(baseline, metrics) if r.metric == "mutation_score_global")
        ci = all(r["passed"] for r in sa.check_ratchets(plan_ratchets, baseline, metrics)
                 if r["metric"] == "mutation_score_global")  # fmt: skip
        assert here == ci  # la CI del producto juzga igual que la fábrica
        return here

    old = {"mutation_score_global": 1.0}  # la referencia de antes del cambio: solo la mejor marca
    assert passes(old, 0.992)  # primera entrega: aún no hay «como se encontró», vale el suelo del 1 %
    found = ratchet.updated_baseline(old, {"mutation_score_global": 0.992})
    assert found[ratchet.AS_FOUND] == 0.992 and found["mutation_score_global"] == 1.0
    assert not passes(found, 0.9905)  # antes pasaba (≥ 0,99): gastaba la holgura a costa de la siguiente
    assert passes(found, 0.9917)  # dentro del ruido de medida
    assert ratchet.updated_baseline(found, {"mutation_score_global": 0.9917})[ratchet.AS_FOUND] == 0.992
    assert ratchet.updated_baseline(found, {"mutation_score_global": 0.995})[ratchet.AS_FOUND] == 0.995
    assert not passes({**found, ratchet.AS_FOUND: 0.9}, 0.95)  # el suelo de la mejor marca sigue en pie
