"""Entrada de peticiones y cola de Jira: la fábrica trabaja sola y pregunta solo si hace falta."""

from __future__ import annotations

import itertools
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest

from factory.agents.outputs import SliceProposal, TriageOutput
from factory.agents.runner import AgentCall, FakeRunner
from factory.control_plane import rules
from factory.control_plane.intake import INLINE_LIMIT, read_document, submit
from factory.control_plane.queue import NEEDS_HUMAN, SPLIT, TRIAGED, WorkQueue, depends_on, duration
from factory.control_plane.registry import Registry
from factory.integrations.jira import JiraGateway, issue_sources

PRIORITY = {"Highest": 0, "High": 1, "Medium": 2, "Low": 3, "Lowest": 4}


class FakeJira:
    """Jira en memoria con el subconjunto de consultas que usa la cola."""

    project = "FACT"

    def __init__(self) -> None:
        self.issues: dict[str, dict[str, Any]] = {}
        self.comments: dict[str, list[str]] = {}
        self.attachments: dict[str, list[tuple[str, str]]] = {}
        self._n = itertools.count(1)

    # ---------------------------------------------------------------- utilidades de test
    def add(
        self, summary: str, text: str = "", *, labels: tuple[str, ...] = (), priority: str = "Medium"
    ) -> str:
        key = f"FACT-{next(self._n)}"
        self.issues[key] = {
            "key": key,
            "fields": {
                "summary": summary,
                "description": text,
                "labels": list(labels),
                "priority": {"name": priority},
                "status": {"name": "Tareas por hacer", "statusCategory": {"key": "new"}},
                "seq": int(key.split("-")[1]),
            },
        }
        return key

    def status(self, key: str) -> str:
        return str(self.issues[key]["fields"]["status"]["name"])

    def labels_of(self, key: str) -> set[str]:
        return set(self.issues[key]["fields"]["labels"])

    # ---------------------------------------------------------------- pasarela
    def search(self, role: str, jql: str, fields: str = "") -> list[dict[str, Any]]:
        items = list(self.issues.values())
        if m := re.search(r"key in \((.*)\)", jql):
            keys = [k.strip() for k in m.group(1).split(",")]
            return [i for i in items if i["key"] in keys]
        if m := re.search(r'labels = "?([\w-]+)"?', jql):
            items = [i for i in items if m.group(1) in i["fields"]["labels"]]
        if "statusCategory != Done" in jql:
            items = [i for i in items if i["fields"]["status"]["statusCategory"]["key"] != "done"]
        if m := re.search(r"labels not in \(([^)]*)\)", jql):
            excluded = {x.strip() for x in m.group(1).split(",")}
            items = [i for i in items if not excluded & set(i["fields"]["labels"])]
        return sorted(items, key=lambda i: (PRIORITY[i["fields"]["priority"]["name"]], i["fields"]["seq"]))

    def full_issue(self, role: str, key: str) -> dict[str, Any]:
        issue = self.issues[key]
        comments = [{"body": c} for c in self.comments.get(key, [])]
        files = [{"filename": n, "content": n} for n, _ in self.attachments.get(key, [])]
        return {
            **issue,
            "fields": {**issue["fields"], "comment": {"comments": comments}, "attachment": files},
        }

    def attachment_text(self, role: str, a: dict[str, Any]) -> str | None:
        return next(t for issue in self.attachments.values() for n, t in issue if n == a["filename"])

    def go_to(self, role: str, key: str, state: str) -> bool:
        name = {"Por hacer": "Tareas por hacer"}.get(state, state)
        cat = {"Finalizada": "done", "Tareas por hacer": "new"}.get(name, "indeterminate")
        self.issues[key]["fields"]["status"] = {"name": name, "statusCategory": {"key": cat}}
        return True

    def set_agent(self, role: str, key: str, field_id: str | None, agent: str, line: str) -> None:
        self.issues[key]["fields"]["agente"] = agent
        self.comments.setdefault(key, []).append(line)

    def move_to(self, role: str, key: str, status: str) -> bool:
        cat = {"Finalizada": "done", "En curso": "indeterminate"}.get(status, "new")
        self.issues[key]["fields"]["status"] = {"name": status, "statusCategory": {"key": cat}}
        return True

    def labels(self, role: str, key: str, *, add: tuple[str, ...] = (), remove: tuple[str, ...] = ()) -> None:
        current = self.issues[key]["fields"]["labels"]
        self.issues[key]["fields"]["labels"] = [x for x in current if x not in remove] + [
            a for a in add if a not in current
        ]

    def comment(self, role: str, key: str, text: str, *, item: str | None = None) -> dict[str, Any]:
        self.comments.setdefault(key, []).append(f"{text}\n\n— Factory PO (rol: {role}, item: {item})")
        return {}

    def create_issue(
        self,
        role: str,
        summary: str,
        description: str,
        *,
        item: str | None = None,
        labels: tuple[str, ...] = (),
        priority: str | None = None,
        issue_type: str = "Tarea",
        parent: str | None = None,
    ) -> dict[str, Any]:
        key = self.add(summary, description, labels=("ai-factory", *labels), priority=priority or "Medium")
        self.issues[key]["fields"]["issuetype"] = issue_type
        self.issues[key]["fields"]["parent"] = parent
        return {"key": key}

    def attach(self, role: str, key: str, filename: str, text: str) -> dict[str, Any]:
        self.attachments.setdefault(key, []).append((filename, text))
        return {}


def _slice(title: str, n: int = 2, deps: list[int] | None = None) -> SliceProposal:
    return SliceProposal(
        title=title,
        story=f"Historia de {title}",
        acceptance_criteria=[f"c{i}" for i in range(n)],
        depends_on=deps or [],
    )


def _queue(
    jira: FakeJira, triage: list[Any], outcomes: dict[str, str] | None = None
) -> tuple[WorkQueue, list[str]]:
    built: list[str] = []

    def run_item(key: str, sources: dict[str, str]) -> str:
        built.append(key)
        return (outcomes or {}).get(key, "released")

    q = WorkQueue(jira, FakeRunner({"po_triage": triage}), run_item, log=lambda _: None)  # type: ignore[arg-type]
    return q, built


