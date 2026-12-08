# C07 — TechnicalDesign

| Campo | Valor |
|---|---|
| Productor | A2 Solution Architect |
| Consumidores | Developer (read, implement), QE-A4a (read), QE-A4b (read), Humano (L4: approve vía C13), Núcleo (validate) |
| Niveles | L2–L4 |
| Estado del workflow | `DESIGNING` → `DESIGN_CHECK` → `STRATEGY` · `ESCALATED` (3 rondas sin coincidir) |

## Propósito
Definir **cómo** se construye, separando quién diseña de quién implementa.

## Payload (las secciones obligatorias dependen del nivel)
```yaml
technical_design:
  spec_ref: C04@version
  summary: string
  components_affected: [ { path: string, change: add | modify | remove } ]   # L2
  evidence_refs: [ "src/payments/ledger.py::Ledger.apply" ]                  # obligatorio: diseño basado en el código real
  flow: string | mermaid                                                     # L2
  key_decisions: [ { decision: string, alternatives: [string], rationale: string } ]   # L2
  api_contract_changes:                                                      # L3
    openapi_ref: uri
    compatibility: backward_compatible | breaking
  data_migration:                                                            # L3
    required: bool
    reversible: bool
    plan: string
  threat_model: [ { threat: string, stride: S|T|R|I|D|E, control: string } ] # L3
  performance_budget: [ { nfr: NFR-..., budget: string } ]                   # L3
  adr_refs: [docs/decisions/ADR-0012.md]                                     # L3
  rollback_plan: string                                                      # L4
  deployment_strategy: canary | staged | blue_green                          # L4
  failure_modes: [ { mode: string, detection: string, mitigation: string } ] # L4
  constraints_for_developer: [string]
```

## Validación
- Secciones obligatorias según el nivel (el esquema impide sobre-ingeniería en L2 y omisiones en L3+).
- `evidence_refs` no vacío.
- `data_migration.reversible: false` ⇒ el suelo pasa a L4 (C12 automático).
- `compatibility: breaking` ⇒ ESCALATE.

## Relaciones
- **Depende de:** C04 APPROVED, C06 PASS.
- **Nueva versión:** invalida **solo** los `TC-*` de C08 que referencian las secciones cambiadas, y la implementación solo si cambian `components_affected` o `constraints_for_developer` ([invalidación por ID](README.md#invalidación-por-id)).
