"""Cómo se llama a Claude Code."""

from __future__ import annotations

import json


def test_schema_sent_to_claude_code_has_only_standard_keywords() -> None:
    """Claude Code valida el esquema en modo estricto: una palabra propia de la fábrica lo rompe todo."""
    import json

    from factory.agents.roles import ROLES
    from factory.agents.runner import AgentCall, ClaudeCodeRunner, cli_schema

    for role in ROLES.values():
        assert "field_class" not in json.dumps(cli_schema(role.output_model)), role.name
    cmd = ClaudeCodeRunner().build_command(
        AgentCall(role="po", model="m", prompt="p", output_model=ROLES["po"].output_model)
    )
    assert "field_class" not in cmd[cmd.index("--json-schema") + 1]


def test_timeout_stops_the_container_and_says_why(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import subprocess

    import pytest

    from factory.agents.roles import ROLES
    from factory.agents.runner import AgentCall, AgentError, DockerClaudeRunner, container_name

    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1] == "run":
            raise subprocess.TimeoutExpired(cmd, 3600)
        if cmd[1] == "top":  # HANG-1 (0.77.0): se dice qué seguía en marcha
            return subprocess.CompletedProcess(
                cmd, 0, "ELAPSED COMMAND\n59:58 node /work/node_modules/.bin/vite\n", ""
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    role = ROLES["qe_harness"]
    call = AgentCall(
        role=role.name, model="m", prompt="p", output_model=role.output_model, timeout_s=role.timeout_s
    )
    with pytest.raises(AgentError) as err:
        DockerClaudeRunner().run(call)
    assert str(err.value) == (
        "El agente qe_harness no respondió en 60 min; "
        "seguía en marcha: 59:58 node /work/node_modules/.bin/vite"
    )
    assert err.value.kind == "infra"
    name = container_name(call)
    assert calls[0][calls[0].index("--name") + 1] == name
    assert calls[2] == ["docker", "kill", name]


def test_exit_reason_reads_claude_json_from_stdout() -> None:
    """El motivo de un fallo del agente viene en el JSON de stdout (FACT-2: llegaba vacío)."""
    from factory.agents.runner import exit_reason

    out = json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True,
                      "result": "Invalid API key", "api_error_status": 401})  # fmt: skip
    reason = exit_reason(out, "")
    assert "error_during_execution" in reason and "Invalid API key" in reason and "401" in reason
    assert exit_reason("algo raro", "") == "algo raro"
    assert exit_reason("", "boom") == "boom"
    assert exit_reason("", "") == "sin mensaje del agente"
