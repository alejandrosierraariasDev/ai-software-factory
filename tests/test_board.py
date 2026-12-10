"""Tablero de Jira y registro de conversaciones (0.26.0)."""

from __future__ import annotations

from pathlib import Path

from factory.control_plane.board import Board, blocked_line
from factory.control_plane.convlog import ConversationLog
from factory.integrations.jira import JiraGateway


def _board(now: list[float]) -> tuple[Board, list[tuple[str, ...]]]:
    calls: list[tuple[str, ...]] = []
    b = Board(
        transition=lambda k, st: calls.append(("move", k, st)) or True,  # type: ignore[func-returns-value]
        assign=lambda k, a, line: calls.append(("agent", k, a, line)),  # type: ignore[func-returns-value]
        clock=lambda: "10/12 17:00",
        now=lambda: now[0],
    )
    return b, calls


def test_board_moves_once_per_state_and_once_per_agent() -> None:
    b, calls = _board([0.0])
    b.role("FACT-2", "po")
    b.role("FACT-2", "po")  # mismo estado y agente: ninguna llamada
    b.role("FACT-2", "qe_blind")
    b.role("FACT-2", "qe_compare")  # mismo agente visible: ninguna llamada
    b.role("FACT-2", "architect_stack")
    b.role("FACT-2", "qe_harness")  # mismo estado, otro agente: solo el campo y la línea
    moves = [c for c in calls if c[0] == "move"]
    assert [m[2] for m in moves] == ["Análisis", "Revisión QE", "Arquitectura"]
    agents = [c[2] for c in calls if c[0] == "agent"]
    assert agents == ["PO", "QE revisor", "Arquitecto", "QE (scripts de calidad)"]
    assert calls[1][3] == "10/12 17:00 · Análisis · lo recibe: PO"


def test_board_watchdog_warns_once_after_two_hours_in_the_same_state() -> None:
    now = [0.0]
    b, calls = _board(now)
    b.role("FACT-2", "developer")
    now[0] = 2 * 3600 + 1
    b.role("FACT-2", "developer")
    b.role("FACT-2", "developer")
    warnings = [c for c in calls if c[0] == "agent" and "vigilante" in c[3]]
    assert len(warnings) == 1 and "más de 2 h en Desarrollo" in warnings[0][3]


def test_blocked_line_is_one_short_line() -> None:
    line = blocked_line("motivo\n" + "x " * 500)
    assert "\n" not in line and len(line) == 300 and line.endswith("…")


def test_conversation_log_keeps_prompts_answers_and_failures(tmp_path: Path) -> None:
    echoed: list[str] = []
    log = ConversationLog(tmp_path, echo=echoed.append)
    log.agent("FACT-2", "po", "sonnet", "escribe la spec", {"requirements": ["REQ-1"]})
    log.failure("FACT-2", "developer", "opus", "arregla", "Contenedor terminó con 1: 401")
    log.note("FACT-2", "spec_gate SPEC-10: allow")
    text = log.read("FACT-2")
    assert "--- recibe\nescribe la spec" in text and '"REQ-1"' in text
    assert "--- falla\nContenedor terminó con 1: 401" in text and "orquestador" in text
    assert (tmp_path / "conversaciones" / "FACT-2.log").is_file()
    assert echoed[0].startswith("[FACT-2] po (sonnet): responde")


def test_go_to_uses_one_cached_global_transition_and_set_agent_is_one_call() -> None:
    sent: list[tuple[str, str, object]] = []

    def transport(method: str, path: str, body: object) -> dict[str, object]:
        sent.append((method, path, body))
        if path.endswith("/transitions") and method == "GET":
            return {"transitions": [
                {"id": "81", "to": {"name": "Revisión QE", "statusCategory": {"key": "indeterminate"}}},
                {"id": "151", "to": {"name": "Tareas por hacer", "statusCategory": {"key": "new"}}},
                {"id": "161", "to": {"name": "Finalizada", "statusCategory": {"key": "done"}}},
            ]}  # fmt: skip
        return {}

    j = JiraGateway("x", "e", "t", "FACT", transport=transport)
    assert j.go_to("po", "FACT-2", "Revisión QE") and j.go_to("po", "FACT-3", "Por hacer")
    assert j.go_to("po", "FACT-4", "Finalizada")
    reads = [s for s in sent if s[0] == "GET"]
    posts = [s for s in sent if s[0] == "POST"]
    assert len(reads) == 1 and [p[2] for p in posts] == [
        {"transition": {"id": "81"}}, {"transition": {"id": "151"}}, {"transition": {"id": "161"}}
    ]  # fmt: skip
    j.set_agent(
        "po", "FACT-2", "customfield_1", "Developer", "10/12 17:00 · Desarrollo · lo recibe: Developer"
    )
    method, path, body = sent[-1]
    assert method == "PUT" and path == "/issue/FACT-2" and body["fields"] == {"customfield_1": "Developer"}  # type: ignore[index]
