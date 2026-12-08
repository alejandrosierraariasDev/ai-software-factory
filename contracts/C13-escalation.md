# C13 — Escalation — escalado a una persona y su decisión

Un solo contrato con varias **variantes**; cada variante comparte el sobre común ([envelope.md](envelope.md)).

## Variante: DecisionRequest

| Campo | Valor |
|---|---|
| Productor | **Exception Handler** (plantilla determinista, sin LLM) |
| Consumidores | Human Gateway → Humano (read, decide) |
| Niveles | Por escalado; obligatorio en las aprobaciones humanas de L3–L4 |
| Estado del workflow | → `ESCALATED` / `HUMAN_*` (suspendido con checkpoint) |

### Propósito
Presentar al humano **una decisión concreta**, con opciones, riesgo, coste y evidencia. No es un volcado de estado.

### Payload
```yaml
decision_request:
  id: DEC-0042
  work_item: PAY-311
  rigor_level: 3
  kind: escalation | spec_approval | design_approval | release_approval | rollout_approval
        | waiver | level_downgrade | budget_increase | policy_change | agent_change_promotion
  reason: retry_limit_exceeded | critical_security | ambiguous_requirement | verifier_disagreement
          | false_claim_repeated | verifier_untrusted | unclassified_exception | budget_threshold | error_budget | ...
  question: "QE-A4b rechaza 2 veces por violación de INV-PAY-04 (saldo nunca negativo) en concurrencia."
  options:                              # mínimo 2, cada una con riesgo y coste
    - { id: A, action: "Escalar a L4: rediseño con Architect (Fable) y bloqueo optimista", risk: low, estimated_cost_usd: 18 }
    - { id: B, action: "Waiver temporal + feature flag desactivado en producción", risk: high, estimated_cost_usd: 0 }
    - { id: C, action: "Cancelar el item", risk: none, estimated_cost_usd: 0 }
  recommendation: A
  recommendation_source: exceptions.yaml#row-7   # la recomendación sale de la tabla, no de un LLM
  evidence: [QER-311-v2, QER-311-v3, mutation-report-311]
  required_role: factory-owner | security-approver | product-owner-human
  sla: 24h
```

### Reglas
- Mínimo dos opciones, cada una con riesgo y coste (para evitar sesgo hacia la recomendación).
- Si vence el SLA: recordatorio y luego cancelación segura. **Nunca se aprueba por silencio.**

### Relaciones
- **Respuesta esperada:** C13.

## Variante: HumanDecisionRecord

| Campo | Valor |
|---|---|
| Productor | Humano (vía Human Gateway) |
| Consumidores | Núcleo (authorize_transition), el solicitante, todos los que referencien la decisión (read) |
| Niveles | Por escalado y aprobaciones humanas |
| Inmutable | **Sí, siempre.** Firmado |

### Propósito
Dejar constancia auditable de **quién** decidió **qué**, **por qué** y **con qué evidencia**. Es la *human accountability* del principio arquitectónico.

### Payload
```yaml
human_decision:
  decision_request_ref: C13@version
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

### Validación
- El Human Gateway comprueba que `role` es suficiente para el `kind` de C13.
- Los waivers caducan (`expires_at` obligatorio) y quedan **anotados** en C10, C14.

### Relaciones
- **Desbloquea:** la transición suspendida.
- Una decisión `level_downgrade` produce un nuevo C02.
