# C12 — IndependentVerificationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine |
| Consumidores | QE-A4b (read, verify); en L4, también el 2º verificador (otro proveedor, ciego) |
| Niveles | Todos (en L0 solo ejecuta los gates de CI) |
| Estado del workflow | → `VERIFYING` |

## Propósito
Pedir la verificación independiente de un **commit exacto** contra la baseline aprobada.

## Payload
```yaml
verification_request:
  mode: initial | reverification
  baseline:
    spec_ref: C04@version
    design_ref: C09@version | null
    strategy_ref: C08@version           # vista full, con los tests reservados
  scope_ids: [REQ-..., TC-...] | all    # re-verificación limitada por ID o por impacto
  target:
    submission_ref: C11@version          # vista structured
    pull_request: 45
    commit_sha: abc123
    previous_commit_sha: string | null   # en re-verificación, para el análisis de impacto
  previous_report_ref: C13@version | null
  open_findings: [FIND-...]              # en re-verificación
  harness_version: "2.1.0"
  environment: staging
  limits: { budget_usd: number, timeout_minutes: int }
  verifier_model_constraint: "!= <developer_model>"   # POL-011
```

## Relaciones
- **Respuesta esperada:** C13 (initial) o C15 (reverification).
