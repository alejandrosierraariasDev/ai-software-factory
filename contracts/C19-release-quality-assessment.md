# C19 — ReleaseQualityAssessment

| Campo | Valor |
|---|---|
| Productor | QE-A4c Release & Production Quality |
| Consumidores | Núcleo (validate), QE-A4c (lo integra en C20), Humano (read, L3+) |
| Niveles | Por release (obligatorio si la release contiene algún item L3+) |
| Estado del workflow | `MERGED` → `RELEASE_QUALITY` |

## Propósito
Dar el veredicto **de calidad** sobre una release completa. Es distinto de la readiness global (C20), que añade DORA, el error budget y los aspectos operativos.

## Payload
```yaml
release_quality_assessment:
  release: "2.4.0"
  items: [ { work_item: PROJ-101, rigor_level: 2, final_report_ref: C13@v | C15@v } ]
  requirements_summary:
    total: 48
    verified_passed: 47
    not_verified: 0
    blocked: 0
    not_applicable: 1                   # con justificación
  open_defects:
    - { ref: C22-DEF-0091, severity: medium, blocking_scope: production, accepted_by: C18@v | null }
  release_regression: { executed: bool, report_ref: uri, result: PASSED | FAILED }
  smoke_plan_ref: uri
  waivers_in_effect: [C18@v]
  residual_risks: [ { description: string, level: low | medium | high } ]
  recommendation: PASS | FAIL | ESCALATE
  reason: string
```

## Validación
- POL-008 y POL-012: `not_verified == 0` y `blocked == 0` para los requisitos críticos de la release.
- Un defecto abierto con `blocking_scope ∈ {release, production}` sin C18 ⇒ FAIL.
- Una regresión de release no ejecutada ⇒ FAIL (la ausencia de evidencia no es éxito).

## Relaciones
- **Depende de:** los C13/C15 finales de los items, C22 abiertos y C18 de waivers.
- **Lo consume:** C20.
