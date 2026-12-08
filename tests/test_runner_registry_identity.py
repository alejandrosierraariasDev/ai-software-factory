from __future__ import annotations

import json

import pytest

from factory.agents import guard
from factory.agents.outputs import VerifierOutput
from factory.agents.runner import AgentCall, AgentError, ClaudeCodeRunner, parse_claude_output
from factory.contracts.base import Producer
from factory.contracts.models import RequirementsSpecification
from factory.control_plane import identity
from factory.control_plane.registry import Registry, RegistryError


def call(**kw: object) -> AgentCall:
    base: dict[str, object] = {
        "role": "qe_verifier",
        "model": "claude-opus-5-5",
        "prompt": "x",
        "output_model": VerifierOutput,
    }
    base.update(kw)
    return AgentCall(**base)  # type: ignore[arg-type]


def test_claude_command_is_isolated_and_schema_bound() -> None:
    c = call(allowed_tools=("Read",), disallowed_tools=("WebFetch",), effort="medium")
    cmd = ClaudeCodeRunner().build_command(c)
    for flag in ("-p", "--json-schema", "--no-session-persistence", "--strict-mcp-config", "--session-id"):
        assert flag in cmd
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5"
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert cmd[cmd.index("--allowedTools") + 1] == "Read"


def test_every_call_gets_a_new_session() -> None:
    assert call().session_id != call().session_id


def test_guard_hook_is_installed_when_writes_are_limited() -> None:
    cmd = ClaudeCodeRunner(python="py").build_command(call(write_allowed_paths=("src/*",)))
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert "factory.agents.guard" in settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


def test_parse_output() -> None:
    raw = {"structured_output": {"findings": [], "recommendation": "PASS"}, "total_cost_usd": 0.01}
    res = parse_claude_output(json.dumps(raw), call())
    assert isinstance(res.output, VerifierOutput) and res.output.recommendation == "PASS"
    with pytest.raises(AgentError) as e:
        parse_claude_output(json.dumps({"structured_output": {"recommendation": "QUIZÁ"}}), call())
    assert e.value.kind == "invalid_output"


def test_guard_blocks_writes_outside_task(tmp_path: object) -> None:
    allowed = ["src/*"]
    assert guard.decide({"tool_input": {"file_path": "src/calc.py"}}, allowed, "/repo")[0]
    assert not guard.decide({"tool_input": {"file_path": "policies/x.py"}}, allowed, "/repo")[0]
    assert not guard.decide({"tool_input": {"file_path": "/etc/passwd"}}, allowed, "/repo")[0]


def test_registry_is_append_only_and_sessions_unique(spec: RequirementsSpecification) -> None:
    reg = Registry()
    reg.publish(spec)
    with pytest.raises(RegistryError):
        reg.publish(spec)  # misma versión
    reused = spec.model_copy(update={"envelope": spec.envelope.model_copy(update={"version": 2})})
    with pytest.raises(RegistryError):
        reg.publish(reused)  # misma sesión de agente (POL-023)
    fresh = spec.model_copy(
        update={
            "envelope": spec.envelope.model_copy(update={"version": 2, "produced_by": Producer(agent="po")})
        }
    )
    reg.publish(fresh)
    assert reg.get("C04-CALC-1").envelope.version == 2
    assert reg.get("C04-CALC-1", 1).envelope.version == 1


def test_identities_and_permissions() -> None:
    assert identity.can_use("po", "jira_create")
    assert not identity.can_use("developer", "jira_comment")
    assert not identity.can_use("qe_verifier", "jira_transition")
    dev = identity.identity_for("developer")
    assert identity.git_env(dev)["GIT_AUTHOR_EMAIL"] == "developer@factory.local"
    trailers = identity.commit_trailers(
        role="developer", item="CALC-1", session_id="s", model="m", contract_ref="C09@1"
    )
    assert "Factory-Role: developer" in trailers and "Factory-Contract: C09@1" in trailers
    me = identity.human("Persona", "persona@example.com")
    assert me.kind == "human" and me.git_author == "Persona <persona@example.com>"
