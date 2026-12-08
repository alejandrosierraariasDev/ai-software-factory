# C08 — QualityStrategy

| Campo | Valor |
|---|---|
| Productor | QE-A4a (L1–L4) · plantilla determinista de CI (L0) |
| Consumidores | QE-A4b (read, view `full`), Developer (read, solo **`developer_view`**: ningún test), Núcleo (validate), Motor de métricas (read) |
| Niveles | Todos |
| Estado del workflow | `QUALITY_STRATEGY` → `IMPLEMENTING` |

## Propósito
Convertir requisitos, riesgos y políticas en una **estrategia de verificación ejecutable**, escrita **antes del código** (independencia de criterio).

## Payload (vista `full`)
```yaml
quality_strategy:
  id: QS-101
  spec_ref: C04@version
  design_ref: C09@version | null
  rigor_ref: C02@version

  risk_assessment:                  # dominio 2: granularidad por requisito o componente
    taxonomy_version: string
    items:
      - ref: REQ-PAY-003
        dimensions: { business_impact: 4, failure_probability: 2, data_exposure: 3, security: 3,
                      technical_complexity: 2, dependencies: 1, reversibility: 4, operational_impact: 3 }
        level: low | medium | high | critical
    aggregate_exceeds_rigor_level: bool    # true ⇒ C16

  test_levels: [static, unit, component, integration, api, contract, e2e, regression,
                smoke, exploratory, performance, security, resilience]
  techniques: [property_based, mutation, fuzz, metamorphic, differential, invariant]

  visibility: hidden                # TODOS los tests del QE están ocultos al Developer (decisión 2026-12-08)
  test_cases:
    - id: TC-AUTH-014
      requirement_ids: [REQ-AUTH-001]
      spec_trace:                     # para resolver disputas: de dónde sale lo que el test espera
        acceptance_criterion: AC-AUTH-001-2
        gherkin_example: SC-AUTH-001-2   # escenario o ejemplo concreto de la spec
        expected_from_spec: "mensaje 'Credenciales inválidas' y HTTP 401"
      ac_ids: [AC-AUTH-001-2]
      title: Reject invalid credentials
      type: positive | negative | edge | boundary | exception | concurrency | recovery
      level: api
      priority: high
      preconditions: [ { user_exists: true } ]
      steps: [ { action: submit_login, username: valid_user, password: invalid_password } ]
      expected_result: { http_status: 401, authenticated: false, session_created: false }
      dataset: auth-users@v3
      evidence_required: [execution_result, response_payload]

  invariant_checks:
    - invariant: INV-PAY-004
      technique: property_based
      property: "∀ secuencia de operaciones concurrentes: balance >= 0"
      runs: 1000

  nfr_checks:
    - nfr: NFR-AUTH-001
      tool: k6
      threshold: "p95 < 300ms @ 200 rps"

  pyramid_rationale: string         # distribución para este cambio; sin porcentajes universales
  datasets: [ { id: auth-users, version: v3, kind: synthetic | anonymized | authorized_real } ]
  environments: [ { name: staging, parity_gaps: [string] } ]
  regression_selection:
    strategy: impact_based
    criteria: [changed_files, components, linked_requirements, risk, defect_history]
  thresholds:
    mutation_score_min: 0.70        # L3+, calculado SOLO sobre las líneas del diff
    flaky_tolerance: 0
  gates: [specification, ci, security, qa, merge]
  evidence_required_per_requirement: [execution_result, commit_sha, spec_version]
```

## Vista `developer_view` (la que recibe el Developer)
```yaml
developer_view:
  required_test_levels_for_dev: [unit, integration]   # los escribe el propio Developer
  gates: [ci, security, qa, merge]
  evidence_dev_must_provide: [ci_run, unit_results, integration_results, coverage_report]
  nfr_targets: [ { nfr: NFR-AUTH-001, threshold: "p95 < 300ms" } ]
  hidden_notice: "Todos los tests de aceptación del QE están ocultos. Un fallo se comunica por comportamiento (requisito, entrada, esperado, obtenido), nunca con el test."
  # SIN test_cases, SIN invariant_checks, SIN datasets
```

### Por qué el Developer no ve ningún test del QE
- Si ve tests, tiende a programar **para pasarlos** en vez de para cumplir la spec.
- Al no verlos, su única guía es la **spec** (y el diseño) y sus **propios tests unitarios y de integración**: es una segunda lectura independiente de los requisitos.
- **Coste asumido:** más fallos en la primera verificación. Se mitiga con: spec y diseño más precisos (escenarios con ejemplos concretos), sus propios tests y un aviso por comportamiento en cada push si un test oculto falla repetidamente.

## Validación
- POL-002: cada AC, invariante y RNF de C04 aparece en al menos un `test_case`, `invariant_check` o `nfr_check`.
- Las técnicas cubren el mínimo de `C02.derived.qe_checks`. **Se pueden ampliar, nunca recortar.**
- Los datasets referenciados existen y están versionados.
- Cada `test_case` tiene `spec_trace`: lo que espera el test debe salir **literalmente** de un criterio o escenario de la spec (lo comprueba un script). Un test sin traza se rechaza.
- La materialización de los tests **empieza en paralelo** con la implementación (estado `BUILD_AND_TEST`).
- L3+: `mutation` se aplica **solo a las líneas del diff**.

## Relaciones
- **Depende de:** C04, C09 (L2+) y C02.
- **Nueva versión:** invalida **solo** los resultados de C13/C15 de los `TC-*` modificados ([invalidación por ID](README.md#invalidación-por-id)).
- Si `aggregate_exceeds_rigor_level` es true ⇒ C16.