# ------------------------------------------------------------------ reglas del troceado


def test_triage_rules() -> None:
    ok = rules.triage_gate(single=False, slices=[("a", 2, []), ("b", 3, [0])], open_questions=0)
    assert ok.outcome == "allow" and ok.action == "split"
    assert rules.triage_gate(single=True, slices=[("a", 1, [])], open_questions=0).action == "build"
    # 0.26.0: las dudas ya no paran nada (sin partes, lo que falla es la forma: SLICE-2)
    assert rules.triage_gate(single=False, slices=[], open_questions=2).rule_id == "SLICE-2"
    assert rules.triage_gate(single=True, slices=[("a", 1, [])], open_questions=3).action == "build"
    bad = rules.triage_gate(single=True, slices=[("a", 0, []), ("a", 9, [1])], open_questions=0)
    assert bad.outcome == "deny" and {r.split(":")[0] for r in bad.reasons} >= {
        "SLICE-3",
        "SLICE-4",
        "SLICE-5",
        "SLICE-6",
    }


# ------------------------------------------------------------------ cola


def test_small_request_is_built_and_finished() -> None:
    jira = FakeJira()
    key = jira.add("Portada con el IPC")
    q, built = _queue(jira, [TriageOutput(single=True, slices=[_slice("Portada")])])
    assert q.tick().action == "built" and built == [key]
    assert jira.status(key) == "Finalizada" and TRIAGED in jira.labels_of(key)
    assert q.tick().action == "idle"


def test_big_request_is_split_and_parts_run_in_order() -> None:
    jira = FakeJira()
    parent = jira.add("Web de datos del INE", "Quiero cuatro cruces…")
    out = TriageOutput(single=False, slices=[_slice("Cruce IPC"), _slice("Cruce paro", deps=[0])])
    q, built = _queue(jira, [out])
    first = q.tick()
    assert first.action == "built" and built == ["FACT-2"]  # trocea y sigue con la primera parte
    assert SPLIT in jira.labels_of(parent) and depends_on(jira.issues["FACT-3"]) == ["FACT-2"]
    assert "Parte de FACT-1" in jira.issues["FACT-3"]["fields"]["description"]
    q.tick()
    assert built == ["FACT-2", "FACT-3"]
    assert q.tick().action == "closed_parents" and jira.status(parent) == "Finalizada"


class LaggingSearchJira(FakeJira):
    """Como Jira real: el buscador no ve enseguida las etiquetas recién puestas; la lectura directa sí."""

    def __init__(self) -> None:
        super().__init__()
        self.unindexed: dict[str, list[str]] = {}

    def labels(self, role: str, key: str, *, add: tuple[str, ...] = (), remove: tuple[str, ...] = ()) -> None:
        before = list(self.issues[key]["fields"]["labels"])
        super().labels(role, key, add=add, remove=remove)
        self.unindexed[key] = self.issues[key]["fields"]["labels"]
        self.issues[key]["fields"]["labels"] = before

    def full_issue(self, role: str, key: str) -> dict[str, Any]:
        issue = super().full_issue(role, key)
        if key in self.unindexed:
            issue["fields"]["labels"] = self.unindexed[key]
        return issue


def test_split_happens_once_even_if_jira_search_lags() -> None:
    jira = LaggingSearchJira()
    jira.add("Web de datos del INE", "Quiero cuatro cruces…")
    out = TriageOutput(single=False, slices=[_slice("Cruce IPC"), _slice("Cruce paro", deps=[0])])
    q, built = _queue(jira, [out, out])
    assert q.tick().action == "built" and built == ["FACT-2"]
    assert sorted(jira.issues) == ["FACT-1", "FACT-2", "FACT-3"]  # sin partes repetidas
    assert sum("troceada en" in c for c in jira.comments["FACT-1"]) == 1
    assert jira.issues["FACT-2"]["fields"]["parent"] == "FACT-1"  # las partes son subtareas de la petición
    assert jira.issues["FACT-2"]["fields"]["issuetype"] == "Subtarea"
    # Siguiente vuelta con el buscador aún atrasado: tampoco se vuelve a trocear.
    q.tick()
    assert sorted(jira.issues) == ["FACT-1", "FACT-2", "FACT-3"]


def test_part_waits_for_its_dependency() -> None:
    jira = FakeJira()
    jira.add("A", labels=(TRIAGED,))
    jira.add("B", "Depende de: FACT-1", labels=(TRIAGED,), priority="Highest")
    q, built = _queue(jira, [], outcomes={"FACT-1": "escalated"})
    assert q.tick().key == "FACT-1"  # B tiene más prioridad, pero depende de A
    assert NEEDS_HUMAN in jira.labels_of("FACT-1") and q.tick().action == "idle"


def test_priority_then_age_and_pause() -> None:
    jira = FakeJira()
    jira.add("viejo", labels=(TRIAGED,))
    jira.add("pausado", labels=(TRIAGED, "pausa"), priority="Highest")
    jira.add("urgente", labels=(TRIAGED,), priority="High")
    q, built = _queue(jira, [])
    q.tick()
    q.tick()
    assert built == ["FACT-3", "FACT-1"]


def test_open_questions_never_wait_for_a_person_and_board_lines_are_not_answers() -> None:
    """0.26.0: nadie contesta por Jira. Las dudas quedan como supuestos y la historia sigue; las líneas del
    tablero no cuentan como respuestas de una persona, pero lo que escriba una persona sí."""
    jira = FakeJira()
    key = jira.add("Algo ambiguo")
    jira.comments[key] = ["10/12 16:47 · Análisis · lo recibe: PO", "Para el público general"]
    seen: list[str] = []

    def triage(call: AgentCall) -> TriageOutput:
        seen.append(call.prompt)
        return TriageOutput(single=True, slices=[_slice("Ya claro")], open_questions=["¿Para quién es?"])

    q, built = _queue(jira, [triage])
    assert q.tick().action == "built" and built == [key]
    assert NEEDS_HUMAN not in jira.labels_of(key)
    assert "Para el público general" in seen[0] and "lo recibe" not in seen[0]


