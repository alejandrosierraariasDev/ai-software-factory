# C06 — SpecificationQualityReport

| Campo | Valor |
|---|---|
| Productor | QE-A4a Spec Reviewer |
| Consumidores | Núcleo (validate), PO (read), Architect (read), QE-A4d (read) |
| Niveles | L1–L4 |
| Estado del workflow | `SPEC_REVIEW` → `SPECIFYING` (FAIL) · `DESIGNING` / `STRATEGY` (PASS) · `ESCALATED` (3 rondas sin coincidir) |

## Propósito
Informar de si la spec es **completa, consistente, no ambigua y verificable**, con hallazgos accionables.

## Payload
```yaml
spec_quality_report:
  subject: spec | design              # el mismo contrato cubre la revisión de spec y la de diseño
  spec_ref: C04@version
  design_ref: C07@version | null
  blind_derivation:                   # se publica ANTES de recibir C04/C07 (POL-022)
    published_at: datetime            # el Registry comprueba que es anterior al acceso a C04/C07
    source_refs: [uri]
    expected_requirements: [ { id: BD-1, statement: string, quote: string } ]
    expected_invariants: [string]
    expected_risks: [string]          # para subject: design
  comparison:
    missing_in_spec: [BD-...]         # lo que la fuente pide tal cual y la spec no recoge (el contexto no cuenta)
    missing_inferred: [BD-...]        # lo que falta pero es deducción del QE o contexto: no bloquea en la última ronda (SPEC-7)
    unsupported_in_spec: [ { refs: [REQ-|AC-|SC-|INV-...], reason: string } ]  # IDs exactos; los supuestos SUP-… declarados no cuentan
    divergent_interpretation: [ { bd: BD-..., req: REQ-..., difference: string } ]
  recommendation: PASS | FAIL | ESCALATE
  summary: string
  findings:
    - id: SQF-001
      category: incomplete | ambiguous | contradictory | duplicate | untestable_ac
                | missing_scenario | missing_nfr | missing_invariant | undocumented_rule
                | divergent_interpretation | unsupported_requirement | slice_not_independent
                | design_risk_uncovered
      severity: blocker | critical | high | medium | low
      refs: [REQ-..., AC-...]
      description: string
      suggestion: string            # propuesta, nunca un cambio aplicado
  scenario_coverage:                # por requisito
    - req: REQ-AUTH-001
      happy: bool
      negative: bool
      edge: bool
      boundary: bool
      exception: bool
      corner: bool
      recovery: bool
      concurrency: bool | n/a
  nfr_coverage: { performance: covered | missing | n/a, security: ..., privacy: ..., ... }
  risks_identified: [ { ref: REQ-..., risk: string, level: low | medium | high | critical } ]
  open_questions: [string]          # se convierten en C05
  recommendations: [string]
  reclassification_suggested: bool  # si es true, también emite C12
```

## Validación
- Solo hay PASS o FAIL; no existe "aprobado con comentarios".
- Un hallazgo `blocker` o `critical` ⇒ `recommendation` tiene que ser FAIL.
- Cada hallazgo referencia al menos un ID de C04.
- Los IDs de `unsupported_in_spec` son los que el orquestador puede quitar en el desempate (SPEC-5, ver C04).

## Relaciones
- **Depende de:** C03 (→ C04).
- Si es FAIL, vuelve a C03 (nueva ronda) con `prior_feedback_ref`.
- Las `open_questions` generan C05.
