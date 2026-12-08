# C25 — StatusReport

| Campo | Valor |
|---|---|
| Productor | Cualquier agente o instancia |
| Consumidores | Workflow Engine (contadores de coste y progreso), Exception Handler (bloqueos), QE-A4d (trazas), Motor de métricas |
| Naturaleza | **Operativo**, no gobernado: no dispara transiciones ni se aprueba |

## Propósito
Dar al control plane **visibilidad global sin contexto global**: estado, progreso y bloqueos, sin el razonamiento privado del agente.

## Payload
```yaml
status:
  agent: software-engineer
  task: PROJ-101
  status: STARTED | IN_PROGRESS | BLOCKED | IMPLEMENTATION_COMPLETED | FAILED
  progress: string                      # breve
  evidence:                             # solo referencias
    pull_request: "PR #42"
    commit_sha: abc123
  pending: [independent_qa_validation]
  blockers: [ { kind: tool_failure | missing_context | ambiguity | budget, detail: string } ]
  usage: { tokens_in: int, tokens_out: int, cost_usd: number, elapsed_s: int }
```

## Reglas
- No contiene razonamiento ni texto de otros agentes.
- Un `status: IMPLEMENTATION_COMPLETED` **no** equivale a un C11: el avance solo ocurre con contratos gobernados.