def test_bad_slicing_retries_with_reasons_then_asks() -> None:
    jira = FakeJira()
    key = jira.add("Grande")
    bad = TriageOutput(single=False, slices=[_slice("x", 20)])
    prompts: list[str] = []

    def bad_again(call: AgentCall) -> TriageOutput:
        prompts.append(call.prompt)
        return bad

    q, _ = _queue(jira, [bad, bad_again])
    q.tick()
    assert "SLICE-5" in prompts[0] and NEEDS_HUMAN in jira.labels_of(key)


# ------------------------------------------------------------------ entrada


def test_request_from_text_and_long_transcript(tmp_path: Path) -> None:
    jira = FakeJira()
    short = submit(jira, text="Quiero una web con datos del INE\ncon estética editorial")  # type: ignore[arg-type]
    assert jira.issues[short]["fields"]["summary"] == "Quiero una web con datos del INE"
    transcript = tmp_path / "reunion.vtt"
    transcript.write_text("WEBVTT\n\n" + "hablamos de datos " * (INLINE_LIMIT // 10))
    key = submit(jira, documents=[transcript], title="Reunión de arranque")  # type: ignore[arg-type]
    assert jira.attachments[key][0][0] == "reunion.md"
    sources = issue_sources(jira.full_issue("po", key), jira)  # type: ignore[arg-type]
    assert any("adjunto/reunion.md" in k for k in sources)


def test_word_document_is_read(tmp_path: Path) -> None:
    doc = tmp_path / "funcional.docx"
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>Hola</w:t></w:r>'
            "<w:r><w:t> INE</w:t></w:r></w:p><w:p><w:r><w:t>Segundo</w:t></w:r></w:p></w:body></w:document>",
        )
    assert read_document(doc) == "Hola INE\nSegundo\n"


def test_factory_comments_are_not_sources() -> None:
    issue = {
        "key": "FACT-1",
        "fields": {
            "summary": "s",
            "description": "d",
            "comment": {
                "comments": [
                    {"body": "Empiezo\n\n— Factory PO (rol: po, item: FACT-1)"},
                    {"body": "Respuesta de Alex"},
                ]
            },
        },
    }
    sources = issue_sources(issue)
    assert sources["jira://FACT-1/respuestas"] == "Respuesta de Alex\n"


def test_gateway_permissions_and_queries() -> None:
    calls: list[tuple[str, str]] = []

    def transport(method: str, path: str, body: dict[str, Any] | None) -> dict[str, Any]:
        calls.append((method, path))
        if path.endswith("/transitions") and method == "GET":
            return {"transitions": [{"id": "31", "to": {"name": "Finalizada"}}]}
        return {}

    j = JiraGateway("s", "e", "t", "FACT", transport=transport)
    assert j.move_to("po", "FACT-1", "finalizada")
    assert ("POST", "/issue/FACT-1/transitions") in calls
    j.labels("po", "FACT-1", add=("x",))
    from factory.integrations.jira import JiraPermissionError

    with pytest.raises(JiraPermissionError):
        j.labels("developer", "FACT-1", add=("x",))


# ------------------------------------------------------------------ nube


@pytest.mark.skipif(shutil.which("openssl") is None, reason="sin openssl")
def test_state_is_encrypted_and_restored(tmp_path: Path) -> None:
    from factory import cloud

    home = tmp_path / "home"
    home.mkdir()
    (home / "products.json").write_text('{"ine": 1}')
    (home / "factory.db").write_bytes(b"sqlite")
    (home / "products").mkdir()  # las copias de productos no viajan
    blob = cloud.encrypt(cloud.pack(home), "clave")
    assert b"products.json" not in blob
    out = tmp_path / "out"
    assert sorted(cloud.unpack(cloud.decrypt(blob, "clave"), out)) == ["factory.db", "products.json"]
    assert (out / "products.json").read_text() == '{"ine": 1}'
    for n in range(300):  # 0.78.0: antes fallaba 1 de cada 256 veces (relleno válido por azar)
        with pytest.raises(cloud.CloudError):
            cloud.decrypt(blob, f"otra-{n}")


def test_cloud_agents_use_the_token_without_putting_it_in_the_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from factory.agents.roles import ROLES
    from factory.agents.runner import DockerClaudeRunner

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "secreto-123")
    cmd = DockerClaudeRunner().docker_command(
        AgentCall(role="po", model="m", prompt="p", output_model=ROLES["po"].output_model)
    )
    assert "CLAUDE_CODE_OAUTH_TOKEN" in cmd and not any("secreto-123" in c for c in cmd)
    assert not any(".credentials.json" in c for c in cmd)


# ------------------------------------------------------------------ contador de tiempo


def test_duration_is_readable() -> None:
    assert duration(20) == "menos de 1 min"
    assert duration(35 * 60) == "35 min"
    assert duration(2 * 3600 + 5 * 60 + 59) == "2 h 05 min"


def test_only_real_work_counts_even_across_a_quota_pause() -> None:
    from factory.agents.runner import UsageLimitReached

    jira = FakeJira()
    reg = Registry()
    now = [0.0]
    parent = jira.add("Web de datos del INE")
    out = TriageOutput(single=False, slices=[_slice("Cruce IPC"), _slice("Cruce paro", deps=[0])])
    calls: list[str] = []

    def run_item(key: str, sources: dict[str, str]) -> str:
        calls.append(key)
        now[0] += {1: 1800, 2: 600, 3: 900}[len(calls)]  # 30 min, cupo agotado; luego 10 y 15 min
        if len(calls) == 1:
            raise UsageLimitReached("You've hit your session limit", None)
        return "released"

    q = WorkQueue(
        jira, FakeRunner({"po_triage": [out]}), run_item, log=lambda _: None,  # type: ignore[arg-type]
        event=lambda item, kind, data: reg.log_event(item, kind, data),
        worked=reg.worked_seconds, clock=lambda: now[0],
    )  # fmt: skip
    with pytest.raises(UsageLimitReached):
        q.tick()  # troceado (0 s) y 30 min en FACT-2 hasta que se acaba el cupo
    now[0] += 5 * 3600  # la pausa por cupo no cuenta
    q.tick()  # FACT-2 termina: 10 min más
    assert "Finalizada" in jira.comments["FACT-2"][-1] and "40 min de trabajo" in jira.comments["FACT-2"][-1]
    q.tick()  # FACT-3: 15 min
    assert "15 min de trabajo" in jira.comments["FACT-3"][-1]
    assert q.tick().action == "closed_parents"
    assert "2 partes terminadas · 55 min de trabajo" in jira.comments[parent][-1]
    assert jira.status(parent) == "Finalizada"


