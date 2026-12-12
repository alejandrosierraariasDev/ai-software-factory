"""Contrato real grabado de una dependencia MCP (0.46.0).

Sin él, el Developer y el QE se inventaban cada uno un simulador del servicio y nunca coincidían (FACT-10).
La fábrica abre una sesión con el servidor real (Streamable HTTP), guarda sus herramientas y una serie de
llamadas con sus respuestas literales, y lo deja en el producto (qa/dependencies/<nombre>.json). Así el
cliente de la app y los dobles del QE parten de lo mismo: lo que responde el servicio de verdad.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

Post = Callable[[str, dict[str, Any], str | None], tuple[str | None, list[dict[str, Any]]]]
_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def http_post(url: str, body: dict[str, Any], session: str | None) -> tuple[str | None, list[dict[str, Any]]]:
    headers = dict(_HEADERS) | ({"mcp-session-id": session} if session else {})
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:  # noqa: S310 - URL que da la persona
        session = r.headers.get("mcp-session-id") or session
        raw = r.read().decode()
    events = [json.loads(line[5:]) for line in raw.splitlines() if line.startswith("data:")]
    return session, events or ([json.loads(raw)] if raw.strip() else [])


def record(
    url: str,
    calls: list[dict[str, Any]],
    *,
    source: str = "",
    run: str = "",
    post: Post = http_post,
) -> dict[str, Any]:
    """Graba herramientas y llamadas en UNA sesión (el servidor puede exigir el orden de los pasos)."""
    session, _ = post(url, {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "factory-recorder", "version": "1"}}}, None)  # fmt: skip
    post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
    _, listed = post(url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, session)
    recorded = []
    for n, c in enumerate(calls, start=2):
        _, out = post(url, {"jsonrpc": "2.0", "id": n, "method": "tools/call",
                            "params": {"name": c["tool"], "arguments": c["arguments"]}}, session)  # fmt: skip
        response = out[-1] if out else None
        recorded.append({"tool": c["tool"], "arguments": c["arguments"], "response": response})
    return {
        "protocol": "mcp (Streamable HTTP, JSON-RPC 2.0)",
        "source": source,
        "how_to_run": run,
        "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "tools": (listed[-1].get("result") or {}).get("tools", []) if listed else [],
        "calls": recorded,
    }


def digest(contract: dict[str, Any], *, limit: int = 4000) -> dict[str, Any]:
    """Lo que reciben los agentes: herramientas con su esquema y cada llamada con su respuesta (recortada
    solo si es enorme; el fichero completo está en el repo)."""

    def cut(x: Any) -> Any:
        text = json.dumps(x, ensure_ascii=False)
        return x if len(text) <= limit else text[:limit] + " …(recortado; completo en el fichero)"

    return {
        "fuente": contract.get("source"),
        "cómo_se_arranca": contract.get("how_to_run"),
        "protocolo": contract.get("protocol"),
        "herramientas": [
            {"name": t.get("name"), "inputSchema": t.get("inputSchema")} for t in contract.get("tools", [])
        ],
        "llamadas_reales": [
            {"tool": c["tool"], "arguments": c["arguments"], "response": cut(c["response"])}
            for c in contract.get("calls", [])
        ],
    }
