# C21 — ProductionQualityReport

| Campo | Valor |
|---|---|
| Productor | QE-A4c |
| Consumidores | Núcleo (read), Motor de métricas (read), Humano (read), QE-A4d y A4e (read: mejora continua) |
| Niveles | Después de cada deploy; obligatorio en L4 (criterios de canary y rollout) |
| Estado del workflow | `DEPLOYED` → `PRODUCTION_VALIDATION` |

## Propósito
Demostrar que la calidad **se mantiene en producción** y, cuando no es así, identificar **qué mecanismo de la fábrica falló**.

## Payload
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
    - defect_ref: C22@v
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

## Reglas
- QE-A4c **recomienda** rollback; no lo ejecuta.
- Cada defecto escapado necesita una `improvement_action` sobre **el mecanismo**, no solo un arreglo del código.
- Una `improvement_action` dirigida a `policy` o `classifier` se convierte en C17 (decisión humana).