def test_time_is_counted_when_github_cuts_the_run() -> None:
    jira = FakeJira()
    reg = Registry()
    now = [0.0]
    key = jira.add("Portada", labels=(TRIAGED,))

    def run_item(k: str, sources: dict[str, str]) -> str:
        now[0] += 3600
        raise KeyboardInterrupt  # GitHub corta la vuelta

    q = WorkQueue(
        jira, FakeRunner({}), run_item, log=lambda _: None,  # type: ignore[arg-type]
        event=lambda item, kind, data: reg.log_event(item, kind, data),
        worked=reg.worked_seconds, clock=lambda: now[0],
    )  # fmt: skip
    with pytest.raises(KeyboardInterrupt):
        q.tick()
    assert reg.worked_seconds(key) == 3600


def test_escalated_ticket_is_not_retaken_while_jira_search_lags() -> None:
    jira = LaggingSearchJira()
    key = jira.add("Portada", labels=(TRIAGED,))
    q, built = _queue(jira, [], outcomes={key: "escalated"})
    assert q.tick().action == "escalated"
    assert q.tick().action == "idle" and built == [key]  # el buscador aún no ve la etiqueta; no se repite


def test_blocked_story_gets_one_short_line_and_the_full_reason_goes_to_the_log(tmp_path: Path) -> None:
    from factory.control_plane.convlog import ConversationLog

    jira = FakeJira()
    key = jira.add("Portada", labels=(TRIAGED,))
    long_reason = "HARNESS-2: " + "falta qa/phases/x.sh; " * 3000
    q, _ = _queue(jira, [])
    q.convlog = ConversationLog(tmp_path, echo=lambda _: None)
    q.run_item = lambda k, s: ("escalated", long_reason)
    assert q.tick().action == "escalated"
    last = jira.comments[key][-1]
    assert jira.status(key) == "Bloqueada" and "HARNESS-2: falta qa/phases/x.sh" in last
    assert len(last) < 400  # en Jira, una línea
    assert long_reason.strip() in q.convlog.read(key)  # el motivo completo, en el registro


def test_escalation_without_reason_says_so() -> None:
    jira = FakeJira()
    key = jira.add("Portada", labels=(TRIAGED,))
    q, _ = _queue(jira, [], outcomes={key: "escalated"})
    q.tick()
    assert "Bloqueada" in jira.comments[key][-1] and "no registrado (escalated)" in jira.comments[key][-1]


def test_unexpected_error_escalates_that_item_and_the_queue_goes_on() -> None:
    jira = FakeJira()
    first = jira.add("Portada", labels=(TRIAGED,))
    second = jira.add("Fuente", labels=(TRIAGED,))
    built: list[str] = []

    def run_item(key: str, sources: dict[str, str]) -> str:
        built.append(key)
        if key == first:
            raise IsADirectoryError("Is a directory: .scratch/demo")
        return "released"

    q, _ = _queue(jira, [])
    q.run_item = run_item
    assert q.tick().action == "escalated"
    assert "error interno de la fábrica: IsADirectoryError" in jira.comments[first][-1]
    assert NEEDS_HUMAN in jira.issues[first]["fields"]["labels"]
    assert q.tick().action == "built" and built == [first, second]


def test_jira_transient_errors_are_retried() -> None:
    import urllib.error

    from factory.integrations.jira import _with_retries

    calls: list[int] = []
    waits: list[float] = []

    def flaky() -> bytes:
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.HTTPError("https://x", 503, "Service Unavailable", None, None)  # type: ignore[arg-type]
        return b"{}"

    assert _with_retries(flaky, sleep=waits.append) == b"{}" and waits == [5, 15]

    def denied() -> bytes:
        raise urllib.error.HTTPError("https://x", 403, "Forbidden", None, None)  # type: ignore[arg-type]

    with pytest.raises(urllib.error.HTTPError):
        _with_retries(denied, sleep=waits.append)  # lo que no es pasajero no se reintenta


def test_without_common_base_only_the_first_story_is_built() -> None:
    jira = FakeJira()
    first = jira.add("Base de la web", labels=(TRIAGED,))
    second = jira.add("Fuente", labels=(TRIAGED,))
    q, built = _queue(jira, [], outcomes={first: "escalated"})
    base = {"ready": False}
    q.has_base = lambda: base["ready"]
    assert q.tick().action == "escalated"
    assert q.tick().action == "idle" and built == [first]  # las demás esperan a la base
    assert not q.has_work()
    jira.labels("po", first, remove=(NEEDS_HUMAN,))
    q.run_item = lambda k, s: (built.append(k), "released")[1]  # type: ignore[func-returns-value]
    assert q.tick().action == "built"
    base["ready"] = True  # la base ya está en dev
    assert q.tick().action == "built" and built == [first, first, second]


def test_escalated_story_is_retried_alone_with_a_new_factory_version() -> None:
    jira = FakeJira()
    key = jira.add("Portada", labels=(TRIAGED,))
    events: list[tuple[str, str, dict[str, Any]]] = []
    q, built = _queue(jira, [], outcomes={key: "escalated"})
    q.event = lambda k, kind, data: events.append((k, kind, data))
    q.version = "1.0.0"
    q.escalated_version = lambda k: next(
        (d["version"] for kk, kind, d in reversed(events) if kk == k and kind == "build_escalated"), None
    )
    assert q.tick().action == "escalated"
    assert jira.status(key) == "Bloqueada"
    assert q.tick().action == "idle"  # con la misma versión, no se repite
    q.version = "1.1.0"  # sale una versión nueva de la fábrica
    assert q.has_work()
    q.run_item = lambda k, s: "released"
    assert q.tick().action == "built" and NEEDS_HUMAN not in jira.labels_of(key)
    assert any("reintento con la versión 1.1.0 (antes 1.0.0)" in c for c in jira.comments[key])


