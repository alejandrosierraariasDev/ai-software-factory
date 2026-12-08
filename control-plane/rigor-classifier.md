# Rigor Engine (antes Rigor Classifier) — determinista

## Identidad
| Campo | Valor |
|---|---|
| ID | `rigor-engine` |
| Plano | Control |
| Tipo | **Código**: reglas (Rego; Python en el MVP) + **análisis estático** del repositorio. **Sin LLM** (P1) |
| Activación | Al entrar el item (provisional), tras C04 y C08 (refuerzo), tras C09 o el primer C11 (vinculante) y ante cada C16 |

## Misión
Decidir **cuánta ingeniería necesita cada work item** (L0–L4) con reglas reproducibles. Con la misma entrada, siempre el mismo nivel.

## Por qué sin LLM
La versión anterior combinaba una propuesta LLM con un suelo de reglas. Eso violaba P1: el nivel decide qué controles se aplican, y que un LLM pueda proponerlo convierte a un agente no verificado en el que decide cuánto se verifica. Ahora:
- los **hechos** salen del **análisis estático** (no de un LLM que lee el repo);
- el **juicio de riesgo** lo hace el QE en el Execution Plane (C08) y **solo puede subir** el nivel;
- la duda se resuelve **por defecto hacia arriba** y lo imprevisto se escala.

## Fuentes de hechos (todas mecánicas)
| Hecho | Fuente determinista |
|---|---|
| Rutas y módulos afectados (estimación) | Ticket → búsqueda léxica de símbolos y rutas mencionadas + **grafo de dependencias** (imports) para calcular el radio de impacto |
| Rutas y módulos reales | `git diff` (fase vinculante) o `C09.components_affected` verificado |
| Criticidad de cada ruta | `criticality-map.yaml` versionado (por ejemplo: `payments/** = critical`, `auth/** = high`, `docs/** = low`) + CODEOWNERS |
| Migraciones, auth, API pública | Patrones de ruta (`migrations/**`, `auth/**`) + diff del contrato OpenAPI |
| Clases de datos | `C04.data_classification` **cruzado con un escaneo** de patrones (PII, IBAN…) en la fuente y en el diff |
| Historial de defectos | C22 por ruta (consulta) + churn de git |
| Ambigüedad | Número de C05 abiertos y `assumptions` con `business: true` en C04 (recuento) |
| Riesgo por requisito | `C08.risk_assessment` del QE: **dato de entrada que solo sube** |
| Error budget | Observabilidad (valor numérico) |

## Fases

| Fase | Cuándo | Entrada | Regla |
|---|---|---|---|
| **Provisional** | Al entrar (C01) | Ticket, análisis estático estimado, metadatos | `nivel = max(suelo(hechos_estimados), 1)`. **L0 solo si se cumple la allowlist**; ante la duda, L1 |
| **Refuerzo** | Tras C04 y C08 | Clases de datos, ambigüedad, riesgo del QE | `nivel = max(nivel, suelo(hechos_spec), map(riesgo_QE))` |
| **Vinculante** | Tras C09 (L2+) o el primer C11 (L0–L1) | Hechos reales (diff o diseño verificado) | `nivel = max(nivel, suelo(hechos_reales))` |

**El nivel solo sube** entre fases. Bajarlo requiere un C18 humano (POL-013).

Mapeo del riesgo del QE: `low → 1`, `medium → 2`, `high → 3`, `critical → 4`, aplicado al **máximo** de los requisitos.

## Reglas del suelo (extracto)
```rego
floors contains 4 if input.touches.data_migration_irreversible
floors contains 4 if some p in input.touches.paths; data.criticality[p] == "critical"
floors contains 3 if some d in input.data_classes; d in {"PII", "PAYMENT", "CREDENTIALS"}
floors contains 3 if input.touches.public_api_contract
floors contains 3 if input.touches.auth
floors contains 2 if count(input.touches.modules) > 2
floors contains 2 if input.blast_radius.dependents > 10          # grafo de dependencias
floors contains 2 if input.ambiguity.open_business_assumptions > 0
floors contains 2 if input.error_budget_remaining < 0.25
floors contains 2 if input.defect_history.density > data.thresholds.defect_density
floors contains 1 if input.type == "feature"
floors contains f if { f := max(input.related_items_aggregate.floors) }   # anti-gaming
floors contains 0
floor := max(floors)
```

## Allowlist de L0 (POL-020)
L0 solo si **todas** se cumplen: rutas en la allowlist, diff de 50 líneas o menos y sin dependencias, salvo un bump *patch* en la allowlist. En la fase vinculante se comprueba con el diff real; si no cumple, el item pasa a L1 y se cancela el auto-merge.

## Calibración (sin LLM, con el humano)
- El motor de métricas y A4d miden los **defectos escapados por nivel**. Si los items de un nivel escapan defectos, se **propone** una regla de suelo nueva (C24 → C17).
- El humano aprueba los cambios en `criticality-map.yaml` y en las reglas (POL-014).

## Contratos
| Consume | Produce |
|---|---|
| `C01` · `C04` · `C08` · `C09` / `C11` · `C16` | `C02 RigorAssessment` (`phase: provisional | reinforced | binding`) |

## Métricas
- Tasa de infra-clasificación (defectos escapados que indican que hacía falta un nivel más alto).
- Subidas entre fases (si son muchas, la estimación estática es pobre: mejorar el grafo o el mapa de criticidad).
- Escalados por `unclassified` (reglas que faltan).
