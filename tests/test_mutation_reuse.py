"""INCR-3 (0.177.0): la mutación era el 94 % de la CI del producto y se repetía entera en cada entrega."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from factory.quality import mutation_reuse as mr

PIPELINE = Path(mr.__file__).parents[1] / "templates/product/.github/workflows/pipeline.yml"
REPORT = {
    "files": {
        "src/a.ts": {
            "mutants": [
                {"id": str(i), "status": s}
                for i, s in enumerate(["Killed", "Survived", "CompileError", "Timeout", "NoCoverage"])
            ]
        }
    }
}


def _git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@t"]
    done = subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True, text=True)
    return done.stdout.strip()


@pytest.fixture
def product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "src.txt").write_text("1")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    monkeypatch.chdir(repo)
    base = _git(repo, "rev-parse", "HEAD")
    state: dict[str, Any] = {"repo": repo, "report": json.dumps(REPORT), "downloads": []}
    state["runs"] = [
        {"databaseId": 9, "headSha": base, "headBranch": "dev"},
        {"databaseId": 8, "headSha": base, "headBranch": "feature/X-2"},
        {"databaseId": 7, "headSha": base, "headBranch": "feature/X-1"},
    ]
    state["missing"] = {"8"}
    real = mr._run

    def run(cmd: list[str]) -> str:
        if cmd[:3] == ["gh", "run", "list"]:
            return json.dumps(state["runs"])
        if cmd[:3] == ["gh", "run", "download"]:
            state["downloads"].append(cmd[3])
            if cmd[3] in state["missing"]:
                raise subprocess.CalledProcessError(1, cmd)
            (Path(cmd[-1]) / mr.INCREMENTAL).write_text(state["report"])
            return ""
        return real(cmd)

    monkeypatch.setattr(mr, "_run", run)
    return state


def _change(repo: Path, path: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text("x")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", path)


def test_the_ci_starts_from_the_last_green_delivery(product: dict[str, Any], tmp_path: Path) -> None:
    """Se salta el paso a pro y la evidencia caducada; lo que no estaba detectado se vuelve a probar."""
    out = tmp_path / "out" / mr.INCREMENTAL
    _change(product["repo"], "src/b.ts")
    assert mr.main(["--repo", "o/r", "--output", str(out)]) == 0
    assert product["downloads"] == ["8", "7"]
    kept = [m["status"] for m in json.loads(out.read_text())["files"]["src/a.ts"]["mutants"]]
    assert kept == ["Killed", "CompileError"]


@pytest.mark.parametrize(
    ("path", "full"),
    [
        ("package.json", True),
        ("package-lock.json", True),
        ("tsconfig.app.json", True),
        ("vitest.config.ts", True),
        ("src/jsdom.d.ts", True),
        ("qa/phases/typescript/F2.sh", True),
        ("tests/nadie-lo-nombra.ts", True),
        ("src/a.ts", False),
        ("src/a.test.ts", False),
        ("tests/integration/a.int.test.ts", False),
        ("tests/e2e/a.spec.ts", False),
        ("tests/e2e/helpers.ts", False),
        ("qa/evidence/X-1.json", False),
        ("README.md", False),
    ],
)
def test_what_stryker_cannot_see_forces_the_whole_mutation(
    product: dict[str, Any], tmp_path: Path, path: str, full: bool
) -> None:
    out = tmp_path / mr.INCREMENTAL
    _change(product["repo"], path)
    assert mr.main(["--repo", "o/r", "--output", str(out)]) == 0
    assert out.exists() is not full


TEXTS = {
    "src/a.test.ts": "import { f } from '../tests/fake-ccaa.js'",
    "src/b.test.ts": "import { g } from '../tests/otra.js'",
    "src/c.test.ts": "const cruce = indicadores",
    "src/d.test.ts": "read('public/data/cruce/indicadores.json')",
    "src/e.test.ts": "read(`tests/fixtures/portada/${x}`)",
    "tests/otra.ts": "import { f } from './fake-ccaa.js'",
    "vitest.config.ts": "setupFiles: ['tests/entorno.ts']",
}


@pytest.mark.parametrize(
    ("changed", "tests", "full"),
    [
        ("tests/fake-ccaa.ts", {"src/a.test.ts", "src/b.test.ts"}, None),  # también a través de otro ayudante
        ("public/data/cruce/indicadores.json", {"src/d.test.ts"}, None),  # una palabra corriente no cuenta
        ("tests/fixtures/portada/index.html", {"src/e.test.ts"}, None),
        ("tests/entorno.ts", set(), "tests/entorno.ts"),  # lo cargan todas las pruebas
        ("scripts/copy.mjs", set(), None),
    ],
)
def test_a_changed_helper_only_repeats_what_its_tests_detected(
    changed: str, tests: set[str], full: str | None
) -> None:
    """Con la mutación entera por cualquier ayudante, 7 de las 13 últimas entregas no habrían ganado nada."""
    assert mr.affected_tests([changed], TEXTS) == (frozenset(tests), full)


def test_what_an_affected_test_detected_is_tried_again() -> None:
    data = {
        "testFiles": {"src/a.test.ts": {"tests": [{"id": "1"}]}, "src/b.test.ts": {"tests": [{"id": "2"}]}},
        "files": {
            "src/a.ts": {
                "mutants": [
                    {"id": "10", "status": "Killed", "killedBy": ["1"]},
                    {"id": "11", "status": "Killed", "killedBy": ["2"]},
                    {"id": "12", "status": "CompileError"},
                ]
            }
        },
    }
    kept = mr.reusable(data, frozenset({"src/a.test.ts"}))["files"]["src/a.ts"]["mutants"]
    assert [m["id"] for m in kept] == ["11", "12"]


def test_any_problem_means_the_whole_mutation_never_a_broken_ci(
    product: dict[str, Any], tmp_path: Path
) -> None:
    out = tmp_path / mr.INCREMENTAL
    args = ["--repo", "o/r", "--output", str(out)]
    lost = {"databaseId": 7, "headSha": "0" * 40, "headBranch": "feature/X"}
    for change in ({"report": "no es JSON"}, {"missing": {"7", "8"}}, {"runs": []}, {"runs": [lost]}):
        before = {k: product[k] for k in change}
        product.update(change)
        assert mr.main(args) == 0 and not out.exists(), change
        product.update(before)


def test_only_the_way_into_dev_reuses_and_the_result_travels_in_the_evidence() -> None:
    jobs = yaml.safe_load(PIPELINE.read_text(encoding="utf-8"))["jobs"]
    dev, main = jobs["quality-dev"], jobs["quality-main"]
    names = [str(s.get("run", "")) for s in dev["steps"]]
    reuse = next(i for i, r in enumerate(names) if "qa/reuse_mutation.py" in r)
    assert reuse < next(i for i, r in enumerate(names) if "run-phases.sh dev" in r)
    assert "/reports/" in dev["env"]["QA_STRYKER_INCREMENTAL_FILE"]  # si no, la siguiente empieza de cero
    assert dev["permissions"]["actions"] == "read"
    assert "reuse_mutation" not in str(main) and "INCREMENTAL" not in str(main)  # a pro, siempre entera


def test_the_product_receives_the_same_program_as_the_factory(tmp_path: Path) -> None:
    from factory.product_template import refresh_managed_files, write_skeleton

    write_skeleton(tmp_path, "p")
    copy = tmp_path / "qa" / "reuse_mutation.py"
    assert copy.read_text() == Path(mr.__file__).read_text()
    copy.write_text("viejo")
    refresh_managed_files(tmp_path, "p")
    assert copy.read_text() == Path(mr.__file__).read_text()