def test_watchdog_unblocks_after_ten_minutes_at_most_twice_per_version() -> None:
    """Vigilante: más de 10 min bloqueada (LIGHT-4, 0.108.0) con la misma versión → el orquestador la
    desbloquea (máx. 2 veces).
    UNBLOCK-2 (0.78.0): antes eran 2 h; en FACT-16 cada bloqueo costaba 2 h de espera."""
    from factory.control_plane.queue import MAX_AUTO_UNBLOCKS, STUCK_S

    jira = FakeJira()
    key = jira.add("Portada", labels=(TRIAGED,))
    events: list[tuple[str, str, dict[str, Any]]] = []
    clock = [1_000_000.0]
    blocked: dict[str, float] = {}
    q, built = _queue(jira, [], outcomes={key: "escalated"})

    def event(k: str, kind: str, data: dict[str, Any]) -> None:
        events.append((k, kind, data))
        if kind == "build_escalated":
            blocked[k] = clock[0]

    q.event = event
    q.now = lambda: clock[0]
    q.blocked_at = lambda k: blocked.get(k)
    q.escalated_version = lambda k: q.version if k in blocked else None
    q.auto_unblocks = lambda k, v: sum(1 for kk, kind, d in events if kk == k and kind == "auto_unblock"
                                       and d["version"] == v)  # fmt: skip
    q.diagnose = lambda k: "EX-07: el contenedor terminó con 1"
    assert q.tick().action == "escalated"
    clock[0] += STUCK_S - 60
    assert STUCK_S == 10 * 60
    assert q.tick().action == "idle"  # aún no han pasado 10 min
    for n in range(MAX_AUTO_UNBLOCKS):
        clock[0] += STUCK_S + 60
        assert q.tick().action == "escalated" and len(built) == n + 2  # desbloqueada y reintentada
    clock[0] += STUCK_S + 60
    assert q.tick().action == "idle" and NEEDS_HUMAN in jira.labels_of(key)  # agotados: espera versión
    assert any("desbloqueo automático tras 10 min" in c for c in jira.comments[key])
    assert q.next_wake() is None  # WAKE-1: agotados, no hay a qué hora despertar


def test_the_queue_says_when_a_blocked_story_will_be_reviewed() -> None:
    """0.50.0 (WAKE-1): sin trabajo ahora, la cola dice cuándo cumple sus 30 min la primera bloqueada."""
    from factory.control_plane.queue import STUCK_S

    jira = FakeJira()
    key = jira.add("Portada", labels=(TRIAGED, NEEDS_HUMAN))
    q, _ = _queue(jira, [])
    assert q.next_wake() is None  # sin hora de bloqueo
    q.blocked_at = lambda k: 1_000.0 if k == key else None
    q.auto_unblocks = lambda k, v: 0
    assert q.next_wake() == 1_000.0 + STUCK_S


def test_waiting_for_answers_is_not_retried_with_a_new_version() -> None:
    jira = FakeJira()
    key = jira.add("Petición", labels=(NEEDS_HUMAN,))
    q, _ = _queue(jira, [])
    q.version = "9.9.9"  # sin escalado de construcción registrado: espera respuestas de una persona
    assert q.retry_on_new_version() == [] and NEEDS_HUMAN in jira.labels_of(key)


def test_jira_links_and_cards_keep_their_url() -> None:
    """0.46.0 (FACT-1): el enlace-tarjeta al MCP oficial del INE se perdía y todos inventaron uno."""
    from factory.integrations.jira import adf_text

    doc = {"type": "doc", "content": [{"type": "paragraph", "content": [
        {"type": "text", "text": "el servidor MCP oficial del INE ("},
        {"type": "inlineCard", "attrs": {"url": "https://github.com/es-ine/mcp"}},
        {"type": "text", "text": "), ver "},
        {"type": "text", "text": "la API", "marks": [{"type": "link", "attrs": {"href": "https://www.ine.es/api"}}]},
    ]}]}  # fmt: skip
    text = adf_text(doc)
    assert "(https://github.com/es-ine/mcp)" in text and "la API (https://www.ine.es/api)" in text


def test_the_whole_story_goes_to_production_once_all_parts_are_in_pre() -> None:
    """0.52.0 (REL-1): las partes acaban en pre; las pruebas completas se pasan una vez, con la historia."""
    jira = FakeJira()
    parent = jira.add("Web de datos del INE", "Quiero dos cruces…")
    out = TriageOutput(single=False, slices=[_slice("Cruce IPC"), _slice("Cruce paro", deps=[0])])
    q, _ = _queue(jira, [out])
    released: list[str] = []
    answers = iter([("escalated", "soak en rojo"), ("released", "")])

    def release_parent(key: str) -> tuple[str, str]:
        released.append(key)
        return next(answers)

    q.release_parent = release_parent
    q.tick()
    q.tick()  # las dos partes, en pre
    assert released == [] and jira.status("FACT-2") == "Finalizada"
    q.tick()  # todas en pre: paso a producción de la historia completa, que falla
    assert released == [parent] and NEEDS_HUMAN in jira.labels_of(parent)
    assert jira.status(parent) != "Finalizada"
    q.tick()
    assert released == [parent]  # bloqueada: no se repite en cada vuelta
    jira.labels("po", parent, remove=(NEEDS_HUMAN,))  # versión nueva o vigilante
    assert q.tick().action == "closed_parents" and jira.status(parent) == "Finalizada"
    assert released == [parent, parent]


def test_ready_parts_are_built_at_the_same_time_each_in_its_own_copy() -> None:
    """0.88.0 (PAR-1): en FACT-16, FACT-19 y FACT-22 no dependían una de otra y se hicieron seguidas."""
    import threading

    jira = FakeJira()
    a = jira.add("Sistema de diseño", labels=(TRIAGED,))
    b = jira.add("Retícula", "Depende de: FACT-1", labels=(TRIAGED,), priority="Highest")
    c = jira.add("Gráfico", labels=(TRIAGED,))
    together = threading.Barrier(2, timeout=5)  # si no fueran a la vez, nunca se juntarían
    slots: dict[str, int] = {}
    order: list[str] = []
    q, _ = _queue(jira, [])

    def run_item(key: str, sources: dict[str, str]) -> str:
        slots[key] = q.slots[key]
        if key != b:
            together.wait()
        order.append(key)
        return "released"

    q.run_item, q.parallel = run_item, 2
    result = q.tick()
    assert result.action == "built" and {slots[a], slots[c]} == {0, 1}  # cada una en su copia
    assert order.index(b) > order.index(a)  # B esperó a que terminara A, de la que depende
    assert q.slots == {} and jira.status(a) == jira.status(c) == jira.status(b) == "Finalizada"


