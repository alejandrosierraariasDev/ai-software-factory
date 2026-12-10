"""Cola de trabajo: Jira es la única entrada. La fábrica coge sola el siguiente ticket y lo sube a pro.

Todo entra igual, venga de donde venga (texto por la línea de órdenes, documento funcional, transcripción
o ticket escrito a mano en Jira): es un ticket del proyecto del producto. En cada vuelta:

1. Cierra los tickets troceados cuyas partes ya están todas en producción.
2. Elige el siguiente ticket: no finalizado, sin pausa ni a la espera de una persona, con sus
   dependencias en producción; primero la prioridad más alta y, a igualdad, el más antiguo.
3. Triaje (una vez por ticket): un PO nuevo decide si es una entrega pequeña o lo trocea. Las reglas
   SLICE-1..6 lo comprueban; si no cumple, un reintento con los motivos y después una persona.
   Troceado → crea las partes como tickets nuevos y sigue con la primera.
4. Construye: «En curso», flujo completo hasta producción y «Finalizada». Si escala, lo marca como
   a la espera de una persona y la cola sigue con los demás.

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
from factory.agents.runner import AgentCall, AgentError, AgentRunner, UsageLimitReached
from factory.control_plane import rules
from factory.integrations.jira import JiraGateway, adf_text, issue_sources, shorten

# Etiquetas que entiende la cola (las personas pueden poner o quitar `pausa` y `fabrica-necesita-persona`).
PAUSED = "pausa"
NEEDS_HUMAN = "fabrica-necesita-persona"
TRIAGED = "fabrica-triada"
SPLIT = "fabrica-troceada"
REQUEST = "fabrica-peticion"
PART_OF = "parte-de-"
DONE = "Finalizada"
IN_PROGRESS = "En curso"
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


def _done(issue: dict[str, Any]) -> bool:
    return bool(issue.get("fields", {}).get("status", {}).get("statusCategory", {}).get("key") == "done")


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
            if issue["key"] in skip or NEEDS_HUMAN in _labels(issue):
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
        )

    # ------------------------------------------------------------------ reintento con versión nueva
    def retry_on_new_version(self) -> list[str]:
        """Quita la espera a lo que la fábrica escaló con una versión anterior: se reintenta solo."""
        waiting = self.jira.search(
            "po",
            f'project = "{self.project}" AND labels = {NEEDS_HUMAN} AND statusCategory != Done',
            "labels",
        )
        retried: list[str] = []
        for issue in waiting:
            key = issue["key"]
            old = self.escalated_version(key)
            if old is None or old == self.version:
                continue
            self.jira.labels("po", key, remove=(NEEDS_HUMAN,))
            self.jira.comment(
                "po",
                key,
                f"Versión nueva de la fábrica ({old} → {self.version}): reintento esta entrega.",
                item=key,
            )
            self.event(key, "auto_retry", {"role": "orchestrator", "from": old, "to": self.version})
            self.log(f"{key}: reintento con la versión {self.version}")
            retried.append(key)
        return retried

    # ------------------------------------------------------------------ tickets troceados
    def _finished_parents(self) -> dict[str, list[str]]:
        parents = self.jira.search(
            "po", f'project = "{self.project}" AND labels = {SPLIT} AND statusCategory != Done', "labels"
        )
        ready: dict[str, list[str]] = {}
        for p in parents:
            parts = self.jira.search(
                "po", f'project = "{self.project}" AND labels = "{PART_OF}{p["key"]}"', "status"
            )
            if parts and all(_done(x) for x in parts):
                ready[p["key"]] = [x["key"] for x in parts]
        return ready

    def close_parents(self) -> list[str]:
        closed = self._finished_parents()
        for key, parts in closed.items():
            total = self.worked(key) + sum(self.worked(p) for p in parts)
            self.jira.comment(
                "po", key,
                "Todas las partes están en producción. Petición completada.\n"
                f"Tiempo de trabajo de la fábrica: {duration(total)} en total "
                f"(división y {len(parts)} partes; {PAUSES_NOTE}).",
                item=key,
            )  # fmt: skip
            self.jira.move_to("po", key, DONE)
        return list(closed)

    # ------------------------------------------------------------------ triaje
    def _triage_call(self, key: str, sources: dict[str, str], feedback: list[str]) -> outputs.TriageOutput:
        role = ROLES["po_triage"]
        prompt = "# Petición (fuentes literales)\n" + "\n\n".join(f"## {k}\n{v}" for k, v in sources.items())
        if feedback:
            prompt += "\n\n# Tu propuesta anterior no cumple estas reglas\n" + "\n".join(
                f"- {f}" for f in feedback
            )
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
        self.event(key, "agent_call", {"role": "po_triage", "actor": "po_triage", "session": res.session_id})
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
            if d.outcome == "escalate":
                questions = "\n".join(f"- {q}" for q in out.open_questions)
                return self._wait_human(
                    key,
                    "Para poder trocear la petición necesito que me contestes en un comentario:\n"
                    f"{questions}\nCuando respondas, quita la etiqueta {NEEDS_HUMAN} y seguiré.",
                )
            if d.outcome == "allow":
                if d.action == "build":
                    self.jira.labels("po", key, add=(TRIAGED,))
                    return None
                return self._split(issue, out)
            feedback = list(d.reasons)
        return self._wait_human(
            key, "El troceado no cumple las reglas tras dos intentos:\n- " + "\n- ".join(feedback)
        )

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
            new = self.jira.create_issue(
                "po", s.title, body, item=key, labels=(TRIAGED, f"{PART_OF}{key}"), priority=priority
            )
            created.append(str(new["key"]))
        self.jira.labels("po", key, add=(SPLIT,))
        self.jira.comment("po", key, f"Troceada en {len(created)} entregas: {', '.join(created)}.", item=key)
        self.event(key, "split", {"role": "orchestrator", "created": created})
        self.log(f"{key}: troceada en {', '.join(created)}")
        return TickResult("split", key, created=created)

    def _wait_human(self, key: str, text: str) -> TickResult:
        self.jira.labels("po", key, add=(NEEDS_HUMAN,))
        self.jira.comment("po", key, text, item=key)
        self.event(key, "waiting_human", {"role": "orchestrator", "reason": text[:500]})
        self.log(f"{key}: a la espera de una persona")
        return TickResult("waiting_human", key, text)

    # ------------------------------------------------------------------ una vuelta
    def tick(self) -> TickResult:
        self.retry_on_new_version()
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
            if TRIAGED not in _labels(issue):
                started = self.clock()
                try:
                    outcome = self.triage(issue)
                finally:
                    self._count(key, started, "triage")
                if outcome is not None:
                    continue  # troceado o a la espera: se sigue con el siguiente ticket
            result = self.build(key)
            if result.action == "skipped":
                continue
            return result
        return TickResult("idle", detail="demasiados saltos en una vuelta")

    def build(self, key: str) -> TickResult:
        issue = self.jira.full_issue("po", key)
        if _done(issue) or _labels(issue) & {NEEDS_HUMAN, PAUSED, SPLIT}:  # lectura directa, no el buscador
            return TickResult("skipped", key)
        resuming = issue.get("fields", {}).get("status", {}).get("name") == IN_PROGRESS
        if not resuming:
            self.jira.move_to("po", key, IN_PROGRESS)
        text = "Retomo esta entrega donde se quedó." if resuming else "Empiezo a construir esta entrega."
        self.jira.comment("po", key, text, item=key)
        self.log(f"{key}: {'retomando' if resuming else 'construyendo'}")
        sources = issue_sources(issue, self.jira)
        started = self.clock()
        try:
            outcome = self.run_item(key, sources)
        except UsageLimitReached as limit:
            # Todo se queda como está (estado, etiquetas y avance) y se sigue sola cuando se renueva el cupo.
            self.jira.comment(
                "po", key, f"Pausa: se ha agotado el cupo de Claude. {resume_text(limit)}", item=key
            )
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
        spent = f"Tiempo de trabajo de la fábrica: {duration(self.worked(key))} ({PAUSES_NOTE})."
        if status == "released":
            self.jira.comment("po", key, f"Terminada y en producción.\n{spent}", item=key)
            self.jira.move_to("po", key, DONE)
            return TickResult("built", key, status)
        if status == "merged":  # en pre; la subida a producción está desactivada
            return TickResult("built", key, status)
        self.jira.labels("po", key, add=(NEEDS_HUMAN,))
        self.event(key, BUILD_ESCALATED, {"role": "orchestrator", "version": self.version, "status": status})
        self.jira.comment(
            "po", key,
            f"La fábrica no ha podido terminar esta entrega.\n"
            f"Motivo: {shorten(reason, REASON_LIMIT) if reason else 'no registrado (' + status + ')'}\n"
            f"La reintentaré sola con la próxima versión de la fábrica; si quieres que la retome antes, "
            f"quita la etiqueta {NEEDS_HUMAN}.\n{spent}",
            item=key,
        )  # fmt: skip
        return TickResult("escalated", key, status)


MAX_HOPS = 20
REASON_LIMIT = 3000  # el motivo completo queda en el registro (`factory audit`)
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
