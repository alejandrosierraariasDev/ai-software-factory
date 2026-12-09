"""Desempate de la spec sin persona (regla SPEC-5): quitar lo que no tiene fuente.

Tras la última ronda, si el QE solo objeta elementos sin respaldo en la fuente, el orquestador los
quita de la spec y la aprueba. Quitar un escenario deja su criterio; un criterio sin escenarios se
quita; un requisito sin criterios se quita. Las rebanadas pierden los criterios quitados y desaparecen
si se quedan vacías.
"""

from __future__ import annotations

from factory.contracts.models import RequirementsSpecificationPayload


def strip_unsupported(
    spec: RequirementsSpecificationPayload, refs: set[str]
) -> tuple[RequirementsSpecificationPayload, list[str]]:
    """Devuelve la spec sin esos elementos y la lista de IDs quitados (en orden)."""
    removed: list[str] = []
    requirements = []
    for req in spec.requirements:
        if req.id in refs:
            removed.append(req.id)
            for ac in req.acceptance_criteria:  # lo que cuelga de él también se va
                removed += [ac.id, *(sc.id for sc in ac.scenarios)]
            continue
        criteria = []
        for ac in req.acceptance_criteria:
            if ac.id in refs:
                removed += [ac.id, *(sc.id for sc in ac.scenarios)]
                continue
            scenarios = [sc for sc in ac.scenarios if sc.id not in refs]
            removed += [sc.id for sc in ac.scenarios if sc.id in refs]
            if scenarios:
                criteria.append(ac.model_copy(update={"scenarios": scenarios}))
            else:
                removed.append(ac.id)
        if criteria:
            requirements.append(req.model_copy(update={"acceptance_criteria": criteria}))
        else:
            removed.append(req.id)
    invariants = [inv for inv in spec.invariants if inv.id not in refs]
    removed += [inv.id for inv in spec.invariants if inv.id in refs]
    kept = {ac.id for r in requirements for ac in r.acceptance_criteria}
    slices = [
        s.model_copy(update={"acceptance_criteria": [a for a in s.acceptance_criteria if a in kept]})
        for s in spec.slices
    ]
    slices = [s for s in slices if s.acceptance_criteria]
    alive = {s.id for s in slices}
    slices = [s.model_copy(update={"depends_on": [d for d in s.depends_on if d in alive]}) for s in slices]
    gone = set(removed)
    assumptions = []
    for a in spec.assumptions:  # un supuesto que solo usaba lo quitado ya no hace falta
        still = [u for u in a.used_in if u not in gone]
        if still or not a.used_in:
            assumptions.append(a.model_copy(update={"used_in": still}))
    trimmed = spec.model_copy(
        update={"requirements": requirements, "invariants": invariants, "slices": slices,
                "assumptions": assumptions}
    )  # fmt: skip
    return trimmed, removed
