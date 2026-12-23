"""Contratos de la primera versión (MVP). Ver contracts/README.md para el catálogo completo.

Incluidos: C01, C03, C04, C06, C08, C09, C10, C11, C13.
Fuera del MVP (se añadirán aquí): C02, C05, C07, C12, C14, C15, C16.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from factory.contracts.base import Contract, Strict, argument, claim, fact

Severity = Literal["blocker", "critical", "high", "medium", "low"]
Recommendation = Literal["PASS", "FAIL", "ESCALATE"]


# ---------------------------------------------------------------- C01 Entrada del item
class WorkItemIntakePayload(Strict):
    title: str
    description: str
    type: Literal["feature", "bugfix", "refactor", "chore"] = "feature"
    source_uris: list[str] = fact()  # fuentes autorizadas (ticket, transcripción, docs)


class WorkItemIntake(Contract):
    CONTRACT_TYPE = "C01"
    payload: WorkItemIntakePayload


# ---------------------------------------------------------------- C03 Petición a un agente
RequestKind = Literal["spec", "spec_review", "strategy", "implementation", "verification", "remediation"]


class AgentRequestPayload(Strict):
    kind: RequestKind
    target_agent: str
    inputs: list[str] = Field(default_factory=list)  # referencias id@version
    allowed_paths: list[str] = Field(default_factory=list)  # globs que puede escribir
    attempt: int = 1
    max_attempts: int = 2
    round: int = 1
    max_rounds: int = 3


class AgentRequest(Contract):
    CONTRACT_TYPE = "C03"
    payload: AgentRequestPayload


# ---------------------------------------------------------------- C04 Especificación
class SourceRef(Strict):
    uri: str
    quote: str  # cita literal; un script comprueba que existe (POL-016)


class Scenario(Strict):
    id: str  # SC-...
    given: str
    when: str
    then: str


class AcceptanceCriterion(Strict):
    id: str  # AC-...
    statement: str
    scenarios: list[Scenario]


class Requirement(Strict):
    id: str  # REQ-...
    statement: str
    source_ref: SourceRef
    acceptance_criteria: list[AcceptanceCriterion]


class Invariant(Strict):
    id: str  # INV-...
    statement: str
    source_ref: SourceRef


class Assumption(Strict):
    """Detalle concreto que el PO fija sin que la fuente lo diga (cifras, formatos, datos de ejemplo).
    No es un requisito de la fuente: está declarado, así que no cuenta como «sin fuente»."""

    id: str  # SUP-...
    statement: str
    used_in: list[str] = Field(default_factory=list)  # IDs de REQ/AC/SC/INV que lo usan


class Slice(Strict):
    id: str  # SL-...
    acceptance_criteria: list[str]
    depends_on: list[str] = Field(default_factory=list)


class PriorityScores(Strict):
    """Fórmula fija: (valor + urgencia + reducción de riesgo) / esfuerzo. Cada puntuación cita su fuente."""

    business_value: int = Field(ge=1, le=10)
    urgency: int = Field(ge=1, le=10)
    risk_reduction: int = Field(ge=1, le=10)
    effort: int = Field(ge=1, le=10)
    sources: list[SourceRef]

    @property
    def priority(self) -> float:
        return (self.business_value + self.urgency + self.risk_reduction) / self.effort


class RequirementsSpecificationPayload(Strict):
    requirements: list[Requirement]
    invariants: list[Invariant] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    slices: list[Slice]
    priority: PriorityScores | None = None
    out_of_scope: list[str] = Field(default_factory=list)
    rationale: str = argument("")


class RequirementsSpecification(Contract):
    CONTRACT_TYPE = "C04"
    payload: RequirementsSpecificationPayload

    def acceptance_criteria(self) -> dict[str, AcceptanceCriterion]:
        return {ac.id: ac for r in self.payload.requirements for ac in r.acceptance_criteria}

    def scenarios(self) -> dict[str, Scenario]:
        return {sc.id: sc for ac in self.acceptance_criteria().values() for sc in ac.scenarios}


# ---------------------------------------------------------------- C06 Revisión a ciegas
class BlindExpectation(Strict):
    id: str  # BD-...
    statement: str
    quote: str


class BlindDerivation(Strict):
    published_at: datetime
    expected: list[BlindExpectation]


class Divergence(Strict):
    expectation_id: str
    requirement_id: str
    difference: str


class Unsupported(Strict):
    refs: list[str]  # IDs de la spec (REQ/AC/SC/INV) sin respaldo en la fuente
    reason: str


class Comparison(Strict):
    missing_in_spec: list[str] = Field(default_factory=list)  # BD-... que la fuente pide y la spec no recoge
    # BD-... que la spec no recoge pero la fuente no pide tal cual: deducciones del QE o contexto (SPEC-7)
    missing_inferred: list[str] = Field(default_factory=list)
    unsupported_in_spec: list[Unsupported] = Field(default_factory=list)
    divergent: list[Divergence] = Field(default_factory=list)

    @property
    def matches(self) -> bool:
        return not (
            self.missing_in_spec or self.missing_inferred or self.unsupported_in_spec or self.divergent
        )


class ReviewFinding(Strict):
    id: str
    severity: Severity
    refs: list[str]
    description: str


class ReviewReportPayload(Strict):
    subject: Literal["spec", "design"]
    reviewed_ref: str
    blind_derivation: BlindDerivation
    comparison: Comparison
    findings: list[ReviewFinding] = Field(default_factory=list)
    recommendation: Recommendation = claim()
    reasoning: str = argument("")


class ReviewReport(Contract):
    CONTRACT_TYPE = "C06"
    payload: ReviewReportPayload


# ---------------------------------------------------------------- C08 Estrategia de calidad
_CITED = {p: re.compile(rf"\b{p}-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*") for p in ("AC", "SC")}


def cited_ids(text: str, prefix: str) -> list[str]:
    """CITE-1 (0.112.0): los agentes citan a veces el ID con su texto («SC-CRUCE-1-1-1: se lee la sección…»;
    FACT-56 se bloqueó por eso, y el PO hacía lo mismo con los criterios, 0.34.0). Cuentan los IDs citados."""
    return list(dict.fromkeys(_CITED[prefix].findall(text)))


class SpecTrace(Strict):
    acceptance_criterion: str
    scenario: str  # uno o varios del mismo criterio, separados por comas (TRACE-2, 0.102.0)
    expected_from_spec: str  # debe aparecer literalmente en uno de los escenarios citados

    @field_validator("acceptance_criterion")
    @classmethod
    def _criterion_id(cls, v: str) -> str:
        return next(iter(cited_ids(v, "AC")), v.strip())

    @field_validator("scenario")
    @classmethod
    def _scenario_ids(cls, v: str) -> str:
        return ", ".join(cited_ids(v, "SC")) or v

    def scenarios(self) -> list[str]:
        """TRACE-2 (0.102.0): una prueba puede cubrir varios escenarios del mismo criterio (FACT-40)."""
        return [s for s in (part.strip() for part in self.scenario.replace(";", ",").split(",")) if s]


class TestCase(Strict):
    __test__ = False  # que pytest no lo confunda con una clase de tests
    id: str  # TC-...
    requirement_ids: list[str]
    spec_trace: SpecTrace
    path: str  # ruta en el repositorio oculto del QE
    covers: list[str] = Field(
        default_factory=list,
        description="DOMAIN-1 (0.136.0): pruebas obligatorias del dominio del producto que cubre este caso",
    )
    preserves: bool = Field(
        False,
        description="PROVE-1 (0.133.0): comprueba algo que ya funcionaba y debe seguir igual; pasa sin el "
        "cambio. Las demás pruebas deben fallar contra la app sin el cambio",
    )


class TestHook(Strict):
    """0.84.0 (LOCATE-1): una marca de prueba que el Developer pone y las pruebas del QE usan."""

    __test__ = False
    test_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$", description="valor del atributo data-testid")
    marks: str = Field(description="qué elemento lleva la marca, en palabras de la spec")


class DeveloperView(Strict):
    """Lo único de la estrategia que ve el Developer: ningún test del QE."""

    test_hooks: list[TestHook] = Field(
        default_factory=list,
        description="marcas data-testid que el Developer debe poner; las pruebas del QE solo localizan "
        "por ellas, por el papel accesible o por el texto visible",
    )

    required_test_levels: list[Literal["unit", "integration"]] = Field(
        default_factory=lambda: list[Literal["unit", "integration"]](["unit", "integration"])
    )
    hidden_notice: str = (
        "Todos los tests de aceptación del QE están ocultos. Los fallos se comunican por comportamiento."
    )


class QualityStrategyPayload(Strict):
    test_cases: list[TestCase]
    developer_view: DeveloperView = Field(default_factory=DeveloperView)
    pyramid_rationale: str = argument("")


class QualityStrategy(Contract):
    CONTRACT_TYPE = "C08"
    payload: QualityStrategyPayload


# ---------------------------------------------------------------- C09 Entrega del Developer
class FileChange(Strict):
    path: str
    change: Literal["add", "modify", "delete"]


class TestTouched(Strict):
    __test__ = False
    test: str = fact()
    reason: str = argument("")


class Dispute(Strict):
    finding_id: str
    kind: Literal["test_defect", "spec_ambiguity"]


class ImplementationSubmissionPayload(Strict):
    branch: str
    base_sha: str
    commit_sha: str
    files_changed: list[FileChange] = claim()  # se compara con git diff
    tests_skipped_or_modified: list[TestTouched] = claim(default_factory=list)
    dependencies_added: list[str] = claim(default_factory=list)
    disputes: list[Dispute] = Field(default_factory=list)
    notes: str = argument("")


class ImplementationSubmission(Contract):
    CONTRACT_TYPE = "C09"
    payload: ImplementationSubmissionPayload


# ---------------------------------------------------------------- C10 Informe de evidencia
RequirementStatus = Literal["VERIFIED_PASSED", "VERIFIED_FAILED", "NOT_VERIFIED", "BLOCKED"]
RootCause = Literal["specification", "design", "implementation", "test", "environment"]


class TestResult(Strict):
    __test__ = False
    test_id: str
    outcome: Literal["passed", "failed", "error", "skipped"]
    detail: str | None = None  # por qué falló o dio error (mensaje del test o registro de la app), recortado


class RequirementResult(Strict):
    requirement_id: str
    status: RequirementStatus


class Behavior(Strict):
    """Cómo se comunica un fallo sin revelar el test."""

    requirement_id: str
    input: str
    expected: str
    actual: str


class EvidenceFinding(Strict):
    id: str  # FIND-...
    test_id: str
    severity: Severity
    behavior: Behavior
    root_cause_phase: RootCause


class Canaries(Strict):
    injected: int = 0
    detected: int = 0


class QualityEvidenceReportPayload(Strict):
    mode: Literal["verification", "reverification"] = "verification"
    commit_sha: str
    # --- producido por la herramienta de tests (provenance: harness) ---
    test_results: list[TestResult]
    requirement_results: list[RequirementResult]
    harness_completed_at: datetime
    # --- producido por el QE (provenance: llm) ---
    findings: list[EvidenceFinding] = Field(default_factory=list)
    code_first_read_at: datetime | None = None
    recommendation: Recommendation = claim()
    reasoning: str = argument("")
    # --- lo rellena el orquestador después (provenance: control_plane) ---
    canaries: Canaries = Field(default_factory=Canaries)


class QualityEvidenceReport(Contract):
    CONTRACT_TYPE = "C10"
    payload: QualityEvidenceReportPayload


# ---------------------------------------------------------------- C11 Petición de arreglo
class RemediationRequestPayload(Strict):
    attempt: int
    max_attempts: int
    commit_sha: str
    behaviors: list[Behavior]  # nunca el test, nunca el razonamiento del QE


class RemediationRequest(Contract):
    CONTRACT_TYPE = "C11"
    payload: RemediationRequestPayload


# ---------------------------------------------------------------- C13 Escalado y decisión
class EscalationOption(Strict):
    id: str
    action: str
    risk: Literal["none", "low", "medium", "high", "critical"]


class EscalationDecision(Strict):
    option_id: str
    justification: str
    decided_by: str
    decided_at: datetime


class EscalationPayload(Strict):
    reason: str
    question: str
    options: list[EscalationOption] = Field(min_length=2)
    recommendation: str | None = None
    recommendation_source: str  # fila de la tabla de reglas, nunca un LLM
    evidence: list[str] = Field(default_factory=list)
    decision: EscalationDecision | None = None


class Escalation(Contract):
    CONTRACT_TYPE = "C13"
    payload: EscalationPayload


CONTRACT_TYPES: dict[str, type[Contract]] = {
    c.CONTRACT_TYPE: c
    for c in (
        WorkItemIntake,
        AgentRequest,
        RequirementsSpecification,
        ReviewReport,
        QualityStrategy,
        ImplementationSubmission,
        QualityEvidenceReport,
        RemediationRequest,
        Escalation,
    )
}
