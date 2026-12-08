"""Plan de quality gates de un producto: lo especifica el QE y el Architect solo puede endurecerlo.

Sin IA en las decisiones: los agentes proponen gates (hechos), el código decide qué entra.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from factory.agents import outputs
from factory.agents.roles import ROLES
from factory.agents.runner import AgentCall, AgentRunner
from factory.control_plane.rules import Decision
from factory.quality.gates import Gate, GatePlan, MergeOutcome, below_floor, merge_proposals, plan_change
from factory.quality.presets import Stack, tools_for, uncovered_metrics

Log = Callable[[str, str, Decision | None, dict[str, Any]], None]


def _ask(runner: AgentRunner, role_name: str, prompt: str) -> list[Gate]:
    role = ROLES[role_name]
    res = runner.run(
        AgentCall(
            role=role.name,
            model=role.model,
            effort=role.effort,
            prompt=prompt,
            output_model=role.output_model,
            system_prompt=role.system_prompt(),
            allowed_tools=role.allowed_tools,
            disallowed_tools=role.disallowed_tools,
        )
    )
    assert isinstance(res.output, outputs.GateProposalOutput)
    return list(res.output.gates)


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def _measurable(gates: list[Gate], stacks: list[Stack], ignored: list[str], who: str) -> list[Gate]:
    bad = set(uncovered_metrics(stacks, [g.name for g in gates]))
    ignored += [f"{who}:{n}:no medible con el stack" for n in sorted(bad)]
    return [g for g in gates if g.name not in bad]


def plan_gates(
    runner: AgentRunner,
    base: GatePlan,
    *,
    stacks: list[Stack],
    spec_facts: dict[str, Any],
    design_facts: dict[str, Any] | None = None,
    log: Log | None = None,
) -> tuple[MergeOutcome, Decision]:
    catalog = [t.model_dump() for t in tools_for(stacks)]
    base_gates = [g.model_dump() for g in base.gates]
    qe = _ask(
        runner,
        "qe_gates",
        f"# Suelo y plan vigente\n{_dump(base_gates)}\n\n# Stack\n{_dump(stacks)}\n\n"
        f"# Catálogo de herramientas\n{_dump(catalog)}\n\n"
        f"# Especificación (solo hechos)\n{_dump(spec_facts)}",
    )
    ignored: list[str] = []
    qe = _measurable(qe, stacks, ignored, "qe")
    after_qe = merge_proposals(base, qe, [])
    arch = _ask(
        runner,
        "architect_gates",
        f"# Plan vigente (suelo + QE)\n{_dump([g.model_dump() for g in after_qe.plan.gates])}\n\n"
        f"# Catálogo de herramientas\n{_dump(catalog)}\n\n"
        f"# Diseño (solo hechos)\n{_dump(design_facts or {})}",
    )
    arch = _measurable(arch, stacks, ignored, "architect")
    outcome = merge_proposals(base, qe, arch)
    outcome = outcome.model_copy(update={"ignored": [*ignored, *outcome.ignored]})
    issues = below_floor(outcome.plan)
    decision = (
        Decision("escalate", "escalate", "GATES-1", tuple(issues))
        if issues
        else Decision("allow", "apply_plan", "GATES-2", tuple(outcome.accepted))
    )
    if log:
        log("gate_plan", "orchestrator", decision, {"accepted": outcome.accepted, "ignored": outcome.ignored})
    return outcome, decision


def change_policy(old: GatePlan, new: GatePlan, *, actor: str) -> Decision:
    """Cambios a un plan vigente: endurecer lo aplica el QE solo; relajar o mezclar, una persona."""
    if below_floor(new):
        return Decision("deny", "reject", "GATES-3", tuple(below_floor(new)))
    kind = plan_change(old, new)
    if kind == "unchanged":
        return Decision("allow", "noop", "GATES-4")
    if kind == "stricter" and actor in ("qe_gates", "architect_gates", "human"):
        return Decision("allow", "apply_plan", "GATES-5", (kind,))
    if actor == "human":
        return Decision("allow", "apply_plan", "GATES-6", (kind, "aprobado por una persona"))
    return Decision("escalate", "human_approval", "GATES-7", (f"cambio {kind}: necesita a una persona",))
