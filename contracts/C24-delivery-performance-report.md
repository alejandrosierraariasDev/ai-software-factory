# C24 — DeliveryPerformanceReport

| Campo | Valor |
|---|---|
| Productor | Motor de métricas (cifras, código) + QE-A4c (interpretación, cada afirmación cita una métrica) |
| Consumidores | Humano (informativo, vía Human Gateway), QE-A4e, Rigor Engine (calibración, vía decisión humana) |
| Frecuencia | Por iteración + tendencias periódicas |

## Propósito
Medir si la fábrica **mejora** o solo produce más, y alimentar la calibración del rigor adaptativo.

## Payload
```yaml
delivery_performance:
  iteration: "2026-S49"
  metric_definitions_version: string    # denominadores, ventanas y fuentes versionados
  dora: { deployment_frequency, change_lead_time, failed_deployment_recovery_time, change_fail_rate, deployment_rework_rate }
  flow: { throughput, cycle_time, e2e_lead_time, blocked_time, wip, time_per_phase: {po, spec_review, design, dev, qe, remediation, release} }
  quality:                              # definiciones del QE (A4e); calculadas aquí
    requirements_coverage: number
    ac_pass_rate: number
    mutation_score: number
    defect_escape_rate: number
    flaky_test_rate: number
    reopened_defect_rate: number
  reliability: { availability, slo_compliance, error_budget_consumption, incidents }
  agents: { per_agent: [ { agent, task_success, retry_rate, escalation_rate, cost_per_story } ] }
  adaptive_sdd:
    items_per_level: { L0: int, L1: int, L2: int, L3: int, L4: int }
    reclassifications_up: int
    downgrades_by_human: int
    cost_per_level_usd: { ... }
    escaped_defects_per_level: { ... }   # input clave para recalibrar los suelos
  quality_annex_ref: uri                 # informe de calidad de dirección (A4e)
  narrative: string                      # cada afirmación cita una métrica por ID
  recommendations: [ { change: string, evidence: [metric_id], requires_human_decision: true } ]
```

## Reglas
- El LLM **no calcula**: recibe las cifras ya calculadas y las cita.
- Las métricas sirven para mejorar el sistema, no para premiar o penalizar a agentes o personas.
