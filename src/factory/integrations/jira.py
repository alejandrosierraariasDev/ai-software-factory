"""Jira: solo el PO escribe (comentar, mover estado, crear tickets). Todo queda firmado con el rol.

Los agentes no tienen acceso directo a Jira: el PO devuelve en su contrato las acciones que quiere
hacer y el orquestador las ejecuta con esta pasarela tras comprobar el permiso.
"""

from __future__ import annotations

import base64
import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from factory.control_plane.identity import Tool, can_use, identity_for

Transport = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]


class JiraPermissionError(PermissionError):
    pass


def _adf(text: str) -> dict[str, Any]:
    paragraphs = [p for p in text.split("\n\n") if p.strip()] or [text]
    return {
        "type": "doc",
        "version": 1,
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs],
    }


def signature(role: str, item: str | None) -> str:
    ident = identity_for(role)
    return f"— {ident.display_name} (rol: {role}{f', item: {item}' if item else ''})"


@dataclass
class JiraGateway:
    site: str
    email: str
    api_token: str
    project: str
    transport: Transport | None = None
    audit: Callable[[str, str, dict[str, Any]], None] | None = None

    # ------------------------------------------------------------------ transporte
    def _http(self, method: str, path: str, body: dict[str, Any] | None) -> dict[str, Any]:
        token = base64.b64encode(f"{self.email}:{self.api_token}".encode()).decode()
        req = urllib.request.Request(
            f"https://{self.site}/rest/api/3{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Basic {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - URL fija de Jira Cloud
            raw = resp.read()
        return json.loads(raw) if raw else {}

    def _send(
        self, role: str, tool: Tool, method: str, path: str, body: dict[str, Any] | None
    ) -> dict[str, Any]:
        if not can_use(role, tool):
            raise JiraPermissionError(f"El rol {role} no puede usar {tool} en Jira (solo el PO escribe)")
        result = (self.transport or self._http)(method, path, body)
        if self.audit:
            self.audit(role, tool, {"method": method, "path": path})
        return result

    # ------------------------------------------------------------------ acciones
    def get_issue(self, role: str, key: str) -> dict[str, Any]:
        return self._send(role, "jira_read", "GET", f"/issue/{key}", None)

    def comment(self, role: str, key: str, text: str, *, item: str | None = None) -> dict[str, Any]:
        body = {"body": _adf(f"{text}\n\n{signature(role, item)}")}
        return self._send(role, "jira_comment", "POST", f"/issue/{key}/comment", body)

    def transition(self, role: str, key: str, transition_id: str) -> dict[str, Any]:
        return self._send(
            role,
            "jira_transition",
            "POST",
            f"/issue/{key}/transitions",
            {"transition": {"id": transition_id}},
        )

    def create_issue(
        self, role: str, summary: str, description: str, *, issue_type: str = "Tarea", item: str | None = None
    ) -> dict[str, Any]:
        fields = {
            "project": {"key": self.project},
            "summary": summary,
            "issuetype": {"name": issue_type},
            "description": _adf(f"{description}\n\n{signature(role, item)}"),
            "labels": ["ai-factory", f"factory-role-{role}"],
        }
        return self._send(role, "jira_create", "POST", "/issue", {"fields": fields})


def adf_text(node: Any) -> str:
    """Texto plano de un documento ADF de Jira (descripción o comentario)."""
    if isinstance(node, str) or node is None:
        return node or ""
    if isinstance(node, list):
        return "".join(adf_text(n) for n in node)
    if node.get("type") == "text":
        return str(node.get("text", ""))
    inner = adf_text(node.get("content", []))
    block = node.get("type") in ("paragraph", "heading", "listItem", "codeBlock", "blockquote", "rule")
    return f"{inner}\n" if block else inner


def issue_sources(issue: dict[str, Any]) -> dict[str, str]:
    """El ticket como fuente autorizada para el PO: clave, resumen y descripción, literal."""
    fields = issue.get("fields", {})
    key = issue.get("key", "?")
    text = f"{key}: {fields.get('summary', '')}\n\n{adf_text(fields.get('description')).strip()}\n"
    return {f"jira://{key}": text}
