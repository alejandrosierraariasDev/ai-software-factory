"""0.56.0: la vuelta tarda menos (REL-2, PRE-1, 2 intentos del Developer)."""

from __future__ import annotations

import json
from pathlib import Path

from factory.control_plane import preflight
from factory.control_plane.workflow import SliceConfig
from factory.quality import standalone_evaluator as sa


def _gate(name: str, category: str, direction: str, threshold: float) -> dict[str, object]:
    return {
        "name": name,
        "category": category,
        "direction": direction,
        "threshold": threshold,
        "stage": "dev",
    }


PLAN = {
    "gates": [
        _gate("mutation_score_new_code", "technical", "min", 0.9),
        _gate("load_p95_ms", "technical", "max", 2000),
        _gate("ui_smoke_failures", "business", "max", 0),
    ],
    "ratchets": [{"metric": "load_p95_ms", "direction": "max", "tolerance": 0.05}],
    # 0.65.0: el suelo viaja en gates.json; con el rendimiento quitado, decía «load_p95_ms: falta» (FACT-11)
    "floor": [{"name": "load_p95_ms", "direction": "max", "threshold": 2000, "stage": "dev"}],
}


def test_the_developer_gets_two_attempts_before_the_architect() -> None:
    assert SliceConfig(item="X").max_attempts == 2


def test_performance_is_not_required_in_pre_for_each_subtask(tmp_path: Path) -> None:
    plan, metrics = tmp_path / "gates.json", tmp_path / "m.json"
    plan.write_text(json.dumps(PLAN))
    metrics.write_text(json.dumps({"mutation_score_new_code": 0.95, "ui_smoke_failures": 0}))
    base = ["--plan", str(plan), "--stage", "dev", "--metrics", str(metrics)]
    assert sa.main(base) == sa.EXIT_FAIL  # sin la marca, falta el rendimiento
    assert sa.main([*base, "--perf-at-release"]) == sa.EXIT_OK
    main = ["--plan", str(plan), "--stage", "main", "--metrics", str(metrics), "--perf-at-release"]
    assert sa.main(main) == sa.EXIT_FAIL  # al pasar a pro, sí


def test_preflight_judges_only_what_it_measured() -> None:
    found = preflight.failures(PLAN, {"mutation_score_new_code": 0.7}, {"load_p95_ms": 10})
    assert found == ("mutation_score_new_code: no alcanza el umbral (valor 0.7, umbral 0.9)",)
    assert preflight.failures(PLAN, {"mutation_score_new_code": 0.95}, {}) == ()


def test_preflight_without_a_quality_plan_leaves_it_to_ci(tmp_path: Path) -> None:
    assert preflight.run(tmp_path, "X-1") is None
