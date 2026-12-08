# C18 — HumanDecisionRecord

| Campo | Valor |
|---|---|
| Productor | Humano (vía Human Gateway) |
| Consumidores | Núcleo (authorize_transition), el solicitante, todos los que referencien la decisión (read) |
| Niveles | Por escalado y aprobaciones humanas |
| Inmutable | **Sí, siempre.** Firmado |

## Propósito
Dejar constancia auditable de **quién** decidió **qué**, **por qué** y **con qué evidencia**. Es la *human accountability* del principio arquitectónico.

## Payload
```yaml
human_decision:
  decision_request_ref: C17@version
  decided_by: { identity: string, role: factory-owner | security-approver | ... }
  option_chosen: A
  custom_instruction: string | null
  justification: string                 # obligatoria
  conditions: [string]                  # p.ej. "waiver válido hasta la release 2.4"
  waiver:                               # si aplica
    policy_id: POL-009
    finding_ids: [FIND-...]
    expires_at: datetime
    compensating_controls: [string]
  signature: string
  decided_at: datetime
```

## Validación
- El Human Gateway comprueba que `role` es suficiente para el `kind` de C17.
- Los waivers caducan (`expires_at` obligatorio) y quedan **anotados** en C13, C19 y C20.

## Relaciones
- **Desbloquea:** la transición suspendida.
- Una decisión `level_downgrade` produce un nuevo C02.
