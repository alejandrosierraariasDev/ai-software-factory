# C20 — ReleaseReadinessReport

| Campo | Valor |
|---|---|
| Productor | QE-A4c Release & Production Quality (con los datos operativos del motor de métricas) |
| Consumidores | Núcleo (validate), Humano (approve en L3+ vía C17/C18) |
| Niveles | Por release |
| Estado del workflow | `RELEASE_QUALITY` → `DEPLOYED` (decide el orquestador por reglas; `ESCALATED` solo si QE y reglas discrepan tras un segundo QE) |

## Propósito
Combinar la calidad (C19) con la salud de la entrega y la operación para **recomendar** (no autorizar) la release.

## Payload
```yaml
release_readiness:
  release: "2.4.0"
  quality_assessment_ref: C19@version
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

## Validación
- POL-008: C19 PASS.
- Si `error_budget_remaining` está por debajo del umbral del servicio ⇒ NOT_READY o ESCALATE (según la política).
- L3+ ⇒ requiere un C18 `release_approval`.
- Los datos numéricos vienen del motor de métricas (código); el LLM solo redacta.
