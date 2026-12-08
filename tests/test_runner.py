"""Cómo se llama a Claude Code."""

from __future__ import annotations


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
