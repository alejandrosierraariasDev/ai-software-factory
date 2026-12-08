# C10 — ApprovedImplementationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine |
| Consumidores | Developer (read, implement) |
| Niveles | Todos |
| Estado del workflow | → `IMPLEMENTING` |

## Propósito
Autorizar formalmente la implementación. Solo se emite si los contratos previos exigidos por el nivel están `APPROVED`.

## Payload
```yaml
implementation_request:
  spec_ref: C04@version | null          # null en L0 (basta con el ticket)
  design_ref: C09@version | null
  strategy_ref: C08@version             # el Developer recibe developer_view
  rigor_ref: C02@version
  repository: string
  base_branch: main
  branch_name: feat/PROJ-101
  definition_of_done: [string]
  dependency_allowlist_ref: uri
  limits:
    budget_usd: number
    max_remediations: int
    max_diff_factor: 3 | 2              # frente a la estimación; si se supera, C16
    timeout_minutes: int
```

## Validación (precondición, Policy Engine)
- Para L1+: C04 APPROVED y C07 PASS. Para L2+: también C09 APPROVED. Para L3+: también C18 de aprobación de la spec. Para L4: también C18 de aprobación del diseño. Siempre: C08 APPROVED.

## Relaciones
- **Respuesta esperada:** C11.
