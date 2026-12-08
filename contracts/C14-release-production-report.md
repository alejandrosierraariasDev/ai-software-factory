# C14 — ReleaseAndProductionReport — release y producción (QE-A4c)

Un solo contrato con varias **variantes**; cada variante comparte el sobre común ([envelope.md](envelope.md)).

## Variante: ReleaseQualityAssessment

| Campo | Valor |
|---|---|
| Productor | QE-A4c Release & Production Quality |
| Consumidores | Núcleo (validate), QE-A4c (lo integra en C14), Humano (read, L3+) |
| Niveles | Por release (obligatorio si la release contiene algún item L3+) |
| Estado del workflow | `MERGED` → `RELEASE_QUALITY` |

### Propósito
Dar el veredicto **de calidad** sobre una release completa. Es distinto de la readiness global (C14), que añade DORA, el error budget y los aspectos operativos.

### Payload
```yaml
release_quality_assessment:
  release: "2.4.0"
  items: [ { work_item: PROJ-101, rigor_level: 2, final_report_ref: C10@v | C10@v } ]
  requirements_summary:
    total: 48
    verified_passed: 47
    not_verified: 0
    blocked: 0
    not_applicable: 1                   # con justificación
  open_defects:
    - { ref: C15-DEF-0091, severity: medium, blocking_scope: production, accepted_by: C13@v | null }
  release_regression: { executed: bool, report_ref: uri, result: PASSED | FAILED }
  smoke_plan_ref: uri
  waivers_in_effect: [C13@v]
  residual_risks: [ { description: string, level: low | medium | high } ]
  recommendation: PASS | FAIL | ESCALATE
  reason: string
```

### Validación
- POL-008 y POL-012: `not_verified == 0` y `blocked == 0` para los requisitos críticos de la release.
- Un defecto abierto con `blocking_scope ∈ {release, production}` sin C13 ⇒ FAIL.
- Una regresión de release no ejecutada ⇒ FAIL (la ausencia de evidencia no es éxito).

### Relaciones
- **Depende de:** los C10 finales de los items, C15 abiertos y C13 de waivers.
- **Lo consume:** C14.

## Variante: ReleaseReadinessReport

| Campo | Valor |
|---|---|
| Productor | QE-A4c Release & Production Quality (con los datos operativos del motor de métricas) |
| Consumidores | Núcleo (validate), Humano (approve en L3+ vía C13) |
| Niveles | Por release |
| Estado del workflow | `RELEASE_QUALITY` → `DEPLOYED` (decide el orquestador por reglas; `ESCALATED` solo si QE y reglas discrepan tras un segundo QE) |

### Propósito
Combinar la calidad (C14) con la salud de la entrega y la operación para **recomendar** (no autorizar) la release.

### Payload
```yaml
release_readiness:
  release: "2.4.0"
  quality_assessment_ref: C14@version
  delivery:
    change_lead_time_p50_h: number
    change_fail_rate_30d: number
    deployment_rework_rate_30d: number
  reliability:
    error_budget_remaining: 0.0-1.0
    open_incidents: [ { id: string, severity: string } ]
    slo_compliance_30d: number
  operational:
    rollback_plan_ref: uri | null       # obligatorio si hay items L4
    deployment_strategy: canary | staged | blue_green | direct
    on_call_ready: bool
  recommendation: READY | NOT_READY | READY_WITH_CONDITIONS
  conditions: [string]
  reasons: [string]                     # cada afirmación cita una métrica o un evento por ID
```

### Validación
- POL-008: C14 PASS.
- Si `error_budget_remaining` está por debajo del umbral del servicio ⇒ NOT_READY o ESCALATE (según la política).
- L3+ ⇒ requiere un C13 `release_approval`.
- Los datos numéricos vienen del motor de métricas (código); el LLM solo redacta.

## Variante: ProductionQualityReport

| Campo | Valor |
|---|---|
| Productor | QE-A4c |
| Consumidores | Núcleo (read), Motor de métricas (read), Humano (read), QE-A4d y A4e (read: mejora continua) |
| Niveles | Después de cada deploy; obligatorio en L4 (criterios de canary y rollout) |
| Estado del workflow | `DEPLOYED` → `PRODUCTION_VALIDATION` |

### Propósito
Demostrar que la calidad **se mantiene en producción** y, cuando no es así, identificar **qué mecanismo de la fábrica falló**.

### Payload
```yaml
production_quality_report:
  release: "2.4.0"
  window: { from: datetime, to: datetime }
  post_deploy_validation:
    health_checks: PASSED | FAILED
    smoke_tests: { executed: int, passed: int, report_ref: uri }
    critical_integrations: [ { name: string, status: PASSED | FAILED } ]
    user_journeys: [ { journey: string, success_rate: number } ]
    latency: [ { endpoint: string, p95_ms: number, slo: string } ]
    data_consistency_checks: PASSED | FAILED | NOT_EXECUTED
  canary:                               # L4
    stage: string
    error_rate_delta: number
    recommendation: promote | hold | rollback
  escaped_defects:
    - defect_ref: C15@v
      requirement: REQ-...
      commit_sha: string
      release: string
      test_that_should_have_caught: TC-... | none
      escaped_at_phase: specification | design | implementation | verification | gate | classification
      factory_root_cause: missing_requirement | missing_scenario | bad_test_design | insufficient_dataset
                          | harness_gap | dev_misinterpretation | gate_bypass | under_classification
      improvement_action: { owner: A1 | A4a | A4b | A4e | policy | classifier, description: string, status: open | done }
  recommendation: HEALTHY | DEGRADED | ROLLBACK_RECOMMENDED
```

### Reglas
- QE-A4c **recomienda** rollback; no lo ejecuta.
- Cada defecto escapado necesita una `improvement_action` sobre **el mecanismo**, no solo un arreglo del código.
- Una `improvement_action` dirigida a `policy` o `classifier` se convierte en C13 (decisión humana).
