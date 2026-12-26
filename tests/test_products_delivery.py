"""Productos (padre → hijos), entrega por GitHub con la CI del producto y arranque del stack."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest

from factory.agents.outputs import DeveloperOutput, GateProposalOutput, HarnessOutput, StackDecisionOutput
from factory.agents.runner import AgentCall
from factory.contracts.models import FileChange
from factory.control_plane.publisher import DeliveryOutcome, LocalPublisher, read_gate_report
from factory.control_plane.registry import Registry
from factory.control_plane.workflow import Factory, SliceConfig
from factory.integrations.github import GitHubGateway
from factory.integrations.jira import issue_sources
from factory.products import Product, ProductError, ProductStore, developer_paths_ok, sync_clone
from factory.workspace import GitWorkspace
from tests.conftest import GOOD_CODE, SOURCES, git
from tests.test_workflow_e2e import PASS, base_script, developer

# ------------------------------------------------------------------ registro de productos


def test_store_add_get_update(tmp_path: Path) -> None:
    store = ProductStore(tmp_path)
    store.add(Product(name="ine-explorer", github_repo="me/ine-explorer"))
    assert store.get("ine-explorer").allowed_paths == ["src/*", "tests/*"]
    store.update("ine-explorer", stacks=["python"], jira_project="INE")
    p = store.get("ine-explorer")
    assert p.has_stack and p.jira_project == "INE"
    assert store.clone_dir("ine-explorer") == tmp_path / "products" / "ine-explorer"
    assert store.hidden_dir("ine-explorer", "INE-1").is_relative_to(tmp_path / "hidden-tests")
    with pytest.raises(ProductError):
        store.get("otro")
    with pytest.raises(ProductError):
        store.add(Product(name="Mal Nombre", github_repo="me/x"))


def test_developer_never_gets_qa_or_pipeline_but_can_edit_local_env() -> None:
    assert developer_paths_ok(["src/*", "pyproject.toml", "web/src/*", ".env", ".env.example"]) == []
    assert developer_paths_ok(["q*", "./qa/x"]) == ["q*", "./qa/x"]
    assert developer_paths_ok(["qa/phases/*", ".github/workflows/x.yml", "*"]) == [
        "qa/phases/*",
        ".github/workflows/x.yml",
        "*",
    ]


def test_sync_clone_discards_local_changes(tmp_path: Path) -> None:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True, capture_output=True)
    (seed / "README.md").write_text("hola\n")
    git(seed, "add", "-A")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "-m", "init")
    git(seed, "push", "-q", "origin", "HEAD:main", "HEAD:dev")
    store = ProductStore(tmp_path / "home")
    product = store.add(Product(name="p1", github_repo="me/p1"))
    clone = store.clone_dir("p1")
    clone.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    (clone / "README.md").write_text("tocado a mano\n")
    (clone / "basura.txt").write_text("x")
    assert sync_clone(store, product) == clone
    assert (clone / "README.md").read_text() == "hola\n" and not (clone / "basura.txt").exists()
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "dev"


# ------------------------------------------------------------------ entrega con la CI del producto


class FakeCI:
    """Publicador que simula la CI del producto: una lista de resultados por entrega."""

    def __init__(self, ws: GitWorkspace, outcomes: list[DeliveryOutcome]) -> None:
        self.local = LocalPublisher(ws)
        self.outcomes = outcomes
        self.delivered: list[str] = []

    def prepare(self, item: str) -> str:
        return self.local.prepare(item)

    def deliver(self, item: str, *, head_sha: str, events: Iterable[Mapping[str, Any]]) -> DeliveryOutcome:
        self.delivered.append(head_sha)
        out = self.outcomes.pop(0)
        if out.status != "merged":
            return out
        merged = self.local.deliver(item, head_sha=head_sha, events=events)
        return DeliveryOutcome("merged", sha=merged.sha, metrics=out.metrics)


def _factory(repo: Path, tmp_path: Path, script: dict[str, list[Any]], ci: list[DeliveryOutcome], **kw: Any):  # type: ignore[no-untyped-def]
    from factory.agents.runner import FakeRunner

    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    pub = FakeCI(ws, ci)
    notes: list[str] = []
    f = Factory(FakeRunner(script), Registry(), ws, SliceConfig(item="CALC-1", **kw), publisher=pub,
                notify=notes.append)  # fmt: skip
    return f, pub, notes


MUTATION = "mutation_score_new_code: no alcanza el umbral (valor 0.6, umbral 0.8)"
RED = DeliveryOutcome("ci_failed", detail="CI en rojo: gates de entrada en pre (dev)", failures=(MUTATION,))


def test_red_ci_goes_back_to_developer_then_merges(repo: Path, tmp_path: Path) -> None:
    def fix_from_ci(call: AgentCall) -> DeveloperOutput:
        assert "mutation_score_new_code" in call.prompt  # recibe qué gate falló
        assert call.cwd is not None
        (call.cwd / "tests" / "test_more.py").write_text("def test_x():\n    assert True\n")
        return DeveloperOutput(files_changed=[FileChange(path="tests/test_more.py", change="add")])

    script = base_script() | {"developer": [developer(GOOD_CODE), fix_from_ci], "qe_verifier": [PASS, PASS]}
    f, pub, notes = _factory(repo, tmp_path, script, [RED, DeliveryOutcome("merged")])
    final = f.run()
    assert final["status"] == "merged"
    assert len(pub.delivered) == 2
    kinds = [e["kind"] for e in f.registry.events("CALC-1")]
    assert "ci_failed" in kinds and kinds[-1] == "merged"
    evidence = json.loads((repo / "qa" / "evidence" / "CALC-1.json").read_text())
    assert evidence["verified_requirements_ratio"] == 1.0 and evidence["forbidden_path_touches"] == 0
    assert "Factory-Role: orchestrator" in git(repo, "log", "--format=%B", "-n", "20")
    assert notes and "dev" in notes[-1]


def test_product_problem_in_ci_escalates(repo: Path, tmp_path: Path) -> None:
    broken = DeliveryOutcome("ci_failed", detail="CI en rojo: plan de gates íntegro", product_problem=True)
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, _, notes = _factory(repo, tmp_path, script, [broken])
    final = f.run()
    assert final["status"] == "escalated" and "plan de gates" in final["escalation_reason"]
    # 0.64.0 (RESUME-4): lo aceptado por QE y PO no se tira: la próxima versión sigue desde esa entrega
    assert final["resume_at"] == "implement" and final["best"]["sha"] == final["head_sha"]
    # los avisos van al registro de conversaciones (decisiones del orquestador); el motivo del bloqueo lo
    # apunta la cola una sola vez
    assert not any("plan de gates" in n for n in notes)


# ------------------------------------------------------------------ arranque: stack + gates + harness

PAGES = {"publish_build": "mkdir -p site && echo hola > site/index.html", "publish_dir": "site"}


def _harness(stacks: list[str], *, stray: bool = False) -> Any:
    def write(call: AgentCall) -> HarnessOutput:
        assert call.cwd is not None and call.write_allowed_paths == ("qa/phases/*",)
        files = []
        for st in stacks:
            for n in range(1, 9):
                p = call.cwd / "qa" / "phases" / st / f"F{n}.sh"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("#!/usr/bin/env bash\nset -euo pipefail\n")
                files.append(FileChange(path=f"qa/phases/{st}/F{n}.sh", change="add"))
        if stray:
            (call.cwd / "src" / "colado.py").write_text("x = 1\n")
            cache = call.cwd / ".scratch" / "cache" / "venv"
            cache.mkdir(parents=True)
            (cache / "x.so").write_text("bin")
            nested = call.cwd / ".scratch" / "demo"  # un repositorio git de prueba dentro del producto
            nested.mkdir()
            subprocess.run(["git", "init", "-q", str(nested)], check=True)
            (nested / "a.txt").write_text("x")
        return HarnessOutput(files_changed=files)

    return write


def _boot_script(decision: StackDecisionOutput, harness: Any) -> dict[str, list[Any]]:
    none = GateProposalOutput(gates=[])
    return base_script() | {
        "architect_stack": [decision],
        "qe_gates": [none],
        "architect_gates": [none],
        "qe_harness": [harness],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }


def test_first_item_fixes_stack_gates_and_harness(repo: Path, tmp_path: Path) -> None:
    saved: dict[str, Any] = {}
    decision = StackDecisionOutput(
        stacks=["python"], developer_paths=["src/*", "tests/*", "pyproject.toml"], **PAGES
    )
    script = _boot_script(decision, _harness(["python"]))
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], needs_stack=True, product="calc")
    f.on_stack = lambda stacks, paths: saved.update(stacks=stacks, paths=paths)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert json.loads((repo / "qa" / "stack.json").read_text()) == {"stacks": ["python"]}
    plan = json.loads((repo / "qa" / "gates.json").read_text())
    assert plan["stacks"] == ["python"] and plan["floor"]
    assert (repo / "qa" / "evaluate_gates.py").is_file() and (repo / "qa" / "run-phases.sh").is_file()
    assert saved == {
        "stacks": ["python"],
        "paths": ["src/*", "tests/*", "pyproject.toml", "Dockerfile", "compose.yaml", ".dockerignore"],
    }
    authors = git(repo, "log", "--format=%an", "-n", "30")
    assert "Factory Architect" in authors and "Factory QE (harness)" in authors
    rules_used = {e["rule_id"] for e in f.registry.events("CALC-1")}
    assert {"STACK-1", "GATES-2", "HARNESS-1"} <= rules_used


def test_architect_cannot_give_developer_the_qa_folder(repo: Path, tmp_path: Path) -> None:
    bad = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "qa/*"], **PAGES)
    script = _boot_script(bad, _harness(["python"])) | {"architect_stack": [bad, bad]}
    f, _, _ = _factory(repo, tmp_path, script, [], needs_stack=True)
    final = f.run()
    assert final["status"] == "escalated" and "qa/*" in final["escalation_reason"]


def test_architect_retry_gets_the_reasons_and_can_fix_it(repo: Path, tmp_path: Path) -> None:
    bad = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", ".github/ci.yml"], **PAGES)
    good = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"], **PAGES)
    script = _boot_script(good, _harness(["python"])) | {"architect_stack": [bad, good]}
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], needs_stack=True)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in f.runner.calls if c.role == "architect_stack"]
    assert len(prompts) == 2 and ".github" not in prompts[0]
    assert "ruta prohibida para el Developer: .github/ci.yml" in prompts[1]
    assert any(e["rule_id"] == "STACK-1" for e in f.registry.events("CALC-1"))


def test_qe_harness_timeout_retries_only_the_harness(repo: Path, tmp_path: Path) -> None:
    from factory.agents.runner import AgentError

    def timeout(call: AgentCall) -> HarnessOutput:
        assert call.cwd is not None
        (call.cwd / "qa" / "phases").mkdir(parents=True, exist_ok=True)
        (call.cwd / "qa" / "phases" / "a-medias.sh").write_text("#!/bin/sh\n")  # resto del intento cortado
        raise AgentError("El agente qe_harness no respondió en 60 min", kind="infra")

    decision = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"], **PAGES)
    script = _boot_script(decision, _harness(["python"])) | {"qe_harness": [timeout, _harness(["python"])]}
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], needs_stack=True)
    assert f.run()["status"] == "merged"
    roles = [c.role for c in f.runner.calls]
    assert roles.count("architect_stack") == 1 and roles.count("qe_harness") == 2
    assert not (repo / "qa" / "phases" / "a-medias.sh").exists()
    exc = [e for e in f.registry.events("CALC-1") if e["kind"] == "exception"]
    assert "no respondió en 60 min" in exc[0]["data"]["reasons"][0]


def test_unknown_or_incomplete_stack_is_rejected(repo: Path, tmp_path: Path) -> None:
    mobile_only = StackDecisionOutput(stacks=["android"], developer_paths=["app/*"], **PAGES)
    script = _boot_script(mobile_only, _harness(["android"])) | {
        "architect_stack": [mobile_only, mobile_only]
    }
    f, _, _ = _factory(repo, tmp_path, script, [], needs_stack=True)
    assert f.run()["status"] == "escalated"


def test_qe_leftovers_outside_its_folder_are_discarded(repo: Path, tmp_path: Path) -> None:
    decision = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"], **PAGES)
    f, _, _ = _factory(repo, tmp_path, _boot_script(decision, _harness(["python"], stray=True)),
                       [DeliveryOutcome("merged")], needs_stack=True)  # fmt: skip
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert not (repo / "src" / "colado.py").exists() and not (repo / ".scratch").exists()
    assert "colado.py" not in git(repo, "log", "--all", "--name-only", "--format=")
    cleanup = [e for e in f.registry.events("CALC-1") if e["kind"] == "harness_cleanup"]
    assert cleanup and {"src/colado.py", ".scratch/cache/venv/x.so", ".scratch/demo/"} <= set(
        cleanup[0]["data"]["removed"]
    )


def test_qe_file_list_different_from_git_only_warns(repo: Path, tmp_path: Path) -> None:
    """Manda git: una lista declarada que no cuadra se avisa, no para la historia (FACT-4, 0.24.0)."""

    def declares(call: AgentCall) -> HarnessOutput:
        out = _harness(["python"])(call)
        extra = FileChange(path="qa/phases/python/zap-rules.tsv", change="modify")  # no lo tocó
        return HarnessOutput(files_changed=[*out.files_changed, extra])

    decision = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"], **PAGES)
    f, _, _ = _factory(repo, tmp_path, _boot_script(decision, declares), [DeliveryOutcome("merged")],
                       needs_stack=True)  # fmt: skip
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    ev = [e for e in f.registry.events("CALC-1") if e["rule_id"] == "HARNESS-1"]
    assert "zap-rules.tsv" in ev[0]["data"]["reasons"][0]


def test_qe_missing_phase_script_is_escalated(repo: Path, tmp_path: Path) -> None:
    def partial(call: AgentCall) -> HarnessOutput:
        out = _harness(["python"])(call)
        assert call.cwd is not None
        (call.cwd / "qa" / "phases" / "python" / "F8.sh").unlink()
        return HarnessOutput(files_changed=out.files_changed[:-1])

    decision = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"], **PAGES)
    f, _, _ = _factory(repo, tmp_path, _boot_script(decision, partial), [], needs_stack=True)
    final = f.run()
    assert final["status"] == "escalated" and "falta qa/phases/python/F8.sh" in final["escalation_reason"]


# ------------------------------------------------------------------ GitHub y Jira (sin red)


OK = {
    "name": "gitflow",
    "status": "COMPLETED",
    "conclusion": "SUCCESS",
    "detailsUrl": "https://x/runs/7/job/1",
}
SKIPPED = {"name": "gitflow", "status": "COMPLETED", "conclusion": "SKIPPED", "detailsUrl": ""}
RUNNING = {"name": "gates de entrada en pre (dev)", "status": "IN_PROGRESS", "conclusion": ""}
FAILED = {"name": "gates de entrada en pre (dev)", "status": "COMPLETED", "conclusion": "FAILURE"}


def test_github_checks_and_failed_gates(tmp_path: Path) -> None:
    report = tmp_path / "evidencia-dev" / "reports"
    report.mkdir(parents=True)
    (report / "gates-dev.json").write_text(json.dumps({
        "results": [{"name": "secrets_found", "passed": False, "reason": "no alcanza el umbral",
                     "value": 1, "threshold": 0}, {"name": "lint_errors", "passed": True}],
        "ratchets": [{"metric": "load_p95_ms", "passed": False, "value": 1200, "baseline": 1000}],
    }))  # fmt: skip
    assert read_gate_report(tmp_path) == [
        "secrets_found: no alcanza el umbral (valor 1, umbral 0)",
        "trinquete load_p95_ms: 1200 frente a 1000",
    ]
    calls: list[list[str]] = []
    state: dict[str, list[dict[str, str]]] = {"rollup": [OK, SKIPPED]}

    def exec(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "pr", "view"]:
            return json.dumps({"statusCheckRollup": state["rollup"]})
        if cmd[:3] == ["gh", "pr", "list"]:
            return json.dumps([{"url": "https://github.com/me/p/pull/3"}])
        return ""

    gh = GitHubGateway("me/p", exec=exec)
    assert gh.find_pr("feature/X-1", "dev") == "https://github.com/me/p/pull/3"
    assert gh.ci_green("3")
    state["rollup"] = [OK, RUNNING]
    assert [c["bucket"] for c in gh.checks("3")] == ["pass", "pending"] and not gh.ci_green("3")
    state["rollup"] = [OK, FAILED]
    assert gh.checks("3")[1]["bucket"] == "fail"
    state["rollup"] = [{"context": "externo", "state": "PENDING"}]
    assert gh.checks("3") == [{"name": "externo", "bucket": "pending", "link": ""}]


def test_a_red_ci_names_the_ui_test_that_fails(tmp_path: Path, monkeypatch: Any) -> None:
    """E2E-1 (0.140.0): en FACT-71 la CI dijo solo «regression_failures 5» y el Developer no supo qué prueba
    arreglar. Como en la prueba previa (DETAIL-1, UNIT-1), cada gate de la CI lleva lo concreto que falla."""
    evidence = tmp_path / "evidencia-dev"
    reports = evidence / "reports"
    (reports / "typescript" / "F7" / "playwright-regression").mkdir(parents=True)
    (reports / "gates-dev.json").write_text(json.dumps({"results": [
        {"name": "regression_failures", "passed": False, "reason": "no alcanza el umbral", "value": 5,
         "threshold": 0}]}))  # fmt: skip
    spec = {
        "title": "ratón: año y valores iguales a la tabla",
        "file": "explore.spec.ts",
        "tests": [
            {
                "results": [
                    {
                        "status": "failed",
                        "error": {"message": "\x1b[31m503 /data/ocupados-sector/espana.json"},
                    }
                ]
            }
        ],
    }
    (reports / "typescript" / "F7" / "playwright-regression" / "results.json").write_text(
        json.dumps({"suites": [{"title": "explore.spec.ts", "file": "explore.spec.ts", "specs": [spec]}]})
    )
    gh = GitHubGateway("me/p", exec=lambda cmd: "")
    monkeypatch.setattr(gh, "_download", lambda checks: [tmp_path])
    [gate] = gh.failed_gates([{"name": "gates", "bucket": "fail", "link": ""}])
    assert gate.startswith("regression_failures")
    assert (
        "explore.spec.ts «ratón: año y valores iguales a la tabla» falla: 503 /data/ocupados-sector" in gate
    )


def test_jira_ticket_becomes_authorized_source() -> None:
    issue = {
        "key": "INE-1",
        "fields": {
            "summary": "Paro por provincia",
            "description": {
                "type": "doc",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": "Mostrar la tasa de paro."}]},
                    {"type": "paragraph", "content": [{"type": "text", "text": "Fuente: EPA del INE."}]},
                ],
            },  # fmt: skip
        },
    }
    assert issue_sources(issue) == {
        "jira://INE-1": "INE-1: Paro por provincia\n\nMostrar la tasa de paro.\nFuente: EPA del INE.\n"
    }


class FakeGitHub:
    """Hace de GitHub con un remoto local: push real, PR simulada, CI programada y merge real en `dev`."""

    def __init__(self, ws: GitWorkspace, ci: list[list[dict[str, str]]]) -> None:
        self.ws, self.ci, self.prs, self.merged = ws, ci, 0, []

    def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
        self.ws._git("push", "-q", "origin", branch)

    def find_pr(self, head: str, base: str) -> str | None:
        return "PR-1" if self.prs else None

    def open_pr(self, head: str, base: str, title: str, body: str) -> str:
        self.prs += 1
        assert "Historial" in body
        return "PR-1"

    def checks(self, pr: str) -> list[dict[str, str]]:
        # cada estado de la CI se ve en dos lecturas seguidas (GIT-4 pide una lista estable)
        self.reads = getattr(self, "reads", 0) + 1
        return self.ci.pop(0) if self.reads % 2 == 0 else self.ci[0]

    def pr_head(self, pr: str) -> str:
        return self.ws._git("rev-parse", "HEAD")

    def failed_gates(self, failed: list[dict[str, str]]) -> list[str]:
        return ["lint_errors: no alcanza el umbral (valor 3, umbral 0)"]

    def gate_metrics(self, checks: list[dict[str, str]]) -> dict[str, float]:
        return {"mutation_score_global": 0.91, "load_p95_ms": 900.0}

    def behind(self, pr: str) -> bool:
        return False

    def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
        assert self.ws.head() == head_sha  # --match-head-commit
        self.ws.merge(head, "dev", item="X-1")  # firmado por el orquestador, como en GitHub
        self.ws._git("push", "-q", "origin", "dev")
        self.merged.append(head_sha)


def test_github_publisher_waits_for_ci_and_merges(tmp_path: Path) -> None:
    from factory.control_plane.publisher import GitHubPublisher

    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True, capture_output=True)
    (seed / "README.md").write_text("hola\n")
    git(seed, "add", "-A")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "-m", "init")
    git(seed, "push", "-q", "origin", "HEAD:main", "HEAD:dev")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    ws = GitWorkspace(clone, tmp_path / "hidden", {})
    pending = [{"name": "gates de entrada en pre (dev)", "bucket": "pending", "link": ""}]
    red = [{"name": "gates de entrada en pre (dev)", "bucket": "fail", "link": ""}]
    green = [{"name": "gates de entrada en pre (dev)", "bucket": "pass", "link": ""},
             {"name": "gitflow", "bucket": "pass", "link": ""}]  # fmt: skip
    gh = FakeGitHub(ws, [pending, red, green])
    waits: list[float] = []
    pub = GitHubPublisher(ws, gh, poll_s=5, sleep=waits.append)  # type: ignore[arg-type]
    pub.prepare("X-1")
    (clone / "a.txt").write_text("1\n")
    head = ws.commit_all(role="developer", item="X-1", message="a", session_id="s", model=None)
    first = pub.deliver("X-1", head_sha=head, events=[])
    assert first.status == "ci_failed" and not first.product_problem
    assert first.failures == ("lint_errors: no alcanza el umbral (valor 3, umbral 0)",)
    assert waits == [5, 5, 5]  # esperó a que acabara la CI y a que la lista no cambiara
    (clone / "a.txt").write_text("2\n")
    head = ws.commit_all(role="developer", item="X-1", message="b", session_id="s", model=None)
    second = pub.deliver("X-1", head_sha=head, events=[])
    assert second.status == "merged" and gh.prs == 1  # reutiliza la misma PR
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "dev"
    assert git(clone, "rev-parse", "HEAD") == git(clone, "rev-parse", "origin/dev")


def test_github_publisher_flags_product_checks(tmp_path: Path) -> None:
    from factory.control_plane.publisher import GitHubPublisher

    class Gh(FakeGitHub):
        def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
            pass

        def pr_head(self, pr: str) -> str:
            return "x"

    ws = GitWorkspace(tmp_path / "r", tmp_path / "h", {})
    gh = Gh(ws, [[{"name": "plan de gates íntegro", "bucket": "fail", "link": ""}]])
    out = GitHubPublisher(ws, gh, sleep=lambda _: None).deliver("X-1", head_sha="x", events=[])  # type: ignore[arg-type]
    assert out.status == "ci_failed" and out.product_problem


def test_github_publisher_does_not_take_the_first_quick_checks_as_the_whole_ci(tmp_path: Path) -> None:
    """FACT-9 (0.42.6): al empezar la CI solo existían los trabajos rápidos, ya en verde; la fábrica lo
    tomó por CI verde y el merge se paró con GIT-3. GIT-4: la lista de checks debe ser estable."""
    from factory.control_plane.publisher import GitHubPublisher

    quick = [{"name": "gitflow", "bucket": "pass", "link": ""}]
    full = quick + [{"name": "gates de entrada en pre (dev)", "bucket": "fail", "link": ""}]

    class Gh(FakeGitHub):
        def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
            pass

        def checks(self, pr: str) -> list[dict[str, str]]:
            return self.ci.pop(0) if len(self.ci) > 1 else self.ci[0]

        def pr_head(self, pr: str) -> str:
            return "x"

    ws = GitWorkspace(tmp_path / "r", tmp_path / "h", {})
    gh = Gh(ws, [quick, full])
    out = GitHubPublisher(ws, gh, sleep=lambda _: None).deliver("X-1", head_sha="x", events=[])  # type: ignore[arg-type]
    assert out.status == "ci_failed"


# ------------------------------------------------------------------ tablero, conversaciones y Pages (0.26.0)


def test_order_is_spec_then_architecture_and_board_follows_each_agent(repo: Path, tmp_path: Path) -> None:
    from factory.control_plane.board import ROLE_STATE

    decision = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"], **PAGES)
    script = _boot_script(decision, _harness(["python"]))
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], needs_stack=True)
    roles: list[str] = []
    talks: list[tuple[str, str | None]] = []
    f.on_role = roles.append
    f.conversation = lambda role, model, prompt, out, err: talks.append((role, err))
    assert f.run()["status"] == "merged"
    assert (
        roles.index("po")
        < roles.index("architect_stack")
        < roles.index("qe_harness")
        < roles.index("developer")
    )  # Análisis → Arquitectura → Desarrollo
    states = [ROLE_STATE[r][0] for r in roles if r in ROLE_STATE]
    assert states[0] == "Análisis" and "Arquitectura" in states and states[-1] == "Verificación"
    assert {r for r, _ in talks} >= {"po", "architect_stack", "developer", "qe_verifier"}
    stack_prompt = next(c.prompt for c in f.runner.calls if c.role == "architect_stack")
    assert "GitHub Pages" in stack_prompt and "Especificación revisada" in stack_prompt
    assert json.loads((repo / "qa" / "publish.json").read_text()) == {
        "build": PAGES["publish_build"],
        "dir": "site",
    }
    assert (repo / ".github" / "workflows" / "pages.yml").is_file()


def test_architect_without_pages_build_is_rejected(repo: Path, tmp_path: Path) -> None:
    no_pages = StackDecisionOutput(stacks=["python"], developer_paths=["src/*", "tests/*"])
    script = _boot_script(no_pages, _harness(["python"])) | {"architect_stack": [no_pages, no_pages]}
    f, _, _ = _factory(repo, tmp_path, script, [], needs_stack=True)
    final = f.run()
    assert final["status"] == "escalated" and "publish_build" in final["escalation_reason"]


def test_publish_pages_enables_pages_and_waits_for_the_dev_run() -> None:
    calls: list[list[str]] = []
    runs = iter([
        "[]",  # aún no hay flujo para ese commit
        '[{"status": "in_progress", "conclusion": "", "url": "u", "databaseId": 7}]',
        '[{"status": "completed", "conclusion": "success", "url": "u", "databaseId": 7}]',
    ])  # fmt: skip

    def exec_(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "api", "repos/o/p/pages"] and len(cmd) == 3:
            if sum(c[:3] == ["gh", "api", "repos/o/p/pages"] for c in calls) == 1:
                from factory.integrations.github import GitHubError

                raise GitHubError("404")
            return '{"html_url": "https://o.github.io/p/", "build_type": "workflow"}'
        if "branches/dev" in " ".join(cmd):
            return "abc123"
        if cmd[:3] == ["gh", "run", "list"]:
            return next(runs)
        return ""

    url = GitHubGateway("o/p", exec=exec_).publish_pages(log=lambda _: None, sleep=lambda _: None)
    assert url == "https://o.github.io/p/"
    flat = [" ".join(c) for c in calls]
    assert any("-X POST repos/o/p/pages -f build_type=workflow" in c for c in flat)  # activa Pages
    assert any("deployment-branch-policies -f name=dev" in c for c in flat)  # dev puede publicar
    assert any(c.startswith("gh workflow run pages.yml") for c in flat)  # lo lanza si no había flujo


def test_red_ci_after_the_developer_used_all_attempts_still_goes_back(repo: Path, tmp_path: Path) -> None:
    """FACT-8: el Developer gastó sus intentos con el QE y la CI (que solo ve las gates) lo paró en seco.
    La CI tiene su propio cupo: el Developer recibe lo que falló y una ronda nueva de intentos."""
    from tests.test_workflow_e2e import BUGGY_CODE, FAIL

    def fix(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    def fix_from_ci(call: AgentCall) -> DeveloperOutput:
        assert "mutation_score_new_code" in call.prompt
        assert call.cwd is not None
        (call.cwd / "tests" / "test_more.py").write_text("def test_x():\n    assert True\n")
        return DeveloperOutput(files_changed=[FileChange(path="tests/test_more.py", change="add")])

    script = base_script() | {
        "developer": [developer(BUGGY_CODE), fix, fix_from_ci],
        "qe_verifier": [FAIL, PASS, PASS],
    }
    f, pub, _ = _factory(repo, tmp_path, script, [RED, DeliveryOutcome("merged")], max_attempts=2)
    final = f.run()
    assert final["status"] == "merged"
    assert len(pub.delivered) == 2


def test_static_web_without_api_does_not_require_api_gates() -> None:
    from factory.quality.gates import NO_API_EXEMPTIONS, below_floor, export_plan, floor_plan

    plan = floor_plan("p", ["typescript"], api=False)
    names = {g.name for g in plan.gates}
    assert not names & NO_API_EXEMPTIONS and "lint_errors" in names
    assert below_floor(plan) == []
    exported = export_plan(plan)
    assert exported["api"] is False and "idor_failures" in exported["exemptions"]
    assert not {g["name"] for g in exported["gates"]} & NO_API_EXEMPTIONS  # type: ignore[union-attr]
    assert exported["ratchet_exemptions"] == []
    assert "idor_failures" in {g.name for g in floor_plan("p", ["typescript"]).gates}  # con API, se exigen


def test_developer_gets_quality_minimums_and_self_check(tmp_path: Path) -> None:
    """0.28.0: los mínimos de la CI llegan al Developer en su encargo, con cómo medirlos él mismo."""
    from factory.quality.gates import export_plan, floor_plan
    from factory.quality.standards import developer_standards

    assert developer_standards(tmp_path) == ""  # sin plan de gates, nada que añadir
    qa = tmp_path / "qa"
    (qa / "phases" / "typescript").mkdir(parents=True)
    for ph in ("F1", "F2", "F3", "F4"):
        (qa / "phases" / "typescript" / f"{ph}.sh").write_text("true\n")
    (qa / "gates.json").write_text(json.dumps(export_plan(floor_plan("p", ["typescript"], api=False))))
    (qa / "stack.json").write_text(json.dumps({"stacks": ["typescript"]}))
    (qa / "publish.json").write_text(json.dumps({"build": "npm run build", "dir": "dist"}))
    text = developer_standards(tmp_path)
    assert "lint_errors ≤ 0" in text and "line_coverage_new_code ≥ 0.9" in text
    assert "idor_failures" not in text  # sin API no aplica
    assert "`npm run build`" in text
    assert "qa/phases/typescript/F2.sh" in text and "F4.sh" not in text
    assert "evaluate_gates.py" in text


def test_developer_sees_what_each_phase_expects_and_factory_reports_acceptance_on_app(tmp_path: Path) -> None:
    """FACT-8 (2ª ronda): solo faltaban los tests de interfaz (regression_failures) y la verificación de los
    criterios en la app, que ya hace la fábrica con las pruebas de caja negra del QE."""
    from factory.quality.gates import export_plan, floor_plan
    from factory.quality.standards import developer_standards

    qa = tmp_path / "qa"
    (qa / "phases" / "typescript").mkdir(parents=True)
    (qa / "phases" / "typescript" / "F7.sh").write_text(
        "#!/usr/bin/env bash\n"
        "# Métricas dev: regression_failures (Playwright, batería completa de e2e/)\nset -e\n"
    )
    (qa / "gates.json").write_text(json.dumps(export_plan(floor_plan("p", ["typescript"], api=False))))
    (qa / "stack.json").write_text(json.dumps({"stacks": ["typescript"]}))
    text = developer_standards(tmp_path)
    assert "### typescript F7" in text and "batería completa de e2e/" in text and "#!/usr" not in text


def test_restarted_story_replaces_its_own_remote_branch() -> None:
    calls: list[list[str]] = []
    gh = GitHubGateway("me/p1", exec=lambda cmd: calls.append(cmd) or "")  # type: ignore[func-returns-value]
    gh.push_branch("/w", "feature/FACT-8", item="FACT-8")
    assert "--force" in calls[-1]


def test_built_web_is_not_part_of_the_delivery(tmp_path: Path) -> None:
    from factory.quality.standards import BUILD_LEFTOVERS, SCRATCH, scratch_paths

    assert scratch_paths(tmp_path) == SCRATCH + BUILD_LEFTOVERS
    (tmp_path / "qa").mkdir()
    (tmp_path / "qa" / "publish.json").write_text('{"build": "npm run build", "dir": "./dist"}')
    assert scratch_paths(tmp_path) == (*SCRATCH, *BUILD_LEFTOVERS, "dist")
    (tmp_path / "qa" / "publish.json").write_text('{"build": "x", "dir": "src"}')  # nunca el código
    assert scratch_paths(tmp_path) == SCRATCH + BUILD_LEFTOVERS
    r = tmp_path / "r"  # FACT-8: el egg-info que deja instalar el paquete en local
    (r / "src" / "app.egg-info").mkdir(parents=True)
    (r / "src" / "app.egg-info" / "PKG-INFO").write_text("x")
    (r / "src" / "app.py").write_text("x = 1\n")
    tools = r / ".qa-tools" / "qa-tools-typescript" / "eslint"  # FACT-9: lo que instalan las fases en local
    tools.mkdir(parents=True)
    (tools / "package.json").write_text("{}")
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    GitWorkspace(r, tmp_path / "h", {}).discard_untracked(scratch_paths(r))
    assert not (r / "src" / "app.egg-info").exists() and (r / "src" / "app.py").exists()
    assert not [f for f in (r / ".qa-tools").rglob("*") if f.is_file()]  # git no ve carpetas vacías


def test_gate_without_evidence_tells_the_developer_what_to_create(repo: Path, tmp_path: Path) -> None:
    """FACT-8: F7 no encontró tests de interfaz y el Developer creyó que no podía escribirlos."""
    missing = "regression_failures: None (≤ 0.0) sin evidencia"
    red = DeliveryOutcome("ci_failed", detail="CI en rojo: gates en pre (dev)", failures=(missing,))

    def fix(call: AgentCall) -> DeveloperOutput:
        assert "créalo tú" in call.prompt and "Tus ficheros permitidos son: src/*" in call.prompt
        assert call.cwd is not None
        (call.cwd / "tests" / "test_more.py").write_text("def test_x():\n    assert True\n")
        return DeveloperOutput(files_changed=[FileChange(path="tests/test_more.py", change="add")])

    script = base_script() | {"developer": [developer(GOOD_CODE), fix], "qe_verifier": [PASS, PASS]}
    f, _, _ = _factory(repo, tmp_path, script, [red, DeliveryOutcome("merged")])
    assert f.run()["status"] == "merged"


def test_factory_brings_smoke_and_first_delivery_regression(repo: Path, tmp_path: Path) -> None:
    """FACT-8 (0.37.0): «sin evidencia» en ui_smoke_failures (de negocio: la aporta la fábrica) y en
    perf_regression_ratio (la primera entrega no tiene referencia con la que compararse)."""
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")])
    assert f.run()["status"] == "merged"
    evidence = json.loads((repo / "qa" / "evidence" / "CALC-1.json").read_text())
    assert evidence["ui_smoke_failures"] == 0.0
    assert "perf_regression_ratio" not in evidence  # no es la primera entrega del producto
    f.config.needs_stack = True
    state = {"app_ratio": 0.5}
    first = f._factory_evidence(f.config.allowed_paths, state)  # type: ignore[arg-type]
    assert first["perf_regression_ratio"] == 0.0 and first["ui_smoke_failures"] >= 1
    f.registry.save_baseline("product", {"load_p95_ms": 120.0})
    assert "perf_regression_ratio" not in f._factory_evidence(f.config.allowed_paths, state)  # type: ignore[arg-type]


# ------------------------------------------------------------------ 0.45.0: harness al día con el preset
def test_existing_product_gets_only_the_changed_tool_rewritten(repo: Path, tmp_path: Path) -> None:
    from factory.quality.gates import export_plan, floor_plan
    from factory.quality.presets import REVISIONS_FILE

    plan = export_plan(floor_plan("calc", ["python"]))
    plan["gates"] = [g for g in plan["gates"] if g["name"] != "soak_memory_growth_ratio"]  # plan antiguo
    (repo / "qa").mkdir(exist_ok=True)
    (repo / "qa" / "gates.json").write_text(json.dumps(plan))
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["python"]}))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "producto con scripts antiguos")
    tasks: list[str] = []

    def harness(call: AgentCall) -> HarnessOutput:
        tasks.append(call.prompt)
        return _harness(["python"])(call)

    script = base_script() | {
        "qe_harness": [harness],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], product="calc")
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert len(tasks) == 1 and "Actualización del harness" in tasks[0]
    assert "soak_memory_growth_ratio" in tasks[0]
    assert "qa/phases/python/F6.sh" in tasks[0] and "qa/phases/python/F1.sh" not in tasks[0]
    assert json.loads((repo / REVISIONS_FILE).read_text())["k6 v2 (resistencia)"] == 2
    gates = {g["name"] for g in json.loads((repo / "qa" / "gates.json").read_text())["gates"]}
    assert "soak_memory_growth_ratio" in gates


def test_harness_up_to_date_is_not_rewritten(repo: Path, tmp_path: Path) -> None:
    from factory.quality.presets import write_revisions

    (repo / "qa").mkdir(exist_ok=True)
    (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": ["python"]}))
    write_revisions(repo, ["python"])
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "producto al día")
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, _, _ = _factory(repo, tmp_path, script, [DeliveryOutcome("merged")], product="calc")
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert "qe_harness" not in [c.role for c in f.runner.calls]  # type: ignore[attr-defined]


def test_github_publisher_reruns_once_when_a_tool_could_not_measure(tmp_path: Path) -> None:
    """0.74.0 (CI-RETRY-1): en FACT-20 opengrep no pudo bajar sus reglas («código 7») y la gate de
    vulnerabilidades salió «sin evidencia»; la parte volvía al Arquitecto, que no podía arreglarlo."""
    from factory.control_plane.publisher import GitHubPublisher, tool_flake

    assert tool_flake(["vulnerabilities_high_critical: None (≤ 0.0) sin evidencia", "CI: opengrep código 7"])
    assert not tool_flake(["lint_errors: no alcanza el umbral (valor 3, umbral 0)"])
    assert not tool_flake(["regression_failures: 1 sin evidencia"])  # la da el producto: no se relanza

    red = [
        {"name": "gates de entrada en pre (dev)", "bucket": "fail", "link": "https://x/actions/runs/7/job/1"}
    ]
    pending = [{"name": "gates de entrada en pre (dev)", "bucket": "pending", "link": ""}]
    green = [{"name": "gates de entrada en pre (dev)", "bucket": "pass", "link": ""}]

    class Gh(FakeGitHub):
        reruns: list[str] = []

        def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
            pass

        def pr_head(self, pr: str) -> str:
            return "x"

        def failed_gates(self, failed: list[dict[str, str]]) -> list[str]:
            return ["vulnerabilities_high_critical: None (≤ 0.0) sin evidencia"]

        def rerun_failed(self, pr: str, failed: list[dict[str, str]]) -> None:
            self.reruns.append(failed[0]["link"])

        def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
            self.merged.append(head_sha)

    ws = GitWorkspace(tmp_path / "r", tmp_path / "h", {})
    gh = Gh(ws, [red, pending, green])
    pub = GitHubPublisher(ws, gh, sleep=lambda _: None)  # type: ignore[arg-type]
    pub._git = lambda *a: "sha"  # type: ignore[method-assign]
    out = pub.deliver("X-1", head_sha="x", events=[])
    assert out.status == "merged" and gh.reruns == ["https://x/actions/runs/7/job/1"]


def test_without_permission_to_rerun_the_pr_is_reopened() -> None:
    """0.81.0 (CI-RETRY-2): en FACT-24 `gh run rerun` falló («Resource not accessible by personal access
    token») y la parte se bloqueó por un error interno. Sin ese permiso se cierra y reabre la PR."""
    from factory.integrations.github import GitHubError, GitHubGateway

    calls: list[list[str]] = []

    def exec_(cmd: list[str]) -> str:
        calls.append(cmd)
        if cmd[:3] == ["gh", "run", "rerun"]:
            raise GitHubError("run 7 cannot be rerun; Resource not accessible by personal access token")
        return ""

    GitHubGateway("me/p", exec=exec_).rerun_failed(
        "12", [{"name": "gates", "link": "https://x/actions/runs/7/job/1"}]
    )
    assert calls[1:] == [
        ["gh", "pr", "close", "12", "--repo", "me/p"],
        ["gh", "pr", "reopen", "12", "--repo", "me/p"],
    ]


def test_every_ci_verdict_ignores_the_pages_publication() -> None:
    """0.94.0 (RELEASE-12): FACT-25 tenía las gates de paso a pro en verde, pero el merge a main se negó por
    un fallo pasajero de GitHub al publicar dev en Pages. RELEASE-9 ya decía que publicar no es una gate,
    pero solo se aplicaba al esperar la CI. Se comprueban los dos jueces con el mismo rollup."""
    from factory.control_plane.release import Releaser

    pages = {"name": "publicar", "workflowName": "pages", "status": "COMPLETED", "conclusion": "FAILURE"}
    rollup = [OK, pages]
    merged: list[list[str]] = []

    def exec(cmd: list[str]) -> str:
        if cmd[:3] == ["gh", "pr", "view"]:
            return json.dumps({"statusCheckRollup": rollup, "headRefOid": "abc"})
        if cmd[:3] == ["gh", "pr", "merge"]:
            merged.append(cmd)
        return ""

    gh = GitHubGateway("me/p", exec=exec)
    assert gh.ci_green("36")
    gh.merge("36", "dev", "main", head_sha="abc", gate_allows=True)
    assert merged
    from types import SimpleNamespace

    fake = SimpleNamespace(github=gh, timeout_s=10, poll_s=1, sleep=lambda s: None)
    waited = Releaser._wait(fake, "36")  # type: ignore[arg-type]
    assert [c["name"] for c in waited] == ["gitflow"]


def test_another_part_entering_dev_during_the_ci_brings_dev_and_delivers_again(
    repo: Path, tmp_path: Path
) -> None:
    """0.98.0 (PAR-3): FACT-35 tenía el visto bueno del PO y la CI en verde, pero FACT-36 entró en dev
    mientras esperaba. Su rama quedó atrás y GitHub no la fusionó («5 of 5 required status checks are
    expected»): la parte se bloqueó por un error interno. Ahora se trae dev y se entrega otra vez."""
    from factory.control_plane.publisher import GitHubPublisher

    behind = DeliveryOutcome("behind", detail="dev avanzó", pr="PR-1")
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, pub, _ = _factory(repo, tmp_path, script, [behind, behind, DeliveryOutcome("merged")])
    assert f.run()["status"] == "merged"
    assert len(pub.delivered) == 3
    assert [e["data"]["n"] for e in f.registry.events("CALC-1") if e["kind"] == "dev_moved"] == [1, 2]

    class Behind(FakeGitHub):
        def behind(self, pr: str) -> bool:
            return True

    class Refused(FakeGitHub):
        def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
            from factory.integrations.github import GitHubError

            raise GitHubError("GraphQL: 5 of 5 required status checks are expected. (mergePullRequest)")

    class Conflicted(FakeGitHub):  # MERGE-CONFLICT-1 (0.134.0): FACT-60
        def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
            from factory.integrations.github import GitHubError

            raise GitHubError("GraphQL: Pull Request has merge conflicts (mergePullRequest)")

    class Unmergeable(FakeGitHub):  # MERGE-CONFLICT-2 (0.149.0): FACT-69, otro mensaje para lo mismo
        def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
            from factory.integrations.github import GitHubError

            raise GitHubError(
                "X Pull request #64 is not mergeable: the merge commit cannot be cleanly created."
            )

    class NewWording(FakeGitHub):  # MERGE-CONFLICT-2: un mensaje que no se conoce; GitHub dice que va detrás
        def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
            from factory.integrations.github import GitHubError

            self.refused = True
            raise GitHubError("algo que GitHub dirá mañana")

        def behind(self, pr: str) -> bool:
            return getattr(self, "refused", False)

    class NoCi(FakeGitHub):  # WAIT-1 (0.144.0): FACT-69, una hora esperando una CI que GitHub no lanza
        def checks(self, pr: str) -> list[dict[str, str]]:
            self.polls = getattr(self, "polls", 0) + 1
            return []

        def conflicted(self, pr: str) -> bool:
            return True

    green = [{"name": "gates de entrada en pre (dev)", "bucket": "pass", "link": ""}]
    for n, gh_class in enumerate((Behind, Refused, Conflicted, Unmergeable, NewWording, NoCi)):
        origin = tmp_path / f"origin{n}.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        clone = tmp_path / f"clone{n}"
        subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
        (clone / "README.md").write_text("hola\n")
        git(clone, "add", "-A")
        git(clone, "-c", "user.name=t", "-c", "user.email=t@x", "commit", "-q", "-m", "init")
        git(clone, "push", "-q", "origin", "HEAD:main", "HEAD:dev")
        ws = GitWorkspace(clone, tmp_path / f"h{n}", {})
        gh = gh_class(ws, [green, green])
        publisher = GitHubPublisher(ws, gh, sleep=lambda _: None)  # type: ignore[arg-type]
        publisher.prepare("X-1")
        (clone / "a.txt").write_text("1\n")
        head = ws.commit_all(role="developer", item="X-1", message="a", session_id="s", model=None)
        out = publisher.deliver("X-1", head_sha=head, events=[])
        assert out.status == "behind" and gh.merged == []
        assert getattr(gh, "polls", 1) == 1  # con conflictos no se espera a la CI


def test_factory_files_that_clash_with_dev_are_resolved_by_the_factory(tmp_path: Path) -> None:
    """MERGE-UNION-1 (0.152.0): FACT-69 se bloqueó con «SYNC-1: no se pudo resolver el conflicto con dev en
    qa/lecciones-developer.md»: dos partes añadieron a la vez su lección al final. Es de la fábrica (el
    Arquitecto no puede tocarlo): se conservan las lecciones de los dos lados. La evidencia, la de la rama."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    who = ["-c", "user.name=t", "-c", "user.email=t@x"]
    lessons, evidence = clone / "qa" / "lecciones-developer.md", clone / "qa" / "evidence" / "X-1.json"
    evidence.parent.mkdir(parents=True)
    lessons.write_text("# Lecciones\n")
    evidence.write_text("{}\n")
    git(clone, "add", "-A")
    git(clone, *who, "commit", "-q", "-m", "init")
    git(clone, "push", "-q", "origin", "HEAD:main", "HEAD:dev")
    git(clone, "checkout", "-q", "-b", "feature/X-1")
    lessons.write_text("# Lecciones\n- X-1: cierra los servidores\n")
    evidence.write_text('{"item": "X-1"}\n')
    git(clone, *who, "commit", "-qam", "x1")
    git(clone, "checkout", "-q", "dev")
    lessons.write_text("# Lecciones\n- X-2: espera a la red\n")
    evidence.write_text('{"item": "X-2"}\n')
    git(clone, *who, "commit", "-qam", "x2")
    git(clone, "push", "-q", "origin", "dev")
    git(clone, "checkout", "-q", "feature/X-1")
    ws = GitWorkspace(clone, tmp_path / "h", {})
    assert ws.integrate("origin/dev", item="X-1") == []
    text = lessons.read_text()
    assert "X-1: cierra los servidores" in text and "X-2: espera a la red" in text and "<<<<<<<" not in text
    assert evidence.read_text() == '{"item": "X-1"}\n'
    git(clone, "merge-base", "--is-ancestor", "origin/dev", "HEAD")  # la fusión quedó hecha


