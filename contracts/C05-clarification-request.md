# C05 — ClarificationRequest

| Campo | Valor |
|---|---|
| Productor | PO, Architect o Developer |
| Consumidores | Núcleo → **Humano** (ambigüedad de negocio, vía C13) o **PO** (técnica/de spec) |
| Niveles | L1–L4 |
| Estado del workflow | Suspende el item en el estado actual hasta que se resuelve |

## Propósito
Convertir una ambigüedad en una **pregunta explícita**, en lugar de que el agente la resuelva suponiendo.

## Payload
```yaml
clarification:
  raised_by: product-owner | solution-architect | software-engineer
  kind: business | specification | technical_feasibility
  refs: [REQ-..., AC-..., ASM-...]
  question: string
  why_it_matters: string
  options: [ { id: A, description: string, impact: string } ]   # opcional
  blocking: bool
resolution:                       # lo rellena quien responde
  answered_by: human | product-owner
  answer: string
  decision_record_ref: C13@version | null
  spec_change_required: bool      # true ⇒ nueva versión de C04
```

## Enrutado (Workflow Engine)
| `kind` | Destino |
|---|---|
| `business` | Humano (C13 → C13) |
| `specification` | PO (nueva versión de C04) |
| `technical_feasibility` | PO + Architect; si cambia el alcance, al humano |

## Relaciones
- Una resolución con `spec_change_required: true` produce un C04 nuevo, con su invalidación en cascada.
