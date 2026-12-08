"""Informe de delivery calculado por código (sin IA): velocidad, esfuerzo, calidad y riesgo de fecha.

Fuentes: el registro de eventos de la fábrica (quién hizo qué y cuándo), las métricas del pipeline y la
fecha comprometida del item (Jira). Las alertas salen de reglas, no de opiniones.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from factory.control_plane.rules import Decision

Risk = Literal["ok", "at_risk", "late"]


class DeliveryReport(BaseModel):
    item: str
    status: str
    lead_time_hours: float | None
    developer_attempts: int
    agent_calls: int
    escalations: int
    remediation_cycles: int
    tests_total: int | None
    vulnerabilities_high_critical: int | None
    deadline_risk: Risk | None
    deadline_rule: str | None = None
    deadline_reasons: tuple[str, ...] = ()


def _at(e: Mapping[str, Any]) -> datetime:
    return datetime.fromisoformat(str(e["at"]))


def deadline_risk(
    *, now: datetime, due: datetime, slices_left: int, hours_per_slice: float | None
) -> Decision:
    """Riesgo de no llegar a la fecha: tiempo restante frente a lo que tardan las rebanadas."""
    left_h = (due - now).total_seconds() / 3600
    if left_h < 0 and slices_left > 0:
        return Decision(
            "escalate", "late", "DELIVERY-1", (f"fecha superada con {slices_left} rebanadas pendientes",)
        )
    if slices_left == 0:
        return Decision("allow", "ok", "DELIVERY-2")
    if hours_per_slice is None:
        return Decision("deny", "at_risk", "DELIVERY-3", ("sin histórico para estimar",))
    needed = slices_left * hours_per_slice
    if needed > left_h:
        return Decision("deny", "at_risk", "DELIVERY-4",
                        (f"se necesitan ~{needed:.1f} h y quedan {left_h:.1f} h",))  # fmt: skip
    return Decision("allow", "ok", "DELIVERY-5", (f"margen de {left_h - needed:.1f} h",))


def report(
    item: str,
    events: Sequence[Mapping[str, Any]],
    *,
    pipeline_metrics: Mapping[str, float] | None = None,
    tests_total: int | None = None,
    due: datetime | None = None,
    now: datetime | None = None,
    slices_left: int = 0,
    hours_per_slice: float | None = None,
) -> DeliveryReport:
    kinds = [e["kind"] for e in events]
    merged = [e for e in events if e["kind"] == "merged"]
    lead = None
    if events and merged:
        lead = (_at(merged[-1]) - _at(events[0])).total_seconds() / 3600
    status = "merged" if merged else "escalated" if "escalated" in kinds else "in_progress"
    dev_calls = sum(
        1 for e in events if e["kind"] == "agent_call" and e.get("data", {}).get("role") == "developer"
    )
    risk = None
    if due is not None and now is not None:
        risk = deadline_risk(now=now, due=due, slices_left=slices_left, hours_per_slice=hours_per_slice)
    vulns = (pipeline_metrics or {}).get("vulnerabilities_high_critical")
    return DeliveryReport(
        item=item,
        status=status,
        lead_time_hours=round(lead, 3) if lead is not None else None,
        developer_attempts=dev_calls,
        agent_calls=kinds.count("agent_call"),
        escalations=kinds.count("escalated"),
        remediation_cycles=kinds.count("remediation"),
        tests_total=tests_total,
        vulnerabilities_high_critical=int(vulns) if vulns is not None else None,
        deadline_risk=risk.action if risk else None,
        deadline_rule=risk.rule_id if risk else None,
        deadline_reasons=risk.reasons if risk else (),
    )
