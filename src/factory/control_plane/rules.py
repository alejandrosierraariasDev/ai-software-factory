"""Reglas del orquestador (Python primero; OPA más adelante).

Todas son funciones puras: (datos) → Decision. Sin red, sin LLM, sin reloj ni azar.
Cada Decision indica qué regla se aplicó, para el *replay test* (POL-028).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from factory.contracts.models import (
    QualityEvidenceReport,
    RequirementsSpecification,
    ReviewReport,
    RootCause,
    TestCase,
)
from factory.control_plane.verifiers.common import VerificationResult, contains_literally
from factory.quality.ratchet import RatchetResult

Outcome = Literal["allow", "deny", "escalate"]
BLOCKING = {"blocker", "critical"}


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    action: str
    rule_id: str
    reasons: tuple[str, ...] = ()


# ------------------------------------------------------------------ spec y diseño
DISPUTE_ID = re.compile(r"(?:BD|REQ|AC|SC|INV)-[A-Za-z0-9-]*[A-Za-z0-9]")


def dispute_id(text: str) -> str:
    """ID del punto en disputa al principio de un texto del QE («BD-11 (parte…): …» → «BD-11»)."""
    m = DISPUTE_ID.match(text.strip())
    return m.group(0) if m else text.strip()


def spec_gate(
    verification: VerificationResult,
    review: ReviewReport | None,
    *,
    round: int,
    max_rounds: int = 3,
    arbitrated: bool = False,
    dismissed: frozenset[str] = frozenset(),
) -> Decision:
    """La spec se aprueba si pasan las comprobaciones Y coincide con la lectura a ciegas del QE.
    `dismissed`: puntos que el Architect descartó en su arbitraje (SPEC-8); ya no bloquean."""
    last = round >= max_rounds
    if not verification.ok:
        reasons = tuple(f"{x.code}:{x.field}" for x in verification.violations)
        # SPEC-9 (desempate): en la última ronda, lo que solo falla por una cita que no está en la fuente
        # se quita (no tiene respaldo) y la spec resultante la revisa el QE.
        if last and all(x.code == "quote_not_found" for x in verification.violations):
            return Decision("allow", "strip_unquoted", "SPEC-9", reasons)
        if last:
            return Decision("escalate", "escalate", "SPEC-1", reasons)
        return Decision("deny", "respecify", "SPEC-1", reasons)
    if review is None:
        return Decision("deny", "review", "SPEC-2", ("sin revisión del QE",))
    c = review.payload.comparison
    findings = [f for f in review.payload.findings if f.severity in BLOCKING]
    if dismissed:  # lo que el Architect descartó deja de contar
        c = c.model_copy(
            update={
                "missing_in_spec": [x for x in c.missing_in_spec if dispute_id(x) not in dismissed],
                "missing_inferred": [x for x in c.missing_inferred if dispute_id(x) not in dismissed],
                "divergent": [d for d in c.divergent if d.requirement_id not in dismissed],
                "unsupported_in_spec": [u for u in c.unsupported_in_spec if not set(u.refs) <= dismissed],
            }
        )
        findings = [
            f for f in findings if not (f.refs and set(f.refs) <= dismissed) and f.id not in dismissed
        ]
    blocking = [f.id for f in findings]
    if c.matches and not blocking:
        return Decision("allow", "strategy", "SPEC-8" if dismissed else "SPEC-3")
    reasons = (
        *(f"falta:{x}" for x in c.missing_in_spec),
        *(f"falta_deducido:{x}" for x in c.missing_inferred),
        *(f"sin_fuente:{'/'.join(u.refs)}: {u.reason}" for u in c.unsupported_in_spec),
        *(f"diverge:{d.requirement_id}: {d.difference}" for d in c.divergent),
        *(f"hallazgo:{x}" for x in blocking),
    )
    # SPEC-5 (desempate): en la última ronda, si solo queda lo que no tiene fuente, se quita y se aprueba.
    unsupported = {r for u in c.unsupported_in_spec for r in u.refs}
    uncovered = [f.id for f in findings if not (f.refs and set(f.refs) <= unsupported)]
    if last and unsupported and not (c.missing_in_spec or c.divergent or uncovered):
        return Decision("allow", "strip_unsupported", "SPEC-5", reasons)
    # SPEC-7 (desempate): en la última ronda, lo que el QE echa en falta sin que la fuente lo pida tal cual
    # (deducción suya o contexto) no bloquea; queda en el registro como hueco aceptado.
    if last and c.missing_inferred and not (c.missing_in_spec or c.divergent or uncovered):
        return Decision("allow", "strategy", "SPEC-7", reasons)
    # SPEC-8 (arbitraje): antes de recurrir a una persona, el Architect decide cada punto en disputa.
    if last and not arbitrated:
        return Decision("deny", "arbitrate", "SPEC-8", reasons)
    if last:
        return Decision("escalate", "escalate", "SPEC-4", reasons)
    return Decision("deny", "respecify", "SPEC-4", reasons)


def dispute_refs(review: ReviewReport) -> list[str]:
    """IDs de los puntos en disputa de una revisión del QE, sin repetir y en orden."""
    c = review.payload.comparison
    refs = [
        *(dispute_id(x) for x in c.missing_in_spec),
        *(dispute_id(x) for x in c.missing_inferred),
        *(d.requirement_id for d in c.divergent),
        *(r for u in c.unsupported_in_spec for r in u.refs),
        *(r for f in review.payload.findings if f.severity in BLOCKING for r in (f.refs or [f.id])),
    ]
    return list(dict.fromkeys(refs))


# ------------------------------------------------------------------ merge
def rules_pass(
    evidence: QualityEvidenceReport, verification: VerificationResult
) -> tuple[bool, tuple[str, ...]]:
    p = evidence.payload
    reasons: list[str] = []
    if not verification.ok:
        reasons += [f"verificador:{x.code}" for x in verification.violations]
    reasons += [
        f"requisito:{r.requirement_id}={r.status}"
        for r in p.requirement_results
        if r.status != "VERIFIED_PASSED"
    ]
    reasons += [f"hallazgo:{f.id}:{f.severity}" for f in p.findings if f.severity in BLOCKING]
    if not p.requirement_results:
        reasons.append("sin requisitos verificados")
    return (not reasons, tuple(reasons))


def merge_gate(
    evidence: QualityEvidenceReport,
    verification: VerificationResult,
    *,
    second_opinion: Literal["PASS", "FAIL", "ESCALATE"] | None = None,
) -> Decision:
    """Merge solo si coinciden el QE y las reglas; si discrepan, un segundo QE; si persiste, persona."""
    p = evidence.payload
    if p.canaries.detected < p.canaries.injected:
        return Decision(
            "escalate", "escalate", "MERGE-1", ("fallo trampa no detectado: el QE no es de fiar aquí",)
        )
    ok, reasons = rules_pass(evidence, verification)
    qe = p.recommendation
    if qe == "ESCALATE":
        return Decision("escalate", "escalate", "MERGE-2", ("el QE pide escalar", *reasons))
    if ok and qe == "PASS":
        return Decision("allow", "merge", "MERGE-3")
    if not ok and qe == "FAIL":
        return Decision("deny", "remediate", "MERGE-4", reasons)
    # discrepancia entre el QE y las reglas
    if second_opinion is None:
        return Decision(
            "deny", "second_verification", "MERGE-5", (f"QE={qe} reglas={'PASS' if ok else 'FAIL'}",)
        )
    rules_verdict = "PASS" if ok else "FAIL"
    if second_opinion == rules_verdict:
        return (
            Decision("allow", "merge", "MERGE-6") if ok else Decision("deny", "remediate", "MERGE-6", reasons)
        )
    return Decision(
        "escalate", "escalate", "MERGE-7", (f"QE1={qe} QE2={second_opinion} reglas={rules_verdict}",)
    )


# ------------------------------------------------------------------ arreglos
MODEL_LADDER: tuple[str, ...] = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2")


def remediation_step(
    *,
    attempt: int,
    max_attempts: int = 2,
    model_tier: int,
    has_design: bool,
    root_causes: frozenset[RootCause],
    repeated_finding: bool,
) -> Decision:
    """Escalera: 2 intentos → modelo más potente → Architect → spec → persona."""
    if "specification" in root_causes:
        return Decision("deny", "back_to_spec", "FIX-1")
    if "design" in root_causes:
        return Decision("deny", "back_to_design", "FIX-2")
    if "test" in root_causes:
        return Decision("deny", "fix_test", "FIX-3")
    if attempt < max_attempts and not repeated_finding:
        return Decision("deny", "remediate", "FIX-4")
    if model_tier + 1 < len(MODEL_LADDER):
        return Decision("deny", "upgrade_model", "FIX-5", (MODEL_LADDER[model_tier + 1],))
    if not has_design:
        return Decision("deny", "activate_architect", "FIX-6")
    return Decision("escalate", "escalate", "FIX-7", ("escalera agotada",))


# ------------------------------------------------------------------ disputas
def resolve_dispute(test: TestCase, spec: RequirementsSpecification) -> Decision:
    """La spec manda: si lo que espera el test sale literalmente de la spec, el código está mal."""
    ac = spec.acceptance_criteria().get(test.spec_trace.acceptance_criterion)
    sc = next((s for s in ac.scenarios if s.id == test.spec_trace.scenario), None) if ac else None
    if sc is None:
        return Decision("deny", "back_to_spec", "DISPUTE-1", ("la spec no tiene el escenario citado",))
    if contains_literally(f"{sc.given} {sc.when} {sc.then}", test.spec_trace.expected_from_spec):
        return Decision("deny", "code_must_change", "DISPUTE-2")
    return Decision("deny", "fix_test", "DISPUTE-3", ("lo esperado por el test no sale de la spec",))


# ------------------------------------------------------------------ release (dev → main)
def release_gate(
    *,
    slices_total: int,
    slices_in_dev: int,
    ci_green_dev: bool,
    main_gates_passed: bool | None,
    release_qe: Literal["PASS", "FAIL", "ESCALATE"] | None,
    open_incidents: int = 0,
) -> Decision:
    """Se sube a producción al completar un item: todas sus rebanadas en dev, CI de dev verde, sin
    incidentes, gates de `main` en verde (incluida la aceptación a ciegas del PO) y QE de release a favor."""
    if slices_total == 0 or slices_in_dev < slices_total:
        return Decision("deny", "wait", "RELEASE-1", (f"rebanadas en dev {slices_in_dev}/{slices_total}",))
    if not ci_green_dev:
        return Decision("deny", "wait", "RELEASE-2", ("CI de dev no está en verde",))
    if open_incidents:
        return Decision("deny", "wait", "RELEASE-3", (f"{open_incidents} incidentes abiertos",))
    if main_gates_passed is None or release_qe is None:
        return Decision(
            "deny", "release_verification", "RELEASE-4", ("faltan las gates de main o el QE de release",)
        )
    if not main_gates_passed:
        return Decision("deny", "remediate", "RELEASE-5", ("gates de main en rojo",))
    if release_qe == "PASS":
        return Decision("allow", "release", "RELEASE-6")
    if release_qe == "FAIL":
        return Decision(
            "deny", "second_verification", "RELEASE-7", ("gates en verde pero el QE de release no",)
        )
    return Decision("escalate", "escalate", "RELEASE-8", ("el QE de release pide escalar",))


# ------------------------------------------------------------------ trinquetes y parada de línea
def ratchet_gate(results: list[RatchetResult]) -> Decision:
    """Mutación y cobertura globales nunca bajan; si el rendimiento empeora > 5 %, se para la línea."""
    perf = [r for r in results if r.stops_the_line]
    if perf:
        return Decision("deny", "stop_the_line", "RATCHET-1", tuple(f"{r.metric}: {r.reason}" for r in perf))
    bad = [r for r in results if not r.passed]
    if bad:
        return Decision("deny", "remediate", "RATCHET-2", tuple(f"{r.metric}: {r.reason}" for r in bad))
    return Decision("allow", "continue", "RATCHET-3")


# ---------------------------------------------------------------------------- triaje de peticiones
MAX_SLICES = 12
MAX_CRITERIA = 8


def triage_gate(
    *,
    single: bool,
    slices: list[tuple[str, int, list[int]]],  # (título, nº de criterios, dependencias)
    open_questions: int,
) -> Decision:
    """SLICE-1..6: el troceado del PO se acepta solo si cumple la forma de una entrega pequeña."""
    if open_questions:
        return Decision("escalate", "ask_human", "SLICE-1", ("el PO necesita respuestas de una persona",))
    reasons: list[str] = []
    if not slices or len(slices) > MAX_SLICES:
        reasons.append(f"SLICE-2: entre 1 y {MAX_SLICES} entregas (hay {len(slices)})")
    if single and len(slices) != 1:
        reasons.append("SLICE-3: si es una sola entrega, debe haber exactamente una")
    titles = [t.strip().lower() for t, _, _ in slices]
    if len(set(titles)) != len(titles) or any(not t for t in titles):
        reasons.append("SLICE-4: títulos vacíos o repetidos")
    for i, (title, criteria, deps) in enumerate(slices):
        if not 1 <= criteria <= MAX_CRITERIA:
            reasons.append(f"SLICE-5: «{title}» tiene {criteria} criterios (entre 1 y {MAX_CRITERIA})")
        if any(not 0 <= d < i for d in deps):
            reasons.append(f"SLICE-6: «{title}» depende de entregas que no son anteriores {deps}")
    if reasons:
        return Decision("deny", "retry", reasons[0].split(":")[0], tuple(reasons))
    return Decision("allow", "split" if len(slices) > 1 else "build", "SLICE-0", ())
