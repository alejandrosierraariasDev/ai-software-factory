"""Cómo se llama a Claude Code."""

from __future__ import annotations

import json

from factory.agents.runner import AgentCall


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


def _docker_top(cmd: list[str], rows: str):  # type: ignore[no-untyped-def]
    """Como Docker: sin la columna PID, `docker top` falla (TOP-1, 0.110.0)."""
    import subprocess

    if "pid" not in cmd[cmd.index("-o") + 1].split(","):
        return subprocess.CompletedProcess(cmd, 1, "", "Couldn't find PID field in ps output")
    return subprocess.CompletedProcess(cmd, 0, "PID ELAPSED COMMAND\n" + rows, "")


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
            return _docker_top(cmd, "4242 59:58 node /work/node_modules/.bin/vite\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    role = ROLES["qe_harness"]
    call = AgentCall(
        role=role.name, model="m", prompt="p", output_model=role.output_model, timeout_s=role.timeout_s
    )
    with pytest.raises(AgentError) as err:
        DockerClaudeRunner().run(call)
    assert str(err.value) == (
        "El agente qe_harness no respondió en 30 min; "
        "seguía en marcha: 59:58 node /work/node_modules/.bin/vite"
    )
    assert err.value.kind == "infra" and err.value.timed_out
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


def test_a_crashing_client_is_retried_with_the_next_model(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """0.80.0 (CRASH-1): con Fable el cliente de Claude Code terminaba con 139 sin mensaje (FACT-19, FACT-22,
    FACT-23) y, tras los reintentos con el mismo modelo, la parte se bloqueaba."""
    import json
    import subprocess

    from factory.agents.roles import ROLES
    from factory.agents.runner import AgentCall, DockerClaudeRunner

    models: list[str] = []

    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        model = cmd[cmd.index("--model") + 1]
        models.append(model)
        if model == "claude-fable-5-2":
            return subprocess.CompletedProcess(cmd, 139, "", "")
        out = {"structured_output": {"files_changed": [], "notes": "ok"}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    role = ROLES["developer"]
    call = AgentCall(role=role.name, model="claude-fable-5-2", prompt="p", output_model=role.output_model)
    res = DockerClaudeRunner().run(call)
    assert models == ["claude-fable-5-2", "claude-opus-5-5"] and res.model == "claude-opus-5-5"


def _docker_call(role: str = "developer", model: str = "m") -> AgentCall:
    from factory.agents.roles import ROLES

    r = ROLES[role]
    return AgentCall(role=r.name, model=model, prompt="p", output_model=r.output_model, timeout_s=r.timeout_s)


def test_every_tool_use_leaves_a_heartbeat_and_the_guard_stays() -> None:
    """0.86.0 (HANG-2): el latido es lo que permite saber que el agente sigue trabajando."""
    from dataclasses import replace

    from factory.agents.runner import HEARTBEAT, DockerClaudeRunner

    call = replace(_docker_call(), write_allowed_paths=("src/*",))
    cmd = DockerClaudeRunner().build_command(call)
    hooks = json.loads(cmd[cmd.index("--settings") + 1])["hooks"]
    assert "factory.agents.guard" in hooks["PreToolUse"][0]["hooks"][0]["command"]
    for event in ("PreToolUse", "PostToolUse"):
        assert any(h["hooks"][0]["command"] == f"touch {HEARTBEAT}" for h in hooks[event])


def test_an_agent_that_stops_using_tools_is_cut_long_before_the_hour(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """HANG-2: en FACT-23 y FACT-24 se esperó la hora entera; ahora se corta a los 15 min sin herramientas."""
    import subprocess
    import threading

    import pytest

    from factory.agents.runner import AgentError, DockerClaudeRunner

    killed = threading.Event()

    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "run":
            assert killed.wait(5), "el vigilante no lo paró"
            return subprocess.CompletedProcess(cmd, 137, "", "")
        if cmd[1] == "exec":
            return subprocess.CompletedProcess(cmd, 0, "960\n", "")  # 16 min desde la última herramienta
        if cmd[1] == "top":
            return _docker_top(cmd, "9 16:02 npx vite preview\n")
        if cmd[1] == "kill":
            killed.set()
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner = DockerClaudeRunner()
    runner.watch_every_s = 0.01
    with pytest.raises(AgentError) as err:
        runner.run(_docker_call())
    assert str(err.value).startswith("HANG-2: el agente developer lleva 16 min sin usar ninguna herramienta")
    assert "npx vite preview" in str(err.value) and err.value.kind == "infra"


def test_a_crash_says_how_much_memory_the_agent_was_using(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """CRASH-2 (0.86.0): para averiguar por qué se cae el cliente con código 139."""
    import subprocess
    import time

    import pytest

    from factory.agents.runner import AgentError, DockerClaudeRunner

    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "run":
            time.sleep(0.2)
            return subprocess.CompletedProcess(cmd, 139, "", "")
        if cmd[1] == "stats":
            return subprocess.CompletedProcess(cmd, 0, "3.9GiB / 4GiB\n", "")
        return subprocess.CompletedProcess(cmd, 0, "5\n", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner = DockerClaudeRunner()
    runner.watch_every_s = 0.01
    with pytest.raises(AgentError) as err:
        runner.run(_docker_call(model="sin-repuesto"))
    assert "memoria del contenedor: 3.9GiB / 4GiB, límite 4g" in str(err.value)


def test_a_crash_says_what_was_running_and_how_much_temporary_disk_was_left(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """CRASH-3 (0.100.0): FACT-40 se cayó 4 veces seguidas con 139 «sin mensaje del agente» y ~500 MB de
    memoria: no había por dónde empezar. Ahora la caída dice qué corría y cuánto disco temporal quedaba, y el
    contenedor arranca con un init que recoge los procesos hijos."""
    import subprocess
    import time

    import pytest

    from factory.agents.runner import AgentError, DockerClaudeRunner

    def fake_run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "run":
            assert "--init" in cmd
            time.sleep(0.2)
            return subprocess.CompletedProcess(cmd, 139, "", "")
        if cmd[1] == "top":
            return _docker_top(cmd, "77 02:10 npx playwright test\n")
        if cmd[1] == "exec" and "df" in cmd[-1]:
            disk = "tmpfs 256M 250M 6M 98% /home/agent\ntmpfs 512M 1M 511M 1% /tmp\n"
            return subprocess.CompletedProcess(cmd, 0, disk, "")
        return subprocess.CompletedProcess(cmd, 0, "5\n", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner = DockerClaudeRunner()
    runner.watch_every_s = 0.01
    with pytest.raises(AgentError) as err:
        runner.run(_docker_call(model="sin-repuesto"))
    assert "en marcha: 02:10 npx playwright test" in str(err.value)
    assert "disco temporal: tmpfs 256M 250M 6M 98% /home/agent" in str(err.value)


def test_what_was_running_keeps_the_end_of_each_command() -> None:
    """TOP-2 (0.113.0): en FACT-57 «seguía en marcha» guardó solo el preámbulo de shell de Claude Code; la
    orden real (aquí, la mutación) va al final y se perdía."""
    from factory.agents.runner import MAX_COMMAND_CHARS, running_lines

    wrapper = "bash -c " + "{ \\builtin unalias -- 'which'; } >/dev/null 2>&1 || true && " * 60
    top = f"PID ELAPSED COMMAND\n1 31:02 node /usr/bin/claude -p\n2 29:40 {wrapper}eval 'npx stryker run'\n"
    found = running_lines(top)
    assert found.startswith("31:02 node /usr/bin/claude -p | 29:40 …")
    assert found.endswith("eval 'npx stryker run'")
    assert len(found) < 2 * MAX_COMMAND_CHARS + 60


def test_no_agent_launches_the_mutation_run_or_the_quality_phases() -> None:
    """SLOW-1 (0.115.0): en FACT-56 el Developer lanzó Stryker y esperó a que acabara: agotó dos veces sus
    30 minutos. El guardián bloquea esas órdenes y le dice qué hacer en su lugar."""
    from factory.agents.guard import decide_command, main
    from factory.agents.runner import ClaudeCodeRunner

    hooks = ClaudeCodeRunner().guard_settings(["src/*"])["hooks"]["PreToolUse"]
    bash = [h for h in hooks if h["matcher"] == "Bash"]
    assert bash and "--commands" in bash[0]["hooks"][0]["command"]
    slow = [
        "npx stryker run",
        "pnpm run test:mutation",
        "npm run mutation > /tmp/sk.log 2>&1 &",
        "bash qa/run-phases.sh F2",
        "cd /repo && ./qa/run-phases.sh",
        "qa/phases/f2.sh",
        "until grep -qE 'Final mutation' /tmp/sk.log; do sleep 5; done; npx stryker run --incremental",
        "uv run mutmut run",
    ]
    fast = [
        "npx vitest run src/charts/serie.test.ts",
        "pytest tests/test_x.py",
        "npm run lint",
        "git status",
        "cat qa/run-phases.sh",
        "grep -n DURATION qa/run-phases.sh",
        "cat stryker.config.json",
    ]
    for cmd in slow:
        ok, why = decide_command({"tool_input": {"command": cmd}})
        assert not ok and "30 min" in why, cmd
    for cmd in fast:
        assert decide_command({"tool_input": {"command": cmd}}) == (True, ""), cmd
    assert decide_command({"tool_input": {"file_path": "x"}}) == (True, "")
    import io
    import sys

    sys.stdin = io.StringIO(json.dumps({"tool_input": {"command": "npx stryker run"}}))
    try:
        assert main(["--commands"]) == 2
    finally:
        sys.stdin = sys.__stdin__