def test_when_the_quota_runs_out_in_one_part_the_other_still_finishes() -> None:
    from factory.agents.runner import UsageLimitReached

    jira = FakeJira()
    a = jira.add("Sistema de diseño", labels=(TRIAGED,))
    c = jira.add("Gráfico", labels=(TRIAGED,))
    q, _ = _queue(jira, [])
    finished: list[str] = []

    def run_item(key: str, sources: dict[str, str]) -> str:
        if key == a:
            raise UsageLimitReached("cupo agotado", resets_at=None)
        finished.append(key)
        return "released"

    q.run_item, q.parallel = run_item, 2
    with pytest.raises(UsageLimitReached):
        q.tick()
    assert finished == [c] and jira.status(c) == "Finalizada"


def test_without_common_base_nothing_goes_in_parallel() -> None:
    jira = FakeJira()
    jira.add("Base de la web", labels=(TRIAGED,))
    jira.add("Fuente", labels=(TRIAGED,))
    q, built = _queue(jira, [])
    q.parallel, q.has_base = 2, lambda: False
    assert q.tick().action == "built" and len(built) == 1


def test_each_parallel_slot_has_its_own_copy_of_the_product(tmp_path: Path) -> None:
    from factory.products import ProductStore

    store = ProductStore(tmp_path)
    assert len({store.clone_dir("p"), store.clone_dir("p", 1), store.clone_dir("p", 2)}) == 3
    assert store.clone_dir("p", 0) == tmp_path / "products" / "p"  # la de siempre no cambia


def test_a_free_slot_takes_the_next_ready_part_without_waiting_for_the_other() -> None:
    """0.90.0 (PAR-2): en FACT-25, FACT-28 y FACT-29 esperaron mientras el Arquitecto seguía con FACT-27."""
    import threading

    jira = FakeJira()
    slow = jira.add("Gráfico (lento)", labels=(TRIAGED,), priority="Highest")
    quick = jira.add("Fuente (rápida)", labels=(TRIAGED,), priority="High")
    later = jira.add("Nota del gráfico", labels=(TRIAGED,))
    started_later = threading.Event()
    q, _ = _queue(jira, [])

    def run_item(key: str, sources: dict[str, str]) -> str:
        if key == slow:  # sigue trabajando hasta que la tercera parte haya empezado
            assert started_later.wait(5), "la tercera parte esperó a la lenta"
        if key == later:
            started_later.set()
        return "released"

    q.run_item, q.parallel = run_item, 2
    assert q.tick().action == "built"
    assert all(jira.status(k) == "Finalizada" for k in (slow, quick, later))


def test_each_part_gets_the_design_guide_of_its_request() -> None:
    """0.91.0 (DESIGN-1): la guía va adjunta a la petición; antes las partes no la veían."""
    from factory.control_plane.queue import PART_OF

    jira = FakeJira()
    parent = jira.add("Pulir el diseño", labels=(SPLIT,))
    jira.attach("po", parent, "guia-diseno.md", "Paleta: Aqua Splash 14-4812")
    jira.attach("po", parent, "notas.md", "otra cosa")
    part = jira.add("Paleta", labels=(TRIAGED, f"{PART_OF}{parent}"))
    seen: dict[str, dict[str, str]] = {}
    q, _ = _queue(jira, [])

    def run_item(key: str, sources: dict[str, str]) -> str:
        seen[key] = sources
        return "released"

    q.run_item = run_item
    q.build(part)
    guide = f"jira://{parent}/adjunto/guia-diseno.md"
    assert seen[part][guide] == "Paleta: Aqua Splash 14-4812" and f"jira://{part}" in seen[part]
    assert f"jira://{parent}/adjunto/notas.md" not in seen[part]


def test_a_short_design_guide_still_travels_as_an_attachment(tmp_path: Path) -> None:
    """0.93.0 (DESIGN-2): una guía de 10 KB se copiaba en la descripción y no llegaba a las partes."""
    from factory.integrations.jira import is_design_guide

    jira = FakeJira()
    guide, notes = tmp_path / "guia-diseno.md", tmp_path / "notas.md"
    guide.write_text("Paleta: Aqua Splash 14-4812")
    notes.write_text("una nota corta")
    key = submit(jira, text="Mejorar el diseño", documents=[guide, notes])  # type: ignore[arg-type]
    assert [n for n, _ in jira.attachments[key]] == ["guia-diseno.md"]  # la nota corta va en el texto
    sources = issue_sources(jira.full_issue("po", key), jira)  # type: ignore[arg-type]
    assert [u for u in sources if is_design_guide(u)] == [f"jira://{key}/adjunto/guia-diseno.md"]


def test_an_error_releasing_one_story_does_not_stop_the_queue() -> None:
    """0.94.0 (RELEASE-12): el merge de FACT-25 a main lanzó una excepción y tumbó dos vueltas enteras;
    FACT-30, recién pedida, ni se troceó. Ahora esa historia se bloquea y la cola sigue."""
    jira = FakeJira()
    parent = jira.add("Web de datos del INE", "Quiero dos cruces…")
    out = TriageOutput(single=False, slices=[_slice("Cruce IPC"), _slice("Cruce paro")])
    q, _ = _queue(jira, [out])

    def release_parent(key: str) -> tuple[str, str]:
        raise RuntimeError("GIT-3: CI no está en verde")

    q.release_parent = release_parent
    q.tick()
    q.tick()
    q.tick()  # las dos partes en pre: el paso a producción rompe, pero la vuelta termina
    assert NEEDS_HUMAN in jira.labels_of(parent) and jira.status(parent) != "Finalizada"
    assert "GIT-3" in jira.comments[parent][-1]


