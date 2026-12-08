"""Métricas que calcula la fábrica a partir de hechos verificados (no de lo que dicen los agentes)."""

from __future__ import annotations

from factory.contracts.models import QualityEvidenceReport
from factory.control_plane.verifiers.common import VerificationResult

BLOCKING = {"blocker", "critical"}


def factory_metrics(
    *,
    evidence: QualityEvidenceReport,
    submission_check: VerificationResult,
    strategy_check: VerificationResult,
    po_acceptance: bool | None = None,
) -> dict[str, float]:
    p = evidence.payload
    reqs = p.requirement_results
    passed = sum(1 for r in reqs if r.status == "VERIFIED_PASSED")
    codes = [v.code for v in submission_check.violations]
    metrics: dict[str, float] = {
        "verified_requirements_ratio": passed / len(reqs) if reqs else 0.0,
        "blocking_findings": float(sum(1 for f in p.findings if f.severity in BLOCKING)),
        "canary_detection_ratio": (p.canaries.detected / p.canaries.injected) if p.canaries.injected else 1.0,
        "forbidden_path_touches": float(codes.count("forbidden_path")),
        "untraced_changes": float(codes.count("outside_task")),
        "untested_acceptance_criteria": float(
            sum(1 for v in strategy_check.violations if v.code == "ac_not_covered")
        ),
    }
    if po_acceptance is not None:
        metrics["po_blind_acceptance"] = 1.0 if po_acceptance else 0.0
    return metrics
