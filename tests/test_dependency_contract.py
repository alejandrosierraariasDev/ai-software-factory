"""0.46.0: contrato real grabado de las dependencias (FACT-10: cada agente se inventaba el MCP del INE)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from factory.agents.outputs import DeveloperOutput
from factory.agents.runner import AgentCall
from factory.contracts.models import FileChange
from factory.integrations.mcp_record import digest, record
from factory.quality.container_harness import CONTRACT_RULE, read_contracts
from tests.conftest import GOOD_CODE, git
from tests.test_workflow_e2e import PASS, base_script, build, developer

TOOLS = [{"name": "ine_select_operation", "inputSchema": {"type": "object"}}]


def fake_server() -> tuple[Any, list[tuple[str, str | None]]]:
    seen: list[tuple[str, str | None]] = []

    def post(url: str, body: dict[str, Any], session: str | None) -> tuple[str | None, list[dict[str, Any]]]:
        seen.append((body["method"], session))
        if body["method"] == "initialize":
            return "S1", [{"result": {}}]
        if body["method"] == "tools/list":
            return session, [{"result": {"tools": TOOLS}}]
        if body["method"] == "tools/call":
            return session, [{"result": {"structuredContent": {"operations": [{"id": "25", "name": "IPC"}]}}}]
        return session, []

    return post, seen


def test_record_keeps_tools_and_real_answers_in_one_session() -> None:
    post, seen = fake_server()
    calls = [{"tool": "ine_select_operation", "arguments": {"params": {"queries": ["IPC"]}}}]
    c = record("http://mcp", calls, source="https://github.com/es-ine/mcp", run="uv run ine-mcp", post=post)
    assert c["tools"] == TOOLS and c["source"] == "https://github.com/es-ine/mcp"
    assert c["calls"][0]["response"]["result"]["structuredContent"]["operations"][0]["name"] == "IPC"
    assert [s for _, s in seen[1:]] == ["S1"] * 3  # todo en la misma sesión: el servidor exige el orden


def test_digest_cuts_only_huge_answers() -> None:
    big = {"tools": TOOLS, "calls": [{"tool": "t", "arguments": {}, "response": {"x": "y" * 10_000}}]}
    small = {"tools": TOOLS, "calls": [{"tool": "t", "arguments": {}, "response": {"x": "y"}}]}
    assert "recortado" in digest(big)["llamadas_reales"][0]["response"]
    assert digest(small)["llamadas_reales"][0]["response"] == {"x": "y"}


def test_developer_and_qe_get_the_recorded_contract(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La fábrica guarda el contrato (productos/<p>/dependencies) y el orquestador lo lleva a la rama."""
    from factory.control_plane import workflow

    post, _ = fake_server()
    contract = record("http://mcp", [{"tool": "ine_select_operation", "arguments": {}}], post=post)
    store = tmp_path / "productos"
    (store / "calc" / "dependencies").mkdir(parents=True)
    (store / "calc" / "dependencies" / "ine_mcp.json").write_text(json.dumps(contract))
    monkeypatch.setattr(workflow, "PRODUCTS_DIR", store)
    prompts: dict[str, str] = {}

    def spy(role: str, inner: Any) -> Any:
        def call(c: AgentCall) -> Any:
            prompts[role] = c.prompt
            return inner(c) if callable(inner) else inner

        return call

    script = base_script()
    script["qe_strategy"] = [spy("qe_strategy", script["qe_strategy"][0])]
    script |= {"developer": [spy("developer", developer(GOOD_CODE))], "qe_verifier": [PASS]}
    f, _ = build(repo, tmp_path, script)
    f.config.product = "calc"
    assert f.run()["status"] == "merged"
    assert set(read_contracts(repo)) == {"ine_mcp"}  # llegó a dev con la historia
    assert "contrato real grabado" in git(repo, "log", "--format=%s", "-n", "20")
    for role in ("qe_strategy", "developer"):
        assert "ine_select_operation" in prompts[role] and CONTRACT_RULE.split(":")[0] in prompts[role]


def test_contract_arriving_mid_story_makes_the_qe_redo_its_tests(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FACT-10 se retoma en desarrollo: si llega un contrato, el QE rehace sus pruebas y su doble con él."""
    from factory.control_plane import workflow
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL

    store = tmp_path / "productos"
    monkeypatch.setattr(workflow, "PRODUCTS_DIR", store)
    post, _ = fake_server()

    def buggy_then_contract(call: AgentCall) -> Any:
        out = developer(BUGGY_CODE)(call)
        (store / "calc" / "dependencies").mkdir(parents=True)
        contract = record("http://mcp", [], post=post)
        (store / "calc" / "dependencies" / "ine_mcp.json").write_text(json.dumps(contract))
        return out

    script = base_script()
    script["qe_strategy"] = script["qe_strategy"] * 2

    def fix(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None and "ine_select_operation" in call.prompt
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script |= {"developer": [buggy_then_contract, fix], "qe_verifier": [FAIL, PASS]}
    f, runner = build(repo, tmp_path, script)
    f.config.product = "calc"
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls].count("qe_strategy") == 2
    assert any(e["kind"] == "contracts_synced" for e in f.registry.events("CALC-1"))


def test_going_back_to_an_older_delivery_does_not_redo_the_qe_tests_forever(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """0.46.1: volver a la mejor entrega (anterior al contrato) reiniciaba los intentos sin fin."""
    from factory.control_plane import workflow
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL

    store = tmp_path / "productos"
    monkeypatch.setattr(workflow, "PRODUCTS_DIR", store)
    post, _ = fake_server()
    worse = "def add(a, b):\n    raise RuntimeError('roto')\n"

    def buggy_then_contract(call: AgentCall) -> Any:
        out = developer(BUGGY_CODE)(call)
        (store / "calc" / "dependencies").mkdir(parents=True)
        (store / "calc" / "dependencies" / "ine_mcp.json").write_text(
            json.dumps(record("http://m", [], post=post))
        )
        return out

    def writes(code: str) -> Any:
        def write(call: AgentCall) -> DeveloperOutput:
            assert call.cwd is not None
            (call.cwd / "src" / "calc.py").write_text(code)
            return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

        return write

    script = base_script()
    script["qe_strategy"] = script["qe_strategy"] * 3
    script |= {
        "developer": [buggy_then_contract, writes(worse), writes(GOOD_CODE)],
        "qe_verifier": [FAIL, FAIL, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    f.config.product = "calc"
    f.config.max_attempts = 5
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls].count(
        "qe_strategy"
    ) == 2  # una vez al empezar y otra con el contrato
    assert set(read_contracts(repo)) == {"ine_mcp"}  # tras volver atrás, el contrato sigue en la rama
