# C01 — WorkItemIntake

| Campo | Valor |
|---|---|
| Productor | Humano o Jira (webhook) |
| Consumidores | Rigor Engine (read), PO (read, ≥L1) |
| Niveles | Todos |
| Estado del workflow | → `TRIAGE` |

## Propósito
Es el punto de entrada de cualquier trabajo a la fábrica. Normaliza la petición para que el Classifier pueda asignarle un nivel.

## Payload
```yaml
work_item:
  jira_key: PROJ-101
  type: feature | bugfix | chore | dependency | incident_fix | spike
  title: string
  description: string
  requested_by: string
  business_priority: low | medium | high | critical
  sources:                       # material para el PO
    - { kind: meet_transcript | notes | doc | ticket, uri: string }
  hints:                         # opcionales; el Classifier no se fía de ellos sin verificar
    estimated_modules: [string]
    data_classes: [PII | PAYMENT | CREDENTIALS | NONE]
    touches_public_api: bool
  related_items: [jira_key]      # para la regla anti-gaming
  deadline: date | null
```

## Validación
- `jira_key` existe y no tiene otro item activo en la fábrica.
- Las `sources` son accesibles con los permisos del PO.

## Relaciones
- **Produce:** el disparo del Classifier → C02.
- Toda la cadena de trazabilidad nace aquí.
