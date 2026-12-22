"""Verificadores de C04 (spec del PO) y C08 (estrategia del QE)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from factory.contracts.models import (
    PriorityScores,
    QualityStrategy,
    QualityStrategyPayload,
    RequirementsSpecification,
    SourceRef,
)
from factory.control_plane.verifiers.common import (
    VerificationResult,
    Violation,
    contains_literally,
    normalize,
)

# Términos sin métrica que hacen un criterio no verificable (ampliable).
VAGUE_TERMS: tuple[str, ...] = (
    "rápido",
    "rápida",
    "fácil",
    "intuitivo",
    "intuitiva",
    "amigable",
    "adecuado",
    "adecuada",
    "eficiente",
    "robusto",
    "user-friendly",
    "fast",
    "easy",
    "intuitive",
    "appropriate",
    "etc",
)
_ID = {
    "REQ": re.compile(r"^REQ-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    "AC": re.compile(r"^AC-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    "SC": re.compile(r"^SC-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    "INV": re.compile(r"^INV-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    "SL": re.compile(r"^SL-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    "TC": re.compile(r"^TC-[A-Z0-9]+(-[A-Z0-9]+)*$"),
    "SUP": re.compile(r"^SUP-[A-Z0-9]+(-[A-Z0-9]+)*$"),
}


def _quote_ok(ref: SourceRef, sources: Mapping[str, str]) -> bool:
    return ref.uri in sources and contains_literally(sources[ref.uri], ref.quote)


def priority_quotes_ok(priority: PriorityScores, sources: Mapping[str, str]) -> bool:
    return all(_quote_ok(ref, sources) for ref in priority.sources)


def verify_spec(spec: RequirementsSpecification, sources: Mapping[str, str]) -> VerificationResult:
    p = spec.payload
    v: list[Violation] = []

    ids: list[tuple[str, str]] = []
    for r in p.requirements:
        ids.append(("REQ", r.id))
        if not _quote_ok(r.source_ref, sources):
            v.append(
                Violation(
                    "quote_not_found",
                    f"{r.id}.source_ref",
                    "La cita no existe literalmente en la fuente",
                    r.source_ref.quote,
                )
            )
        for ac in r.acceptance_criteria:
            ids.append(("AC", ac.id))
            if not ac.scenarios:
                v.append(Violation("ac_without_scenario", ac.id, "Criterio sin escenario"))
            low = ac.statement.lower()
            vague = [t for t in VAGUE_TERMS if re.search(rf"\b{re.escape(t)}\b", low)]
            if vague:
                v.append(Violation("vague_ac", ac.id, f"Términos sin métrica: {vague}", ac.statement))
            ids.extend(("SC", sc.id) for sc in ac.scenarios)
    for inv in p.invariants:
        ids.append(("INV", inv.id))
        if not _quote_ok(inv.source_ref, sources):
            v.append(
                Violation(
                    "quote_not_found",
                    f"{inv.id}.source_ref",
                    "La cita no existe literalmente en la fuente",
                    inv.source_ref.quote,
                )
            )
    ids.extend(("SL", s.id) for s in p.slices)
    ids.extend(("SUP", a.id) for a in p.assumptions)

    seen: set[str] = set()
    for kind, ident in ids:
        if not _ID[kind].match(ident):
            v.append(Violation("bad_id", ident, f"Formato de ID inválido para {kind}"))
        if ident in seen:
            v.append(Violation("duplicate_id", ident, "ID repetido"))
        seen.add(ident)

    if p.priority is not None:
        for ref in p.priority.sources:
            if not _quote_ok(ref, sources):
                v.append(
                    Violation("quote_not_found", "priority.sources", "Puntuación sin cita válida", ref.quote)
                )

    known = {i for _, i in ids}
    for a in p.assumptions:
        for used in a.used_in:
            if used not in known:
                v.append(
                    Violation(
                        "unknown_ref", f"{a.id}.used_in", f"El supuesto cita un ID que no existe: {used}"
                    )
                )
    v.extend(_check_slices(spec))
    return VerificationResult(tuple(v), frozenset())


def _check_slices(spec: RequirementsSpecification) -> list[Violation]:
    p = spec.payload
    v: list[Violation] = []
    acs = set(spec.acceptance_criteria())
    owner: dict[str, list[str]] = {}
    slice_ids = {s.id for s in p.slices}
    for s in p.slices:
        for ac in s.acceptance_criteria:
            owner.setdefault(ac, []).append(s.id)
            if ac not in acs:
                v.append(Violation("unknown_ac_in_slice", s.id, f"La rebanada cita un AC inexistente: {ac}"))
        for dep in s.depends_on:
            if dep not in slice_ids:
                v.append(
                    Violation("unknown_slice_dependency", s.id, f"Depende de una rebanada inexistente: {dep}")
                )
    for ac in sorted(acs):
        if len(owner.get(ac, [])) != 1:
            v.append(
                Violation(
                    "ac_slice_ownership", ac, f"Cada AC debe estar en una sola rebanada: {owner.get(ac, [])}"
                )
            )
    graph = {s.id: [d for d in s.depends_on if d in slice_ids] for s in p.slices}
    if _has_cycle(graph):
        v.append(Violation("slice_cycle", "slices", "Las dependencias entre rebanadas tienen un ciclo"))
    return v


def _has_cycle(graph: dict[str, list[str]]) -> bool:
    state: dict[str, int] = {}

    def visit(n: str) -> bool:
        if state.get(n) == 1:
            return True
        if state.get(n) == 2:
            return False
        state[n] = 1
        if any(visit(m) for m in graph.get(n, [])):
            return True
        state[n] = 2
        return False

    return any(visit(n) for n in graph)


def _criterion_by_text(acs: dict[str, Any], tr: Any) -> Any:
    """CITE-2 (0.119.0): en FACT-55 el QE puso en acceptance_criterion el TEXTO del criterio, sin su ID, y la
    estrategia se rechazó dos veces (CITE-1 ya aceptaba «ID + texto»). Se reconoce el criterio por su
    texto o, si no, por los escenarios citados (cada escenario es de un solo criterio)."""
    text = str(tr.acceptance_criterion)
    by_text = [ac for ac in acs.values() if contains_literally(ac.statement, text) or (
        len(normalize(ac.statement)) > 20 and contains_literally(text, ac.statement))]  # fmt: skip
    if len(by_text) == 1:
        return by_text[0]
    owners = {ac.id: ac for ac in acs.values() for sc in ac.scenarios if sc.id in tr.scenarios()}
    return next(iter(owners.values())) if len(owners) == 1 else None


def resolve_criteria(
    payload: QualityStrategyPayload, spec: RequirementsSpecification
) -> QualityStrategyPayload:
    """CITE-2: cambia por su ID el criterio citado solo con su texto."""
    acs = spec.acceptance_criteria()
    cases = []
    for tc in payload.test_cases:
        tr = tc.spec_trace
        if tr.acceptance_criterion not in acs and (ac := _criterion_by_text(acs, tr)) is not None:
            tc = tc.model_copy(update={"spec_trace": tr.model_copy(update={"acceptance_criterion": ac.id})})
        cases.append(tc)
    return payload.model_copy(update={"test_cases": cases})


def verify_strategy(strategy: QualityStrategy, spec: RequirementsSpecification) -> VerificationResult:
    v: list[Violation] = []
    acs = spec.acceptance_criteria()
    reqs = {r.id for r in spec.payload.requirements}
    covered: set[str] = set()
    seen: set[str] = set()
    for tc in strategy.payload.test_cases:
        if not _ID["TC"].match(tc.id):
            v.append(Violation("bad_id", tc.id, "Formato de ID inválido para TC"))
        if tc.id in seen:
            v.append(Violation("duplicate_id", tc.id, "ID repetido"))
        seen.add(tc.id)
        for rid in tc.requirement_ids:
            if rid not in reqs:
                v.append(Violation("unknown_requirement", tc.id, f"Requisito inexistente: {rid}"))
        tr = tc.spec_trace
        ac = acs.get(tr.acceptance_criterion)
        if ac is None:
            v.append(Violation("trace_unknown_ac", tc.id, f"AC inexistente: {tr.acceptance_criterion}"))
            continue
        covered.add(ac.id)
        own = {s.id: s for s in ac.scenarios}
        if unknown := [s for s in tr.scenarios() if s not in own] or (
            [] if tr.scenarios() else [tr.scenario]
        ):
            v.append(
                Violation(
                    "trace_unknown_scenario", tc.id, f"Escenario {', '.join(unknown)} no pertenece a {ac.id}"
                )
            )
            continue
        cited = [own[s] for s in tr.scenarios()]
        sc = next(
            (s for s in cited if contains_literally(f"{s.given} {s.when} {s.then}", tr.expected_from_spec)),
            cited[0],
        )
        if not contains_literally(f"{sc.given} {sc.when} {sc.then}", tr.expected_from_spec):
            v.append(
                Violation(
                    "trace_not_in_spec",
                    tc.id,
                    "Lo esperado no sale literalmente del escenario",
                    tr.expected_from_spec,
                    sc.then,
                )
            )
    for missing in sorted(set(acs) - covered):
        v.append(Violation("ac_not_covered", missing, "Criterio sin ningún test (POL-002)"))
    return VerificationResult(tuple(v), frozenset())
