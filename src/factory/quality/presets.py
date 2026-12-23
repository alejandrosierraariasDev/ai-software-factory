"""Presets de calidad del QE por tecnología: qué pruebas, con qué herramienta, con qué configuración
y en qué paso del pipeline. Aprobados por la persona el 2026-12-08 (tras investigación de herramientas).

El Architect elige el stack; el QE aplica el preset. Ninguno de los dos puede quitar nada del
**estándar greenfield** (tipologías de test obligatorias); solo añadir o endurecer.

Pasos del pipeline:
- `dev` (entrar en pre): unitarias, mutación, lint, seguridad estática, integración, contrato y seguridad
  de la API, comportamiento de la API, carga corta (regla del 5 %), UI EXHAUSTIVA y negocio.
- `main` (pasar de pre a pro): todo lo anterior y además rendimiento EXHAUSTIVO y de regresión,
  seguridad dinámica completa (ZAP activo + matriz IDOR completa), humo de UI y aceptación ciega del PO.
  Si falla, vuelve a pre.

Cambiar un preset es un cambio MINOR de la metodología.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

Stack = Literal["python", "typescript", "dotnet", "java", "kotlin", "android", "ios"]
PhaseId = Literal["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"]
StageName = Literal["dev", "main"]

PHASES: dict[PhaseId, str] = {
    "F1": "Estática y seguridad estática",
    "F2": "Unitarias, cobertura y mutación",
    "F3": "Integración y contratos",
    "F4": "Contrato y seguridad de la API",
    "F5": "Comportamiento de la API",
    "F6": "Rendimiento",
    "F7": "Interfaz de usuario",
    "F8": "Negocio",
}

# ------------------------------------------------------------------ estándar greenfield (obligatorio)
# Tipologías de test que TODO producto nuevo debe tener en cada paso. Nadie puede quitarlas.
GREENFIELD_STANDARD: dict[StageName, tuple[str, ...]] = {
    "dev": (
        "lint", "complexity", "duplication", "security_static", "secrets", "dependencies", "architecture",
        "unit", "coverage", "mutation", "integration", "contract",
        "api_contract", "api_security", "idor", "api_behavior",
        "performance_load", "ui_exhaustive", "accessibility", "business_acceptance",
    ),
    "main": (
        "performance_exhaustive", "performance_regression", "dast_full", "idor_full",
        "ui_smoke", "regression", "po_blind_acceptance",
    ),
}  # fmt: skip


class Tool(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    test_type: str
    phase: PhaseId
    stage: StageName = "dev"
    metrics: tuple[str, ...] = ()
    blocking: bool = True  # False: solo informa (no rompe la build)
    settings: dict[str, Any] = Field(default_factory=dict)
    note: str = ""
    # 0.45.0: sube cuando cambia lo que debe hacer la herramienta; los productos que ya tienen sus scripts
    # los rehacen (solo esa herramienta) al empezar el siguiente item.
    revision: int = 1


def T(phase: PhaseId, test_type: str, name: str, *metrics: str, stage: StageName = "dev", blocking: bool = True,
      note: str = "", revision: int = 1, **settings: Any) -> Tool:  # fmt: skip
    return Tool(name=name, test_type=test_type, phase=phase, stage=stage, metrics=metrics, blocking=blocking,
                settings=settings, note=note, revision=revision)  # fmt: skip


# ------------------------------------------------------------------ piezas comunes a todos los stacks
_SECURITY = (
    T(
        "F1",
        "security_static",
        "opengrep",
        "vulnerabilities_high_critical",
        rulesets=["owasp-top-ten", "<lenguaje>"],
        fail_on="ERROR",
    ),
    T(
        "F1",
        "secrets",
        "betterleaks",
        "secrets_found",
        scope="historial completo de la rama",
        fail_on="cualquiera",
    ),
    T("F1", "duplication", "jscpd / cpd", "duplication_ratio", max_ratio=0.03),
    T("F1", "dependencies", "sbom cyclonedx", "sbom_generated", note="SBOM en cada build"),
    T(
        "F1",
        "dependencies",
        "licencias",
        "license_violations",
        shipped="solo permisivas (MIT, Apache-2.0, BSD, ISC)",
        test_only="MPL/LGPL permitidas si están en la lista aprobada por una persona",
    ),
)
_API = (
    T(
        "F4",
        "api_contract",
        "spectral",
        "openapi_lint_errors",
        extends=["spectral:oas", "@stoplight/spectral-owasp-ruleset@2.0.1"],
        fail_severity="warn",
        custom_rules=["401/403/429 declarados", "maxLength en strings", "additionalProperties: false"],
    ),
    T(
        "F4",
        "api_security",
        "owasp zap (api scan, pasivo)",
        "dast_high_findings",
        auth="contexto con usuario",
        fail_on="Medium o superior",
        exceptions="fichero de reglas revisado",
    ),
    T(
        "F4",
        "idor",
        "matriz idor",
        "idor_failures",
        matrix="2 usuarios × cada rol × cada endpoint con ID",
        expect="403/404 sobre recursos ajenos",
    ),
    T(
        "F4",
        "dast_full",
        "owasp zap (scan activo completo)",
        "dast_full_high_findings",
        stage="main",
        fail_on="Medium o superior",
    ),
    T(
        "F4",
        "idor_full",
        "matriz idor completa",
        "idor_full_failures",
        stage="main",
        matrix="todos los tenants × roles × endpoints × verbos",
    ),
)
_K6 = (
    T(
        "F6",
        "performance_load",
        "k6 v2 (carga corta)",
        "load_p95_ms",
        "load_error_rate",
        duration="5m",
        thresholds={"http_req_failed": "rate<0.01", "http_req_duration": "p(95)<2000"},
        regression="≤5 % peor que la referencia de dev; si no, se congela dev y se avisa al Architect",
    ),
    T(
        "F6",
        "performance_exhaustive",
        "k6 v2 (estrés)",
        "stress_error_rate",
        stage="main",
        load="2× la carga esperada",
        thresholds={"http_req_failed": "rate<0.01"},
    ),
    T(
        "F6",
        "performance_exhaustive",
        "k6 v2 (picos)",
        "spike_p95_ms",
        stage="main",
        thresholds={"p95": "<2000"},
    ),
    T(
        "F6",
        "performance_exhaustive",
        "k6 v2 (resistencia)",
        "soak_degradation_ratio",
        "soak_memory_growth_ratio",
        stage="main",
        revision=2,
        duration="≥1h",
        max_degradation=0.10,
        max_memory_growth=0.10,
        method=(
            "Tendencia, no extremos (0.45.0): p95 de cada ventana de 10 min (≥6 ventanas) y memoria residente"
            " (RSS) del proceso que sirve la app cada minuto durante toda la prueba. Ajusta una recta por"
            " mínimos cuadrados a cada serie: soak_degradation_ratio = (p95 ajustado al final / p95 ajustado"
            " al principio) − 1 y soak_memory_growth_ratio = (RSS ajustada al final / RSS ajustada tras el"
            " calentamiento de 5 min) − 1. Deja las dos series en reports/soak-series.json."
        ),
    ),
    T(
        "F6",
        "performance_regression",
        "k6 v2 (regresión)",
        "perf_regression_ratio",
        stage="main",
        max_regression=0.05,
        on_fail="vuelve a pre, se congela dev y se avisa al Architect",
    ),
)
_WEB_UI = (
    T(
        "F7",
        "ui_exhaustive",
        "playwright (runner typescript)",
        "acceptance_criteria_verified_on_app_ratio",
        "regression_failures",
        retries=0,
        trace="retain-on-failure",
        screenshot="only-on-failure",
        visual="toHaveScreenshot maxDiffPixelRatio 0.01",
    ),
    T(
        "F7",
        "accessibility",
        "@axe-core/playwright",
        "accessibility_serious_violations",
        tags=["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"],
        fail_on="serious o critical",
    ),
    T("F7", "ui_smoke", "playwright (humo)", "ui_smoke_failures", stage="main", scope="recorridos críticos"),
)
_MOBILE_UI = (
    T(
        "F7",
        "ui_exhaustive",
        "appium",
        "acceptance_criteria_verified_on_app_ratio",
        "regression_failures",
        devices="emuladores (dispositivos reales en la nube más adelante)",
        retries=0,
    ),
    T("F7", "accessibility", "accessibility scanner / xcui", "accessibility_serious_violations"),
    T("F7", "ui_smoke", "appium (humo)", "ui_smoke_failures", stage="main"),
)
_UNIT_COMMON: dict[str, Any] = {
    "random_order": True,
    "retries": 0,
    "flaky_runs": 3,
    "timeout_unit_s": 2,
    "timeout_integration_s": 30,
    "real_network": False,
    "real_clock": False,
}
_COVERAGE: dict[str, Any] = {
    "new_code_lines": 0.90,
    "new_code_branches": 0.90,
    "per_file": 0.90,
    "global": "nunca baja",
}
_COMPLEXITY: dict[str, Any] = {
    "cyclomatic": 10,
    "cognitive": 15,
    "function_lines": 50,
    "params": 5,
    "nesting": 3,
}
_COV_METRICS = ("line_coverage_new_code", "branch_coverage_new_code", "line_coverage_global",
                "branch_coverage_global", "per_file_coverage_violations")  # fmt: skip
_MUT_METRICS = ("mutation_score_new_code", "mutation_score_global")


PRESETS: dict[Stack, tuple[Tool, ...]] = {
    "python": (
        T("F1", "lint", "ruff", "lint_errors", select="ALL", mccabe_max_complexity=10),
        T("F1", "lint", "mypy", "lint_errors", strict=True, warn_unreachable=True,
          enable_error_code=["ignore-without-code", "redundant-expr", "truthy-bool", "possibly-undefined"]),
        T("F1", "complexity", "complexipy", "max_cognitive_complexity", max_complexity=15),
        T("F1", "complexity", "ruff C901", "max_cyclomatic_complexity", **_COMPLEXITY),
        T("F1", "security_static", "bandit", "vulnerabilities_high_critical", fail_on="medium o superior"),
        T("F1", "dependencies", "pip-audit", "vulnerabilities_high_critical", fail_on="alta/crítica; media con arreglo"),
        T("F1", "architecture", "import-linter", "architecture_violations"),
        *_SECURITY,
        T("F2", "unit", "pytest + hypothesis", "unit_test_failures", "flaky_tests",
          addopts="--strict-markers --strict-config", filterwarnings="error", xfail_strict=True,
          plugins=["pytest-randomly"], hypothesis_profile={"max_examples": 500, "derandomize": True},
          nightly="hypothesis aleatorio con más ejemplos", **_UNIT_COMMON),
        T("F2", "coverage", "coverage.py + diff-cover", *_COV_METRICS, branch=True,
          note="ramas y por fichero mediante script sobre coverage json", **_COVERAGE),
        T("F2", "mutation", "mutmut 3.x", *_MUT_METRICS, new_code_min=0.90, surviving_unjustified=0,
          mutate_only_covered_lines=True, type_check_command="mypy", on_dependency_change="rerun",
          pr_scope="funciones cambiadas (script)", nightly="completo", equivalents="# pragma: no mutate + motivo"),
        T("F3", "integration", "testcontainers-python 4.x", "integration_test_failures", images="fijadas por digest"),
        T("F3", "integration", "respx / wiremock", "integration_test_failures", assert_all_called=True),
        T("F3", "contract", "pact-python v3", "contract_test_failures", can_i_deploy=True),
        *_API,
        T("F4", "api_contract", "schemathesis 4.x", "schema_conformance_failures",
          phases=["examples", "coverage", "fuzzing", "stateful"], checks="all", max_examples=200,
          max_response_time_s=2.0, fail_on_warnings=True),
        T("F5", "api_behavior", "bruno cli 3.x", "api_behavior_failures", reporter="junit", sandbox="safe"),
        *_K6,
        *_WEB_UI,
    ),
    "typescript": (
        T("F1", "lint", "eslint + tsc", "lint_errors",
          eslint="recommended-type-checked + sonarjs", tsc="strict + noUncheckedIndexedAccess"),
        T("F1", "complexity", "eslint complexity + sonarjs", "max_cyclomatic_complexity",
          "max_cognitive_complexity", **_COMPLEXITY),
        T("F1", "dependencies", "npm audit", "vulnerabilities_high_critical", fail_on="alta/crítica; media con arreglo"),
        T("F1", "architecture", "dependency-cruiser", "architecture_violations"),
        *_SECURITY,
        T("F2", "unit", "vitest + testing library", "unit_test_failures", "flaky_tests",
          shuffle=True, testTimeout=2000, **_UNIT_COMMON),
        T("F2", "coverage", "cobertura v8 + diff-cover", *_COV_METRICS, perFile=True, **_COVERAGE),
        T("F2", "mutation", "stryker", *_MUT_METRICS, thresholds={"break": 90, "low": 90, "high": 95},
          mutate="src/**/*.ts(x) sin tests ni generados", checkers=["typescript"], incremental=True),
        T("F3", "integration", "testcontainers-node + wiremock / msw", "integration_test_failures"),
        T("F3", "contract", "pact-js", "contract_test_failures", can_i_deploy=True),
        *_API,
        T("F5", "api_behavior", "bruno cli 3.x", "api_behavior_failures", reporter="junit"),
        *_K6,
        T("F6", "performance_load", "lighthouse ci", "lighthouse_performance_score"),
        *_WEB_UI,
    ),
    "dotnet": (
        T("F1", "lint", "analizadores .net + sonaranalyzer + roslynator", "lint_errors",
          TreatWarningsAsErrors=True, AnalysisLevel="latest-all", Nullable="enable", EnforceCodeStyleInBuild=True,
          generated_code="excluido vía .editorconfig"),
        T("F1", "complexity", "sonaranalyzer (S1541, S3776, S138, S107, S134)", "max_cyclomatic_complexity",
          "max_cognitive_complexity", **_COMPLEXITY),
        T("F1", "complexity", "sonarqube / sonarcloud", "duplication_ratio", "line_coverage_new_code",
          note="panel de código nuevo: cobertura, duplicados y complejidad"),
        T("F1", "dependencies", "nuget audit", "vulnerabilities_high_critical", NuGetAuditMode="all",
          WarningsAsErrors="NU1903;NU1904"),
        T("F1", "dependencies", "paquetes prohibidos", "license_violations",
          banned=["Moq", "FluentAssertions>=8", "NBomber>=5"]),
        T("F1", "architecture", "archunitnet", "architecture_violations"),
        *_SECURITY,
        T("F2", "unit", "xunit v3 + nsubstitute + shouldly", "unit_test_failures", "flaky_tests",
          runner="Microsoft.Testing.Platform", **_UNIT_COMMON),
        T("F2", "coverage", "mtp code coverage + reportgenerator + diff-cover", *_COV_METRICS, **_COVERAGE),
        T("F2", "mutation", "stryker.net", *_MUT_METRICS, thresholds={"break": 90, "low": 90, "high": 95},
          mutation_level="Standard (Advanced en dominio)", pr_scope="since", nightly="completo",
          coverage_analysis="perTest"),
        T("F3", "integration", "testcontainers .net 4.x + webapplicationfactory + wiremock.net",
          "integration_test_failures"),
        T("F3", "contract", "pactnet 5", "contract_test_failures", can_i_deploy=True),
        T("F4", "api_contract", "microsoft.aspnetcore.openapi (generación en build)", "openapi_lint_errors"),
        *_API,
        T("F5", "api_behavior", "alba (in-process) + bruno (caja negra)", "api_behavior_failures"),
        *_K6,
        *_WEB_UI,
        T("F7", "ui_exhaustive", "bunit (si blazor)", "unit_test_failures"),
    ),
    "java": (
        T("F1", "lint", "errorprone + nullaway (jspecify)", "lint_errors", Werror=True, Xlint="all"),
        T("F1", "lint", "spotless + google-java-format + checkstyle google", "lint_errors"),
        T("F1", "complexity", "pmd 7 + cpd", "max_cyclomatic_complexity", "max_cognitive_complexity",
          "duplication_ratio", **_COMPLEXITY),
        T("F1", "lint", "modernizer", "lint_errors"),
        T("F1", "lint", "maven-enforcer / gradle (failOnVersionConflict, verificación de dependencias)",
          "lint_errors", requireJavaVersion="[25,)", rules=["dependencyConvergence", "banDynamicVersions",
                                                            "requirePluginVersions", "requireReleaseDeps"]),
        T("F1", "security_static", "spotbugs + findsecbugs", "vulnerabilities_high_critical", threshold="Medium"),
        T("F1", "dependencies", "osv-scanner + owasp dependency-check", "vulnerabilities_high_critical",
          dependency_check=">=12.1 con clave NVD y caché"),
        T("F1", "architecture", "archunit + spring modulith verify()", "architecture_violations"),
        *_SECURITY,
        T("F2", "unit", "junit 6 + assertj + mockito (strict, -javaagent)", "unit_test_failures", "flaky_tests",
          rerunFailingTestsCount=0, **_UNIT_COMMON),
        T("F2", "coverage", "jacoco + diff-cover", *_COV_METRICS, **_COVERAGE),
        T("F2", "mutation", "pit (stronger)", *_MUT_METRICS, mutators="STRONGER", mutationThreshold=80,
          coverageThreshold=90, failWhenNoMutations=True, timeoutConstant=8000),
        T("F2", "mutation", "pit (all, nocturno)", "mutation_score_all_nightly", blocking=False,
          mutators="ALL", note="solo informe para el QE"),
        T("F3", "integration", "testcontainers 2.x (@ServiceConnection) + slices + wiremock",
          "integration_test_failures"),
        T("F3", "contract", "pact-jvm", "contract_test_failures", can_i_deploy=True),
        T("F4", "api_contract", "springdoc-openapi", "openapi_lint_errors"),
        *_API,
        T("F5", "api_behavior", "resttestclient (dentro) + rest-assured (caja negra)", "api_behavior_failures"),
        *_K6,
        *_WEB_UI,
    ),
    "kotlin": (
        T("F1", "lint", "detekt 2.0.0-alpha.7 (fijado, con tipos)", "lint_errors", maxIssues=0,
          CyclomaticComplexMethod=10, CognitiveComplexMethod=15, LongMethod=50, LongParameterList=5,
          NestedBlockDepth=3),
        T("F1", "complexity", "detekt (complejidad)", "max_cyclomatic_complexity", "max_cognitive_complexity",
          **_COMPLEXITY),
        T("F1", "lint", "ktfmt (kotlinlang) vía spotless", "lint_errors"),
        T("F1", "lint", "compilador kotlin", "lint_errors", allWarningsAsErrors=True, extraWarnings=True,
          progressiveMode=True),
        T("F1", "dependencies", "osv-scanner + owasp dependency-check", "vulnerabilities_high_critical"),
        T("F1", "architecture", "konsist", "architecture_violations"),
        *_SECURITY,
        T("F2", "unit", "junit 6 + kotest assertions + mockk + coroutines-test", "unit_test_failures",
          "flaky_tests", forbidden=["Thread.sleep", "runBlocking en tests"], **_UNIT_COMMON),
        T("F2", "coverage", "kover + delta-coverage", *_COV_METRICS, grouping="CLASS", **_COVERAGE),
        T("F2", "mutation", "pit (solo informe, sin arcmutate)", *_MUT_METRICS, blocking=False,
          note="sin ArcMutate el ruido de Kotlin impide bloquear; la regla 'global nunca baja' no aplica"),
        T("F3", "integration", "testcontainers 2.x + wiremock + ktor testApplication", "integration_test_failures"),
        T("F3", "contract", "pact-jvm", "contract_test_failures", can_i_deploy=True),
        *_API,
        T("F5", "api_behavior", "rest-assured (kotlin) / cliente ktor", "api_behavior_failures"),
        *_K6,
        *_WEB_UI,
    ),
    "android": (
        T("F1", "lint", "android lint", "lint_errors", warningsAsErrors=True, abortOnError=True,
          checkDependencies=True, baseline="prohibida"),
        T("F1", "lint", "detekt + compose-rules", "lint_errors", "max_cyclomatic_complexity", **_COMPLEXITY),
        *_SECURITY,
        T("F2", "unit", "junit 6 + mockk + coroutines-test", "unit_test_failures", "flaky_tests", **_UNIT_COMMON),
        T("F2", "coverage", "kover (jvm) + jacoco (dispositivo)", *_COV_METRICS, **_COVERAGE),
        T("F2", "mutation", "pit (solo informe)", *_MUT_METRICS, blocking=False),
        T("F7", "ui_exhaustive", "compose ui tests + roborazzi", "unit_test_failures", "visual_diffs"),
        *_MOBILE_UI,
    ),
    "ios": (
        T("F1", "lint", "swiftlint (opt-in rules)", "lint_errors", "max_cyclomatic_complexity", **_COMPLEXITY),
        *_SECURITY,
        T("F2", "unit", "xctest", "unit_test_failures", "flaky_tests", randomizeExecutionOrder=True,
          **_UNIT_COMMON),
        T("F2", "coverage", "xccov", *_COV_METRICS, **_COVERAGE),
        T("F2", "mutation", "muter", *_MUT_METRICS, new_code_min=0.80, pr_scope="ficheros cambiados"),
        *_MOBILE_UI,
    ),
}  # fmt: skip

CATALOG = PRESETS

# Métricas que mide la propia fábrica (comprobadores, canarios, aceptación del PO), no la CI.
FACTORY_METRICS: frozenset[str] = frozenset({
    "verified_requirements_ratio", "untraced_changes", "untested_acceptance_criteria", "blocking_findings",
    "canary_detection_ratio", "forbidden_path_touches", "po_blind_acceptance",
    "item_acceptance_criteria_verified_on_app_ratio",
})  # fmt: skip

MOBILE: frozenset[Stack] = frozenset({"android", "ios"})


def tools_for(stacks: list[Stack], domain: str | None = None) -> list[Tool]:
    """Herramientas de los stacks; DOMAIN-1 (0.136.0): sin las que el dominio no exige (herramienta interna)."""
    from factory.quality.domains import skips

    skip = skips(domain)
    seen: dict[str, Tool] = {}
    for s in stacks:
        for t in PRESETS[s]:
            if t.test_type not in skip:
                seen.setdefault(f"{t.name}|{t.stage}", t)
    return sorted(seen.values(), key=lambda t: (t.stage, t.phase))


def phases_for(stacks: list[Stack], stage: StageName, domain: str | None = None) -> dict[PhaseId, list[Tool]]:
    out: dict[PhaseId, list[Tool]] = {p: [] for p in PHASES}
    for t in tools_for(stacks, domain):
        if stage == "main" or t.stage == "dev":
            out[t.phase].append(t)
    return out


def uncovered_metrics(stacks: list[Stack], metrics: list[str]) -> list[str]:
    """Métricas que nadie sabe medir de forma BLOQUEANTE con ese stack."""
    covered = {m for t in tools_for(stacks) if t.blocking for m in t.metrics} | FACTORY_METRICS
    return sorted(set(metrics) - covered)


def missing_test_types(stacks: list[Stack], domain: str | None = None) -> dict[StageName, list[str]]:
    """Tipologías del estándar greenfield que el preset no cubre (el producto no podría arrancar)."""
    from factory.quality.domains import skips

    have = {(t.stage, t.test_type) for t in tools_for(stacks, domain)}
    factory_types = {"business_acceptance", "regression", "po_blind_acceptance"} | skips(domain)
    out: dict[StageName, list[str]] = {}
    for stage, types in GREENFIELD_STANDARD.items():
        gaps = [x for x in types if x not in factory_types and (stage, x) not in have]
        if gaps:
            out[stage] = gaps
    return out


def validate_stacks(stacks: list[Stack]) -> list[str]:
    issues = []
    if not stacks:
        issues.append("sin stack")
    if stacks and set(stacks) <= MOBILE:
        issues.append("una app móvil necesita también el preset de su backend (API, seguridad y rendimiento)")
    return issues


def revisions(stacks: list[Stack]) -> dict[str, int]:
    """Versión vigente de cada herramienta de los stacks (para saber qué scripts rehacer)."""
    return {t.name: t.revision for t in tools_for(stacks)}


def outdated(stacks: list[Stack], written: dict[str, int]) -> list[Tool]:
    """Herramientas cuya definición es más nueva que la que usó el QE al escribir los scripts del producto
    (sin registro: todas en su versión 1)."""
    return [t for t in tools_for(stacks) if t.revision > written.get(t.name, 1)]


REVISIONS_FILE = "qa/phases/preset-revisions.json"


def written_revisions(repo: Path, stacks: list[str]) -> dict[str, int]:
    """Versión de cada herramienta con la que el QE escribió los scripts del producto (0.45.0)."""
    f = repo / REVISIONS_FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def write_revisions(repo: Path, stacks: list[str]) -> None:
    f = repo / REVISIONS_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(
        json.dumps(revisions(cast("list[Stack]", stacks)), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n"
    )
