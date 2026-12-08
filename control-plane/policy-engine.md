# Policy Engine (determinista)

## Identidad
| Campo | Valor |
|---|---|
| ID | `policy-engine` |
| Plano | Control |
| Tipo | **Código**: Open Policy Agent (Rego). Sin LLM |
| Autoridad | **Decide** `allow` / `deny` / `escalate` sobre transiciones y acciones |

## Principios
- Es la pieza central de **P1** ([PRINCIPIOS.md](../PRINCIPIOS.md)): decide solo con reglas y datos verificados.
- Las políticas están **versionadas en Git** (`policies/`), con **CODEOWNERS humano**. Ningún agente puede aprobar un cambio de política, ni siquiera el QE, que es quien las propone.
- Cada decisión devuelve su motivo y la versión de la política, y se registra.
- Las políticas se testean (`opa test`) como cualquier código.

## Catálogo de políticas

| ID | Política | Condición |
|---|---|---|
| POL-001 | Requirement completeness | No se aprueba una historia sin requisitos ni AC (C07 PASS) |
| POL-002 | Test traceability | Toda historia desarrollable tiene una `C08 QualityStrategy` que cubre cada AC |
| POL-003 | PR validation | No hay merge sin los quality gates obligatorios del nivel |
| POL-004 | Independent QA | No se acepta una implementación solo con tests del Developer; C13 debe incluir evidencias `produced_by: qe-*` |
| POL-005 | Jira traceability | Cada PR está vinculada a su issue y a sus requisitos |
| POL-006 | Version integrity | Cada evidencia identifica commit, spec, dataset y harness; un push nuevo invalida C13 |
| POL-007 | Defect management | Todo defecto confirmado genera o actualiza un C22 / issue de Jira |
| POL-008 | Release readiness | No hay release sin C19 PASS y C20 con todas las evidencias |
| POL-009 | Security | Una vulnerabilidad `critical` implica ESCALATE; nunca se ignora automáticamente |
| POL-010 | Human escalation | Las excepciones de alto riesgo y los waivers exigen C18 |
| **POL-011** | **Model independence** *(hipótesis en medición)* | `verifier_model ≠ developer_model`; `spec_reviewer_model ≠ po_model`; `judge_model ≠ evaluated_model`. Se mantiene mientras el benchmark no demuestre que no aporta (ver `model-router.md`). La regla del juez es permanente |
| **POL-012** | **Absence of evidence** | Un requisito `NOT_VERIFIED` o `BLOCKED` nunca cuenta como superado; uno `critical` sin verificar bloquea el merge |
| **POL-013** | **Rigor floor** | `nivel ≥ suelo`; solo el humano puede bajar un nivel |
| **POL-014** | **Self-governance** | Ningún agente puede modificar `policies/`, `routing.yaml`, los límites de autonomía ni los datasets de evaluación sin C18 |
| **POL-015** | **Agent change promotion** | Un cambio de modelo, prompt, tool o harness requiere un C23 sin degradación y un C18 |
| **POL-016** | **Source grounding** | Cada `REQ` de C04 tiene un `source_ref` con una **cita literal** que existe en la fuente (lo comprueba un script, no un LLM). Si la cita no aparece, el requisito se rechaza |
| ~~POL-017~~ | ~~Spec sampling~~ *(retirada 2026-12-08)* | Sustituida por la lectura independiente del QE (POL-022). El humano solo ve la spec si PO y QE no coinciden tras 3 rondas |
| **POL-018** | **Scope isolation** | No se pasa a `IMPLEMENTING` si hay una reserva de escritura incompatible sobre los mismos componentes ([concurrency.md](concurrency.md)) |
| **POL-019** | **Evidence provenance** | Los campos de C13/C15 con `provenance: harness` (cifras, estados por requisito, resultados) deben venir firmados por el harness o la CI. Si los escribe un LLM, deny |
| **POL-020** | **L0 allowlist** | L0 solo si el diff real cumple la allowlist determinista (rutas y tamaño). Si no, pasa a L1 y se cancela el auto-merge |
| **POL-021** | **Context isolation** (P2) | El Registry nunca entrega campos `argument` a un consumidor con permiso `verify` o `validate` |
| **POL-022** | **Blind-first** (P2) | C07 y C13 sin una derivación o ejecución ciega previa registrada ⇒ rechazados |
| **POL-023** | **Stateless agents** (P2) | Cada invocación tiene un `session_id` nuevo; no se reutilizan sesiones ni historial |
| **POL-024** | **Verified claims** (P0) | Ningún contrato se acepta sin pasar su Contract Verifier; un `false_claim` ⇒ rechazo |
| **POL-025** | **QE on every handoff** (P3) | Ninguna transición entre agentes sin el control del QE que corresponde a ese tipo de artefacto |
| **POL-026** | **Canary integrity** (P0) | Un C13 de un item con canarios no detectados es inválido |
| **POL-027** | **No reputation** (P0) | La profundidad de verificación depende solo del nivel y del riesgo, nunca del historial del agente |
| **POL-028** | **Deterministic control plane** (P1) | Ningún componente del control plane invoca un LLM; el *replay test* de decisiones debe pasar en la CI |

