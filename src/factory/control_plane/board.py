"""Tablero de Jira: el estado de cada historia dice qué agente la tiene (0.26.0).

Flujo: Por hacer → Análisis → Revisión QE → Arquitectura → Desarrollo → Verificación → Release → Entrega
→ Finalizada; y Bloqueada cuando la fábrica no puede seguir. Las vueltas atrás (p. ej. Verificación →
Desarrollo) también se ven.

En Jira solo va el estado, el campo «Agente» y una línea al recibir la historia; las conversaciones van
al registro de conversaciones (`factory conversaciones`). Solo el orquestador habla con Jira, por su API,
y con las mínimas llamadas: mover = 1 llamada (transición global) + 1 (agente y línea), y nada si la
historia ya está en ese estado con ese agente.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

TODO = "Por hacer"  # el estado inicial del proyecto (categoría «por hacer»)
ANALYSIS = "Análisis"
REVIEW = "Revisión QE"
ARCHITECTURE = "Arquitectura"
DEVELOPMENT = "Desarrollo"
VERIFICATION = "Verificación"
RELEASE = "Release"
DELIVERY = "Entrega"
DONE = "Finalizada"
BLOCKED = "Bloqueada"

# Estados que crea `factory jira preparar` (nombre, categoría de Jira)
NEW_STATES: tuple[tuple[str, str], ...] = (
    (ANALYSIS, "IN_PROGRESS"),
    (REVIEW, "IN_PROGRESS"),
    (ARCHITECTURE, "IN_PROGRESS"),
    (DEVELOPMENT, "IN_PROGRESS"),
    (VERIFICATION, "IN_PROGRESS"),
    (RELEASE, "IN_PROGRESS"),
    (DELIVERY, "IN_PROGRESS"),
    (BLOCKED, "IN_PROGRESS"),
)
AGENT_FIELD = "Agente"

# Rol del agente → (estado, nombre visible del agente)
ROLE_STATE: dict[str, tuple[str, str]] = {
    "po_triage": (ANALYSIS, "PO (troceado)"),
    "po": (ANALYSIS, "PO"),
    "qe_blind": (REVIEW, "QE revisor"),
    "qe_compare": (REVIEW, "QE revisor"),
    "architect_stack": (ARCHITECTURE, "Arquitecto"),
    "qe_gates": (ARCHITECTURE, "QE (umbrales)"),
    "architect_gates": (ARCHITECTURE, "Arquitecto"),
    "qe_harness": (ARCHITECTURE, "QE (scripts de calidad)"),
    "qe_strategy": (ARCHITECTURE, "QE (pruebas)"),
    "developer": (DEVELOPMENT, "Developer"),
    "qe_verifier": (VERIFICATION, "QE verificador"),
    "po_acceptance": (VERIFICATION, "PO (aceptación)"),
}
ORCHESTRATOR = "Orquestador"


def now_madrid() -> str:
    return datetime.now(ZoneInfo("Europe/Madrid")).strftime("%d/%m %H:%M")


@dataclass
class Board:
    """Mueve historias en Jira recordando dónde está cada una para no repetir llamadas."""

    transition: Callable[[str, str], bool]  # (clave, estado) → ¿se ha movido?
    assign: Callable[[str, str, str], None]  # (clave, agente, línea) → campo Agente + comentario corto
    log: Callable[[str, str], None] = lambda *_: None  # (clave, texto) al registro de conversaciones
    clock: Callable[[], str] = now_madrid
    where: dict[str, tuple[str, str]] = field(default_factory=dict)  # clave → (estado, agente)
    now: Callable[[], float] = time.time
    stuck_after_s: float = 2 * 3600
    since: dict[str, float] = field(default_factory=dict)  # clave → cuándo entró en su estado
    warned: set[str] = field(default_factory=set)

    def move(self, key: str, state: str, agent: str, note: str = "") -> None:
        if self.where.get(key) == (state, agent) and not note:
            return
        previous = self.where.get(key, ("", ""))
        if previous[0] != state:
            self.transition(key, state)
            self.since[key] = self.now()
            self.warned.discard(key)
        line = f"{self.clock()} · {state} · lo recibe: {agent}" + (f" · {note}" if note else "")
        self.assign(key, agent, line)
        self.where[key] = (state, agent)
        self.log(key, f"[tablero] {line}")

    def role(self, key: str, role: str) -> None:
        if role in ROLE_STATE:
            state, agent = ROLE_STATE[role]
            self.move(key, state, agent)
            self.watch(key)

    def watch(self, key: str) -> None:
        """Vigilante: más de 2 h en el mismo estado mientras se trabaja queda avisado (una vez por estado)
        en el registro de conversaciones y en Jira; los límites de intentos de cada paso lo cortan."""
        started = self.since.get(key)
        if started is None or key in self.warned or self.now() - started <= self.stuck_after_s:
            return
        self.warned.add(key)
        state, agent = self.where[key]
        hours = int((self.now() - started) // 3600)
        self.move(key, state, agent, note=f"vigilante: lleva más de {hours} h en {state}")

    def forget(self, key: str) -> None:
        self.where.pop(key, None)


def blocked_line(reason: str, limit: int = 300) -> str:
    one = " ".join(reason.split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


def status_name(issue: dict[str, Any]) -> str:
    return str(issue.get("fields", {}).get("status", {}).get("name", ""))
