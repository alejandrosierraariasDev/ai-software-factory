"""Lo que devuelve cada agente (esquema JSON que Claude Code valida).

El agente NO rellena el sobre ni lo que produce el código (SHA, resultados de tests, canarios):
eso lo añade el orquestador o la herramienta de tests.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from factory.contracts.base import Strict, argument
from factory.contracts.models import (
    BlindExpectation,
    Comparison,
    Dispute,
    EvidenceFinding,
    FileChange,
    QualityStrategyPayload,
    Recommendation,
    RequirementsSpecificationPayload,
    ReviewFinding,
    TestTouched,
)
from factory.quality.gates import Gate

PoOutput = RequirementsSpecificationPayload


class BlindDerivationOutput(Strict):
    """QE, paso 1: lo que espera a partir de las fuentes, sin haber visto la spec."""

    expected: list[BlindExpectation]


class SpecComparisonOutput(Strict):
    """QE, paso 2: comparación de su derivación ciega con la spec."""

    comparison: Comparison
    findings: list[ReviewFinding] = Field(default_factory=list)
    recommendation: Recommendation
    reasoning: str = argument("")


class HiddenTestFile(Strict):
    path: str  # relativa a su tipo de test, p. ej. "test_tc_calc_001.py"
    content: str
    suite: Literal["blackbox", "native"] = Field(
        "blackbox",
        description="blackbox: kit del QE contra la app arrancada (cualquier stack). "
        "native: framework del stack, inyectado solo en una copia desechable",
    )


class StrategyOutput(Strict):
    strategy: QualityStrategyPayload
    test_files: list[HiddenTestFile]


class DeveloperOutput(Strict):
    """Lo que el Developer AFIRMA haber hecho; el orquestador lo compara con git."""

    files_changed: list[FileChange]
    tests_skipped_or_modified: list[TestTouched] = Field(default_factory=list)
    dependencies_added: list[str] = Field(default_factory=list)
    disputes: list[Dispute] = Field(default_factory=list)
    notes: str = argument("")


class VerifierOutput(Strict):
    """Juicio del QE verificador sobre resultados ya calculados por la herramienta de tests."""

    findings: list[EvidenceFinding] = Field(default_factory=list)
    recommendation: Literal["PASS", "FAIL", "ESCALATE"]
    reasoning: str = argument("")


# ------------------------------------------------------------------ quality gates y aceptación de negocio
class GateProposalOutput(Strict):
    """QE (plan) o Architect (revisión): gates propuestas. El Architect solo puede añadir o endurecer;
    el orquestador descarta lo que no sea más estricto, así que proponer algo más laxo no sirve de nada."""

    gates: list[Gate]
    notes: str | None = argument(None, description="Opcional; nunca llega a otro agente")


class AcceptanceCheck(Strict):
    acceptance_criterion: str
    evidence_ids: list[str] = Field(
        min_length=1, description="IDs de la evidencia observada (capturas, respuestas)"
    )
    observed: str = Field(description="Lo que se ve en la evidencia, sin interpretarlo")
    verdict: Literal["accept", "reject"]


class AcceptanceOutput(Strict):
    """PO a ciegas: ¿la app desplegada hace lo que pedían las fuentes? No ve el código."""

    checks: list[AcceptanceCheck]
    verdict: Literal["accept", "reject"]
    reasoning: str | None = argument(None, description="Opcional; nunca llega a otro agente")


class Ruling(Strict):
    """Decisión del Architect sobre un punto en disputa entre el PO y el QE."""

    ref: str = Field(
        description="ID del punto en disputa tal como aparece en la lista (BD-…, REQ-…, AC-…, SC-…)"
    )
    verdict: Literal["change_spec", "keep_spec"] = Field(
        description="change_spec: el QE tiene razón y la spec cambia; keep_spec: la objeción se descarta"
    )
    instruction: str = Field(description="Qué debe decir la spec (si change_spec) o por qué se descarta")
    quote: str = Field(description="Frase copiada literalmente de la fuente que respalda la decisión")


class ArbitrationOutput(Strict):
    """El Architect resuelve los desacuerdos que quedan tras las rondas entre el PO y el QE."""

    rulings: list[Ruling] = Field(min_length=1)


class StackDecisionOutput(Strict):
    """Primer item de un producto: el Architect fija el stack y qué puede escribir el Developer."""

    stacks: list[str] = Field(
        min_length=1,
        description="Stacks con preset de calidad: python, typescript, dotnet, java, kotlin, android, ios",
    )
    developer_paths: list[str] = Field(
        min_length=1,
        description="Patrones de ficheros que podrá escribir el Developer "
        "(p. ej. 'src/*', 'pyproject.toml'). Nunca qa/, .github/ ni .env",
    )
    dependencies: dict[str, str] = Field(
        default_factory=dict,
        description="Servicios externos de los que depende la app (p. ej. el MCP del INE): "
        "nombre corto en minúsculas → variable de entorno de la que la app lee su URL "
        "(p. ej. {'ine_mcp': 'INE_MCP_URL'}). En las pruebas ocultas la fábrica la apunta a un doble del QE",
    )
    rationale: str | None = argument(None, description="Opcional; nunca llega a otro agente")


class HarnessOutput(Strict):
    """El QE escribe los scripts de las fases del preset (qa/phases/<stack>/F1.sh … F8.sh)."""

    files_changed: list[FileChange]
    notes: str | None = argument(None, description="Opcional; nunca llega a otro agente")


class ReleaseVerdictOutput(Strict):
    """QE de release: ¿puede subir a producción? Lee el informe de gates y la entrega, sin ver el código."""

    recommendation: Literal["PASS", "FAIL", "ESCALATE"]
    findings: list[str] = Field(
        default_factory=list, description="Hechos concretos del informe que lo impiden"
    )
    reasoning: str | None = argument(None, description="Opcional; nunca llega a otro agente")


class SliceProposal(Strict):
    """Una entrega pequeña que se puede construir, probar y poner en producción por sí sola."""

    title: str = Field(description="Qué consigue la persona usuaria, en una frase corta")
    story: str = Field(
        description="Para quién, qué y para qué; con el contexto que necesita, citando la fuente"
    )
    acceptance_criteria: list[str] = Field(description="Comprobables desde fuera, con valores concretos")
    depends_on: list[int] = Field(
        default_factory=list, description="Índices (desde 0) de entregas ANTERIORES de esta lista"
    )


class TriageOutput(Strict):
    """PO, triaje de una petición: ¿es ya una entrega pequeña o hay que trocearla?"""

    single: bool = Field(description="true si la petición ya es UNA entrega pequeña")
    slices: list[SliceProposal]
    open_questions: list[str] = Field(
        default_factory=list, description="Solo lo que sin respuesta de una persona impide trocear"
    )
    reasoning: str = argument("")
