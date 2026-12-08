"""Verificador de C10: las cifras se recalculan desde los resultados brutos (POL-019)."""

from __future__ import annotations

from collections.abc import Mapping

from factory.contracts.models import (
    QualityEvidenceReport,
    QualityStrategy,
    RequirementResult,
    RequirementsSpecification,
    RequirementStatus,
    TestResult,
)
from factory.control_plane.verifiers.common import VerificationResult, Violation


def requirement_status(test_ids: list[str], results: Mapping[str, str]) -> RequirementStatus:
    """Estado de un requisito a partir de sus tests. La ausencia de evidencia no es éxito (POL-012)."""
    outcomes = [results.get(t) for t in test_ids]
    if not test_ids or any(o is None for o in outcomes):
        return "NOT_VERIFIED"
    if any(o in ("failed", "error") for o in outcomes):
        return "VERIFIED_FAILED"
    if all(o == "passed" for o in outcomes):
        return "VERIFIED_PASSED"
    return "NOT_VERIFIED"  # skipped


def derive_requirement_results(
    spec: RequirementsSpecification, strategy: QualityStrategy, results: list[TestResult]
) -> list[RequirementResult]:
    by_test = {r.test_id: r.outcome for r in results}
    out = []
    for req in spec.payload.requirements:
        tests = [tc.id for tc in strategy.payload.test_cases if req.id in tc.requirement_ids]
        out.append(RequirementResult(requirement_id=req.id, status=requirement_status(tests, by_test)))
    return out


def verify_evidence(
    report: QualityEvidenceReport,
    spec: RequirementsSpecification,
    strategy: QualityStrategy,
    expected_sha: str,
) -> VerificationResult:
    p = report.payload
    v: list[Violation] = []
    if p.commit_sha != expected_sha:
        v.append(
            Violation(
                "sha_mismatch",
                "commit_sha",
                "La evidencia no es del commit actual (POL-006)",
                p.commit_sha,
                expected_sha,
            )
        )
    expected = {
        r.requirement_id: r.status for r in derive_requirement_results(spec, strategy, p.test_results)
    }
    declared = {r.requirement_id: r.status for r in p.requirement_results}
    if declared != expected:
        v.append(
            Violation(
                "false_claim",
                "requirement_results",
                "No coincide con el recálculo desde los tests",
                declared,
                expected,
            )
        )
    failed = {r.test_id for r in p.test_results if r.outcome in ("failed", "error")}
    for f in p.findings:
        if f.root_cause_phase == "implementation" and f.test_id not in failed:
            v.append(
                Violation(
                    "incoherent_root_cause",
                    f.id,
                    "Causa 'implementation' sin un test fallido que la respalde",
                    f.test_id,
                )
            )
    if p.code_first_read_at is not None and p.code_first_read_at < p.harness_completed_at:
        v.append(
            Violation(
                "not_blind_first",
                "code_first_read_at",
                "El QE leyó el código antes de tener los resultados (POL-022)",
            )
        )
    if p.recommendation == "PASS" and failed:
        v.append(
            Violation(
                "pass_with_failures", "recommendation", "PASS con tests fallidos", actual=sorted(failed)
            )
        )
    claims = frozenset() if v else frozenset({"payload.recommendation"})
    return VerificationResult(tuple(v), claims)