def test_a_ci_still_running_is_waited_for_beyond_the_hour() -> None:
    """WAIT-2 (0.161.0): la CI de FACT-75 tardó 65 min y salió en verde; la fábrica se rindió a los 60 y
    bloqueó la parte por «timeout». Mientras la CI sigue en marcha se la espera (tope aparte); la hora es
    para una CI que ni arranca."""
    from types import SimpleNamespace

    from factory.control_plane.publisher import GitHubPublisher

    def gateway(finish_at: int | None) -> SimpleNamespace:
        polls = {"n": 0}

        def checks(pr: str) -> list[dict[str, str]]:
            polls["n"] += 1
            if finish_at is None:
                return []
            done = polls["n"] > finish_at
            return [{"name": "gates", "bucket": "pass" if done else "pending", "link": ""}]

        return SimpleNamespace(checks=checks, pr_head=lambda pr: "abc", conflicted=lambda pr: False)

    def wait(finish_at: int | None) -> list[str]:
        fake = SimpleNamespace(github=gateway(finish_at), timeout_s=10, running_timeout_s=30, poll_s=1,
                               sleep=lambda s: None)  # fmt: skip
        found = GitHubPublisher._wait(fake, "36", "abc")  # type: ignore[arg-type]  # noqa: SLF001
        return [c["name"] for c in found or []]

    assert wait(15) == ["gates"]  # tarda más que la «hora», pero está en marcha: se espera
    assert wait(99) == ["timeout"]  # ni en marcha se espera sin fin
    assert wait(None) == ["timeout"]  # nunca arrancó: vale el límite corto