## Gates por nivel

```yaml
# policies/data/levels.yaml (lo consume Rego)
levels:
  L0: { required_contracts: [C11, C13],                    qe_checks: [lint, unit, sast],                                    human: [] }
  L1: { required_contracts: [C04, C07, C08, C11, C13],     qe_checks: [acceptance, targeted_regression],                     human: [] }
  L2: { required_contracts: [C04, C07, C08, C09, C11, C13], qe_checks: [acceptance, regression, contract, property, invariant], human: [] }
  L3: { required_contracts: [C04, C07, C08, C09, C11, C13, C19], qe_checks: [..., mutation, performance, security, exploratory],
        human: [spec_approval, release_approval] }
  L4: { required_contracts: [..., C21],                     qe_checks: [..., second_independent_verifier],
        human: [spec_approval, design_approval, release_approval, rollout_approval] }
```

## Suelo de rigor (extracto)

```rego
package factory.rigor

import rego.v1

floors contains 4 if input.touches.data_migration_irreversible
floors contains 4 if some p in input.touches.paths; glob.match("security/crypto/**", [], p)
floors contains 3 if some d in input.data_classes; d in {"PII", "PAYMENT", "CREDENTIALS"}
floors contains 3 if input.touches.public_api_contract
floors contains 3 if input.touches.auth
floors contains 2 if count(input.touches.modules) > 2
floors contains 2 if input.error_budget_remaining < 0.25
floors contains 1 if input.type == "feature"
# Anti-gaming: varios items relacionados en 24 h se evalúan como uno solo
floors contains f if { f := max(input.related_items_aggregate.floors) }
floors contains 0

floor := max(floors)
```

## Allowlist de L0 (POL-020, extracto)

```rego
package factory.l0

import rego.v1

allowed_globs := ["docs/**", "**/*.md", "locales/**", "config/public/**"]

path_allowed(p) if some g in allowed_globs; glob.match(g, ["/"], p)

l0_eligible if {
    every p in input.diff.paths { path_allowed(p) }
    input.diff.lines_changed <= 50
    count(input.diff.dependency_changes) == 0
}
l0_eligible if {
    # bump patch de una dependencia que está en la allowlist, sin más cambios
    count(input.diff.paths) <= 2
    every d in input.diff.dependency_changes { d.kind == "patch"; d.in_allowlist }
}
```

En la fase provisional se evalúa con el diff **estimado** por el sondeo de impacto. En la vinculante, con el diff **real**: si deja de ser elegible, el item pasa a L1.

## Merge gate (extracto)

```rego
package factory.merge

import rego.v1

deny contains "qa_not_passed" if input.c13.assessment.recommendation != "PASS"
deny contains "stale_evidence" if input.c13.source.commit_sha != input.pr.head_sha
deny contains "unverified_critical_requirement" if {
    some r in input.c13.requirements
    r.criticality == "critical"
    r.status in {"NOT_VERIFIED", "BLOCKED"}
}
deny contains "no_independent_tests" if count([e | some e in input.c13.evidence; startswith(e.produced_by, "qe-")]) == 0
deny contains "model_not_independent" if {
    data.hypotheses.POL011.enabled
    input.c13.producer_model == input.c11.producer_model
}
deny contains "llm_authored_evidence" if {
    some field in input.c13.provenance
    field.required == "harness"
    field.actual != "harness"
}
deny contains "holdout_not_executed" if input.c13.results.tests.holdout.executed == 0
escalate contains "critical_security" if input.c13.results.security.critical > 0
```
