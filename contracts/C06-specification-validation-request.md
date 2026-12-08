# C06 — SpecificationValidationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine (cuando el PO entrega C04) |
| Consumidores | QE-A4a (read, validate) |
| Niveles | L1–L4 |
| Estado del workflow | → `SPEC_REVIEW` |

## Propósito
Pedir al QE que valide la especificación **antes** del desarrollo. El material de origen lo describe como "PO → QE", pero en esta arquitectura lo emite el núcleo, para mantener el hub-and-spoke.

## Payload
```yaml
validation_request:
  spec_ref: C04@version
  rigor_ref: C02@version
  related_specs: [C04-id@version]
  defect_history_refs: [C22-id]       # defectos previos del área
  quality_policy_version: string       # checklist aplicable al nivel
  round: int
  max_rounds: int
```

## Relaciones
- **Depende de:** C04 y C02.
- **Respuesta esperada:** C07.
