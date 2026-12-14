"""SIZE-1 (0.68.0): el rendimiento dura según el tamaño del producto, que fijan el Arquitecto y el QE."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from factory.agents.outputs import FileChange, HarnessOutput, SizeOutput
from factory.agents.runner import AgentCall, FakeRunner
from factory.control_plane.registry import Registry
from factory.control_plane.release import Releaser
from factory.quality import sizes
from tests.test_docs import Gh, _git

TEMPLATE = Path(__file__).parents[1] / "src" / "factory" / "templates" / "product" / "qa"


def test_the_bigger_size_wins() -> None:
    assert sizes.bigger("S", "M") == "M" and sizes.bigger("XL", "L") == "XL" and sizes.bigger("S", "S") == "S"
    assert sizes.table()["sizes"]["S"]["QA_SOAK_DURATION"] == "15m"
    assert sizes.table()["default"] == "L"  # sin tamaño, como hasta ahora (1 h de resistencia)


def _phases_env(tmp_path: Path, size: str | None) -> dict[str, str]:
    repo = tmp_path / "p"
    (repo / "qa" / "phases" / "x").mkdir(parents=True)
    shutil.copy(TEMPLATE / "run-phases.sh", repo / "qa" / "run-phases.sh")
    shutil.copy(TEMPLATE / "sizes.json", repo / "qa" / "sizes.json")
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["x"]}))
    if size:
        (repo / "qa" / "size.json").write_text(json.dumps({"size": size}))
    for n in range(1, 9):
        (repo / "qa" / "phases" / "x" / f"F{n}.sh").write_text("true\n")
    (repo / "qa" / "phases" / "x" / "F6.sh").write_text(
        'echo "$QA_SIZE $QA_SOAK_DURATION $QA_SOAK_WINDOW_S" > f6\n'
    )
    env = {**os.environ, "GITHUB_HEAD_REF": "feature/X-1", "GITHUB_REF_NAME": "feature/X-1"}
    subprocess.run(["bash", "qa/run-phases.sh", "main"], cwd=repo, env=env, check=True, capture_output=True)
    size_, soak, window = (repo / "f6").read_text().split()
    return {"size": size_, "soak": soak, "window": window}


def test_the_phases_get_the_durations_of_the_product_size(tmp_path: Path) -> None:
    assert _phases_env(tmp_path / "s", "S") == {"size": "S", "soak": "15m", "window": "150"}
    assert _phases_env(tmp_path / "none", None) == {"size": "L", "soak": "1h", "window": "600"}


def test_release_sizes_the_product_and_adapts_f6(tmp_path: Path) -> None:
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "dev", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    _git(clone, "config", "user.email", "t@t")
    _git(clone, "config", "user.name", "t")
    (clone / "qa" / "phases" / "ts").mkdir(parents=True)
    (clone / "qa" / "phases" / "ts" / "F6.sh").write_text('SOAK_DURATION="1h"\n')
    _git(clone, "add", "-A")
    _git(clone, "commit", "-qm", "base")
    _git(clone, "push", "-q", "origin", "HEAD:dev")

    def adapt(call: AgentCall) -> HarnessOutput:
        assert call.write_allowed_paths == ("qa/phases/*",) and "qa/phases/ts/F6.sh" in call.prompt
        (clone / "qa" / "phases" / "ts" / "F6.sh").write_text('SOAK_DURATION="${QA_SOAK_DURATION:-1h}"\n')
        (clone / "borrador.txt").write_text("x")  # fuera de lo permitido: se deshace
        return HarnessOutput(files_changed=[FileChange(path="qa/phases/ts/F6.sh", change="modify")])

    runner = FakeRunner({
        "architect_size": [SizeOutput(size="S", why="web pequeña sin API propia")],
        "qe_size": [SizeOutput(size="M", why="depende del INE")],
        "qe_harness": [adapt],
    })  # fmt: skip
    reg, gh = Registry(), Gh(clone)
    r = Releaser(reg, gh, runner, "ine", lambda *a: _git(clone, *a), repo=clone, sleep=lambda _: None)  # type: ignore[arg-type]
    assert r.size("INE-1") is None
    assert gh.merged == [("PR-D", "feature/INE-1-size", "dev")]
    saved = json.loads(_git(clone, "show", "feature/INE-1-size:qa/size.json"))
    assert saved["size"] == "M" and saved["architect"]["size"] == "S"  # no coinciden: el mayor
    shown = _git(clone, "show", "--name-only", "--format=", "feature/INE-1-size")
    assert "qa/phases/ts/F6.sh" in shown and "borrador.txt" not in shown
    assert any(e["rule_id"] == "SIZE-1" for e in reg.events("INE-1"))
    assert r.size("INE-1") is None and len(gh.merged) == 1  # una sola vez por historia


def test_the_developer_knows_ui_design() -> None:
    """0.69.0 (UI-1): FACT-1 salió funcional pero con el aspecto por defecto del navegador."""
    from factory.agents.roles import ROLES

    for name in ("developer", "architect_fix"):
        prompt = ROLES[name].system_prompt()
        assert "diseñador UX/UI sénior" in prompt and "tokens de diseño" in prompt
    assert "diseñador UX/UI sénior" not in ROLES["qe_verifier"].system_prompt()