def test_an_unstarted_part_bigger_than_the_limit_is_split_again() -> None:
    """0.105.0 (RESPLIT-1, decisión de la persona): FACT-44..53 se trocearon con la regla vieja (5-7
    criterios). Una parte sin empezar que pasa de MAX_CRITERIA se vuelve a trocear; la vieja no se construye
    y se cierra sola cuando acaban sus trozos, y quien dependía de ella sigue esperando hasta entonces."""
    from factory.control_plane.queue import REPLACED

    jira = FakeJira()
    parent = jira.add("Web de datos", labels=(SPLIT,))
    seven = "Criterios de aceptación:\n" + "\n".join(f"{n}. c{n}" for n in range(1, 8))
    big = jira.add("Parte grande", seven, labels=(TRIAGED, f"parte-de-{parent}"))
    after = jira.add(
        "Depende de la grande", f"1. c1\n\nDepende de: {big}", labels=(TRIAGED, f"parte-de-{parent}")
    )
    out = TriageOutput(single=False, slices=[_slice("Trozo A", 4), _slice("Trozo B", 3, deps=[0])])
    q, built = _queue(jira, [out])
    q.tick()
    assert REPLACED in jira.labels_of(big)
    assert built == ["FACT-4"] and depends_on(jira.issues["FACT-5"]) == ["FACT-4"]
    q.tick()
    assert built == ["FACT-4", "FACT-5"] and jira.status(big) != "Finalizada"
    # REPLACED-2 (0.138.0): cerrar la vieja ya es trabajo; si no, la nube dice «nada pendiente» (FACT-45)
    assert q.has_work()
    q.tick()  # acabados sus trozos, la vieja se cierra y lo que dependía de ella ya se construye
    assert jira.status(big) == "Finalizada" and built == ["FACT-4", "FACT-5", after]


def test_a_blocked_part_is_unblocked_while_the_other_keeps_working(monkeypatch: Any) -> None:
    """UNBLOCK-3 (0.148.0): el vigilante solo miraba al empezar la vuelta. Con dos partes encadenando huecos,
    FACT-62 y FACT-63 estuvieron 4–5 h bloqueadas en vez de 10 min. Ahora el hueco libre también lo mira."""
    import threading

    from factory.control_plane import queue as queue_mod

    monkeypatch.setattr(queue_mod, "REFILL_S", 0.05)
    jira = FakeJira()
    slow = jira.add("Gráfico (lento)", labels=(TRIAGED,), priority="Highest")
    flaky = jira.add("Tabla (se bloquea)", labels=(TRIAGED,), priority="High")
    events: list[tuple[str, str, dict[str, Any]]] = []
    clock = [1_000_000.0]
    blocked: dict[str, float] = {}
    retried = threading.Event()
    q, _ = _queue(jira, [])

    def event(k: str, kind: str, data: dict[str, Any]) -> None:
        events.append((k, kind, data))
        if kind == "build_escalated":
            blocked[k] = clock[0]
            clock[0] += queue_mod.STUCK_S + 60  # pasan los 10 min mientras la lenta sigue

    tries: list[str] = []

    def run_item(key: str, sources: dict[str, str]) -> str:
        if key == slow:
            assert retried.wait(5), "la bloqueada esperó a que acabara la otra parte"
            return "released"
        tries.append(key)
        if len(tries) == 1:
            return "escalated"
        retried.set()
        return "released"

    q.event, q.run_item, q.parallel = event, run_item, 2
    q.now = lambda: clock[0]
    q.blocked_at = lambda k: blocked.get(k)
    q.escalated_version = lambda k: q.version if k in blocked else None
    q.auto_unblocks = lambda k, v: sum(1 for kk, kind, d in events if kk == k and kind == "auto_unblock")
    q.diagnose = lambda k: "EX-10"
    q.tick()
    assert (
        tries == [flaky, flaky] and jira.status(flaky) == "Finalizada" and jira.status(slow) == "Finalizada"
    )


def test_a_passing_github_error_is_not_taken_for_no_saved_state(tmp_path: Path) -> None:
    """STATE-1 (0.156.0): el 25-12 un fallo pasajero de GitHub al bajar el estado se tomó por «aún no hay
    estado» y la vuelta arrancó sin productos. Solo un 404 significa que no hay estado; lo demás se
    reintenta y, si sigue, para la vuelta en vez de seguir con el estado vacío."""
    import pytest

    from factory import cloud

    def fails(message: str, times: int):
        calls = []

        def run(cmd, data=None):
            calls.append(cmd)
            if len(calls) <= times:
                raise cloud.CloudError(f"gh api: {message}")
            if cmd[0] != "gh":
                raise cloud.CloudError("descifrado no previsto en esta prueba")
            if len(calls) == times + 1:
                return b"estado cifrado"
            raise cloud.CloudError("gh api: HTTP 404: Not Found")  # no hay más partes

        return run, calls

    run, calls = fails("HTTP 404: Not Found", 9)
    assert cloud.download_state(tmp_path, "k", "o/r", run, pause_s=0) == []
    assert len(calls) == 2  # ni en partes ni entero (el de antes de 0.163.0)
    run, calls = fails("HTTP 502: Bad Gateway", 9)
    with pytest.raises(cloud.CloudError, match="no se pudo bajar el estado"):
        cloud.download_state(tmp_path, "k", "o/r", run, pause_s=0)
    assert len(calls) == cloud.STATE_TRIES
    run, calls = fails("HTTP 502: Bad Gateway", 1)
    with pytest.raises(cloud.CloudError, match="descifrar"):
        cloud.download_state(tmp_path, "k", "o/r", run, pause_s=0)
    assert len(calls) == 4  # falló, bajó al segundo intento, no había más partes y siguió con el descifrado


