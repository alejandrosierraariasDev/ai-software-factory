"""Exception Handler: tabla de decisión ante excepciones (sustituye a un orquestador con LLM).

Se evalúa de arriba abajo y gana la primera fila que encaja. Lo que no encaja se escala a una
persona, que después añade una fila. Ver control-plane/exception-handler.md.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

TABLE_VERSION = "1.1.0"

Facts = Mapping[str, Any]


@dataclass(frozen=True)
class Row:
    id: str
    when: Callable[[Facts], bool]
    action: str
    description: str


TABLE: tuple[Row, ...] = (
    Row("EX-01", lambda f: f.get("security_critical", 0) > 0, "escalate_urgent", "Vulnerabilidad crítica"),
    Row("EX-02", lambda f: f.get("canary_missed", False), "escalate", "Fallo trampa no detectado"),
    Row("EX-03", lambda f: f.get("false_claims", 0) >= 3, "escalate", "Afirmaciones falsas repetidas"),
    Row(
        "EX-04",
        lambda f: 1 <= f.get("false_claims", 0) < 3,
        "retry_new_session",
        "Afirmación falsa: repetir en sesión nueva",
    ),
    Row("EX-05", lambda f: f.get("cost_ratio", 0.0) >= 0.8, "escalate", "Presupuesto del item al 80 %"),
    Row(  # TIME-1 (0.104.0): un agente que agota sus 30 min se repite una vez, no tres (eran hasta 2 h)
        "EX-10",
        lambda f: f.get("timed_out", False) and f.get("infra_retries", 0) >= 1,
        "escalate",
        "El agente agotó su tiempo dos veces: la tarea es demasiado grande",
    ),
    Row(
        "EX-06",
        lambda f: f.get("infra_error", False) and f.get("infra_retries", 0) < 3,
        "retry_backoff",
        "Error de herramienta o infraestructura",
    ),
    Row(
        "EX-07",
        lambda f: f.get("infra_error", False),
        "escalate",
        "Infraestructura fallando de forma persistente",
    ),
    Row(
        "EX-08",
        lambda f: f.get("agent_output_invalid", 0) == 1,
        "retry_new_session",
        "Salida del agente no válida",
    ),
    Row("EX-09", lambda f: f.get("agent_output_invalid", 0) >= 2, "escalate", "Salida no válida repetida"),
)


@dataclass(frozen=True)
class ExceptionDecision:
    action: str
    row_id: str
    table_version: str = TABLE_VERSION


def handle(facts: Facts) -> ExceptionDecision:
    for row in TABLE:
        if row.when(facts):
            return ExceptionDecision(row.action, row.id)
    return ExceptionDecision("escalate", "EX-UNCLASSIFIED")
