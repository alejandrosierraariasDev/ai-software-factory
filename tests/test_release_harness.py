"""Tests ocultos para cualquier stack, aceptación a ciegas del PO, trinquetes y paso a producción."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from factory.agents.outputs import AcceptanceCheck, AcceptanceOutput, ReleaseVerdictOutput
from factory.agents.runner import AgentCall, FakeRunner
from factory.contracts.models import FileChange, QualityStrategy, RequirementsSpecification
from factory.control_plane.acceptance import app_evidence, verify_acceptance
from factory.control_plane.publisher import DeliveryOutcome
from factory.control_plane.registry import Registry
from factory.control_plane.release import Releaser, ReleaseResult, run_with_release
from factory.quality.container_harness import ContainerHarness, native_dir
from factory.quality.harness import map_to_test_cases, parse_trx
from tests.conftest import GOOD_CODE, env, git, spec_payload, strategy_payload
from tests.test_products_delivery import _factory
from tests.test_workflow_e2e import PASS, base_script, developer

ROOT = Path(__file__).resolve().parents[1]


def spec() -> RequirementsSpecification:
    return RequirementsSpecification(envelope=env("C04", "C04-CALC-1"), payload=spec_payload())


def strategy() -> QualityStrategy:
    return QualityStrategy(envelope=env("C08", "C08-CALC-1"), payload=strategy_payload())


JUNIT = """<testsuites><testsuite name="s">
<testcase name="{a}"/><testcase name="{b}"><failure message="x"/></testcase>
</testsuite></testsuites>"""

# ------------------------------------------------------------------ harness para cualquier stack


def _product(tmp_path: Path, *, compose: bool = True, stacks: Sequence[str] = ("java",)) -> Path:
    repo = tmp_path / "repo"
    (repo / "qa").mkdir(parents=True)
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": list(stacks)}))
    if compose:
        (repo / "compose.yaml").write_text("services:\n  app:\n    build: .\n")
    return repo


def _hidden(tmp_path: Path, suite: str) -> Path:
    hidden = tmp_path / "hidden"
    d = hidden / suite
    d.mkdir(parents=True)
    for tc in strategy().payload.test_cases:
        (d / tc.path).write_text("# test oculto")
    return hidden


class FakeDocker:
    def __init__(
        self, *, app_starts: bool = True, report: str | None = None, name: str = "blackbox.xml"
    ) -> None:
        self.calls: list[list[str]] = []
        self.app_starts, self.report, self.name = app_starts, report, name

    def __call__(self, cmd: Sequence[str], cwd: Path | None, timeout: int) -> int:
        self.calls.append(list(cmd))
        if cmd[0] == "sh" and "logs" in cmd[-1]:  # registro de la app
            Path(cmd[-1].rsplit("> ", 1)[1].split(" ")[0].strip("'")).write_text(
                "Error: Cannot find module dist/main.js"
            )
            return 0
        if "up" in cmd:
            return 0 if self.app_starts else 1
        if "run" in cmd and self.report is not None:
            out = Path(next(a.split(":")[0] for a in cmd if a.endswith(":/out")))
            (out / self.name).write_text(self.report)
        return 0


def test_blackbox_runs_against_the_app_whatever_the_stack(tmp_path: Path) -> None:
    repo = _product(tmp_path, stacks=["dotnet"])
    report = JUNIT.format(a="test_tc_calc_1_suma", b="test_tc_calc_2_tipo")
    docker = FakeDocker(report=report)
    results = ContainerHarness(exec=docker).run(repo, _hidden(tmp_path, "blackbox"), strategy())
    assert {r.test_id: r.outcome for r in results} == {"TC-CALC-1": "passed", "TC-CALC-2": "failed"}
    up, run, down = docker.calls
    assert up[-4:] == ["up", "-d", "--build", "--wait"] and down[-3:] == ["down", "-v", "--remove-orphans"]
    assert "APP_URL=http://qe-app:8080" in run and any(a.endswith("_default") for a in run)
    assert not (repo / "tests").exists()  # nada se escribe en el repositorio del producto


def test_app_that_does_not_start_counts_as_error(tmp_path: Path) -> None:
    docker = FakeDocker(app_starts=False)
    results = ContainerHarness(exec=docker).run(_product(tmp_path), _hidden(tmp_path, "blackbox"), strategy())
    assert {r.outcome for r in results} == {"error"} and len(results) == 2
    assert docker.calls[-1][-3:] == ["down", "-v", "--remove-orphans"]  # siempre se limpia


def test_without_compose_nothing_passes(tmp_path: Path) -> None:
    results = ContainerHarness(exec=FakeDocker()).run(
        _product(tmp_path, compose=False), _hidden(tmp_path, "blackbox"), strategy()
    )
    assert {r.outcome for r in results} == {"error"}


def test_native_tests_go_into_a_throwaway_copy(tmp_path: Path) -> None:
    repo = _product(tmp_path, stacks=["java"])
    report = JUNIT.format(a="tc_calc_1_suma()", b="tc_calc_2_tipo()")  # estilo JUnit 5
    docker = FakeDocker(report=report, name="TEST-qehidden.xml")
    results = ContainerHarness(exec=docker).run(repo, _hidden(tmp_path, "native"), strategy())
    assert {r.test_id: r.outcome for r in results} == {"TC-CALC-1": "passed", "TC-CALC-2": "failed"}
    (cmd,) = docker.calls
    assert "eclipse-temurin:25-jdk" in cmd and not (repo / "src").exists()
    assert native_dir("kotlin") == "src/test/kotlin/qehidden" and native_dir("ios") is None


def test_trx_from_dotnet(tmp_path: Path) -> None:
    trx = tmp_path / "r.trx"
    trx.write_text(
        '<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><Results>'
        '<UnitTestResult testName="QeHidden.Calc.tc_calc_1_suma" outcome="Passed"/>'
        '<UnitTestResult testName="QeHidden.Calc.tc_calc_2_tipo" outcome="Failed"/>'
        "</Results></TestRun>"
    )
    cases = parse_trx(trx)
    assert {r.test_id: r.outcome for r in map_to_test_cases(cases, strategy())} == {
        "TC-CALC-1": "passed",
        "TC-CALC-2": "failed",
    }


# ------------------------------------------------------------------ aceptación a ciegas del PO


def _evidence(tmp_path: Path, outcomes: dict[str, str]) -> list[dict[str, Any]]:
    from factory.contracts.models import TestResult

    results = [TestResult(test_id=k, outcome=v) for k, v in outcomes.items()]  # type: ignore[arg-type]
    return app_evidence(spec(), strategy(), results, _hidden(tmp_path, "blackbox"))


def _check(ac: str, ev: str, verdict: str = "accept") -> AcceptanceCheck:
    return AcceptanceCheck(acceptance_criterion=ac, evidence_ids=[ev], observed="visto", verdict=verdict)  # type: ignore[arg-type]


def test_po_cannot_accept_on_red_evidence(tmp_path: Path) -> None:
    ev = _evidence(tmp_path, {"TC-CALC-1": "passed", "TC-CALC-2": "failed"})
    acs = list(spec().acceptance_criteria())
    tcs = {tc.spec_trace.acceptance_criterion: tc.id for tc in strategy().payload.test_cases}
    out = AcceptanceOutput(checks=[_check(ac, tcs[ac]) for ac in acs], verdict="accept")
    v = verify_acceptance(spec(), ev, out)
    assert not v.accepted and any("en rojo" in i for i in v.issues)
    assert v.app_ratio == 0.5


def test_po_accepts_when_everything_is_green_on_the_app(tmp_path: Path) -> None:
    ev = _evidence(tmp_path, {"TC-CALC-1": "passed", "TC-CALC-2": "passed"})
    tcs = {tc.spec_trace.acceptance_criterion: tc.id for tc in strategy().payload.test_cases}
    out = AcceptanceOutput(checks=[_check(ac, tc) for ac, tc in tcs.items()], verdict="accept")
    v = verify_acceptance(spec(), ev, out)
    assert v.accepted and v.app_ratio == 1.0 and not v.issues
    missing = AcceptanceOutput(checks=out.checks[:1], verdict="accept")
    assert not verify_acceptance(spec(), ev, missing).accepted


def test_the_po_may_cite_screenshots_and_knows_their_figures_are_simulated(tmp_path: Path) -> None:
    """SHOTS-1 (0.107.0): en FACT-43 el PO rechazó por «cifras del IPC no creíbles» en las capturas, que se
    hacen con los datos inventados del QE, y su cita de las capturas contaba como evidencia inexistente."""
    from factory.control_plane import workflow

    ev = _evidence(tmp_path, {"TC-CALC-1": "passed", "TC-CALC-2": "passed"})
    tcs = {tc.spec_trace.acceptance_criterion: tc.id for tc in strategy().payload.test_cases}
    checks = [
        AcceptanceCheck(acceptance_criterion=ac, evidence_ids=[tc, "visual-375.png"], observed="ok",
                        verdict="accept")
        for ac, tc in tcs.items()
    ]  # fmt: skip
    out = AcceptanceOutput(checks=checks, verdict="accept")
    v = verify_acceptance(spec(), ev, out, shots=["visual-375.png"])
    assert v.accepted and not v.issues
    only_shot = AcceptanceOutput(checks=[c.model_copy(update={"evidence_ids": ["visual-375.png"]})
                                         for c in checks], verdict="accept")  # fmt: skip
    assert not verify_acceptance(spec(), ev, only_shot, shots=["visual-375.png"]).accepted
    assert "SIMULADOS" in workflow.SIMULATED_DATA


def test_po_rejection_goes_back_to_developer(repo: Path, tmp_path: Path) -> None:
    def reject(call: AgentCall) -> AcceptanceOutput:
        tcs = {tc.spec_trace.acceptance_criterion: tc.id for tc in strategy().payload.test_cases}
        checks = [_check(ac, tc) for ac, tc in tcs.items()]
        checks[0] = _check(checks[0].acceptance_criterion, checks[0].evidence_ids[0], "reject")
        return AcceptanceOutput(checks=checks, verdict="reject")

    def fix(call: AgentCall) -> Any:
        assert "aceptado por el PO en la app" in call.prompt
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n")
        from factory.agents.outputs import DeveloperOutput

        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    from factory.demo import po_accepts

    script = base_script() | {
        "developer": [developer(GOOD_CODE), fix],
        "qe_verifier": [PASS, PASS],
        "po_acceptance": [reject, po_accepts],
    }
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")])
    assert f.run()["status"] == "merged"
    rules_used = [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "po_acceptance"]
    assert rules_used == ["ACCEPT-2", "ACCEPT-1"]
    evidence = json.loads((repo / "qa" / "evidence" / "CALC-1.json").read_text())
    assert evidence["po_blind_acceptance"] == 1.0
    assert evidence["item_acceptance_criteria_verified_on_app_ratio"] == 1.0


def test_when_the_po_keeps_rejecting_the_architect_steps_in(repo: Path, tmp_path: Path) -> None:
    """0.55.0 (ARCH-1): FACT-11 se bloqueó con «FIX-7: el PO no acepta» sin pasar por el Arquitecto."""

    def reject(call: AgentCall) -> AcceptanceOutput:
        tcs = {tc.spec_trace.acceptance_criterion: tc.id for tc in strategy().payload.test_cases}
        checks = [_check(ac, tc) for ac, tc in tcs.items()]
        checks[0] = _check(checks[0].acceptance_criterion, checks[0].evidence_ids[0], "reject")
        return AcceptanceOutput(checks=checks, verdict="reject")

    def fix(call: AgentCall) -> Any:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n")
        from factory.agents.outputs import DeveloperOutput

        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    from factory.demo import po_accepts

    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "architect_fix": [fix],
        "qe_verifier": [PASS, PASS],
        "po_acceptance": [reject, po_accepts],
    }
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], max_attempts=1)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert "architect_takeover" in [e["kind"] for e in f.registry.events("CALC-1")]


# ------------------------------------------------------------------ trinquetes y parada de línea


def _faster(call: AgentCall) -> Any:
    from factory.agents.outputs import DeveloperOutput

    assert "load_p95_ms" in call.prompt  # el Developer recibe qué empeoró
    assert call.cwd is not None
    (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "# más rápido\n")
    return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])


def test_perf_regression_stops_the_line_until_the_item_fixes_it(repo: Path, tmp_path: Path) -> None:
    slow = DeliveryOutcome(
        "ci_failed", detail="CI en rojo", failures=("trinquete load_p95_ms: 1200 frente a 1000",)
    )
    ok = DeliveryOutcome("merged", metrics={"load_p95_ms": 950.0, "mutation_score_global": 0.9})
    script = base_script() | {
        "developer": [developer(GOOD_CODE), _faster],
        "qe_verifier": [PASS, PASS],
    }
    f, _, notes = _factory(repo, tmp_path, script, [slow, ok], product="calc")
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    kinds = [e["kind"] for e in f.registry.events("CALC-1")]
    assert kinds.index("stop_the_line") < kinds.index("architect_notified") < kinds.index("line_resumed")
    assert f.registry.active_freeze("calc") is None
    assert f.registry.baseline("calc") == {
        "load_p95_ms": 950.0,
        "mutation_score_global": 0.9,
        "mutation_score_global_as_found": 0.9,  # FOUND-1 (0.169.0): la nota con que la encuentra la siguiente
    }
    assert any("Parada de línea" in n for n in notes)


def test_next_item_starts_with_the_best_known_baseline(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], product="calc")
    f.registry.save_baseline("calc", {"mutation_score_global": 0.88})
    f.run()
    assert json.loads((repo / "qa" / "baseline.json").read_text()) == {"mutation_score_global": 0.88}
    assert "referencia de los trinquetes" in git(repo, "log", "--format=%s", "-n", "30")


# ------------------------------------------------------------------ paso a producción


class FakeGh:
    def __init__(self, checks: list[dict[str, str]], failures: list[str] | None = None) -> None:
        self._checks, self._failures = checks, failures or []
        self.merged: list[tuple[str, str, str]] = []
        self.tags: list[str] = []
        self.heads_asked, self.stale_first = 0, False

    def find_pr(self, head: str, base: str) -> str | None:
        return None

    def open_pr(self, head: str, base: str, title: str, body: str) -> str:
        assert (head, base) == ("dev", "main")
        return "PR-9"

    def checks(self, pr: str) -> list[dict[str, str]]:
        return self._checks

    def pr_head(self, pr: str) -> str:
        self.heads_asked += 1
        return "sha-old" if self.heads_asked == 1 and self.stale_first else "sha-dev"

    def failed_gates(self, failed: list[dict[str, str]]) -> list[str]:
        return self._failures

    def gate_metrics(self, checks: list[dict[str, str]]) -> dict[str, float]:
        return {"stress_error_rate": 0.002, "po_blind_acceptance": 1.0}

    def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
        self.merged.append((pr, head, base))

    def branch_sha(self, branch: str) -> str:
        return "abc"

    def tag(self, name: str, sha: str) -> None:
        self.tags.append(name)

    def close_stale_fixes(self, item: str) -> list[str]:
        self.tidied = [*getattr(self, "tidied", []), item]
        return []


GREEN = [{"name": "gates de paso a pro (main)", "bucket": "pass", "link": ""}]
RED = [{"name": "gates de paso a pro (main)", "bucket": "fail", "link": ""}]


def _fake_git(*a: str) -> str:
    return "sha-main" if a[:1] == ("merge-base",) else "sha-dev"  # dev aún no está en main


def _releaser(gh: FakeGh, qe: list[Any], *, merged: bool = True) -> tuple[Releaser, Registry, list[str]]:
    reg = Registry()
    if merged:
        reg.log_event("INE-1", "merged", {"role": "orchestrator"})
    notes: list[str] = []
    r = Releaser(reg, gh, FakeRunner({"qe_release": qe}), "ine", _fake_git, notify=notes.append,  # type: ignore[arg-type]
                 sleep=lambda _: None)  # fmt: skip
    return r, reg, notes


def test_release_goes_to_main_when_gates_and_qe_agree() -> None:
    gh = FakeGh(GREEN)
    r, reg, notes = _releaser(gh, [ReleaseVerdictOutput(recommendation="PASS")])
    res = r.release("INE-1")
    assert (
        res.status == "released" and gh.merged == [("PR-9", "dev", "main")] and gh.tags == ["release-INE-1"]
    )
    assert gh.tidied == ["INE-1"]  # 0.43.0: sus arreglos abiertos se cierran
    assert "producción" in notes[-1]
    assert [e["rule_id"] for e in reg.events("INE-1") if e["kind"] == "release_gate"] == ["RELEASE-6"]


def test_pages_publication_is_not_a_release_gate() -> None:
    """FACT-8 (0.38.0): Pages se activa en la Entrega, después; su flujo en rojo no para la release."""
    pages = {"name": "publicar", "bucket": "fail", "link": "", "workflow": "pages"}
    gh = FakeGh([*GREEN, pages])
    r, _, _ = _releaser(gh, [ReleaseVerdictOutput(recommendation="PASS")])
    assert r.release("INE-1").status == "released"


def test_release_red_goes_back_to_pre_and_stops_the_line_on_performance() -> None:
    gh = FakeGh(RED, ["spike_p95_ms: no alcanza el umbral (valor 2600, umbral 2000)"])
    r, reg, notes = _releaser(gh, [])
    res = r.release("INE-1")
    assert res.status == "failed" and res.fix_item == "INE-1-fix1" and not gh.merged
    assert reg.active_freeze("ine") is not None and reg.active_freeze("ine")["fix_item"] == "INE-1-fix1"  # type: ignore[index]
    assert "Vuelve a pre" in notes[-1]
    blocked = r.release("INE-1")  # con la línea parada no se intenta otra release
    assert blocked.status == "blocked" and blocked.rule_id == "RELEASE-3"


def test_second_release_qe_breaks_the_tie() -> None:
    gh = FakeGh(GREEN)
    qe = [
        ReleaseVerdictOutput(recommendation="FAIL", findings=["dudas"]),
        ReleaseVerdictOutput(recommendation="PASS"),
    ]
    r, reg, _ = _releaser(gh, qe)
    assert r.release("INE-1").status == "released"
    rules_used = [e["rule_id"] for e in reg.events("INE-1") if e["kind"] == "release_gate"]
    assert rules_used == ["RELEASE-7", "RELEASE-6"]


def test_no_release_without_the_item_in_dev() -> None:
    r, _, _ = _releaser(FakeGh(GREEN), [], merged=False)
    res = r.release("INE-1")
    assert res.status == "blocked" and res.rule_id == "RELEASE-1"


def test_release_loop_opens_fix_items_and_retries() -> None:
    runs: list[tuple[str, dict[str, str]]] = []
    releases = [
        ReleaseResult("failed", "rojo", ("spike_p95_ms: 2600",), fix_item="INE-1-fix1"),
        ReleaseResult("released"),
    ]

    def run_slice(item: str, sources: dict[str, str]) -> str:
        runs.append((item, sources))
        return "merged"

    status, history = run_with_release(
        "INE-1", {"jira://INE-1": "ticket"}, run_slice=run_slice, release=lambda _: releases.pop(0)
    )
    assert status == "released" and [i for i, _ in runs] == ["INE-1", "INE-1-fix1"]
    assert "spike_p95_ms" in runs[1][1]["release://INE-1"] and "jira://INE-1" in runs[1][1]
    endless = run_with_release(
        "X", {}, run_slice=run_slice,
        release=lambda _: ReleaseResult("failed", "rojo", fix_item="X-fix"), max_fixes=1,
    )  # fmt: skip
    assert endless[0] == "escalated" and len(endless[1]) == 2


# ------------------------------------------------------------------ pipeline del producto (script real)


def test_release_pipeline_takes_the_worst_evidence_of_all_items(tmp_path: Path) -> None:
    repo = tmp_path / "p"
    (repo / "qa" / "phases" / "python").mkdir(parents=True)
    for n in range(1, 9):
        (repo / "qa" / "phases" / "python" / f"F{n}.sh").write_text("true\n")
    (repo / "qa" / "stack.json").write_text('{"stacks": ["python"]}')
    gates = [
        {"name": "po_blind_acceptance", "direction": "min"},
        {"name": "blocking_findings", "direction": "max"},
    ]
    (repo / "qa" / "gates.json").write_text(json.dumps({"gates": gates}))
    (repo / "qa" / "evidence").mkdir()
    (repo / "qa" / "evidence" / "A-1.json").write_text('{"po_blind_acceptance": 1.0, "blocking_findings": 0}')
    (repo / "qa" / "evidence" / "B-2.json").write_text('{"po_blind_acceptance": 0.0, "blocking_findings": 2}')
    script = ROOT / "src" / "factory" / "templates" / "product" / "qa" / "run-phases.sh"
    env = {**os.environ, "GITHUB_HEAD_REF": "dev"}
    subprocess.run(["bash", str(script), "main"], cwd=repo, env=env, check=True, capture_output=True)
    worst = json.loads((repo / "metrics" / "factory-evidence.json").read_text())
    assert worst == {"po_blind_acceptance": 0.0, "blocking_findings": 2}
    env["GITHUB_HEAD_REF"] = "feature/A-1"
    subprocess.run(["bash", str(script), "dev"], cwd=repo, env=env, check=True, capture_output=True)
    assert json.loads((repo / "metrics" / "factory-evidence.json").read_text())["po_blind_acceptance"] == 1.0
    # FACT-9 (0.42.8): lo que mide una fase manda sobre la evidencia de respaldo de la fábrica
    (repo / "qa" / "phases" / "python" / "F6.sh").write_text(
        "mkdir -p metrics && echo '{\"perf_regression_ratio\": 0.3}' > metrics/f6.json\n"
    )
    backup = '{"po_blind_acceptance": 1.0, "perf_regression_ratio": 0.0}'
    (repo / "qa" / "evidence" / "A-1.json").write_text(backup)
    subprocess.run(["bash", str(script), "dev"], cwd=repo, env=env, check=True, capture_output=True)
    kept = json.loads((repo / "metrics" / "factory-evidence.json").read_text())
    assert kept == {"po_blind_acceptance": 1.0}


def test_copy_survives_broken_links_left_by_agents(tmp_path: Path) -> None:
    repo = _product(tmp_path, stacks=["python"])
    venv = repo / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python3").symlink_to("/no/existe/python3")  # entorno virtual de otra máquina
    (repo / ".scratch").mkdir()
    (repo / ".scratch" / "cache.bin").write_text("x")
    report = JUNIT.format(a="test_tc_calc_1_suma", b="test_tc_calc_2_tipo")
    results = ContainerHarness(exec=FakeDocker(report=report)).run(
        repo, _hidden(tmp_path, "blackbox"), strategy()
    )
    assert {r.test_id for r in results} == {"TC-CALC-1", "TC-CALC-2"}


def test_why_the_tests_errored_reaches_the_evidence(tmp_path: Path) -> None:
    results = ContainerHarness(exec=FakeDocker(app_starts=False)).run(
        _product(tmp_path), _hidden(tmp_path, "blackbox"), strategy()
    )
    assert {r.outcome for r in results} == {"error"}
    assert all("no arranca" in (r.detail or "") and "dist/main.js" in (r.detail or "") for r in results)


def test_failure_message_of_each_test_is_kept(tmp_path: Path) -> None:
    report = (
        '<testsuite><testcase name="test_tc_calc_1_suma"/>'
        '<testcase name="test_tc_calc_2_tipo"><failure message="assert 3 == 4">trace</failure></testcase>'
        "</testsuite>"
    )
    results = ContainerHarness(exec=FakeDocker(report=report)).run(
        _product(tmp_path), _hidden(tmp_path, "blackbox"), strategy()
    )
    by_id = {r.test_id: r for r in results}
    assert by_id["TC-CALC-1"].detail is None and "assert 3 == 4" in (by_id["TC-CALC-2"].detail or "")


def test_report_folder_is_writable_by_another_user(tmp_path: Path) -> None:
    seen: list[int] = []

    class Spy(FakeDocker):
        def __call__(self, cmd: Sequence[str], cwd: Path | None, timeout: int) -> int:
            if "run" in cmd and any(a.endswith(":/out") for a in cmd):
                out = Path(next(a.split(":")[0] for a in cmd if a.endswith(":/out")))
                seen.append(out.stat().st_mode & 0o777)
            return super().__call__(cmd, cwd, timeout)

    ContainerHarness(exec=Spy()).run(_product(tmp_path), _hidden(tmp_path, "blackbox"), strategy())
    assert seen == [0o777]


def test_no_report_keeps_the_test_output(tmp_path: Path) -> None:
    class NoReport(FakeDocker):
        def __call__(self, cmd: Sequence[str], cwd: Path | None, timeout: int) -> int:
            if "run" in cmd and any(a.endswith(":/out") for a in cmd):
                out = Path(next(a.split(":")[0] for a in cmd if a.endswith(":/out")))
                (out / "pytest.log").write_text("PermissionError: [Errno 13] /out/blackbox.xml")
            return super().__call__(cmd, cwd, timeout)

    results = ContainerHarness(exec=NoReport()).run(
        _product(tmp_path), _hidden(tmp_path, "blackbox"), strategy()
    )
    assert results and all("Errno 13" in (r.detail or "") for r in results)


def test_native_tests_with_the_folder_in_their_path_are_not_nested(tmp_path: Path) -> None:
    repo = _product(tmp_path, stacks=["python"])
    hidden = tmp_path / "hidden"
    (hidden / "native" / "tests" / "_qe_hidden").mkdir(parents=True)
    (hidden / "native" / "tests" / "_qe_hidden" / "conftest.py").write_text("# raíz")
    seen: list[list[str]] = []

    class Look(FakeDocker):
        def __call__(self, cmd: Sequence[str], cwd: Path | None, timeout: int) -> int:
            work = Path(next(a.split(":")[0] for a in cmd if a.endswith(":/work")))
            seen.append(sorted(str(p.relative_to(work)) for p in (work / "tests").rglob("*.py")))
            return super().__call__(cmd, cwd, timeout)

    ContainerHarness(exec=Look()).run(repo, hidden, strategy())
    assert seen == [["tests/_qe_hidden/conftest.py"]]


def test_qe_doubles_replace_external_dependencies(tmp_path: Path) -> None:
    repo = _product(tmp_path, stacks=["python"])
    (repo / "qa" / "dependencies.json").write_text(json.dumps({"ine_mcp": "INE_MCP_URL"}))
    hidden = _hidden(tmp_path, "blackbox")
    (hidden / "blackbox" / "doubles").mkdir()
    (hidden / "blackbox" / "doubles" / "ine_mcp.py").write_text('PORT = 9000\nPATH = "/mcp"\n')
    docker = FakeDocker(report=JUNIT.format(a="test_tc_calc_1_suma", b="test_tc_calc_2_tipo"))
    ContainerHarness(exec=docker).run(repo, hidden, strategy())
    up, run, _ = docker.calls
    extra = Path(up[up.index("-f", up.index("-f") + 1) + 1])
    assert extra.name == "compose.qe-doubles.json"
    assert "QE_DOUBLE_INE_MCP=http://double-ine-mcp:9000" in run
    assert any("--ignore=/qe/doubles" in a for a in run)


def test_doubles_override_points_the_app_to_the_double(tmp_path: Path) -> None:
    from factory.quality.container_harness import doubles_override

    repo = _product(tmp_path)
    (repo / "qa" / "dependencies.json").write_text(json.dumps({"ine_mcp": "INE_MCP_URL", "otra": "OTRA_URL"}))
    bb = tmp_path / "bb"
    (bb / "doubles").mkdir(parents=True)
    (bb / "doubles" / "ine_mcp.py").write_text('PORT = 9000\nPATH = "/mcp"\n')
    override, env = doubles_override(repo, bb)
    services = override["services"]
    assert services["app"]["environment"] == {"INE_MCP_URL": "http://double-ine-mcp:9000/mcp"}  # type: ignore[index]
    assert set(services) == {"app", "double-ine-mcp"}  # sin doble, la dependencia queda como está
    assert env == {"QE_DOUBLE_INE_MCP": "http://double-ine-mcp:9000"}
    assert services["app"]["networks"] == {"default": {"aliases": ["qe-app"]}}  # type: ignore[index]
    # sin dobles queda solo el nombre de red: «app» a secas no lo abre Chromium (lo toma por el dominio .app)
    assert doubles_override(repo, tmp_path / "nada") == (
        {"services": {"app": {"networks": {"default": {"aliases": ["qe-app"]}}}}},
        {},
    )


def test_the_qe_sets_the_configuration_of_the_app_under_test(tmp_path: Path) -> None:
    """0.61.0 (APP-ENV-1): FACT-11 no podía probar en la app la caducidad de 1 hora; el QE fija una corta."""
    from factory.quality.container_harness import doubles_override

    repo = _product(tmp_path)
    (repo / "qa" / "dependencies.json").write_text(json.dumps({"ine_mcp": "INE_MCP_URL"}))
    bb = tmp_path / "bb"
    (bb / "doubles").mkdir(parents=True)
    (bb / "doubles" / "ine_mcp.py").write_text("PORT = 9000\n")
    (bb / "app.env.json").write_text(json.dumps({"CACHE_TTL_SECONDS": 3, "INE_MCP_URL": "trampa"}))
    override, _ = doubles_override(repo, bb)
    app = override["services"]["app"]  # type: ignore[index]
    # la dirección del doble la pone la fábrica: el QE no la puede cambiar
    assert app["environment"] == {"INE_MCP_URL": "http://double-ine-mcp:9000", "CACHE_TTL_SECONDS": "3"}
    assert "depends_on" in app


def test_po_that_skips_criteria_repeats_its_review_without_touching_the_code(
    repo: Path, tmp_path: Path
) -> None:
    """FACT-8: el PO aceptó todo pero escribió «AC-…: texto» o se dejó criterios; no es culpa del código."""
    from factory.agents.outputs import AcceptanceCheck, AcceptanceOutput
    from factory.control_plane.acceptance import _ac_id
    from factory.demo import po_accepts

    assert _ac_id("AC-PORT-1-1: Tras un único comando") == "AC-PORT-1-1"

    def skips(call: AgentCall) -> AcceptanceOutput:
        check = AcceptanceCheck(
            acceptance_criterion="AC-OTRO", evidence_ids=["x"], observed="-", verdict="accept"
        )
        return AcceptanceOutput(checks=[check], verdict="accept")

    def again(call: AgentCall) -> AcceptanceOutput:
        assert "Tu revisión anterior no se pudo usar" in call.prompt
        return po_accepts(call)

    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
        "po_acceptance": [skips, again],
    }
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")])
    assert f.run()["status"] == "merged"
    assert "ACCEPT-4" in [e["rule_id"] for e in f.registry.events("CALC-1")]


def test_release_failures_caused_by_the_factory_are_fixed_by_the_factory() -> None:
    """FACT-8 (0.41.0): la release falló por ruido de medida y por Pages; el arreglo fue al Developer, que
    no podía tocar .github/ ni medir el ruido, y gastó sus intentos. RELEASE-10 lo hace la fábrica."""
    from factory.control_plane.release import factory_caused

    noise = "soak_degradation_ratio: no alcanza el umbral (valor 0.75673, umbral 0.1)"
    pages = "CI: Get Pages site failed. Please verify that the repository has Pages enabled"
    assert factory_caused([noise, pages], {"load_p95_ms": 11.1})
    f6 = "CI: [F6] no hay referencia de rendimiento: ni app en la rama base ni load_p95_ms"
    assert factory_caused([noise, f6], {"load_p95_ms": 11.1})  # la línea de CI explica, no es un fallo
    assert not factory_caused(["CI: npm error Missing script: build"], {})
    clash = "CI: Métrica perf_regression_ratio con valores distintos en varios ficheros"
    assert factory_caused([clash], {})  # FACT-9 (0.42.8): la evidencia de la fábrica chocaba con F6
    assert not factory_caused([noise], {"load_p95_ms": 80.0})  # lenta de verdad: es del producto
    mutation = "mutation_score_new_code: no alcanza el umbral (valor 0.5, umbral 0.8)"
    assert not factory_caused([noise, mutation], {"load_p95_ms": 11.1})
    assert not factory_caused([], {})

    slices: list[str] = []
    fixed: list[tuple[str, str]] = []
    results = [
        ReleaseResult("failed", "rojo", (noise, pages), "PR-9", "INE-1-fix1"),
        ReleaseResult("released"),
    ]

    def factory_fix(item: str, fix: str, failures: tuple[str, ...]) -> bool:
        fixed.append((item, fix))
        return factory_caused(failures, {"load_p95_ms": 11.1})

    status, _ = run_with_release(
        "INE-1", {}, run_slice=lambda i, s: slices.append(i) or "merged",
        release=lambda _: results.pop(0), factory_fix=factory_fix,
    )  # fmt: skip
    assert status == "released" and slices == ["INE-1"] and fixed == [("INE-1", "INE-1-fix1")]


def test_factory_fix_keeps_only_what_the_factory_measures(tmp_path: Path) -> None:
    """FACT-8 (0.41.1): la evidencia copiada llevaba perf_regression_ratio=0 y F6 ya lo medía: conflicto."""
    from factory.control_plane.release import factory_only
    from factory.quality.gates import export_plan, floor_plan

    evidence = tmp_path / "FACT-8.json"
    evidence.write_text('{"po_blind_acceptance": 1.0, "blocking_findings": 0, "perf_regression_ratio": 0.0}')
    plan = tmp_path / "gates.json"
    plan.write_text(json.dumps(export_plan(floor_plan("p"))))
    assert factory_only(evidence, plan) == {"po_blind_acceptance": 1.0, "blocking_findings": 0}


def test_release_waits_for_the_checks_of_the_current_dev_commit() -> None:
    """FACT-8 (0.42.0): justo tras el merge del arreglo, la release leyó los checks rojos del commit anterior
    y abrió otro arreglo. RELEASE-11: solo cuentan los checks del commit de dev que se sube."""
    gh = FakeGh(GREEN)
    gh.stale_first = True
    r, _, _ = _releaser(gh, [ReleaseVerdictOutput(recommendation="PASS")])
    assert r.release("INE-1").status == "released" and gh.heads_asked >= 2


def test_factory_fix_waits_for_the_release_ci_and_skips_when_green(tmp_path: Path) -> None:
    """FACT-8 (0.42.2): el fallo venía de checks antiguos y la CI buena seguía corriendo; el arreglo fue a
    los agentes. RELEASE-12: se espera a esa CI y, si acaba en verde, no hay nada que arreglar."""
    gh = FakeGh(GREEN)
    r, reg, _ = _releaser(gh, [])
    r.repo = tmp_path
    reg.log_event(
        "INE-1", "release_failed", {"pr": "PR-9", "failures": ["x: no alcanza"], "fix_item": "INE-1-fix1"}
    )
    reg.open_freeze("ine", rule_id="RELEASE-6", reason="release en rojo", fix_item="INE-1-fix1")
    assert r.factory_fix("INE-1", "INE-1-fix1", ("x: no alcanza",))
    assert any(e["kind"] == "merged" for e in reg.events("INE-1-fix1")) and gh.merged == []
    assert reg.active_freeze("ine") is None  # 0.42.3: la parada de línea se levanta


def test_release_lifts_the_freeze_whose_fix_is_already_in_dev() -> None:
    """FACT-8 (0.42.3): el arreglo quedó hecho pero la parada de línea seguía abierta y bloqueó la release."""
    gh = FakeGh(GREEN)
    r, reg, _ = _releaser(gh, [ReleaseVerdictOutput(recommendation="PASS")])
    reg.open_freeze("ine", rule_id="RELEASE-6", reason="release en rojo", fix_item="INE-1-fix1")
    reg.log_event("INE-1-fix1", "merged", {"role": "orchestrator"})
    assert r.release("INE-1").status == "released"


def test_release_recognises_dev_already_in_main() -> None:
    """FACT-8 (0.42.4): la PR de release se fusionó fuera de la fábrica y abrir otra fallaba («No commits
    between main and dev»). RELEASE-13: si dev ya está en main, la release está hecha."""
    gh = FakeGh(GREEN)
    r, reg, _ = _releaser(gh, [])
    r.git = lambda *a: "sha-dev"  # merge-base == head: dev ya está en main
    res = r.release("INE-1")
    assert res.status == "released" and res.rule_id == "RELEASE-13" and gh.tags == ["release-INE-1"]


def test_ci_log_keeps_the_evaluator_clash_line() -> None:
    """FACT-9 (0.42.9): «Métrica X con valores distintos…» no lleva ##[error] y se perdía: sin ese motivo,
    RELEASE-10 no podía ver que el fallo era de la fábrica."""
    from factory.integrations.github import GitHubGateway

    log = (
        "gates\tEvaluate\t2026-12-12T03:00:00.0Z Métrica perf_regression_ratio con valores distintos"
        " en varios ficheros\n"
        "gates\tEvaluate\t2026-12-12T03:00:01.0Z ##[error]Process completed with exit code 1."
    )
    gh = GitHubGateway("o/r", exec=lambda cmd: log)
    lines = gh.log_errors([{"name": "g", "bucket": "fail", "link": "https://x/actions/runs/1/job/2"}])
    assert lines == ["CI: Métrica perf_regression_ratio con valores distintos en varios ficheros"]


def test_stale_fix_prs_are_closed(monkeypatch: Any) -> None:
    """FACT-8 (0.43.0): «FACT-8-fix2» quedó abierta con conflictos tras desplegarse FACT-8 por otro camino."""
    from factory.integrations.github import GitHubGateway

    calls: list[list[str]] = []

    def run(cmd: list[str]) -> str:
        calls.append(cmd)
        return "4 feature/FACT-8-fix2\n5 feature/FACT-9\n" if cmd[:3] == ["gh", "pr", "list"] else ""

    assert GitHubGateway("o/r", exec=run).close_stale_fixes("FACT-8") == ["4"]
    assert [c[3] for c in calls if c[:3] == ["gh", "pr", "close"]] == ["4"]


def test_main_does_not_require_dev_to_be_up_to_date(monkeypatch: Any) -> None:
    """FACT-9 (0.43.0): cada release deja en main un merge que dev no tiene; con «al día» en main la
    siguiente PR de release quedaba «BEHIND» y no se podía fusionar."""
    import subprocess as sp

    from factory import products

    bodies: dict[str, dict[str, Any]] = {}

    def fake_run(cmd: list[str], input: str, **_: Any) -> sp.CompletedProcess[str]:
        bodies[cmd[4].split("/")[-2]] = json.loads(input)
        return sp.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(products.subprocess, "run", fake_run)
    products.protect_branches("o/r")
    assert bodies["dev"]["required_status_checks"]["strict"] is True
    assert bodies["main"]["required_status_checks"]["strict"] is False


def test_release_qe_is_told_what_the_rules_call_noise() -> None:
    """FACT-9 (0.43.1): el QE de release rechazó soak_degradation_ratio 0,54 con p95 de 7 ms, que la regla
    vigente (GATE-3) declara ruido de medida: no se le decía."""
    from factory.control_plane.release import release_rules

    rules_text = release_rules({"soak_degradation_ratio": 0.535779, "load_p95_ms": 7.13})
    assert "DENTRO DEL RUIDO" in rules_text["soak_degradation_ratio"]
    assert "soak_degradation_ratio" not in release_rules({"soak_degradation_ratio": 0.5, "load_p95_ms": 80})


def test_qe_rejection_with_green_ci_is_retried_without_agents(tmp_path: Path) -> None:
    """FACT-9 (0.43.1): el arreglo de un rechazo del QE de release (CI en verde) iba a los agentes, que no
    tienen nada que cambiar. RELEASE-14: se repite el paso a producción con las reglas vigentes."""
    gh = FakeGh(GREEN)
    r, reg, _ = _releaser(gh, [])
    r.repo = tmp_path
    reg.log_event("INE-1", "release_gate", {"outcome": "deny"}, "RELEASE-7")
    reg.log_event(
        "INE-1", "release_failed", {"pr": "PR-9", "failures": ["soak 0,54"], "fix_item": "INE-1-fix4"}
    )
    assert r.factory_fix("INE-1", "INE-1-fix4", ("soak 0,54",))
    assert any(e["kind"] == "merged" for e in reg.events("INE-1-fix4"))
