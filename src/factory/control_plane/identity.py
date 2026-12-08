"""Identidad y trazabilidad de cada actor (agentes y personas) en git, GitHub y Jira.

- Cada rol firma sus commits con su propio autor y con *trailers* (rol, sesión, modelo, item, contrato).
- Cada acción queda en el registro de eventos con actor, rol y fecha; las PR llevan ese historial.
- Solo el PO escribe en Jira. Si el QE escribe código (tests), queda identificado igual que el Developer.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

Tool = Literal[
    "git",
    "github_pr",
    "github_comment",
    "jira_read",
    "jira_comment",
    "jira_transition",
    "jira_create",
    "jira_edit",
]
JIRA_WRITE: frozenset[Tool] = frozenset({"jira_comment", "jira_transition", "jira_create", "jira_edit"})


@dataclass(frozen=True)
class Identity:
    role: str
    display_name: str
    email: str
    kind: Literal["agent", "control_plane", "human"]
    can_write: frozenset[Tool]

    @property
    def git_author(self) -> str:
        return f"{self.display_name} <{self.email}>"


_AGENT_DOMAIN = "factory.local"
IDENTITIES: dict[str, Identity] = {
    i.role: i
    for i in (
        Identity(
            "po",
            "Factory PO",
            f"po@{_AGENT_DOMAIN}",
            "agent",
            frozenset({"jira_read", *JIRA_WRITE}),
        ),
        Identity("developer", "Factory Developer", f"developer@{_AGENT_DOMAIN}", "agent", frozenset({"git"})),
        Identity(
            "qe_strategy",
            "Factory QE (estrategia)",
            f"qe-strategy@{_AGENT_DOMAIN}",
            "agent",
            frozenset({"git", "github_comment"}),
        ),
        Identity(
            "qe_verifier",
            "Factory QE (verificador)",
            f"qe-verifier@{_AGENT_DOMAIN}",
            "agent",
            frozenset({"github_comment"}),
        ),
        Identity("architect", "Factory Architect", f"architect@{_AGENT_DOMAIN}", "agent", frozenset({"git"})),
        Identity(
            "qe_harness", "Factory QE (harness)", f"qe-harness@{_AGENT_DOMAIN}", "agent", frozenset({"git"})
        ),
        Identity("qe_blind", "Factory QE (revisión)", f"qe-review@{_AGENT_DOMAIN}", "agent", frozenset()),
        Identity("qe_compare", "Factory QE (revisión)", f"qe-review@{_AGENT_DOMAIN}", "agent", frozenset()),
        Identity(
            "orchestrator",
            "Factory Orchestrator",
            f"orchestrator@{_AGENT_DOMAIN}",
            "control_plane",
            frozenset({"git", "github_pr", "github_comment"}),
        ),
    )
}


def human(name: str, email: str) -> Identity:
    """Una persona: se identifica con su nombre y correo propios, nunca con los de un agente."""
    return Identity(
        "human",
        name,
        email,
        "human",
        frozenset({"git", "github_pr", "github_comment", "jira_read", *JIRA_WRITE}),
    )


def identity_for(role: str) -> Identity:
    try:
        return IDENTITIES[role]
    except KeyError as exc:
        raise KeyError(f"Rol sin identidad: {role}") from exc


def can_use(role: str, tool: Tool) -> bool:
    return tool in identity_for(role).can_write


def git_env(identity: Identity) -> dict[str, str]:
    """Variables para que git registre al rol como autor del commit (el orquestador, como committer)."""
    orch = IDENTITIES["orchestrator"]
    return {
        "GIT_AUTHOR_NAME": identity.display_name,
        "GIT_AUTHOR_EMAIL": identity.email,
        "GIT_COMMITTER_NAME": orch.display_name,
        "GIT_COMMITTER_EMAIL": orch.email,
    }


def commit_trailers(
    *, role: str, item: str, session_id: str, model: str | None, contract_ref: str | None
) -> str:
    lines = [f"Factory-Role: {role}", f"Factory-Item: {item}", f"Factory-Session: {session_id}"]
    if model:
        lines.append(f"Factory-Model: {model}")
    if contract_ref:
        lines.append(f"Factory-Contract: {contract_ref}")
    return "\n".join(lines)


def audit_table(events: Iterable[Mapping[str, Any]]) -> str:
    """Historial en Markdown para el cuerpo de una PR: fecha, rol, actor, acción y regla."""
    rows = ["| Fecha | Rol | Actor | Acción | Regla |", "|---|---|---|---|---|"]
    for e in events:
        data = e.get("data", {})
        detail = data.get("contract") or data.get("action") or data.get("model") or data.get("sha", "")[:10]
        action = f"{e.get('kind', '')}{f' · {detail}' if detail else ''}"
        rows.append(
            f"| {str(e.get('at', ''))[:19]} | {data.get('role', '')} | {data.get('actor', '')} | {action} "
            f"| {e.get('rule_id') or ''} |"
        )
    return "\n".join(rows)
