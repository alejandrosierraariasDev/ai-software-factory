# C03 — SpecificationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine (plantilla determinista) |
| Consumidores | PO (read, implement) |
| Niveles | L1–L4 |
| Estado del workflow | → `SPECIFYING` |

## Propósito
Encargar al PO la especificación, con el alcance de artefactos que exige el nivel.

## Payload
```yaml
request:
  work_item_ref: C01@version
  rigor_ref: C02@version
  required_artifacts:              # según el nivel
    user_story: true
    acceptance_criteria: true
    gherkin_min_scenarios: 1 | 3 | ...
    nfr: bool                      # L2+
    business_invariants: bool      # L3+
    rollback_business_criteria: bool   # L4
  authorized_sources: [uri]        # lo que el PO puede leer
  related_specs: [C04-id@version]
  prior_feedback_ref: C07@version | null   # si es una ronda posterior a un FAIL
  round: int
  max_rounds: int
```

## Relaciones
- **Depende de:** C01, C02 y, en rondas posteriores, C07.
- **Respuesta esperada:** C04 (o C05 si hay ambigüedad).
