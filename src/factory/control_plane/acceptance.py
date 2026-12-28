"""Aceptación a ciegas del PO: el PO juzga, el código comprueba que su juicio cuadra con la evidencia.

El PO (instancia nueva, sin ver el código) recibe las fuentes, los criterios de aceptación y la
evidencia de la app: resultados de los tests de caja negra del QE, cada uno con su ID. El orquestador:
- exige una revisión por cada criterio y que solo cite evidencia que existe;
- trata como RECHAZO cualquier "accept" sin evidencia superada o con evidencia en rojo (no se fía);
- calcula, sin IA, qué parte de los criterios está verificada en la app.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory.agents.outputs import AcceptanceOutput
from factory.contracts.models import QualityStrategy, RequirementsSpecification, TestResult


def app_evidence(
    spec: RequirementsSpecification,
    strategy: QualityStrategy,
    results: Iterable[TestResult],
    hidden_dir: Path,
) -> list[dict[str, Any]]:
    """Una pieza de evidencia por test del QE: qué criterio prueba, qué esperaba la spec y qué pasó."""
    outcome = {r.test_id: r.outcome for r in results}
    scenarios = spec.scenarios()
    out = []
    for tc in strategy.payload.test_cases:
        sc = scenarios.get(tc.spec_trace.scenario)
        # PATH-2 (0.176.0): una estrategia ya guardada puede traer la ruta con la suite delante (FACT-80)
        where = hidden_dir / "blackbox"
        on_app = (where / tc.path).is_file() or (where / tc.path.removeprefix("blackbox/")).is_file()
        suite = "blackbox" if on_app else "native"
        out.append(
            {
                "id": tc.id,
                "criterio": tc.spec_trace.acceptance_criterion,
                "escenario": sc.model_dump() if sc else tc.spec_trace.scenario,
                "esperado_segun_la_spec": tc.spec_trace.expected_from_spec,
                "resultado": outcome.get(tc.id, "no_ejecutado"),
                "en_la_app": suite == "blackbox",
            }
        )
    return out


@dataclass
class AcceptanceVerdict:
    accepted: bool
    rejected: list[tuple[str, str]] = field(default_factory=list)  # (criterio, lo observado)
    issues: list[str] = field(default_factory=list)  # incoherencias del PO con la evidencia
    app_ratio: float = 0.0


def _ac_id(ref: str) -> str:
    m = re.match(r"\s*(AC-[A-Za-z0-9_-]+?)(?=[\s:.,;)]|$)", ref)
    return m.group(1) if m else ref.strip()


def verify_acceptance(
    spec: RequirementsSpecification,
    evidence: list[dict[str, Any]],
    output: AcceptanceOutput,
    *,
    deferred: frozenset[str] = frozenset(),
    shots: Iterable[str] = (),
) -> AcceptanceVerdict:
    """`deferred`: criterios aplazados al paso a pro (SKIP-2, 0.72.0); el PO no los juzga en dev.
    `shots`: capturas que vio el PO (SHOTS-1, 0.107.0): citarlas es válido, pero no aprueban nada solas."""
    seen = set(shots)
    criteria = {k: v for k, v in spec.acceptance_criteria().items() if k not in deferred}
    by_id = {e["id"]: e for e in evidence}
    # El PO a veces copia el criterio entero («AC-X-1-1: texto…»): cuenta el ID con el que empieza.
    checks = {_ac_id(c.acceptance_criterion): c for c in output.checks}
    v = AcceptanceVerdict(accepted=False)
    for ac_id in criteria:
        check = checks.get(ac_id)
        if check is None:
            v.issues.append(f"{ac_id}: sin revisión del PO")
            v.rejected.append((ac_id, "el PO no lo revisó"))
            continue
        unknown = [e for e in check.evidence_ids if e not in by_id and e not in seen]
        if unknown:
            v.issues.append(f"{ac_id}: cita evidencia que no existe {unknown}")
        cited = [by_id[e] for e in check.evidence_ids if e in by_id]
        if check.verdict == "accept":
            red = [e["id"] for e in cited if e["resultado"] != "passed"]
            if not cited or red:
                v.issues.append(
                    f"{ac_id}: aceptado con evidencia {'en rojo ' + str(red) if red else 'inexistente'}"
                )
                v.rejected.append((ac_id, check.observed))
        else:
            v.rejected.append((ac_id, check.observed))
    v.issues += [
        f"{c}: no es un criterio de la spec" for c in checks if c not in criteria and c not in deferred
    ]
    v.accepted = not v.rejected and output.verdict == "accept"
    if output.verdict == "reject" and not v.rejected:
        v.rejected.append(("global", "el PO rechaza el conjunto"))
    verified = 0
    for ac_id in criteria:
        on_app = [e for e in evidence if e["criterio"] == ac_id and e["en_la_app"]]
        if on_app and all(e["resultado"] == "passed" for e in on_app):
            verified += 1
    v.app_ratio = verified / len(criteria) if criteria else 0.0
    return v
