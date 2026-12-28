"""EARLY-1 (0.178.0): la entrada en dev dice lo rápido antes de lanzar la mutación.

En 21 de los 24 últimos rechazos de ine-explorer ya había un fallo rápido (estilo, pruebas de navegador,
evidencia de la fábrica) y se esperó la mutación, de 25 a 90 min, para decirlo."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from factory.control_plane.publisher import read_gate_report

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "src" / "factory" / "templates" / "product" / "qa"
EVALUATOR = ROOT / "src" / "factory" / "quality" / "standalone_evaluator.py"


def _gate(name: str, category: str, direction: str, threshold: float) -> dict[str, Any]:
    return {"name": name, "category": category, "direction": direction, "threshold": threshold,
            "stage": "dev"}  # fmt: skip


PLAN = {
    "gates": [
        _gate("lint_errors", "technical", "max", 0),
        _gate("regression_failures", "technical", "max", 0),
        _gate("mutation_score_global", "technical", "min", 0.9),
        _gate("unit_test_failures", "technical", "max", 0),
        _gate("ui_smoke_failures", "business", "max", 0),
    ],
    "floor": [],
    "ratchets": [{"metric": "mutation_score_global", "direction": "min", "tolerance": 0.0}],
}


def _run(
    tmp_path: Path, stage: str = "dev", *, lint: int = 0, regression: int = 0,
    evidence: dict[str, float] | None = None, plan: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:  # fmt: skip
    repo = tmp_path / "p"
    phases = repo / "qa" / "phases" / "x"
    phases.mkdir(parents=True)
    shutil.copy(QA / "run-phases.sh", repo / "qa" / "run-phases.sh")
    shutil.copy(EVALUATOR, repo / "qa" / "evaluate_gates.py")
    (repo / "qa" / "stack.json").write_text('{"stacks": ["x"]}')
    (repo / "qa" / "gates.json").write_text(plan if plan is not None else json.dumps(PLAN))
    (repo / "qa" / "baseline.json").write_text('{"mutation_score_global": 1.0}')
    (repo / "qa" / "evidence").mkdir()
    (repo / "qa" / "evidence" / "X-1.json").write_text(json.dumps(evidence or {"ui_smoke_failures": 0}))
    measured = {
        "F1": {"lint_errors": lint},
        "F2": {"mutation_score_global": 1.0, "unit_test_failures": 0},
        "F7": {"regression_failures": regression},
    }
    for n in range(1, 9):
        body = f"echo F{n} >> order\n"
        if f"F{n}" in measured:
            body += f"echo '{json.dumps(measured[f'F{n}'])}' > metrics/F{n}-x.json\n"
        (phases / f"F{n}.sh").write_text(body)
    seed = repo / "reports" / "mutacion" / "seed.json"
    seed.parent.mkdir(parents=True)
    seed.write_text("{}")
    env = {**os.environ, "GITHUB_HEAD_REF": "feature/X-1" if stage == "dev" else "dev",
           "QA_PERF_AT_RELEASE": "1", "QA_STRYKER_INCREMENTAL_FILE": str(seed)}  # fmt: skip
    done = subprocess.run(["bash", "qa/run-phases.sh", stage], cwd=repo, env=env, capture_output=True,
                          text=True, check=False)  # fmt: skip
    return done, (repo / "order").read_text().split(), repo


@pytest.mark.parametrize(
    ("broken", "gate"),
    [
        ({"lint": 1}, "lint_errors"),
        ({"regression": 8}, "regression_failures"),
        ({"evidence": {"ui_smoke_failures": 5}}, "ui_smoke_failures"),
    ],
)
def test_a_quick_failure_is_told_without_the_mutation(tmp_path: Path, broken: Any, gate: str) -> None:
    done, order, repo = _run(tmp_path, **broken)
    assert done.returncode == 1 and "F2" not in order
    failures = read_gate_report(repo / "reports")  # lo que lee la fábrica de la evidencia de la CI
    assert len(failures) == 1 and failures[0].startswith(gate)  # y no «mutación sin evidencia»
    assert not (repo / "reports" / "mutacion" / "seed.json").exists()


def test_all_the_quick_failures_come_together(tmp_path: Path) -> None:
    _, order, repo = _run(tmp_path, lint=1, regression=8)
    assert order == ["F1", "F3", "F4", "F5", "F7"]
    names = {f.split(":")[0] for f in read_gate_report(repo / "reports")}
    assert names == {"lint_errors", "regression_failures"}


def test_without_quick_failures_every_phase_runs_and_nothing_is_approved_early(tmp_path: Path) -> None:
    done, order, repo = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert sorted(order) == ["F1", "F2", "F3", "F4", "F5", "F7", "F8"]
    assert not (repo / "reports" / "gates-dev.json").exists()  # el veredicto es de la evaluación completa
    assert (repo / "reports" / "mutacion" / "seed.json").exists()


def test_the_way_to_production_is_never_cut(tmp_path: Path) -> None:
    done, order, _ = _run(tmp_path, "main", lint=1, regression=8)
    assert done.returncode == 0, done.stderr
    assert order == [f"F{n}" for n in range(1, 9)]


def test_if_the_early_judge_breaks_everything_runs(tmp_path: Path) -> None:
    broken = json.dumps({"gates": [{"name": "lint_errors", "direction": "max"}]})  # sin fase ni umbral
    done, order, _ = _run(tmp_path, lint=1, plan=broken)
    assert done.returncode == 0 and "F2" in order


def test_a_technical_backup_in_the_evidence_is_not_judged_early(tmp_path: Path) -> None:
    backup = {"ui_smoke_failures": 0, "mutation_score_global": 0.1}  # F2 medirá la de verdad
    done, order, _ = _run(tmp_path, evidence=backup)
    assert done.returncode == 0 and "F2" in order
