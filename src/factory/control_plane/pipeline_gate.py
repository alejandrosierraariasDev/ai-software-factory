"""Decisión sobre los resultados del pipeline (gates + trinquetes) y parada de línea. Sin IA."""

from __future__ import annotations

from collections.abc import Mapping

from factory.control_plane.registry import Registry
from factory.control_plane.rules import Decision, ratchet_gate
from factory.quality import ratchet
from factory.quality.gates import GatePlan, GateReport, Stage, evaluate, exemptions_for


def decide(
    registry: Registry,
    *,
    product: str,
    item: str,
    plan: GatePlan,
    stage: Stage,
    metrics: Mapping[str, float],
) -> tuple[Decision, GateReport, list[ratchet.RatchetResult]]:
    report = evaluate(plan, stage, metrics)
    exempt = frozenset({"mutation_score_global"}) if exemptions_for(plan.stacks) else frozenset()
    ratchets = ratchet.check(registry.baseline(product), metrics, exempt=exempt)
    rd = ratchet_gate(ratchets)
    if rd.action == "stop_the_line":
        registry.open_freeze(
            product, rule_id=rd.rule_id, reason="; ".join(rd.reasons), fix_item=f"{item}-perf-fix"
        )
        registry.log_event(
            item,
            "stop_the_line",
            {
                "role": "orchestrator",
                "actor": "orchestrator",
                "action": "congelar dev y avisar al Architect",
                "reasons": list(rd.reasons),
            },
            rd.rule_id,
        )
        registry.log_event(
            item,
            "architect_notified",
            {
                "role": "orchestrator",
                "actor": "orchestrator",
                "action": "arreglar el rendimiento antes de seguir",
                "fix_item": f"{item}-perf-fix",
            },
            rd.rule_id,
        )
        return rd, report, ratchets
    if not report.passed:
        d = Decision("deny", "remediate", "PIPE-1", tuple(f"{r.name}: {r.reason}" for r in report.failures()))
    elif rd.outcome != "allow":
        d = rd
    else:
        d = Decision("allow", "merge", "PIPE-2")
    registry.log_event(
        item,
        "pipeline_gate",
        {
            "role": "orchestrator",
            "actor": "orchestrator",
            "stage": stage,
            "action": d.action,
            "reasons": list(d.reasons),
        },
        d.rule_id,
    )
    return d, report, ratchets


def after_merge(registry: Registry, *, product: str, item: str, metrics: Mapping[str, float]) -> None:
    """Tras un merge aceptado en dev: mejora la referencia y, si era el arreglo, reabre la línea."""
    registry.save_baseline(product, ratchet.updated_baseline(registry.baseline(product), metrics))
    freeze = registry.active_freeze(product)
    if freeze and freeze.get("fix_item") == item:
        registry.close_freeze(product, closed_by=item)
        registry.log_event(
            item,
            "line_resumed",
            {"role": "orchestrator", "actor": "orchestrator", "action": "dev descongelado"},
            "RATCHET-3",
        )
