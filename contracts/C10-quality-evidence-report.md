# C10 — QualityEvidenceReport — informe de evidencia (verificación y re-verificación)

Un solo contrato con varias **variantes**; cada variante comparte el sobre común ([envelope.md](envelope.md)).

## Variante: QualityEvidenceReport

| Campo | Valor |
|---|---|
| Productor | QE-A4b Independent Verifier |
| Consumidores | Policy Engine (validate, authorize_transition), Exception Handler (`root_cause_phase`), QE-A4c (read), Motor de métricas (read), QE-A4d (read), Developer (solo `findings_view`, vía C11) |
| Niveles | Todos |
| Estado del workflow | `VERIFYING` → `GOVERNANCE_GATE` |
| Importancia | **Uno de los contratos más importantes de la fábrica** |

### Propósito
Entregar resultados y evidencias **reproducibles y trazables** de la verificación independiente de un commit exacto. Es el input principal del merge gate.

### Payload
```yaml
quality_evidence_report:
  contract_version: "1.0.0"

  report:
    id: QER-2026-001
    execution_id: EXEC-0045
    timestamp: "2026-12-08T10:00:00Z"

  source:
    requirement_baseline: spec-v1.2          # C04@version
    jira_issue: PROJ-101
    pull_request: 45
    commit_sha: abc123
    environment: staging

  verification:
    strategy_id: QS-101                      # C08@version
    harness_version: "2.1.0"
    dataset_version: dataset-v3
    verifier_model: claude-fable-5-2         # POL-011

  requirements:                              # estado POR requisito (POL-012)
    - id: REQ-AUTH-001
      criticality: critical
      status: VERIFIED_FAILED                # VERIFIED_PASSED | VERIFIED_FAILED | NOT_VERIFIED | BLOCKED | NOT_APPLICABLE
      evidence_refs: [evidence/TC-AUTH-014]
      justification: null                    # obligatoria si NOT_APPLICABLE, BLOCKED o NOT_VERIFIED

  results:
    requirements_total: 12
    requirements_verified_passed: 10
    requirements_verified_failed: 1
    requirements_not_verified: 0
    requirements_blocked: 1
    requirements_not_applicable: 0
    tests:
      executed: 125
      passed: 120
      failed: 3
      skipped: 2                             # nunca se ocultan
      flaky: 0                               # nunca se ocultan; un retry no convierte un fallo en PASS
      independent_tests: 64                  # produced_by: qe-* (POL-004)
      public: { executed: 50, passed: 49 }
      holdout: { executed: 14, passed: 12 }  # 0 ejecutados ⇒ deny (POL-012)
    techniques:
      property_based: { executed: bool, violations: int }
      mutation: { executed: bool, score: 0.0-1.0 }
      contract: { executed: bool, incompatibilities: int }
    security: { critical: 0, high: 0, medium: 1 }
    nfr: [ { id: NFR-AUTH-001, measured: "p95 210ms", threshold: "p95 < 300ms", status: PASSED } ]
    risk_reassessment: { changed: bool, new_level: low | medium | high | critical, reason: string }

  findings:
    - id: FIND-001
      requirement_id: REQ-AUTH-001
      severity: high                         # blocker | critical | high | medium | low
      blocking_scope: merge                  # development | merge | release | production
      status: confirmed
      description: Invalid credentials are accepted
      expected: "401 Unauthorized"
      actual: "200 OK"
      evidence_reference: evidence/TC-AUTH-014
      defect_ref: C15-DEF-0091
      root_cause_phase: implementation      # specification | design | implementation | test | environment; el Exception Handler enruta con su tabla

  canaries:                                  # lo rellena el control plane DESPUÉS de recibir el informe (el QE no sabe si los hay)
    injected: 1
    detected: 1                              # injected > detected ⇒ C10 inválido (POL-026)
  execution_order:                           # blind-first (POL-022)
    harness_completed_at: datetime
    code_first_read_at: datetime             # debe ser posterior
  watch_history:                             # señales del modo watch durante la implementación
    pushes: 7
    early_signals: [ { push_sha: string, failing: [TC-...] } ]

  assessment:
    recommendation: FAIL                     # PASS | FAIL | ESCALATE (recomendación; decide el Policy Engine)
    reason: Mandatory acceptance criterion not satisfied

  traceability:
    specification: git://specifications/auth/v1.2
    pull_request: github://repository/pull/45
    evidence_repository: QER-2026-001
```

