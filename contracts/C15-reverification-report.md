# C15 — ReverificationReport

| Campo | Valor |
|---|---|
| Productor | QE-A4b |
| Consumidores | Policy Engine (validate), Exception Handler (read), Motor de métricas (read), QE-A4d (read) |
| Niveles | Todos |
| Estado del workflow | `VERIFYING` (modo reverification) → `GOVERNANCE_GATE` |

## Propósito
Comprobar las correcciones de una remediación **y** que no se ha roto nada más. Extiende C13 con el análisis de impacto del nuevo diff.

## Payload
Tiene **todos los campos de C13**, más:
```yaml
reverification:
  previous_report_ref: C13@version | C15@version
  remediation_ref: C14@version
  previous_commit_sha: abc123
  new_commit_sha: def456
  impact_analysis:
    files_changed_since: [string]
    tests_selected: [TC-...]            # qué se repite y por qué
    selection_rationale: string
    full_rerun: bool                    # true si el impacto no es acotable
  findings_status:
    - { finding_id: FIND-001, status: resolved | still_failing | regressed }
  new_findings: [ ... ]                 # mismo formato que C13.findings
  progress: bool                        # false ⇒ regla de "sin progreso"
```

## Validación
- Las mismas reglas que C13 sobre `new_commit_sha`.
- Un hallazgo previo solo se cierra con `status: resolved` **y** evidencia nueva.
- `progress: false` dos veces seguidas ⇒ reclasificar o escalar.
