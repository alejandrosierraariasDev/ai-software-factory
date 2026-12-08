"""Contract Verifiers: comprueban mecánicamente las afirmaciones de cada contrato (P0)."""

from factory.control_plane.verifiers.common import VerificationResult, Violation
from factory.control_plane.verifiers.evidence import verify_evidence
from factory.control_plane.verifiers.spec import verify_spec, verify_strategy
from factory.control_plane.verifiers.submission import verify_submission

__all__ = [
    "VerificationResult",
    "Violation",
    "verify_evidence",
    "verify_spec",
    "verify_strategy",
    "verify_submission",
]
