"""Reglas del orquestador (Python primero; OPA más adelante).

Todas son funciones puras: (datos) → Decision. Sin red, sin LLM, sin reloj ni azar.
Cada Decision indica qué regla se aplicó, para el *replay test* (POL-028).
"""

from __future__ import annotations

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
def spec_gate(
    verification: VerificationResult,
    review: ReviewReport | None,
    *,
    round: int,
    max_rounds: int = 2,
) -> Decision:
    """La especificación nunca para la historia (SPEC-10): el QE la revisa una vez y el PO la corrige una
    vez. En la ronda final lo que no tenga cita literal se quita (SPEC-9) y lo demás pasa con avisos."""
    last = round >= max_rounds
    if not verification.ok:
        reasons = tuple(f"{x.code}:{x.field}" for x in verification.violations)
        if last:
            return Decision("allow", "strip_invalid", "SPEC-9", reasons)
        return Decision("deny", "respecify", "SPEC-1", reasons)
    if last:
        return Decision("allow", "strategy", "SPEC-10", review_points(review) if review else ())
    if review is None:
        return Decision("deny", "review", "SPEC-2", ("sin revisión del QE",))
    points = review_points(review)
    if not points:
        return Decision("allow", "strategy", "SPEC-3")
    return Decision("deny", "respecify", "SPEC-4", points)


def review_points(review: ReviewReport) -> tuple[str, ...]:
    """Lo que el QE echa en falta o discute de la spec, como motivos legibles."""
    c = review.payload.comparison
    blocking = [f.id for f in review.payload.findings if f.severity in BLOCKING]
    if c.matches and not blocking:
        return ()
    return (
        *(f"falta:{x}" for x in c.missing_in_spec),
        *(f"falta_deducido:{x}" for x in c.missing_inferred),
        *(f"sin_fuente:{'/'.join(u.refs)}: {u.reason}" for u in c.unsupported_in_spec),
        *(f"diverge:{d.requirement_id}: {d.difference}" for d in c.divergent),
        *(f"hallazgo:{x}" for x in blocking),
    )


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
    if qe == "ESCALATE":  # el QE no para la historia: lo que falla vuelve al Developer con los motivos
        return Decision("deny", "remediate", "MERGE-2", ("el QE pide escalar: vuelve al Developer", *reasons))
    if ok and qe == "PASS":
        return Decision("allow", "merge", "MERGE-3")
    if not ok and qe == "FAIL":
        return Decision("deny", "remediate", "MERGE-4", reasons)
    # discrepancia entre el QE y las reglas
    if second_opinion is None:
        return Decision(
            "deny", "second_verification", "MERGE-5", (f"QE={qe} reglas={'PASS' if ok else 'FAIL'}",)
        )
    if second_opinion == "ESCALATE":  # MERGE-8 (0.44.0): como MERGE-2, el segundo QE tampoco para la historia
        return Decision(
            "deny", "remediate", "MERGE-8", ("el segundo QE pide escalar: vuelve al Developer", *reasons)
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
# COST-1 (0.95.0): sin Fable. Fable solo en usos excepcionales: el segundo QE que desempata (FABLE_EXCEPTIONS)
MODEL_LADDER: tuple[str, ...] = ("claude-sonnet-5-5", "claude-opus-5-5")
FABLE = "claude-fable-5-2"
FABLE_EXCEPTIONS = frozenset({"qe_verifier_2", "qe_release_2"})  # segunda opinión cuando el primero duda


QE_CAUSES: frozenset[str] = frozenset({"test", "environment"})
QE_CAUSES_TRIAGE: frozenset[str] = frozenset(
    {"tests", "environment"}
)  # TRIAGE-1: lo arregla el QE  # causas que no están en el código


def remediation_step(
    *,
    attempt: int,
    max_attempts: int = 3,
    model_tier: int,
    has_design: bool = False,
    root_causes: frozenset[RootCause],
    repeated_finding: bool = False,
    improved: bool = False,
    extra_used: int = 0,
    max_extra: int = 1,  # COST-1 (0.95.0): era 2
    regressed: bool = False,
) -> Decision:
    """Lo que falla vuelve al Developer con los motivos hasta `max_attempts` veces (el último intento con
    un modelo más potente); si el fallo es del test, lo arregla el QE. Agotados los intentos, si la última
    entrega arregló requisitos que antes fallaban se da otra vuelta (FIX-8, hasta `max_extra`); si no, se
    escala. Si una entrega deja más requisitos en rojo que la mejor hasta ahora, se vuelve a la mejor y se
    sigue desde ella (FIX-9), con el mismo cupo."""
    if "test" in root_causes and root_causes <= QE_CAUSES:
        # FIX-3: lo arregla el QE. 0.82.0: también si se mezcla con «environment» (FACT-23: pruebas que
        # necesitaban git en /work); ninguna de las dos cosas la puede arreglar el Developer.
        return Decision("deny", "fix_test", "FIX-3")
    if regressed and (attempt < max_attempts or extra_used < max_extra):
        return Decision("deny", "rollback", "FIX-9", ("la entrega empeora: se vuelve a la mejor",))
    if attempt >= max_attempts and improved and extra_used < max_extra:
        return Decision("deny", "remediate", "FIX-8", ("hay progreso: menos requisitos en rojo",))
    if attempt >= max_attempts:
        return Decision("escalate", "escalate", "FIX-7", (f"{max_attempts} intentos del Developer agotados",))
    if attempt + 1 == max_attempts and model_tier + 1 < len(MODEL_LADDER):
        return Decision("deny", "upgrade_model", "FIX-5", (MODEL_LADDER[model_tier + 1],))
    return Decision("deny", "remediate", "FIX-4")


# ------------------------------------------------------------------ disputas
def resolve_dispute(test: TestCase, spec: RequirementsSpecification) -> Decision:
    """La spec manda: si lo que espera el test sale literalmente de la spec, el código está mal."""
    ac = spec.acceptance_criteria().get(test.spec_trace.acceptance_criterion)
    cited = [s for s in ac.scenarios if s.id in test.spec_trace.scenarios()] if ac else []
    if not cited:
        return Decision("deny", "back_to_spec", "DISPUTE-1", ("la spec no tiene el escenario citado",))
    expected = test.spec_trace.expected_from_spec
    if any(contains_literally(f"{sc.given} {sc.when} {sc.then}", expected) for sc in cited):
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
MAX_SLICES = 20  # SMALL-1 (0.104.0): más partes y más pequeñas
MAX_CRITERIA = 4  # SMALL-1 (0.104.0): con 6-8 criterios el Arquitecto pasaba de 60 min (FACT-42)


def triage_gate(
    *,
    single: bool,
    slices: list[tuple[str, int, list[int]]],  # (título, nº de criterios, dependencias)
    open_questions: int,
) -> Decision:
    """SLICE-2..6: el troceado del PO se acepta solo si cumple la forma de una entrega pequeña.
    SLICE-1 (0.26.0): las dudas ya no paran nada; el PO sigue con su supuesto más razonable y quedan en el
    registro de conversaciones (`open_questions` solo se cuenta)."""
    del open_questions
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
