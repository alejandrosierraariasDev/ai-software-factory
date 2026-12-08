# C02 — RigorAssessment

| Campo | Valor |
|---|---|
| Productor | **Rigor Engine** (determinista: reglas + análisis estático; sin LLM) |
| Consumidores | Núcleo (validate, authorize_transition), todos los agentes (read) |
| Niveles | Todos |
| Estado del workflow | `TRIAGE` → primer estado del nivel · `RECLASSIFY` → estado que falte |

## Propósito
Fijar el **nivel de ingeniería** L0–L4 del item y, con él, los agentes que participan, los gates, la intervención humana, los modelos y los presupuestos.

## Payload
```yaml
assessment:
  phase: provisional | reinforced | binding   # al entrar · tras C04+C08 · tras C09 o el primer C11
  static_impact:                        # análisis estático (grafo de dependencias, criticality-map, CODEOWNERS)
    estimated_paths: [string]
    estimated_modules: [string]
    dependents_count: int
    detected: { migrations: bool, auth: bool, public_api: bool, data_classes: [string] }
  qe_risk_input: { max_requirement_risk: low | medium | high | critical | null, source: C08@version }   # solo sube
  facts_source: estimated | spec | real
  l0_allowlist: { eligible: bool, violations: [string] }   # POL-020, lo calcula Rego
  level_floor: 0-4                 # lo calcula Rego; no lo escribe el LLM
  floor_rules_triggered: [string]  # p.ej. ["data_classes:PII", "modules>2"]
  level_final: 0-4                 # max(floor, nivel de la fase anterior, map(qe_risk_input))
  rules_version: string
  input_hash: string               # para el replay test (POL-028)
  previous_level: 0-4 | null       # en reclasificación
  trigger: intake | reclassification
  trigger_ref: C16-id | null
derived:                           # lo rellena el núcleo desde policies/data/levels.yaml
  required_contracts: [C04, C07, ...]
  qe_checks: [acceptance, regression, ...]
  human_gates: [spec_approval, ...]
  budget_usd: number | null
  max_remediations: int
```

## Validación (Policy Engine)
- POL-013: `level_final ≥ level_floor`; si el item está en curso, `level_final ≥ previous_level` salvo que haya un C18.
- Si faltan hechos (análisis estático incompleto) ⇒ `level_final ≥ 1` y nunca L0.
- Cada fase ⇒ `level_final ≥` el nivel de la fase anterior (nunca baja).
- `level_final == 0` exige `l0_allowlist.eligible` (POL-020).
- *Replay*: con el mismo `input_hash` y `rules_version`, el mismo `level_final` (POL-028).

## Relaciones
- **Depende de:** C01, o C16 en reclasificación.
- **Invalida:** nada. Una subida de nivel **añade** los contratos que exige el nuevo nivel y reutiliza los existentes.
