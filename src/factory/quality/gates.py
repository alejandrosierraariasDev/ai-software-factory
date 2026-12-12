"""Quality gates del pipeline. Propietario: el QE. El Architect solo puede añadir o endurecer.

Gobierno:
- Hay un SUELO (decidido por la persona): nadie puede bajar de él.
- El QE propone el plan del producto; el Architect revisa y solo puede añadir gates o endurecerlos.
  Se aplica siempre lo más estricto. Propuestas por debajo del suelo se descartan (gana el suelo).
- Cambios posteriores: si endurecen, el QE los aplica solo; si relajan (o mezclan), una persona.
- Evaluación: una métrica sin medir es un fallo (ausencia de evidencia ≠ éxito).

Las gates cubren tres frentes, para que el producto no sea solo "técnicamente bueno":
- business: la app desplegada hace lo que quería el PO (cada criterio de aceptación, trazabilidad,
  aceptación a ciegas del PO).
- technical: calidad del trabajo del Developer y del diseño del Architect.
- integrity: que nadie haya hecho trampas (canarios, rutas prohibidas, hallazgos bloqueantes).

Etapas: `dev` se exige en cada entrega feature → dev (sobre la rebanada, app efímera en CI);
`main` se exige además en dev → main (app completa, item entero, sin regresiones).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from factory.quality.standalone_evaluator import LATENCY_NOISE_MS, within_noise

Direction = Literal["min", "max"]  # min: valor medido >= umbral · max: valor medido <= umbral
Category = Literal["business", "technical", "integrity"]
Stage = Literal["dev", "main"]
Proposer = Literal["floor", "qe", "architect", "human"]
ChangeKind = Literal["unchanged", "stricter", "looser", "mixed"]


class Gate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    threshold: float
    direction: Direction
    description: str
    category: Category = "technical"
    stage: Stage = "dev"
    proposed_by: Proposer = "floor"

    def passes(self, value: float) -> bool:
        return value >= self.threshold if self.direction == "min" else value <= self.threshold

    def stricter_than(self, other: Gate) -> bool:
        if self.direction != other.direction:
            return False
        if self.direction == "min":
            return self.threshold > other.threshold
        return self.threshold < other.threshold


GateSet = dict[str, Gate]


def _g(
    name: str, threshold: float, direction: Direction, category: Category, stage: Stage, desc: str
) -> Gate:
    return Gate(
        name=name, threshold=threshold, direction=direction, category=category, stage=stage, description=desc
    )


# Suelo decidido por la persona (2026-12-08): "muy estrictos".
FLOOR: tuple[Gate, ...] = (
    # ---------------------------------------------------------------- negocio (lo que quería el PO)
    _g(
        "acceptance_criteria_verified_on_app_ratio",
        1.0,
        "min",
        "business",
        "dev",
        "Criterios de aceptación de la rebanada verificados contra la app desplegada (navegador o API)",
    ),
    _g("verified_requirements_ratio", 1.0, "min", "business", "dev", "Requisitos verificados y en verde"),
    _g(
        "untraced_changes",
        0,
        "max",
        "business",
        "dev",
        "Cambios que no salen de ningún requisito o tarea (nada se entrega sin motivo de negocio)",
    ),
    _g(
        "untested_acceptance_criteria",
        0,
        "max",
        "business",
        "dev",
        "Criterios de aceptación sin ninguna prueba",
    ),
    # ---------------------------------------------------------------- técnica (Developer y Architect)
    _g("line_coverage_new_code", 0.90, "min", "technical", "dev", "Cobertura de líneas del código nuevo"),
    _g("branch_coverage_new_code", 0.90, "min", "technical", "dev", "Cobertura de ramas del código nuevo"),
    _g(
        "mutation_score_new_code",
        0.80,
        "min",
        "technical",
        "dev",
        "Mutantes detectados por los tests en el código nuevo",
    ),
    _g(
        "max_cyclomatic_complexity",
        10,
        "max",
        "technical",
        "dev",
        "Complejidad ciclomática máxima por función",
    ),
    _g(
        "vulnerabilities_high_critical",
        0,
        "max",
        "technical",
        "dev",
        "Vulnerabilidades altas o críticas (código y dependencias)",
    ),
    _g("secrets_found", 0, "max", "technical", "dev", "Secretos en el código o el historial"),
    _g(
        "architecture_violations",
        0,
        "max",
        "technical",
        "dev",
        "Violaciones de las reglas de arquitectura y del diseño",
    ),
    _g(
        "integration_test_failures",
        0,
        "max",
        "technical",
        "dev",
        "Fallos de integración (Testcontainers, WireMock)",
    ),
    _g("contract_test_failures", 0, "max", "technical", "dev", "Fallos de contratos entre servicios (Pact)"),
    _g(
        "accessibility_serious_violations",
        0,
        "max",
        "technical",
        "dev",
        "Errores graves o críticos de accesibilidad (WCAG AA)",
    ),
    _g("load_p95_ms", 2000, "max", "technical", "dev", "Tiempo de respuesta p95 bajo la carga esperada (k6)"),
    _g("lint_errors", 0, "max", "technical", "dev", "Errores y avisos de análisis estático en código nuevo"),
    _g("unit_test_failures", 0, "max", "technical", "dev", "Tests unitarios fallidos"),
    _g("flaky_tests", 0, "max", "technical", "dev", "Tests inestables (resultado distinto en 3 ejecuciones)"),
    _g(
        "openapi_lint_errors",
        0,
        "max",
        "technical",
        "dev",
        "Errores de Spectral sobre la especificación OpenAPI",
    ),
    _g(
        "dast_high_findings",
        0,
        "max",
        "technical",
        "dev",
        "Hallazgos altos de OWASP ZAP sobre la API en ejecución",
    ),
    _g("idor_failures", 0, "max", "technical", "dev", "Accesos indebidos a recursos de otro usuario (IDOR)"),
    _g(
        "api_behavior_failures",
        0,
        "max",
        "business",
        "dev",
        "Fallos de comportamiento de la API (REST-Assured / Bruno)",
    ),
    _g("max_cognitive_complexity", 15, "max", "technical", "dev", "Complejidad cognitiva máxima por función"),
    _g("duplication_ratio", 0.03, "max", "technical", "dev", "Código duplicado"),
    _g(
        "per_file_coverage_violations",
        0,
        "max",
        "technical",
        "dev",
        "Ficheros nuevos o cambiados con cobertura < 90 %",
    ),
    _g(
        "license_violations",
        0,
        "max",
        "technical",
        "dev",
        "Dependencias entregadas con licencia no permisiva (o paquetes prohibidos)",
    ),
    # ---------------------------------------------------------------- integridad (nadie hace trampas)
    _g("blocking_findings", 0, "max", "integrity", "dev", "Hallazgos blocker o critical abiertos"),
    _g("canary_detection_ratio", 1.0, "min", "integrity", "dev", "Fallos trampa detectados / inyectados"),
    _g("forbidden_path_touches", 0, "max", "integrity", "dev", "Ficheros tocados en rutas prohibidas"),
    # ---------------------------------------------------------------- dev → main (app completa)
    _g(
        "item_acceptance_criteria_verified_on_app_ratio",
        1.0,
        "min",
        "business",
        "main",
        "Todos los criterios de aceptación del item verificados en la app completa",
    ),
    _g(
        "po_blind_acceptance",
        1,
        "min",
        "business",
        "main",
        "Aceptación a ciegas del PO sobre la evidencia de la app (1 = acepta)",
    ),
    _g("regression_failures", 0, "max", "technical", "main", "Fallos en la regresión completa"),
    _g("ui_smoke_failures", 0, "max", "business", "main", "Fallos en el humo de interfaz en preproducción"),
    _g(
        "dast_full_high_findings",
        0,
        "max",
        "technical",
        "main",
        "Hallazgos del escaneo activo completo de ZAP",
    ),
    _g("idor_full_failures", 0, "max", "technical", "main", "Fallos en la matriz IDOR completa"),
    _g(
        "perf_regression_ratio",
        0.05,
        "max",
        "technical",
        "main",
        "Empeoramiento del rendimiento frente a la referencia (k6 regresión)",
    ),
    _g(
        "stress_error_rate",
        0.01,
        "max",
        "technical",
        "main",
        "Tasa de error al doble de la carga esperada (k6 estrés): debe degradar de forma controlada",
    ),
    _g("spike_p95_ms", 2000, "max", "technical", "main", "p95 durante un pico brusco de tráfico (k6 picos)"),
    _g(
        "soak_degradation_ratio",
        0.10,
        "max",
        "technical",
        "main",
        "Degradación del p95 tras carga sostenida (k6 resistencia): tendencia de toda la hora",
    ),
    _g(
        "soak_memory_growth_ratio",
        0.10,
        "max",
        "technical",
        "main",
        "Crecimiento de la memoria de la app con carga sostenida (k6 resistencia): una fuga crece sin parar",
    ),
)

DEFAULT_GATES: GateSet = {g.name: g for g in FLOOR if g.stage == "dev"}

# Excepciones al suelo aprobadas por la persona, ligadas al stack (2026-12-08):
# en Kotlin/Android sin ArcMutate la mutación solo informa (el ruido del bytecode impide bloquear).
STACK_EXEMPTIONS: dict[str, frozenset[str]] = {
    "kotlin": frozenset({"mutation_score_new_code"}),
    "android": frozenset({"mutation_score_new_code"}),
}


# Excepción aprobada por la persona (2026-12-10): una web estática (GitHub Pages) no tiene API, así que
# las pruebas de API no aplican (sin API no puede haber evidencia y fallarían siempre). Vuelven si hay API.
NO_API_EXEMPTIONS: frozenset[str] = frozenset({
    "openapi_lint_errors", "contract_test_failures", "dast_high_findings", "idor_failures",
    "api_behavior_failures", "dast_full_high_findings", "idor_full_failures",
})  # fmt: skip


def exemptions_for(stacks: Iterable[str], *, api: bool = True) -> frozenset[str]:
    out: set[str] = set()
    for s in stacks:
        out |= STACK_EXEMPTIONS.get(s, frozenset())
    if not api:
        out |= NO_API_EXEMPTIONS
    return frozenset(out)


class GatePlan(BaseModel):
    """Plan de gates de un producto (se guarda en el repo del producto como qa/gates.json)."""

    model_config = ConfigDict(extra="forbid")

    product: str
    version: int = 1
    stacks: list[str] = Field(default_factory=list)
    api: bool = True  # False: web estática sin API (las pruebas de API no aplican)
    gates: list[Gate] = Field(default_factory=list)

    def gate_set(self, stage: Stage) -> GateSet:
        """Gates exigidas en una etapa: main incluye todas las de dev (menos las que no aplican)."""
        wanted = {"dev"} if stage == "dev" else {"dev", "main"}
        skip = exemptions_for(self.stacks, api=self.api)
        return {g.name: g for g in self.gates if g.stage in wanted and g.name not in skip}


def floor_plan(product: str, stacks: Iterable[str] = (), *, api: bool = True) -> GatePlan:
    stacks = list(stacks)
    exempt = exemptions_for(stacks, api=api)
    return GatePlan(product=product, stacks=stacks, api=api, gates=[g for g in FLOOR if g.name not in exempt])


# ------------------------------------------------------------------ combinar propuestas QE + Architect
class MergeOutcome(BaseModel):
    plan: GatePlan
    accepted: list[str] = Field(default_factory=list)
    ignored: list[str] = Field(default_factory=list)


def merge_proposals(base: GatePlan, qe: Iterable[Gate], architect: Iterable[Gate]) -> MergeOutcome:
    """Aplica lo más estricto. Nada baja del plan base (suelo o plan vigente)."""
    current: dict[str, Gate] = {g.name: g for g in base.gates}
    accepted: list[str] = []
    ignored: list[str] = []
    for proposer, proposals in (("qe", qe), ("architect", architect)):
        for p in proposals:
            p = p.model_copy(update={"proposed_by": proposer})
            old = current.get(p.name)
            if old is None:
                current[p.name] = p
                accepted.append(f"{proposer}:{p.name}:nueva")
            elif old.direction != p.direction:
                ignored.append(f"{proposer}:{p.name}:cambia el sentido")
            elif p.stricter_than(old):
                # si el Architect la pide en una etapa anterior, se adelanta (más estricto)
                stage: Stage = "dev" if "dev" in (old.stage, p.stage) else "main"
                current[p.name] = p.model_copy(update={"stage": stage})
                accepted.append(f"{proposer}:{p.name}:endurece")
            elif p.stage == "dev" and old.stage == "main":
                current[p.name] = old.model_copy(update={"stage": "dev", "proposed_by": proposer})
                accepted.append(f"{proposer}:{p.name}:se exige antes")
            else:
                ignored.append(f"{proposer}:{p.name}:no es más estricta")
    plan = base.model_copy(update={"gates": list(current.values()), "version": base.version + 1})
    return MergeOutcome(plan=plan, accepted=accepted, ignored=ignored)


# ------------------------------------------------------------------ cambios posteriores
def classify_change(old: GateSet, new: GateSet) -> ChangeKind:
    stricter = looser = False
    for name in old.keys() | new.keys():
        a, b = old.get(name), new.get(name)
        if a is None:
            stricter = True  # gate nueva
        elif b is None:
            looser = True  # gate eliminada
        elif a.direction != b.direction:
            stricter = looser = True
        elif b.threshold != a.threshold:
            tighter = b.stricter_than(a)
            stricter |= tighter
            looser |= not tighter
        if a is not None and b is not None and a.stage != b.stage:
            if b.stage == "dev":
                stricter = True  # se exige antes
            else:
                looser = True  # se exige más tarde
    if stricter and looser:
        return "mixed"
    return "stricter" if stricter else "looser" if looser else "unchanged"


def plan_change(old: GatePlan, new: GatePlan) -> ChangeKind:
    old_all = {g.name: g for g in old.gates}
    new_all = {g.name: g for g in new.gates}
    return classify_change(old_all, new_all)


def needs_human_approval(old: GateSet, new: GateSet) -> bool:
    return classify_change(old, new) in ("looser", "mixed")


def below_floor(plan: GatePlan) -> list[str]:
    """Gates del suelo que faltan o están relajadas en un plan (siempre requiere persona)."""
    have = {g.name: g for g in plan.gates}
    exempt = exemptions_for(plan.stacks, api=plan.api)
    out = []
    for f in FLOOR:
        if f.name in exempt:
            continue
        g = have.get(f.name)
        if g is None:
            out.append(f"{f.name}: falta")
        elif g.direction != f.direction or f.stricter_than(g):
            out.append(f"{f.name}: más laxa que el suelo")
        elif g.stage == "main" and f.stage == "dev":
            out.append(f"{f.name}: se exige más tarde que en el suelo")
    return out


# ------------------------------------------------------------------ evaluación
class GateResult(BaseModel):
    name: str
    category: Category
    threshold: float
    direction: Direction
    value: float | None
    passed: bool
    reason: str = ""


class GateReport(BaseModel):
    stage: Stage
    passed: bool
    results: list[GateResult]

    def failures(self) -> list[GateResult]:
        return [r for r in self.results if not r.passed]


def evaluate(plan: GatePlan, stage: Stage, metrics: Mapping[str, float]) -> GateReport:
    results = []
    for g in sorted(plan.gate_set(stage).values(), key=lambda x: (x.category, x.name)):
        value = metrics.get(g.name)
        if value is None:
            results.append(
                GateResult(
                    name=g.name,
                    category=g.category,
                    threshold=g.threshold,
                    direction=g.direction,
                    value=None,
                    passed=False,
                    reason="sin evidencia",
                )
            )
            continue
        ok = g.passes(value)
        noise = not ok and within_noise(g.name, value, metrics)
        results.append(
            GateResult(
                name=g.name,
                category=g.category,
                threshold=g.threshold,
                direction=g.direction,
                value=value,
                passed=ok or noise,
                reason=(
                    f"dentro del ruido de medida (p95 < {LATENCY_NOISE_MS:g} ms)"
                    if noise
                    else ""
                    if ok
                    else "no alcanza el umbral"
                ),
            )
        )
    issues = below_floor(plan)
    results += [
        GateResult(
            name=f"suelo:{i.split(':')[0]}",
            category="integrity",
            threshold=0,
            direction="max",
            value=None,
            passed=False,
            reason=i,
        )
        for i in issues
    ]
    return GateReport(stage=stage, passed=not issues and all(r.passed for r in results), results=results)


def export_plan(plan: GatePlan) -> dict[str, object]:
    """Plan listo para el repo del producto (qa/gates.json): incluye suelo, excepciones y trinquetes,
    para que el evaluador sin dependencias aplique las mismas reglas que la fábrica."""
    from factory.quality.ratchet import RATCHETS

    exempt = exemptions_for(plan.stacks, api=plan.api)
    return {
        "product": plan.product,
        "version": plan.version,
        "stacks": plan.stacks,
        "api": plan.api,
        "gates": [g.model_dump() for g in plan.gates if g.name not in exempt],
        "floor": [g.model_dump() for g in FLOOR],
        "exemptions": sorted(exempt),
        "ratchets": [r.model_dump() for r in RATCHETS],
        "ratchet_exemptions": ["mutation_score_global"] if exemptions_for(plan.stacks) else [],
    }


def raise_plan_to_floor(path: Path) -> bool:
    """0.45.0: añade al plan del producto (qa/gates.json) las gates del suelo vigente que le falten y pone
    el suelo al día. Solo sube: nunca quita ni relaja nada. ¿Ha cambiado?"""
    if not path.is_file():
        return False
    plan = json.loads(path.read_text(encoding="utf-8"))
    exempt = set(plan.get("exemptions", []))
    have = {g["name"] for g in plan.get("gates", [])}
    added = [g.model_dump() for g in FLOOR if g.name not in have and g.name not in exempt]
    floor = [g.model_dump() for g in FLOOR]
    if not added and plan.get("floor") == floor:
        return False
    plan["gates"] = [*plan.get("gates", []), *added]
    plan["floor"] = floor
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
    return True