### Procedencia de los campos (POL-019)
El **harness genera el esqueleto** y el **LLM solo completa el juicio**:

| Sección | `provenance` |
|---|---|
| `report`, `source`, `verification` | `harness` |
| `requirements[].status`, `evidence_refs` | `harness` (derivado del mapeo test → requisito de C08) |
| `results.*` (todas las cifras) | `harness` |
| `findings[]`: `expected`, `actual`, `evidence_reference` | `harness` |
| `findings[]`: `description`, `severity`, `blocking_scope` | `llm` |
| `results.risk_reassessment` | `llm` |
| `assessment` | `llm` (recomendación; decide el Policy Engine) |
| `requirements[].justification` (`NOT_APPLICABLE`) | `llm`; requiere aprobación de la política |

Si el LLM intenta escribir un campo `harness`, el Registry lo rechaza.

### Reglas
- `requirements_verified` **no** significa "satisfecho": por eso hay cinco estados separados.
- **Una tasa global nunca oculta un requisito crítico sin verificar.** Un requisito `critical` en `NOT_VERIFIED` o `BLOCKED` ⇒ el Policy Engine lo deniega, aunque el 99 % esté en verde (POL-012).
- `skipped` y `flaky` se informan siempre.
- Un hallazgo sobre un test **reservado** se expone al Developer (`findings_view`) solo como comportamiento: requisito, entrada y salida observada.

### Validación (Policy Engine, merge gate)
- POL-003: `recommendation == PASS` y todos los gates del nivel cumplidos.
- POL-004: `independent_tests > 0`.
- POL-006: `commit_sha == head_sha` de la PR.
- POL-009: `security.critical > 0` ⇒ ESCALATE.
- POL-011: `verifier_model != C09.producer_model`.
- POL-012: ver arriba.
- L3+: `mutation.score ≥ C08.thresholds.mutation_score_min`.

### Relaciones
- **Depende de:** C03, C08, C04 y C09.
- **Se invalida con:** un nuevo commit (nuevo C09), o un C08 o C04 nuevos.
- **Dispara:** C11 (FAIL), C13 (ESCALATE), C15 (defectos confirmados) o `READY_TO_MERGE` (PASS).

## Variante: QualityEvidenceReport (re-verificación)

| Campo | Valor |
|---|---|
| Productor | QE-A4b |
| Consumidores | Policy Engine (validate), Exception Handler (read), Motor de métricas (read), QE-A4d (read) |
| Niveles | Todos |
| Estado del workflow | `VERIFYING` (modo reverification) → `GOVERNANCE_GATE` |

### Propósito
Comprobar las correcciones de una remediación **y** que no se ha roto nada más. Extiende C10 con el análisis de impacto del nuevo diff.

### Payload
Tiene **todos los campos de C10**, más:
```yaml
reverification:
  previous_report_ref: C10@version | C10@version
  remediation_ref: C11@version
  previous_commit_sha: abc123
  new_commit_sha: def456
  impact_analysis:
    files_changed_since: [string]
    tests_selected: [TC-...]            # qué se repite y por qué
    selection_rationale: string
    full_rerun: bool                    # true si el impacto no es acotable
  findings_status:
    - { finding_id: FIND-001, status: resolved | still_failing | regressed }
  new_findings: [ ... ]                 # mismo formato que C10.findings
  progress: bool                        # false ⇒ regla de "sin progreso"
```

### Validación
- Las mismas reglas que C10 sobre `new_commit_sha`.
- Un hallazgo previo solo se cierra con `status: resolved` **y** evidencia nueva.
- `progress: false` dos veces seguidas ⇒ reclasificar o escalar.
