# C16 — ReclassificationRequest

| Campo | Valor |
|---|---|
| Productor | Cualquier agente (PO, Architect, Developer, QE-*), Workflow Engine, Motor de métricas (error budget) |
| Consumidores | Rigor Engine (determinista), Núcleo (validate) |
| Niveles | Todos |
| Estado del workflow | → `RECLASSIFY` |

## Propósito
Subir el nivel de rigor **en vuelo** cuando aparece riesgo que no se conocía. Es la pieza que hace *adaptativo* al SDD.

## Payload
```yaml
reclassification:
  current_level: 0-4
  requested_direction: up | down        # down ⇒ siempre requiere C18
  signal: technical_deviation | design_risk | aggregate_requirement_risk | high_severity_defect
          | diff_exceeds_estimate | remediation_exhausted | error_budget_exhausted | other
  facts:                                # hechos verificables, no opiniones
    - { kind: path_touched, value: "migrations/0042_drop_column.py" }
    - { kind: data_class, value: PII }
  evidence_refs: [C11@v, C13@v, ...]
  rationale: string                    # argument: lo ve el humano, no el Rigor Engine (que solo usa los facts)
```

## Reglas
- **Subir:** el Rigor Engine recalcula C02 con los `facts` y, si el nuevo nivel es mayor, el núcleo lo aplica sin humano. Se reutiliza lo ya hecho y se añaden los contratos que falten.
- **Bajar:** nunca automático. Pasa por C17 → C18.
- Si un item ya está en L4 y llega otra señal de subida ⇒ ESCALATE.
