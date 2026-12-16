"""Jira: solo el PO escribe (comentar, mover estado, crear tickets). Todo queda firmado con el rol.

Los agentes no tienen acceso directo a Jira: el PO devuelve en su contrato las acciones que quiere
hacer y el orquestador las ejecuta con esta pasarela tras comprobar el permiso.
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from factory.control_plane.identity import Tool, can_use, identity_for

Transport = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]

# Lo que la fábrica escribe en Jira lleva esta firma; así distingue sus comentarios de los de una persona.
_SIGNATURE = re.compile(r"— Factory [^\n]*\(rol: ")
_BOARD_LINE = re.compile(r"^\s*\d\d/\d\d \d\d:\d\d · ")  # las líneas del tablero (0.26.0) son de la fábrica
TEXT_ATTACHMENT = (".md", ".txt", ".vtt", ".srt", ".csv", ".json")


class JiraPermissionError(PermissionError):
    pass


COMMENT_LIMIT = 8000  # Jira rechaza comentarios de más de ~32 000 caracteres; se deja margen y se lee mejor


def shorten(text: str, limit: int = COMMENT_LIMIT) -> str:
    """Recorta un texto largo para Jira; el detalle completo sigue en el registro (`factory audit`)."""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "… (recortado; el detalle completo está en el registro: factory audit)"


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


RETRY_WAITS_S = (5, 15, 30, 60, 120)  # Jira Cloud da 503/429 a ratos: se reintenta antes de rendirse


def _read(req: urllib.request.Request, timeout: int) -> bytes:
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL de Jira Cloud
        return bytes(resp.read())


def _transient(exc: Exception) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))


def _with_retries(call: Callable[[], bytes], sleep: Callable[[float], None] = time.sleep) -> bytes:
    for wait in (*RETRY_WAITS_S, None):
        try:
            return call()
        except Exception as exc:
            if wait is None or not _transient(exc):
                raise
            sleep(wait)
    raise AssertionError("inalcanzable")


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
        raw = _with_retries(lambda: _read(req, 30))
        return json.loads(raw) if raw else {}

    def _auth(self) -> str:
        return "Basic " + base64.b64encode(f"{self.email}:{self.api_token}".encode()).decode()

    def _raw(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"Authorization": self._auth()})
        return _with_retries(lambda: _read(req, 60))

    def _upload(self, path: str, filename: str, content: bytes) -> dict[str, Any]:
        boundary = uuid.uuid4().hex
        body = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                "Content-Type: text/markdown; charset=utf-8\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        req = urllib.request.Request(
            f"https://{self.site}/rest/api/3{path}",
            method="POST",
            data=body,
            headers={
                "Authorization": self._auth(),
                "X-Atlassian-Token": "no-check",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - URL de Jira Cloud
            raw = resp.read()
        return {"attachments": json.loads(raw) if raw else []}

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
        body = {"body": _adf(f"{shorten(text)}\n\n{signature(role, item)}")}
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
        self,
        role: str,
        summary: str,
        description: str,
        *,
        issue_type: str = "Tarea",
        item: str | None = None,
        labels: tuple[str, ...] = (),
        priority: str | None = None,
        parent: str | None = None,
    ) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "project": {"key": self.project},
            "summary": summary[:250],
            "issuetype": {"name": issue_type},
            "description": _adf(f"{description}\n\n{signature(role, item)}"),
            "labels": ["ai-factory", f"factory-role-{role}", *labels],
        }
        if priority:
            fields["priority"] = {"name": priority}
        if parent:
            fields["parent"] = {"key": parent}
        return self._send(role, "jira_create", "POST", "/issue", {"fields": fields})

    def search(
        self, role: str, jql: str, fields: str = "summary,status,labels,priority,description,created"
    ) -> list[dict[str, Any]]:
        """Tickets que cumplen la consulta, en el orden que pide (hasta 100)."""
        q = urllib.parse.urlencode({"jql": jql, "fields": fields, "maxResults": 100})
        return list(self._send(role, "jira_read", "GET", f"/search/jql?{q}", None).get("issues", []))

    def full_issue(self, role: str, key: str) -> dict[str, Any]:
        """El ticket con sus comentarios y adjuntos (para leer las respuestas de las personas)."""
        q = urllib.parse.urlencode(
            {"fields": "summary,description,comment,attachment,labels,status,priority"}
        )
        return self._send(role, "jira_read", "GET", f"/issue/{key}?{q}", None)

    def move_to(self, role: str, key: str, status: str) -> bool:
        """Mueve el ticket al estado con ese nombre si el flujo lo permite. Devuelve si lo ha movido."""
        options = self._send(role, "jira_read", "GET", f"/issue/{key}/transitions", None)
        for t in options.get("transitions", []):
            if t.get("to", {}).get("name", "").lower() == status.lower():
                self.transition(role, key, str(t["id"]))
                return True
        return False

    # ------------------------------------------------------------------ tablero (0.26.0)
    def setup_call(self, method: str, path: str, body: dict[str, Any] | None) -> Any:
        """Llamada de administración para `factory jira preparar` (estados, flujo y campo)."""
        return (self.transport or self._http)(method, path, body)

    def go_to(self, role: str, key: str, state: str) -> bool:
        """Mueve la historia al estado con una llamada. Las transiciones globales del tablero son las mismas
        para todas las historias: se leen una vez y se recuerdan. «Por hacer» y «Finalizada» se buscan por
        su categoría, porque Jira las muestra traducidas."""
        cache: dict[str, str] = self.__dict__.setdefault("_to_state", {})
        alias = {"por hacer": "@new", "finalizada": "@done"}

        def lookup() -> str | None:
            return cache.get(state.lower()) or cache.get(alias.get(state.lower(), "-"))

        if lookup() is None:  # la lista de una historia no trae el paso a su propio estado: se relee
            options = self._send(role, "jira_read", "GET", f"/issue/{key}/transitions", None)
            for t in options.get("transitions", []):
                to = t.get("to", {})
                cache.setdefault(str(to.get("name", "")).lower(), str(t["id"]))
                cat = to.get("statusCategory", {}).get("key")
                if cat in ("new", "done"):
                    cache.setdefault(f"@{cat}", str(t["id"]))
        tid = lookup()
        if tid is None:
            return False
        try:
            self.transition(role, key, tid)
        except Exception:  # noqa: BLE001 - una transición desde un estado sin ese paso: se vuelve a leer
            self.__dict__["_to_state"] = {}
            return False
        return True

    def set_agent(self, role: str, key: str, field_id: str | None, agent: str, line: str) -> None:
        """Campo «Agente» y una línea corta de comentario, en una sola llamada."""
        body: dict[str, Any] = {"update": {"comment": [{"add": {"body": _adf(line)}}]}}
        if field_id:
            body["fields"] = {field_id: agent}
        self._send(role, "jira_edit", "PUT", f"/issue/{key}", body)

    def field_id(self, name: str) -> str | None:
        found = (self.transport or self._http)("GET", "/field", None)
        items = found if isinstance(found, list) else found.get("fields", [])
        return next((str(f["id"]) for f in items if f.get("custom") and f.get("name") == name), None)

    def labels(self, role: str, key: str, *, add: tuple[str, ...] = (), remove: tuple[str, ...] = ()) -> None:
        ops = [{"add": a} for a in add] + [{"remove": r} for r in remove]
        self._send(role, "jira_edit", "PUT", f"/issue/{key}", {"update": {"labels": ops}})

    def attach(self, role: str, key: str, filename: str, text: str) -> dict[str, Any]:
        if not can_use(role, "jira_edit"):
            raise JiraPermissionError(f"El rol {role} no puede adjuntar en Jira")
        if self.transport is not None:
            return self.transport("POST", f"/issue/{key}/attachments#{filename}", {"text": text})
        return self._upload(f"/issue/{key}/attachments", filename, text.encode("utf-8"))

    def attachment_text(self, role: str, attachment: dict[str, Any]) -> str | None:
        """Texto de un adjunto (solo formatos de texto: las conversiones se hacen al subirlos)."""
        if not str(attachment.get("filename", "")).lower().endswith(TEXT_ATTACHMENT):
            return None
        if not can_use(role, "jira_read"):
            raise JiraPermissionError(f"El rol {role} no puede leer Jira")
        if self.transport is not None:
            return str(self.transport("GET", f"/attachment#{attachment['filename']}", None).get("text", ""))
        return self._raw(str(attachment["content"])).decode("utf-8", errors="replace")


def adf_text(node: Any) -> str:
    """Texto plano de un documento ADF de Jira (descripción o comentario)."""
    if isinstance(node, str) or node is None:
        return node or ""
    if isinstance(node, list):
        return "".join(adf_text(n) for n in node)
    if node.get("type") == "text":
        text = str(node.get("text", ""))
        marks = node.get("marks", [])
        href = next((m.get("attrs", {}).get("href") for m in marks if m.get("type") == "link"), None)
        return f"{text} ({href})" if href and href != text else text
    if node.get("type") in ("inlineCard", "blockCard", "embedCard"):  # 0.46.0: antes se perdían
        return str((node.get("attrs") or {}).get("url", ""))
    inner = adf_text(node.get("content", []))
    block = node.get("type") in ("paragraph", "heading", "listItem", "codeBlock", "blockquote", "rule")
    return f"{inner}\n" if block else inner


DESIGN_GUIDE = "guia-diseno"  # DESIGN-1 (0.91.0): adjunto con la paleta, tipografías y referencias


def is_design_guide(uri: str) -> bool:
    return "/adjunto/" in uri and uri.rsplit("/", 1)[-1].lower().startswith(DESIGN_GUIDE)


def issue_sources(issue: dict[str, Any], jira: JiraGateway | None = None) -> dict[str, str]:
    """El ticket como fuente autorizada para el PO, literal: resumen, descripción, los documentos
    adjuntos y lo que hayan contestado las PERSONAS en los comentarios (lo de la fábrica no cuenta)."""
    fields = issue.get("fields", {})
    key = issue.get("key", "?")
    text = f"{key}: {fields.get('summary', '')}\n\n{adf_text(fields.get('description')).strip()}\n"
    sources = {f"jira://{key}": text}
    for a in fields.get("attachment") or []:
        body = jira.attachment_text("po", a) if jira else None
        if body and body.strip():
            sources[f"jira://{key}/adjunto/{a['filename']}"] = body
    human = [
        adf_text(c.get("body")).strip()
        for c in (fields.get("comment") or {}).get("comments", [])
        if not _SIGNATURE.search(adf_text(c.get("body"))) and not _BOARD_LINE.match(adf_text(c.get("body")))
    ]
    if any(human):
        sources[f"jira://{key}/respuestas"] = "\n\n---\n\n".join(h for h in human if h) + "\n"
    return sources
