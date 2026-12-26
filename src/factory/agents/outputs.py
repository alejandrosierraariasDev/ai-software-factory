"""Lo que devuelve cada agente (esquema JSON que Claude Code valida).

El agente NO rellena el sobre ni lo que produce el código (SHA, resultados de tests, canarios):
eso lo añade el orquestador o la herramienta de tests.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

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

    @model_validator(mode="after")
    def _relative_to_its_suite(self) -> HiddenTestFile:
        """PATH-1 (0.166.0): en FACT-79 el QE devolvió `blackbox/test_….py` y `blackbox/doubles/…` con
        suite «blackbox»: quedaron en `blackbox/blackbox/`, la herramienta no encontró los dobles y ninguna
        prueba se ejecutó («falta QE_DOUBLE_…»); se culpó al Developer y la tarea se bloqueó. La ruta es
        relativa a su suite: si el QE repite el nombre de la suite delante, se quita."""
        path = self.path.replace("\\", "/")
        while path.startswith(("./", f"{self.suite}/")):
            path = path.removeprefix("./").removeprefix(f"{self.suite}/")
        if path != self.path:
            object.__setattr__(self, "path", path)
        return self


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


class ArchitectFixOutput(DeveloperOutput):
    """0.48.0 (ARCH-2): el Arquitecto programa y además enseña al Developer cómo se resuelve."""

    lesson: str = argument(
        "",
        description="Lección para el Developer en historias futuras: el tipo de problema, cómo "
        "reconocerlo y cómo se resuelve, en general (sin nombres de esta historia). "
        "Vacía solo si no hay nada que enseñar.",
    )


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
    publish_build: str = Field(
        default="",
        description="Orden de shell que construye la web ESTÁTICA que se publica en GitHub Pages, desde la "
        "raíz del repo en ubuntu-latest con Node 22 y Python 3.12 (p. ej. 'npm ci && npm run build'). Si "
        "necesita datos externos, los obtiene aquí, en la construcción",
    )
    publish_dir: str = Field(
        default="",
        description="Carpeta que deja publish_build con index.html (p. ej. 'dist'); la sirve GitHub Pages",
    )
    rationale: str | None = argument(None, description="Opcional; nunca llega a otro agente")


class SizeOutput(Strict):
    """SIZE-1 (0.68.0): el Arquitecto o el QE estiman el tamaño del producto (duración del rendimiento)."""

    size: Literal["S", "M", "L", "XL"]
    why: str = Field(description="Por qué: rutas o pantallas, si hay API propia, dependencias, uso esperado")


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
        default_factory=list, description="Dudas resueltas con un supuesto (solo constancia: no paran nada)"
    )
    reasoning: str = argument("")


class BlameOutput(Strict):
    """TRIAGE-1 (0.87.0): de quién es el fallo, antes de gastar una ronda del Arquitecto."""

    blame: Literal["code", "tests", "environment", "unclear"] = Field(
        description="code: la app no hace lo que dice la spec; tests: la prueba del QE no refleja la spec "
        "o no encuentra lo que busca; environment: a la prueba le falta algo del entorno; unclear: no se sabe"
    )
    reason: str = Field(description="Por qué, en 1-3 frases, citando la prueba y el código")


class ArchitectHelpOutput(Strict):
    """El Architect ayuda al Developer tras cada fallo (HELP-1, 0.36.0)."""

    diagnosis: str = Field(description="Causa del fallo, mirando el código y los motivos (2-5 frases)")
    instructions: list[str] = Field(
        min_length=1,
        description="Pasos concretos para el Developer en este intento: qué fichero, qué cambiar, cómo "
        "comprobarlo. Sin pedirle que relaje pruebas ni umbrales",
    )
    extra_paths: list[str] = Field(
        default_factory=list,
        description="Patrones de ficheros que el Developer necesita y aún no puede escribir "
        "(p. ej. 'e2e/*'). Nunca qa/, .github/, tests/acceptance/ ni .env reales",
    )
    escalate: str | None = Field(
        default=None,
        description="Solo si el Developer NO puede arreglarlo en su código (spec contradictoria, fallo de la "
        "fábrica o de una herramienta): qué pasa, para el orquestador. Si no, null",
    )
    qe_tests_wrong: bool = Field(
        default=False,
        description="true solo si escalas porque el fallo está en las PRUEBAS DEL QE (detectan mal, miden "
        "otra cosa o esperan algo que la spec no dice): el orquestador se las devuelve al QE (HELP-4)",
    )
