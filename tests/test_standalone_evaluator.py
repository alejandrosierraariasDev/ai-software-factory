"""El evaluador que se copia a los productos debe decidir exactamente igual que la fábrica."""

from __future__ import annotations

import json
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from factory.quality import ratchet
from factory.quality import standalone_evaluator as sa
from factory.quality.gates import FLOOR, GatePlan, evaluate, export_plan, floor_plan

NAMES = sorted({g.name for g in FLOOR})


@settings(max_examples=150, deadline=None)
@given(
    st.dictionaries(st.sampled_from(NAMES), st.floats(min_value=0, max_value=5000, allow_nan=False)),
    st.sampled_from(["dev", "main"]),
    st.sampled_from([[], ["python"], ["kotlin"]]),
)
def test_same_verdict_as_factory(metrics: dict[str, float], stage: str, stacks: list[str]) -> None:
    plan = floor_plan("p", stacks)
    ours = evaluate(plan, stage, metrics)  # type: ignore[arg-type]
    theirs = sa.evaluate(export_plan(plan), stage, metrics)
    assert ours.passed == theirs["passed"]
    assert [r.name for r in ours.failures()] == [r["name"] for r in theirs["results"] if not r["passed"]]


def test_tampered_plan_fails_against_embedded_floor() -> None:
    exported = export_plan(floor_plan("p"))
    exported["gates"] = [g for g in exported["gates"] if g["name"] != "secrets_found"]  # type: ignore[union-attr]
    green = {g.name: g.threshold for g in FLOOR}
    assert not sa.evaluate(exported, "main", green)["passed"]


def test_same_ratchets_as_factory() -> None:
    base = {
        "mutation_score_global": 0.8,
        "load_p95_ms": 1000,
        "load_error_rate": 0.01,
        "line_coverage_global": 0.9,
        "branch_coverage_global": 0.9,
    }
    now = {**base, "load_p95_ms": 1100}
    ours = [(r.metric, r.passed, r.stops_the_line) for r in ratchet.check(base, now)]
    exported = export_plan(floor_plan("p"))
    theirs = [
        (r["metric"], r["passed"], r["stops_the_line"])
        for r in sa.check_ratchets(exported["ratchets"], base, now)
    ]  # type: ignore[arg-type]
    assert ours == theirs


def test_cli_exit_codes(tmp_path: Path) -> None:
    plan = tmp_path / "gates.json"
    plan.write_text(json.dumps(export_plan(floor_plan("p"))))
    metrics = tmp_path / "m.json"
    green = {g.name: g.threshold for g in FLOOR}
    base = {
        "mutation_score_global": 0.8,
        "load_p95_ms": 1000,
        "load_error_rate": 0.01,
        "line_coverage_global": 0.9,
        "branch_coverage_global": 0.9,
    }
    metrics.write_text(json.dumps({**green, **base}))
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(base))
    args = ["--plan", str(plan), "--stage", "main", "--metrics", str(metrics), "--baseline", str(baseline)]
    assert sa.main(args) == sa.EXIT_OK
    metrics.write_text(json.dumps({**green, **base, "load_p95_ms": 1200}))
    assert sa.main(args) == sa.EXIT_STOP_THE_LINE
    metrics.write_text(json.dumps({}))
    assert sa.main(args) == sa.EXIT_FAIL


def test_plan_roundtrip() -> None:
    plan = floor_plan("p", ["java"])
    assert (
        GatePlan.model_validate(
            {k: v for k, v in export_plan(plan).items() if k in ("product", "version", "stacks", "gates")}
        )
        == plan
    )


def test_product_skeleton(tmp_path: Path) -> None:
    import subprocess
    import sys

    from factory.product_template import write_skeleton

    created = {str(p.relative_to(tmp_path)) for p in write_skeleton(tmp_path, "ine-explorer")}
    assert {"qa/gates.json", "qa/evaluate_gates.py", ".github/workflows/pipeline.yml"} <= created
    copied = (tmp_path / "qa" / "evaluate_gates.py").read_text()
    assert copied == Path(sa.__file__).read_text()  # misma lógica que la fábrica
    check = subprocess.run(
        [sys.executable, "qa/evaluate_gates.py", "--plan", "qa/gates.json", "--check-plan"],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    assert check.returncode == 0
    assert "{{PRODUCT}}" not in (tmp_path / "README.md").read_text()
    assert write_skeleton(tmp_path, "ine-explorer") == []  # no sobrescribe


def test_relative_latency_changes_below_the_noise_floor_do_not_fail() -> None:
    """FACT-8 (0.38.0): la web responde en 11 ms y la resistencia daba un 76 % de «degradación»."""
    plan = floor_plan("p")
    green = {g.name: g.threshold for g in FLOOR}
    for noisy in (
        {"load_p95_ms": 11.1, "soak_degradation_ratio": 0.757},
        {"load_p95_ms": 11.1, "perf_regression_ratio": 0.5},
    ):
        metrics = {**green, **noisy}
        ours = evaluate(plan, "main", metrics)  # type: ignore[arg-type]
        assert ours.passed and sa.evaluate(export_plan(plan), "main", metrics)["passed"]
    slow = {**green, "load_p95_ms": 40.0, "soak_degradation_ratio": 0.757}  # 40 ms → 70 ms: cuenta
    assert not evaluate(plan, "main", slow).passed  # type: ignore[arg-type]
    fast = {"load_p95_ms": 10.0}
    assert all(r.passed for r in ratchet.check(fast, {"load_p95_ms": 14.0}) if r.metric == "load_p95_ms")
