# C14 — RemediationRequest

| Campo | Valor |
|---|---|
| Productor | **Workflow Engine**, con los hallazgos que redacta QE-A4b (`findings_view` de C13) |
| Consumidores | Developer (read, implement) |
| Niveles | Todos |
| Estado del workflow | `GOVERNANCE_GATE` → `REMEDIATING` |

## Propósito
Devolver al Developer **evidencia estructurada** del fallo para que corrija, con límites explícitos.

> El material de origen lo describe como "QE → Developer". Aquí el QE **redacta** los hallazgos y el núcleo **emite** el contrato, añadiendo los contadores y los límites. El QE no tiene un canal directo con el Developer.

## Payload
```yaml
remediation_request:
  id: REM-2026-001
  quality_report_ref: C13@version
  attempt: 1
  max_attempts: 3                       # según el nivel
  failures:
    - finding_id: FIND-001
      requirement_id: REQ-AUTH-001
      verification_status: FAILED
      test_id: TC-AUTH-014              # solo si el test es público; si es reservado, null
      visibility: public | holdout
      behavior:                         # obligatorio si es reservado
        requirement: REQ-AUTH-001
        input: "login con password inválida"
      expected: "401 Unauthorized"
      actual: "200 OK"
      severity: high
      evidence: { commit_sha: abc123, execution_id: RUN-045, uri: evidence/TC-AUTH-014 }
  action_required:
    - investigate_authentication_validation
    - correct_implementation
    - submit_new_commit
  constraints:
    - do_not_modify: [tests/acceptance/**, tests/contract/**, specifications/**]
  limits: { budget_usd: number, timeout_minutes: int }
  no_progress_rule: "si el mismo finding_id falla 2 veces seguidas ⇒ reclasificar o escalar"
```

## Remediación limitada por ID
Si el fallo viene de un cambio en C04 o C08, el C14 se limita a los IDs afectados ([invalidación por ID](README.md#invalidación-por-id)).

## Lo que **no** contiene
El razonamiento del QE, los tests reservados ni los datasets reservados: solo la evidencia necesaria para reproducir y corregir el comportamiento.

## Relaciones
- **Depende de:** C13 o C15 con FAIL.
- **Respuesta esperada:** un nuevo C11 (con `attempt + 1`).
- Si `attempt > max_attempts`, o no hay progreso ⇒ `RECLASSIFY` (C16) o ESCALATE (C17).
