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
    assert agents == ["PO · 5 %", "QE revisor · 10 %", "Arquitecto · 15 %", "QE (scripts de calidad) · 15 %"]
    assert calls[1][3] == "10/12 17:00 · Análisis · 5 % · lo recibe: PO"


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


def test_jira_setup_recovers_the_todo_state_and_starts_new_stories_there() -> None:
    """Si alguien quita «Por hacer» del flujo, `factory jira preparar` lo recupera y lo vuelve inicial."""
    from factory.integrations import jira_setup

    sent: list[tuple[str, str, object]] = []
    states = [{"id": "10035", "name": "To Do", "statusCategory": "TODO"},
              {"id": "10036", "name": "Done", "statusCategory": "DONE"},
              {"id": "10037", "name": "Análisis", "statusCategory": "IN_PROGRESS"}]  # fmt: skip
    workflow = {
        "workflows": [
            {
                "id": "w",
                "version": {"id": "v"},
                "statuses": [{"statusReference": "10036"}, {"statusReference": "10037"}],
                "transitions": [
                    {"id": "1", "type": "INITIAL", "toStatusReference": "10037"},
                    {"id": "161", "type": "GLOBAL", "toStatusReference": "10036", "actions": []},
                    {"id": "71", "type": "GLOBAL", "toStatusReference": "10037"},
                ],
            }
        ],  # fmt: skip
        "statuses": [
            {"id": "10036", "name": "Done", "statusCategory": "DONE"},
            {"id": "10037", "name": "Análisis", "statusCategory": "IN_PROGRESS"},
        ],  # fmt: skip
    }

    def call(method: str, path: str, body: object) -> object:
        sent.append((method, path, body))
        if path.startswith("/statuses/search"):
            return {"values": states, "isLast": True}
        if path.startswith("/project/"):
            return {"id": "1"}
        if path.startswith("/workflowscheme/project"):
            return {"values": [{"workflowScheme": {"defaultWorkflow": "FACT wf"}}]}
        if path == "/workflows":
            return workflow
        return {}

    jira_setup.ensure_workflow(call, "FACT", {"Análisis": "10037"}, log=lambda _: None)
    update = next(b for m, p, b in sent if p == "/workflows/update")
    wf = update["workflows"][0]  # type: ignore[index]
    assert {"statusReference": "10035"}.items() <= next(
        s for s in wf["statuses"] if s["statusReference"] == "10035"
    ).items()
    initial = next(t for t in wf["transitions"] if t["type"] == "INITIAL")
    assert initial["toStatusReference"] == "10035"
    assert any(t["type"] == "GLOBAL" and t["toStatusReference"] == "10035" for t in wf["transitions"])


def test_completion_percentage_by_phase_and_green_requirements() -> None:
    """0.36.0: 100 % = desplegada; en desarrollo sube con los requisitos en verde y nunca baja."""
    from factory.control_plane.board import BLOCKED, DELIVERY, ORCHESTRATOR, parse_label, tests_pct

    b, calls = _board([0.0])
    b.role("FACT-8", "po")
    b.role("FACT-8", "developer")
    b.progress("FACT-8", tests_pct(3, 6), "3/6 requisitos en verde")
    b.progress("FACT-8", tests_pct(1, 6))  # peor: no baja
    b.role("FACT-8", "architect_help")
    agents = [c[2] for c in calls if c[0] == "agent"]
    assert [parse_label(a)[1] for a in agents] == [5, 30, 55, 55]
    assert parse_label(agents[-1]) == ("Arquitecto (ayuda al Developer)", 55)
    b.move("FACT-8", BLOCKED, ORCHESTRATOR, note="motivo")  # bloqueada: conserva lo hecho
    assert parse_label([c[2] for c in calls if c[0] == "agent"][-1])[1] == 55
    b.move("FACT-8", DELIVERY, ORCHESTRATOR)
    assert parse_label([c[2] for c in calls if c[0] == "agent"][-1])[1] == 100
    b.role("FACT-9", "po")
    b.move("FACT-9", BLOCKED, ORCHESTRATOR)
    b.move("FACT-9", "Por hacer", ORCHESTRATOR)  # reintento con otra versión: se retoma (0.42.7)
    assert parse_label([c[2] for c in calls if c[0] == "agent"][-1])[1] == 5
    b.role("FACT-9", "po")  # el PO analiza desde cero: empieza de nuevo
    assert parse_label([c[2] for c in calls if c[0] == "agent"][-1])[1] == 5


def test_progress_report_shows_completion_blocks_and_total() -> None:
    from factory.cli import progress_lines

    def issue(key: str, status: str, label: str | None, parent: str | None = "FACT-1") -> dict[str, object]:
        fields: dict[str, object] = {"status": {"name": status}, "cf": label}
        if parent:
            fields["parent"] = {"key": parent}
        return {"key": key, "fields": fields}

    issues = [
        issue("FACT-1", "Análisis", None, parent=None),
        issue("FACT-8", "Finalizada", "Orquestador · 100 %"),
        issue("FACT-9", "Bloqueada", "Orquestador · 55 %"),
        issue("FACT-10", "Tareas por hacer", None),
    ]
    lines = progress_lines(issues, "cf", {"FACT-9": "falta e2e/"})  # type: ignore[arg-type]
    assert lines[0].startswith("FACT-8  100 %")
    assert "55 %" in lines[1] and "BLOQUEADA: falta e2e/" in lines[1]
    assert lines[-1] == "FACT-1   51 %  en total (3 subtareas)"


def test_release_fix_shows_on_its_story_without_losing_progress() -> None:
    from factory.control_plane.board import parse_label

    b, calls = _board([0.0])
    b.role("FACT-8-fix2", "developer")
    b.progress("FACT-8-fix2", 40)
    moves = [c for c in calls if c[0] == "move"]
    agents = [c for c in calls if c[0] == "agent"]
    assert moves[-1][1] == "FACT-8" and agents[-1][1] == "FACT-8"
    assert parse_label(agents[-1][2]) == ("Developer · arreglo 2 del paso a producción", 90)


def test_retry_keeps_the_completion_it_already_had() -> None:
    """FACT-9 (0.42.7): al reintentarla con una versión nueva volvía a 0 % aunque se retoma donde iba."""
    from factory.control_plane.board import BLOCKED, TODO, Board

    lines: list[str] = []
    b = Board(transition=lambda *_: True, assign=lambda k, a, line: lines.append(a), recall=lambda _: 90)
    b.move("X-1", TODO, "Orquestador", note="reintento")
    assert lines[-1].endswith("90 %")
    b.move("X-1", BLOCKED, "Orquestador")
    assert b.pct["X-1"] == 90
