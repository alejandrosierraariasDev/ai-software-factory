# C15 — DefectReport

| Campo | Valor |
|---|---|
| Productor | QE-A4b (verificación) · QE-A4c (producción) |
| Consumidores | Núcleo (validate: ¿bloquea?), Jira (sync), Motor de métricas (read), Developer (vía C11), QE-A4d (read) |
| Niveles | Todos |

## Propósito
Gestionar los defectos con trazabilidad completa (POL-007), siguiendo el flujo de bugs del documento original.

## Payload
```yaml
defect:
  id: DEF-0091
  jira_issue: PROJ-140
  detected_by: qe-independent-verifier | qe-release-production | customer | monitoring
  detected_in: verification | release_regression | production
  title: string
  severity: blocker | critical | high | medium | low
  blocking_scope: development | merge | release | production
  priority: p0 | p1 | p2 | p3           # se asigna por reglas
  links:
    requirement: REQ-...
    story: US-...
    pull_request: 45
    commit_sha: abc123
    release: "2.4.0" | null
  reproduction: { steps: [string], evidence_ref: uri }
  status: open | in_remediation | fixed_pending_verification | verified_closed | reopened | deferred
  closure_evidence_ref: C10@v | null    # solo se cierra con evidencia de re-verificación
```

## Flujo
1. Lo detecta QE o producción.
2. Se registra en Jira.
3. Se le asignan prioridad e impacto mediante reglas.
4. El Policy Engine decide si bloquea, según `blocking_scope`.
5. Se vincula a historia, PR, commit y release.
6. Se crea la tarea de corrección.
7. Se emite C11.
8. El Developer implementa la corrección.
9. QE-A4b verifica y ejecuta la regresión por riesgo (C10).
10. Se actualiza Jira.
11. Se recalculan las métricas.

**Solo se cierra con evidencia** (`closure_evidence_ref`). Un defecto `deferred` necesita un C13 si su `blocking_scope` es `release` o `production`.
