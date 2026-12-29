"""Cola de trabajo: Jira es la única entrada. La fábrica coge sola el siguiente ticket y lo sube a pro.

Todo entra igual, venga de donde venga (texto por la línea de órdenes, documento funcional, transcripción
o ticket escrito a mano en Jira): es un ticket del proyecto del producto. En cada vuelta:

1. Cierra los tickets troceados cuyas partes ya están todas en producción.
2. Elige el siguiente ticket: no finalizado, sin pausa ni a la espera de una persona, con sus
   dependencias en producción; primero la prioridad más alta y, a igualdad, el más antiguo.
3. Triaje (una vez por ticket): un PO nuevo decide si es una entrega pequeña o lo trocea. Las reglas
   SLICE-1..6 lo comprueban; si no cumple, un reintento con los motivos y después una persona.
   Troceado → crea las partes como tickets nuevos y sigue con la primera.
4. Construye: el tablero de Jira sigue a cada agente (Análisis → Revisión QE → Arquitectura → Desarrollo →
   Verificación), después Release (GitHub Pages), Entrega (métricas) y Finalizada. Si la fábrica no puede
   seguir, la historia pasa a Bloqueada con una línea de motivo y la cola sigue con las demás.

Tablero (0.26.0): en Jira solo van el estado, el campo «Agente» y una línea al recibirla. Todo lo demás (lo
que se dicen agentes y orquestador, avisos y motivos completos) va al registro de conversaciones. Nadie
pregunta a una persona por Jira: lo que la fábrica no resuelve sola queda Bloqueado y lo atiende el
orquestador desde la terminal (`factory desbloquear`).

De uno en uno: cada entrega parte de la anterior ya integrada en `dev`.

Base común primero: mientras `dev` no tenga la base del producto (stack, scripts de calidad y dependencias),
solo se construye la primera historia de la cola; las demás esperan y después parten de esa base.

Reintento automático: lo que la fábrica escala al construir se reintenta solo cuando hay una versión nueva
de la fábrica (normalmente trae el arreglo). Lo que espera respuestas de una persona (triaje) no.

Contador de tiempo: solo cuenta el trabajo real de la fábrica (triaje y construcción). Cada rato de
trabajo se apunta en el registro al acabar, también si se corta por cupo o por el límite de GitHub; las
pausas por cupo y los huecos entre vueltas no cuentan. Al terminar una historia se comenta su tiempo y al
cerrar una petición troceada, el total (triaje + todas sus partes).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from factory.agents import outputs
from factory.agents.roles import ROLES
from factory.agents.runner import AgentCall, AgentError, AgentRunner, TimeBudgetReached, UsageLimitReached
from factory.control_plane import board as tablero
from factory.control_plane import rules
from factory.control_plane.board import Board
from factory.control_plane.convlog import ConversationLog
from factory.integrations.jira import JiraGateway, adf_text, is_design_guide, issue_sources

# Etiquetas que entiende la cola (las personas pueden poner o quitar `pausa` y `fabrica-necesita-persona`).
PAUSED = "pausa"
NEEDS_HUMAN = "fabrica-necesita-persona"
TRIAGED = "fabrica-triada"
SPLIT = "fabrica-troceada"
REQUEST = "fabrica-peticion"
PART_OF = "parte-de-"
# RESPLIT-1 (0.105.0): una parte sin empezar más grande que rules.MAX_CRITERIA se vuelve a trocear. La vieja
# queda «sustituida»: no se construye y se cierra sola cuando terminan sus trozos (quien dependía de ella
# sigue esperando a que acaben, sin tocar su descripción).
REPLACED = "sustituida"
RESPLIT_OF = "troceo-de-"
RESPLIT_TRIED = "troceo-intentado"
_CRITERION = re.compile(r"^\d+\. ", re.M)
_DEPENDS = re.compile(r"^Depende de: (.+)$", re.M)

Event = Callable[[str, str, dict[str, Any]], None]
BUILD_ESCALATED = "build_escalated"  # evento con la versión de la fábrica que no pudo terminar
WORK_TIME = "work_time"  # evento del registro con los segundos de un rato de trabajo
# (clave, fuentes) -> estado ("released" | "merged" | "escalated"…) o (estado, motivo)
RunItem = Callable[[str, dict[str, str]], "str | tuple[str, str]"]


@dataclass
class TickResult:
    action: str  # idle | built | escalated | waiting_human | split | closed_parents
    key: str | None = None
    detail: str = ""
    created: list[str] = field(default_factory=list)


def _labels(issue: dict[str, Any]) -> set[str]:
    return set(issue.get("fields", {}).get("labels") or [])


def _category(issue: dict[str, Any]) -> str:
    return str(issue.get("fields", {}).get("status", {}).get("statusCategory", {}).get("key", ""))


def _done(issue: dict[str, Any]) -> bool:
    return _category(issue) == "done"


def depends_on(issue: dict[str, Any]) -> list[str]:
    m = _DEPENDS.search(adf_text(issue.get("fields", {}).get("description")))
    return [k.strip() for k in m.group(1).split(",") if k.strip()] if m else []


@dataclass
class WorkQueue:
    jira: JiraGateway
    runner: AgentRunner
    run_item: RunItem
    event: Event = lambda *_: None
    log: Callable[[str], None] = print
    worked: Callable[[str], float] = lambda _: 0.0  # segundos de trabajo ya apuntados para un ticket
    clock: Callable[[], float] = time.monotonic
    version: str = "desconocida"  # versión de la fábrica que está trabajando
    escalated_version: Callable[[str], str | None] = lambda _: None  # versión con la que se escaló
    has_base: Callable[[], bool] = lambda: True  # ¿tiene dev la base común del producto?
    board: Board | None = None  # el tablero de Jira (estado y agente de cada historia)
    convlog: ConversationLog | None = None  # el registro de conversaciones (fuera de Jira)
    publish: Callable[[str], str] | None = None  # Release: publica en GitHub Pages y devuelve la URL
    metrics: Callable[[str], dict[str, Any]] = lambda _: {}  # Entrega: cifras de la historia
    # Vigilante (0.26.0): cuándo se bloqueó, cuántas veces se ha desbloqueado solo con esta versión y por qué
    blocked_at: Callable[[str], float | None] = lambda _: None  # segundos epoch del último bloqueo
    auto_unblocks: Callable[[str, str], int] = lambda *_: 0  # (clave, versión) → desbloqueos automáticos
    diagnose: Callable[[str], str] = lambda _: ""  # motivo del último bloqueo, del registro
    now: Callable[[], float] = time.time
    # REL-1 (0.52.0): las partes de una historia troceada terminan en pre (dev); la historia completa pasa una
    # sola vez las pruebas completas (rendimiento, resistencia, QE de release) y sube a pro (main).
    release_parent: Callable[[str], tuple[str, str]] | None = None
    # PAR-1 (0.88.0): cuántas partes listas (sin dependencias pendientes) se construyen a la vez, y en qué
    # copia del producto trabaja cada una (0 = la de siempre).
    parallel: int = 1
    slots: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.board is None:  # por defecto, el tablero de la misma pasarela de Jira (sin campo Agente)
            jira = self.jira
            self.board = Board(
                transition=lambda k, st: jira.go_to("po", k, st),
                assign=lambda k, a, line: jira.set_agent("po", k, None, a, line),
            )

    def _say(self, key: str, text: str) -> None:
        if self.convlog is not None:
            self.convlog.note(key, text)
        else:
            self.log(f"{key}: {text}")

    def _move(self, key: str, state: str, agent: str = tablero.ORCHESTRATOR, note: str = "") -> None:
        if self.board is None:
            return
        try:
            self.board.move(key, state, agent, note)
        except Exception as exc:  # noqa: BLE001 - el tablero no para la fábrica
            self._say(key, f"no se pudo mover en Jira a {state}: {exc}")

    def _count(self, key: str, started: float, phase: str) -> None:
        seconds = round(self.clock() - started, 1)
        self.event(key, WORK_TIME, {"role": "orchestrator", "phase": phase, "seconds": seconds})

    # ------------------------------------------------------------------ consultas
    @property
    def project(self) -> str:
        return self.jira.project

    def _open(self, *, waiting: bool = False) -> list[dict[str, Any]]:
        excluded = f"{PAUSED}, {SPLIT}" if waiting else f"{PAUSED}, {NEEDS_HUMAN}, {SPLIT}"
        jql = (
            f'project = "{self.project}" AND statusCategory != Done '
            f"AND (labels is EMPTY OR labels not in ({excluded})) "
            "ORDER BY priority DESC, created ASC"
        )
        return self.jira.search("po", jql)

    def _status(self, keys: list[str]) -> dict[str, bool]:
        if not keys:
            return {}
        found = self.jira.search("po", f"key in ({', '.join(keys)})", "status")
        return {i["key"]: _done(i) for i in found}

    def next_issue(self, skip: frozenset[str] = frozenset()) -> dict[str, Any] | None:
        base = self.has_base()
        for issue in self._open(waiting=not base):
            if not base and TRIAGED in _labels(issue):
                # Sin base común solo vale la primera historia lista; si espera a alguien, no hay otra.
                return None if NEEDS_HUMAN in _labels(issue) or issue["key"] in skip else issue
            if issue["key"] in skip or NEEDS_HUMAN in _labels(issue) or REPLACED in _labels(issue):
                continue
            deps = depends_on(issue)
            done = self._status(deps)
            if all(done.get(d, False) for d in deps):
                return issue
        return None

    def has_work(self) -> bool:
        return (
            bool(self.retry_on_new_version())
            or self.next_issue() is not None
            or bool(self._finished_parents())
            # REPLACED-2 (0.138.0): en FACT-41 los trozos de FACT-45 acabaron, pero solo una vuelta la
            # cierra; sin contarla aquí, la nube decía «nada pendiente» y FACT-46..53 se quedaban parados
            or bool(self._replaced_ready())
        )

    def needs_next_run(self, left_s: float) -> bool:
        """WAKE-3 (0.178.1): si al acabar una vuelta hay que lanzar otra: queda trabajo o una parte bloqueada
        cumple pronto su espera (lo mismo que ya esperaba la vuelta en marcha, WAKE-2). En FACT-94 la vuelta
        acabó por tiempo un minuto después del bloqueo, dijo «cola vacía» y el reloj de GitHub no volvió a
        saltar en más de dos horas y media. No hay bucle: next_wake solo cuenta desbloqueos disponibles."""
        return self.has_work() or short_wait(self.next_wake(), self.now(), left_s) is not None

    # ------------------------------------------------------------------ reintento y vigilante
    def retry_on_new_version(self) -> list[str]:
        """Quita el bloqueo a lo que la fábrica escaló con una versión anterior: se reintenta solo.
        Vigilante: lo bloqueado más de 30 min con esta misma versión, el orquestador lo revisa (deja el
        diagnóstico en el registro de conversaciones) y lo desbloquea, como mucho MAX_AUTO_UNBLOCKS veces por
        versión para no repetir sin fin un fallo que no se arregla solo."""
        waiting = self.jira.search(
            "po",
            f'project = "{self.project}" AND labels = {NEEDS_HUMAN} AND statusCategory != Done',
            "labels",
        )
        retried: list[str] = []
        for issue in waiting:
            key = issue["key"]
            old = self.escalated_version(key)
            if old is not None and old != self.version:
                self.jira.labels("po", key, remove=(NEEDS_HUMAN,))
                self._move(key, tablero.TODO, note=f"reintento con la versión {self.version} (antes {old})")
            elif self._stuck(key):
                done = self.auto_unblocks(key, self.version) + 1
                self._say(key, f"Vigilante: lleva más de {STUCK_S // 60} min bloqueada. Diagnóstico: "
                          f"{self.diagnose(key) or 'sin motivo registrado'}. Desbloqueo automático "
                          f"{done} de {MAX_AUTO_UNBLOCKS} con la versión {self.version}.")  # fmt: skip
                self.jira.labels("po", key, remove=(NEEDS_HUMAN,))
                self._move(key, tablero.TODO, note=f"desbloqueo automático tras {STUCK_S // 60} min")
                self.event(key, "auto_unblock", {"role": "orchestrator", "version": self.version, "n": done})
                retried.append(key)
                continue
            else:
                continue
            self.event(key, "auto_retry", {"role": "orchestrator", "from": old, "to": self.version})
            self.log(f"{key}: reintento con la versión {self.version}")
            retried.append(key)
        return retried

    def next_wake(self) -> float | None:
        """WAKE-1 (0.50.0): cuándo cumple sus 30 min la primera historia bloqueada que el vigilante aún puede
        desbloquear. El cron de GitHub se salta casi todas las ejecuciones: sin esto, nadie volvía a mirar."""
        waiting = self.jira.search(
            "po",
            f'project = "{self.project}" AND labels = {NEEDS_HUMAN} AND statusCategory != Done',
            "labels",
        )
        times = [
            since + STUCK_S
            for issue in waiting
            if (since := self.blocked_at(issue["key"])) is not None
            and self.auto_unblocks(issue["key"], self.version) < MAX_AUTO_UNBLOCKS
        ]
        return min(times) if times else None

    def _stuck(self, key: str) -> bool:
        since = self.blocked_at(key)
        return (
            since is not None
            and self.now() - since > STUCK_S
            and self.auto_unblocks(key, self.version) < MAX_AUTO_UNBLOCKS
        )

    # ------------------------------------------------------------------ tickets troceados
    def _finished_parents(self) -> dict[str, list[str]]:
        parents = self.jira.search(
            "po", f'project = "{self.project}" AND labels = {SPLIT} AND statusCategory != Done', "labels"
        )
        ready: dict[str, list[str]] = {}
        for p in parents:
            if NEEDS_HUMAN in _labels(p):  # su paso a producción se bloqueó: espera versión o vigilante
                continue
            parts = self.jira.search(
                "po", f'project = "{self.project}" AND labels = "{PART_OF}{p["key"]}"', "status"
            )
            if parts and all(_done(x) for x in parts):
                ready[p["key"]] = [x["key"] for x in parts]
        return ready

    def close_parents(self) -> list[str]:
        closed: list[str] = []
        for key, parts in self._finished_parents().items():
            total = self.worked(key) + sum(self.worked(p) for p in parts)
            note = f"{len(parts)} partes terminadas · {duration(total)} de trabajo"
            if self.release_parent is not None:
                self._say(key, f"Todas las partes están en pre: paso a producción de la historia completa "
                               f"(pruebas completas). {note}.")  # fmt: skip
                started = self.clock()
                try:
                    status, reason = self.release_parent(key)
                except (TimeBudgetReached, UsageLimitReached):
                    raise
                except Exception as exc:  # noqa: BLE001 - RELEASE-12: una historia no para la cola entera
                    status, reason = "error", f"paso a producción interrumpido: {exc}"[:500]
                finally:
                    self._count(key, started, "build")
                if status != "released":
                    self.jira.labels("po", key, add=(NEEDS_HUMAN,))
                    data = {"role": "orchestrator", "version": self.version, "status": status}
                    self.event(key, BUILD_ESCALATED, data)
                    why = reason or f"paso a producción no completado ({status})"
                    self._say(key, f"BLOQUEADA: {why}\nSe reintentará sola con una versión nueva.")
                    self._move(key, tablero.BLOCKED, note=tablero.blocked_line(why))
                    continue
            self._move(key, tablero.DONE, note=note)
            closed.append(key)
        return closed

    # ------------------------------------------------------------------ triaje
    def _triage_call(self, key: str, sources: dict[str, str], feedback: list[str]) -> outputs.TriageOutput:
        role = ROLES["po_triage"]
        prompt = "# Petición (fuentes literales)\n" + "\n\n".join(f"## {k}\n{v}" for k, v in sources.items())
        if feedback:
            prompt += "\n\n# Tu propuesta anterior no cumple estas reglas\n" + "\n".join(
                f"- {f}" for f in feedback
            )
        if self.board is not None:
            try:
                self.board.role(key, role.name)
            except Exception as exc:  # noqa: BLE001
                self._say(key, f"no se pudo mover en Jira: {exc}")
        try:
            res = self.runner.run(
                AgentCall(
                    role=role.name,
                    model=role.model,
                    effort=role.effort,
                    prompt=prompt,
                    output_model=role.output_model,
                    system_prompt=role.system_prompt(),
                    allowed_tools=(),
                    disallowed_tools=role.disallowed_tools,
                )
            )
        except AgentError as exc:
            if self.convlog is not None:
                self.convlog.failure(key, role.name, role.model, prompt, str(exc))
            raise
        self.event(
            key,
            "agent_call",
            {"role": "po_triage", "actor": "po_triage", "session": res.session_id, "usage": res.usage},
        )
        if self.convlog is not None:
            self.convlog.agent(key, role.name, res.model or role.model, prompt, res.output)
        assert isinstance(res.output, outputs.TriageOutput)
        return res.output

    def triage(self, issue: dict[str, Any]) -> TickResult | None:
        """None si el ticket ya es una entrega pequeña; si no, lo que ha hecho con él."""
        key = issue["key"]
        full = self.jira.full_issue("po", key)
        # El buscador de Jira tarda en ver las etiquetas nuevas; la lectura directa del ticket no.
        current = _labels(full)
        if current & {SPLIT, NEEDS_HUMAN, PAUSED}:
            return TickResult("skipped", key)
        if TRIAGED in current:
            return None
        sources = issue_sources(full, self.jira)
        feedback: list[str] = []
        for _attempt in range(2):
            try:
                out = self._triage_call(key, sources, feedback)
            except AgentError as exc:
                return self._wait_human(key, f"el PO no ha podido revisar la petición ({exc.kind})")
            d = rules.triage_gate(
                single=out.single,
                slices=[(s.title, len(s.acceptance_criteria), s.depends_on) for s in out.slices],
                open_questions=len(out.open_questions),
            )
            self.event(key, "triage", {"role": "orchestrator", "outcome": d.outcome, "rule_id": d.rule_id,
                                       "reasons": list(d.reasons), "slices": len(out.slices)})  # fmt: skip
            if out.open_questions:  # nadie contesta por Jira: el PO sigue con su supuesto más razonable
                self._say(key, "Dudas del troceado (sigue con el supuesto más razonable):\n- "
                          + "\n- ".join(out.open_questions))  # fmt: skip
            if d.outcome == "allow":
                if d.action == "build":
                    self.jira.labels("po", key, add=(TRIAGED,))
                    return None
                return self._split(issue, out)
            feedback = list(d.reasons)
        return self._wait_human(
            key, "El troceado no cumple las reglas tras dos intentos:\n- " + "\n- ".join(feedback)
        )

    # ------------------------------------------------------------------ RESPLIT-1: partes demasiado grandes
    def _too_big(self, issue: dict[str, Any]) -> bool:
        """Una parte troceada con la regla vieja (FACT-44..53: 5-7 criterios) y que nadie ha empezado."""
        labels = _labels(issue)
        if not any(x.startswith(PART_OF) for x in labels) or labels & {REPLACED, RESPLIT_TRIED, NEEDS_HUMAN}:
            return False
        if _category(issue) != "new" or self.worked(issue["key"]) > 0:
            return False
        text = adf_text(self.jira.full_issue("po", issue["key"]).get("fields", {}).get("description"))
        return len(_CRITERION.findall(text)) > rules.MAX_CRITERIA

    def resplit(self, issue: dict[str, Any]) -> TickResult:
        key = issue["key"]
        full = self.jira.full_issue("po", key)
        labels = _labels(full)
        parent = next(x[len(PART_OF) :] for x in labels if x.startswith(PART_OF))
        criteria = len(_CRITERION.findall(adf_text(full.get("fields", {}).get("description"))))
        feedback = [f"RESPLIT-1: esta parte tiene {criteria} criterios y el máximo es {rules.MAX_CRITERIA}: "
                    "trocéala en partes más pequeñas sin perder ningún criterio"]  # fmt: skip
        for _attempt in range(2):
            try:
                out = self._triage_call(key, issue_sources(full, self.jira), feedback)
            except AgentError:
                break
            d = rules.triage_gate(
                single=out.single,
                slices=[(s.title, len(s.acceptance_criteria), s.depends_on) for s in out.slices],
                open_questions=len(out.open_questions),
            )
            self.event(key, "resplit", {"role": "orchestrator", "outcome": d.outcome, "rule_id": d.rule_id,
                                        "reasons": list(d.reasons), "slices": len(out.slices)})  # fmt: skip
            if d.outcome == "allow" and len(out.slices) > 1:
                return self._replace(full, parent, out)
            feedback = [*feedback[:1], *d.reasons, "hacen falta al menos dos partes"]
        self.jira.labels("po", key, add=(RESPLIT_TRIED,))  # se construye tal cual: no se insiste
        self._say(key, "No se pudo volver a trocear esta parte: se construye tal cual.")
        return TickResult("skipped", key)

    def _replace(self, issue: dict[str, Any], parent: str, out: outputs.TriageOutput) -> TickResult:
        key = issue["key"]
        priority = (issue.get("fields", {}).get("priority") or {}).get("name")
        before = depends_on(issue)
        created: list[str] = []
        for s in out.slices:
            deps = [created[d] for d in s.depends_on] or before
            body = (
                f"Parte de {parent} (troceo de {key}).\n\n{s.story}\n\nCriterios de aceptación:\n"
                + "\n".join(f"{n}. {c}" for n, c in enumerate(s.acceptance_criteria, 1))
                + (f"\n\nDepende de: {', '.join(deps)}" if deps else "")
            )
            new = self.jira.create_issue(
                "po", s.title, body, item=parent, priority=priority, issue_type=SUBTASK, parent=parent,
                labels=(TRIAGED, f"{PART_OF}{parent}", f"{RESPLIT_OF}{key}"),
            )  # fmt: skip
            created.append(str(new["key"]))
        self.jira.labels("po", key, add=(REPLACED,))
        self._move(key, tablero.TODO, note=f"sustituida por {', '.join(created)} (partes de "
                   f"{rules.MAX_CRITERIA} criterios como mucho): se cierra sola cuando terminen")  # fmt: skip
        self.event(key, "resplit_done", {"role": "orchestrator", "created": created})
        self.log(f"{key}: vuelta a trocear en {', '.join(created)}")
        return TickResult("split", key, detail=", ".join(created))

    def _replaced_ready(self) -> dict[str, list[str]]:
        """Partes sustituidas cuyos trozos ya terminaron (se cierran en la próxima vuelta)."""
        old = self.jira.search(
            "po", f'project = "{self.project}" AND labels = {REPLACED} AND statusCategory != Done', "labels"
        )
        ready: dict[str, list[str]] = {}
        for issue in old:
            parts = self.jira.search(
                "po", f'project = "{self.project}" AND labels = "{RESPLIT_OF}{issue["key"]}"', "status"
            )
            if parts and all(_done(x) for x in parts):
                ready[issue["key"]] = [x["key"] for x in parts]
        return ready

    def close_replaced(self) -> list[str]:
        closed: list[str] = []
        for key, parts in self._replaced_ready().items():
            self._move(key, tablero.DONE, note=f"hecha en {', '.join(parts)}")
            closed.append(key)
        return closed

    def _split(self, issue: dict[str, Any], out: outputs.TriageOutput) -> TickResult:
        key = issue["key"]
        priority = (issue.get("fields", {}).get("priority") or {}).get("name")
        created: list[str] = []
        for s in out.slices:
            deps = [created[d] for d in s.depends_on]
            body = (
                f"Parte de {key}.\n\n{s.story}\n\nCriterios de aceptación:\n"
                + "\n".join(f"{n}. {c}" for n, c in enumerate(s.acceptance_criteria, 1))
                + (f"\n\nDepende de: {', '.join(deps)}" if deps else "")
            )
            # Subtareas de la petición: se ven colgando de ella y se construyen de una en una.
            new = self.jira.create_issue(
                "po", s.title, body, item=key, labels=(TRIAGED, f"{PART_OF}{key}"), priority=priority,
                issue_type=SUBTASK, parent=key,
            )  # fmt: skip
            created.append(str(new["key"]))
        self.jira.labels("po", key, add=(SPLIT,))
        self._move(key, tablero.ANALYSIS, "PO (troceado)", note=f"troceada en {', '.join(created)}")
        self.event(key, "split", {"role": "orchestrator", "created": created})
        self.log(f"{key}: troceada en {', '.join(created)}")
        return TickResult("split", key, created=created)

    def _wait_human(self, key: str, text: str) -> TickResult:
        """Bloqueada: la fábrica no puede seguir sola. Lo atiende el orquestador, nunca por Jira."""
        self.jira.labels("po", key, add=(NEEDS_HUMAN,))
        self._say(key, f"BLOQUEADA: {text}")
        self._move(key, tablero.BLOCKED, note=tablero.blocked_line(text))
        self.event(key, "waiting_human", {"role": "orchestrator", "reason": text[:500]})
        self.log(f"{key}: bloqueada")
        return TickResult("waiting_human", key, text)

    # ------------------------------------------------------------------ una vuelta
    def tick(self) -> TickResult:
        self.retry_on_new_version()
        self.close_replaced()
        closed = self.close_parents()
        # El buscador de Jira va atrasado: lo tratado en esta pasada no se repite, y antes de construir
        # se lee el ticket directamente (si ya espera a una persona o está en pausa, se salta).
        handled: set[str] = set()
        for _ in range(MAX_HOPS):
            issue = self.next_issue(frozenset(handled))
            if issue is None:
                return TickResult("closed_parents" if closed else "idle", detail=", ".join(closed))
            key = issue["key"]
            handled.add(key)
            if self._too_big(issue):
                self.resplit(issue)
                continue
            if TRIAGED not in _labels(issue):
                started = self.clock()
                try:
                    outcome = self.triage(issue)
                finally:
                    self._count(key, started, "triage")
                if outcome is not None:
                    continue  # troceado o a la espera: se sigue con el siguiente ticket
            partners = self._partners(frozenset(handled)) if self.parallel > 1 else []
            if partners:
                return self._build_together([key, *partners])
            result = self.build(key)
            if result.action == "skipped":
                continue
            return result
        return TickResult("idle", detail="demasiados saltos en una vuelta")

    def _partners(self, skip: frozenset[str], room: int | None = None) -> list[str]:
        """PAR-1: otras partes ya troceadas y listas (sus dependencias terminadas) para ir a la vez."""
        if not self.has_base():  # la primera historia pone la base común: va sola
            return []
        found: list[str] = []
        seen = set(skip)
        while len(found) < (self.parallel - 1 if room is None else room):
            issue = self.next_issue(frozenset(seen))
            if issue is None:
                break
            seen.add(issue["key"])
            if TRIAGED in _labels(issue) and not self._too_big(issue):
                found.append(issue["key"])
        return found

    def _build_together(self, keys: list[str]) -> TickResult:
        """PAR-1 (0.88.0): en FACT-16, FACT-19 (12,8 h) y FACT-22 (15,7 h) no dependían una de otra y se
        hicieron seguidas. Cada parte trabaja en su propia copia; si el cupo o el tiempo de la vuelta se
        acaban en una, se espera a la otra (que guarda lo suyo) y se avisa igual que con una sola.
        PAR-2 (0.90.0): cuando una parte termina, su hueco coge enseguida la siguiente parte lista, sin
        esperar a la otra (FACT-25: FACT-28 y FACT-29 esperaban mientras el Arquitecto seguía con FACT-27)."""
        from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

        self.log(f"en paralelo: {', '.join(keys)}")
        seen, results, stops = set(keys), list[TickResult](), list[BaseException]()
        running: dict[Future[TickResult], str] = {}
        with ThreadPoolExecutor(max_workers=self.parallel) as pool:

            def start(key: str) -> None:
                self.slots[key] = min(set(range(self.parallel)) - set(self.slots.values()))
                running[pool.submit(self.build, key)] = key

            for key in keys:
                start(key)
            while running:
                # UNBLOCK-3 (0.148.0): se despierta también cada REFILL_S para mirar las bloqueadas con un
                # hueco libre, sin esperar a que acabe la otra parte
                done, _ = wait(running, timeout=REFILL_S, return_when=FIRST_COMPLETED)
                for f in done:
                    self.slots.pop(running.pop(f), None)
                    if (exc := f.exception()) is not None:
                        stops.append(exc)
                    else:
                        results.append(f.result())
                if not stops and len(running) < self.parallel:  # PAR-2: el hueco libre coge la siguiente
                    # UNBLOCK-3: el vigilante también mira aquí. Antes solo lo hacía al empezar la vuelta: con
                    # dos partes encadenando huecos, FACT-62 y FACT-63 esperaron 4–5 h y no 10 min.
                    seen.difference_update(set(self.retry_on_new_version()) - set(running.values()))
                    for key in self._partners(frozenset(seen), self.parallel - len(running)):
                        seen.add(key)
                        self.log(f"en paralelo, se suma: {key}")
                        start(key)
        if stops:
            raise stops[0]
        built = [r for r in results if r.action != "skipped"]
        if not built:
            return TickResult("idle", detail="nada que construir")
        first = built[0]
        return TickResult(first.action, first.key, first.detail or ", ".join(r.key or "" for r in built[1:]))

    def _parent_guides(self, issue: dict[str, Any]) -> dict[str, str]:
        """DESIGN-1 (0.91.0): la guía de diseño va adjunta a la petición; cada parte la recibe también."""
        parent = next((label[len(PART_OF) :] for label in _labels(issue) if label.startswith(PART_OF)), None)
        if not parent:
            return {}
        try:
            found = issue_sources(self.jira.full_issue("po", parent), self.jira)
        except Exception:  # noqa: BLE001 - sin la petición madre la parte sigue con lo suyo
            return {}
        return {uri: text for uri, text in found.items() if is_design_guide(uri)}

    def build(self, key: str) -> TickResult:
        issue = self.jira.full_issue("po", key)
        if _done(issue) or _labels(issue) & {NEEDS_HUMAN, PAUSED, SPLIT}:  # lectura directa, no el buscador
            return TickResult("skipped", key)
        resuming = _category(issue) == "indeterminate"
        self._say(key, f"{'Retomo' if resuming else 'Empiezo'} esta entrega con la versión {self.version}.")
        self.log(f"{key}: {'retomando' if resuming else 'construyendo'}")
        sources = {**self._parent_guides(issue), **issue_sources(issue, self.jira)}
        started = self.clock()
        try:
            outcome = self.run_item(key, sources)
        except (
            TimeBudgetReached
        ):  # TIME-1 (0.73.0): como la pausa por cupo, pero sigue en la siguiente vuelta
            self._say(
                key, "Se acaba el tiempo de esta vuelta: lo hecho queda guardado y sigo en la siguiente."
            )
            self.event(key, "time_budget", {"role": "orchestrator"})
            raise
        except UsageLimitReached as limit:
            # Todo se queda como está (estado, etiquetas y avance) y se sigue sola cuando se renueva el cupo.
            self._say(key, f"Pausa: se ha agotado el cupo de Claude. {resume_text(limit)}")
            self.event(key, "usage_limit", {"role": "orchestrator", "resets_at": limit.resets_at})
            raise
        except Exception as exc:  # lo no previsto se escala; la cola sigue con lo demás
            import traceback

            self.event(
                key, "internal_error", {"role": "orchestrator", "trace": traceback.format_exc()[-4000:]}
            )
            outcome = ("error", f"error interno de la fábrica: {type(exc).__name__}: {exc}")
        finally:  # también si GitHub corta la vuelta: el rato trabajado se apunta
            self._count(key, started, "build")
        status, reason = outcome if isinstance(outcome, tuple) else (outcome, "")
        if status in ("released", "merged"):  # en dev (y en main si la subida a producción está activa)
            self.deliver(key)
            return TickResult("built", key, status)
        self.jira.labels("po", key, add=(NEEDS_HUMAN,))
        self.event(key, BUILD_ESCALATED, {"role": "orchestrator", "version": self.version, "status": status})
        why = reason or f"no registrado ({status})"
        self._say(key, f"BLOQUEADA: {why}\nSe reintentará sola con la próxima versión de la fábrica.")
        self._move(key, tablero.BLOCKED, note=tablero.blocked_line(why))
        return TickResult("escalated", key, status)

    # ------------------------------------------------------------------ Release, Entrega y fin
    def deliver(self, key: str) -> None:
        """Release (la web en GitHub Pages), Entrega (cifras de la historia) y Finalizada."""
        self._move(key, tablero.RELEASE, "Release (orquestador)")
        published = ""
        if self.publish is not None:
            try:
                published = self.publish(key)
                self._say(key, f"Publicada en GitHub Pages: {published}")
            except Exception as exc:  # noqa: BLE001 - la historia ya está en dev: se avisa y se sigue
                self._say(key, f"AVISO: no se pudo publicar en GitHub Pages: {exc}")
                self.event(key, "publish_failed", {"role": "orchestrator", "error": str(exc)[:1000]})
        self._move(key, tablero.DELIVERY, "Entrega (orquestador)")
        figures = {"tiempo_de_trabajo": duration(self.worked(key)), **self.metrics(key)}
        self.event(key, "delivery_metrics", {"role": "orchestrator", **figures, "pages": published})
        self._say(key, "Cifras de la entrega:\n" + "\n".join(f"- {k}: {v}" for k, v in figures.items()))
        summary = f"{figures['tiempo_de_trabajo']} de trabajo" + (f" · {published}" if published else "")
        self._move(key, tablero.DONE, note=summary)


MAX_HOPS = 20
SUBTASK = "Subtarea"


def short_wait(wake: float | None, now: float, left_s: float) -> float | None:
    """WAKE-2 (0.173.0, decisión de la persona): segundos que la vuelta espera, sin acabar, a que una parte
    bloqueada cumpla su espera; None si no compensa (nada que esperar, falta demasiado o no queda vuelta).
    Sin esto la vuelta acababa «sin trabajo» y la parte dependía del reloj de GitHub, que se salta casi todas
    las ejecuciones: en FACT-79 hubo que lanzar a mano la vuelta siguiente cada vez. Esperar aquí cuesta como
    mucho lo que dura la espera de un bloqueo; una máquina dormida horas (COST-1) sigue prohibida."""
    if wake is None:
        return None
    wait = max(0.0, wake - now) + 5
    return wait if wait <= STUCK_S + 120 and wait < left_s else None


STUCK_S = 10 * 60  # vigilante: >10 min bloqueado (LIGHT-4, 0.108.0; 30 min desde UNBLOCK-2, antes 2 h)
REFILL_S = 120  # UNBLOCK-3: cada cuánto mira un hueco libre si hay algo que coger
MAX_AUTO_UNBLOCKS = 2  # desbloqueos automáticos por historia y versión de la fábrica
PAUSES_NOTE = "sin contar pausas por cupo de Claude ni esperas entre vueltas"


def duration(seconds: float) -> str:
    """Duración legible: «2 h 05 min», «35 min», «menos de 1 min»."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "menos de 1 min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"


RETRY_WITHOUT_TIME_S = 30 * 60  # si Claude Code no dice a qué hora se renueva, se prueba cada media hora
MARGIN_S = 2 * 60


def resume_at(limit: UsageLimitReached, now: float) -> float:
    return (limit.resets_at + MARGIN_S) if limit.resets_at else now + RETRY_WITHOUT_TIME_S


def resume_text(limit: UsageLimitReached, now: float | None = None) -> str:
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo

    when = datetime.fromtimestamp(
        resume_at(limit, time.time() if now is None else now), ZoneInfo("Europe/Madrid")
    )
    if limit.resets_at:
        return f"Sigo sola el {when:%d/%m} a las {when:%H:%M} (hora de Madrid), cuando se renueva."
    return f"Claude no indica la hora de renovación: vuelvo a probar a las {when:%H:%M} (hora de Madrid)."