def test_a_state_too_big_for_one_request_is_saved_in_parts(tmp_path: Path) -> None:
    """STATE-2 (0.163.0): el 26-12 el estado pasó de 42 MB, GitHub lo rechazó entero («input too large») y
    la vuelta perdió su registro. Se sube en partes y se recompone al bajar; un estado guardado entero por
    una versión anterior se sigue leyendo."""
    import base64
    import json
    import os

    from factory import cloud

    files: dict[str, bytes] = {}
    blobs: dict[str, bytes] = {}
    biggest = [0]

    def run(cmd, data=None):
        if cmd[0] != "gh":  # openssl: el cifrado no es lo que se prueba
            return data or b""
        path = cmd[-1] if cmd[-1] != "-" else cmd[-3]
        if path.endswith("/git/blobs"):
            raw = base64.b64decode(json.loads(data)["content"])
            biggest[0] = max(biggest[0], len(raw))
            blobs[f"sha{len(blobs)}"] = raw
            return json.dumps({"sha": f"sha{len(blobs) - 1}"}).encode()
        if path.endswith("/git/trees"):
            files.clear()
            files.update({e["path"]: blobs[e["sha"]] for e in json.loads(data)["tree"]})
            return b'{"sha": "t"}'
        if "/contents/" in path:
            name = path.split("/contents/")[1].split("?")[0]
            if name not in files:
                raise cloud.CloudError("gh api: HTTP 404: Not Found")
            return files[name]
        return b'{"sha": "c"}'

    home = tmp_path / "home"
    home.mkdir()
    (home / "products.json").write_text("{}")
    (home / "factory.db").write_bytes(os.urandom(5000))  # no se comprime: varias partes
    cloud.upload_state(home, "k", "o/r", run, part_bytes=1000)
    assert len(files) > 1 and biggest[0] <= 1000
    back = tmp_path / "back"
    assert sorted(cloud.download_state(back, "k", "o/r", run, pause_s=0)) == ["factory.db", "products.json"]
    assert (back / "factory.db").read_bytes() == (home / "factory.db").read_bytes()
    whole = b"".join(files[k] for k in sorted(files))  # como lo guardaba una versión anterior
    files.clear()
    files[cloud.STATE_FILE] = whole
    old = tmp_path / "old"
    assert sorted(cloud.download_state(old, "k", "o/r", run, pause_s=0)) == ["factory.db", "products.json"]


def test_a_passing_github_error_does_not_lose_the_state_when_saving(tmp_path: Path) -> None:
    """STATE-3 (0.168.0): el 26-12 un «Bad credentials (401)» pasajero al guardar el estado perdió el registro
    de una vuelta. Es el mismo aprendizaje que STATE-1 (bajar), aplicado solo a medias: ahora guardar también
    se reintenta, y solo falla si GitHub sigue sin responder."""
    import json

    import pytest

    from factory import cloud

    def flaky(times: int):
        seen = {"gh": 0, "refs": 0}

        def run(cmd, data=None):
            if cmd[0] != "gh":
                return data or b""
            seen["gh"] += 1
            if seen["gh"] <= times:
                raise cloud.CloudError("gh api: gh: Bad credentials (HTTP 401)")
            seen["refs"] += cmd[-3].endswith("/git/refs/heads/" + cloud.STATE_BRANCH) if cmd[-1] == "-" else 0
            return json.dumps({"sha": "s"}).encode()

        return run, seen

    home = tmp_path / "home"
    home.mkdir()
    (home / "products.json").write_text("{}")
    run, seen = flaky(2)
    cloud.upload_state(home, "k", "o/r", run, pause_s=0)
    assert seen["refs"] == 1  # al tercer intento quedó guardado
    run, seen = flaky(99)
    with pytest.raises(cloud.CloudError, match="no se pudo guardar el estado"):
        cloud.upload_state(home, "k", "o/r", run, pause_s=0)
    assert seen["gh"] == cloud.STATE_TRIES


def test_the_run_waits_for_a_blocked_part_instead_of_ending() -> None:
    """WAKE-2 (0.173.0, decisión de la persona): con una parte bloqueada a la espera de su desbloqueo
    automático, la vuelta acababa «sin trabajo» y la siguiente dependía del reloj de GitHub, que se salta
    casi todas las ejecuciones (en FACT-79 hubo que lanzarla a mano cada vez). La vuelta espera ese rato
    corto y sigue; no espera horas (COST-1) ni más de lo que le queda."""
    from factory.control_plane.queue import STUCK_S, short_wait

    now = 1_000_000.0
    assert short_wait(None, now, 3600) is None  # nada bloqueado que esperar
    assert short_wait(now + 300, now, 3600) == 305
    assert short_wait(now - 50, now, 3600) == 5  # ya cumplió: se retoma enseguida
    assert short_wait(now + STUCK_S + 3600, now, 7200) is None  # horas: eso es del reloj, no de la vuelta
    assert short_wait(now + 300, now, 200) is None  # no cabe en lo que queda de vuelta


def test_a_run_that_ends_counts_the_part_about_to_be_unblocked() -> None:
    """WAKE-3 (0.178.1): FACT-94 se bloqueó un minuto antes de acabar la vuelta; la espera corta (WAKE-2) solo
    se miraba dentro de la vuelta y al acabar se dijo «cola vacía»: más de dos horas y media parada. Todo lo
    que `next_wake` sabe despertar pronto cuenta como trabajo, y la orden de la nube pregunta aquí."""
    import ast
    import inspect

    from factory import cli
    from factory.control_plane.queue import MAX_AUTO_UNBLOCKS

    jira = FakeJira()
    jira.add("Bloqueada", "1. c1", labels=(TRIAGED, NEEDS_HUMAN))
    q, _ = _queue(jira, [])
    q.version, q.escalated_version = "1.0.0", lambda k: "1.0.0"
    clock, used = [1_060.0], [0]
    q.now, q.blocked_at, q.auto_unblocks = lambda: clock[0], lambda k: 1_000.0, lambda k, v: used[0]
    assert not q.has_work() and q.next_wake() is not None  # recién bloqueada: aún no se puede retomar…
    assert q.needs_next_run(7200)  # …pero la vuelta siguiente la espera
    assert not q.needs_next_run(60)  # no cabe en la vuelta
    used[0] = MAX_AUTO_UNBLOCKS
    assert not q.needs_next_run(7200)  # agotados los desbloqueos no se lanza otra: nunca un bucle

    calls = {n.func.attr for n in ast.walk(ast.parse(inspect.getsource(cli.cmd_cola)))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}  # fmt: skip
    assert "needs_next_run" in calls and "has_work" not in calls
