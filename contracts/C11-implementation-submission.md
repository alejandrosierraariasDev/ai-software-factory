# C11 — ImplementationSubmission

| Campo | Valor |
|---|---|
| Productor | A3 Developer |
| Consumidores | Núcleo (validate), QE-A4b (read, view **`structured`**: sin notas libres), Motor de métricas (read) |
| Niveles | Todos |
| Estado del workflow | `IMPLEMENTING` / `REMEDIATING` → `VERIFYING` |

## Propósito
Entregar una implementación trazable, con las evidencias **de desarrollo** (que no sustituyen a la verificación independiente).

## Payload
```yaml
implementation_submission:
  request_ref: C10@version | C14@version
  attempt: int
  requirement_ids: [REQ-...]
  spec_version: "1.2.0"
  jira_keys: [PROJ-101]
  branch: feat/PROJ-101
  commit_sha: abc123
  pull_request: 45                      # en estado Draft
  files_changed: [ { path: string, change: add | modify | delete } ]
  dependencies_changed: [ { name: string, from: string, to: string, in_allowlist: bool } ]
  migrations: [ { id: string, reversible: bool } ]
  dev_test_results:                     # evidencias firmadas por la CI, no afirmaciones del agente
    - { kind: ci_run, execution_id: CI-889, result: PASSED, produced_by: ci, signature: ... }
  technical_deviations:                 # obligatorio declararlas
    - { ref: C09-section | REQ-..., description: string, reason: string, impact: string }
  tests_skipped_or_modified: [ { test: string, reason: string } ]   # obligatorio declararlo
  disputes: [ { finding_id: FIND-..., kind: test_defect | spec_ambiguity } ]   # dato; enrutado por el Exception Handler
  notes: string                         # argument: NO se expone a QE-A4b (POL-021)
  requested_status: SUBMITTED
```

## Validación (Policy Engine)
- POL-005: la PR está vinculada a Jira y a los requisitos.
- POL-006: `commit_sha` = cabeza de la PR.
- Las evidencias de `dev_test_results` tienen `produced_by: ci` y firma.
- **Contract Verifier (P0):** `files_changed`, `tests_skipped_or_modified`, `dependencies_changed` y `migrations` se comparan con el `git diff`; cualquier omisión es un `false_claim` (ver `control-plane/contract-verifiers.md`).
- `reason`, `notes` y los mensajes de commit son `argument`: no llegan al QE.
- Una dependencia fuera de la allowlist, una migración irreversible o una desviación que toque auth, PII o API pública ⇒ C16 automático.
- Un diff mayor que `max_diff_factor` × la estimación ⇒ C16.

## Relaciones
- **Depende de:** C10 o C14.
- **Invalida:** C13 y C15 de commits anteriores.
- **Dispara:** C12.
