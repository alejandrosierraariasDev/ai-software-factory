# Exception Handler (determinista) — sustituye al Orchestrator Agent

## Por qué ya no hay Orchestrator Agent
Un LLM en el control plane contradice **P1** (orquestador determinista) y **P0** (no fiarse de los agentes): tomaría decisiones de enrutado que nadie verifica y que no se pueden reproducir. Lo que hacía se reparte así:

| Función del antiguo Orchestrator Agent | Ahora |
|---|---|
| Componer peticiones (C03, C06, C10, C12) | Plantillas del Workflow Engine |
| Diagnosticar qué artefacto falló | El **QE** clasifica cada hallazgo con `root_cause_phase` (dato, en el Execution Plane) → este componente **enruta** con una tabla |
| Detectar bucles y costes anómalos | Contadores y umbrales del Workflow Engine |
| Redactar `C17 DecisionRequest` | **Plantillas** con los campos de la evidencia |
| Resumir para el humano | Plantillas + resumen agrupado del Human Gateway |

## Identidad
| Campo | Valor |
|---|---|
| ID | `exception-handler` |
| Plano | Control |
| Tipo | **Código**: tabla de decisión versionada (`control-plane/exceptions.yaml`). Sin LLM |
| Autoridad | Elige la acción ante una excepción; la transición sigue necesitando `allow` del Policy Engine |

## Tabla de decisión (extracto)

Se evalúa de arriba abajo; la primera fila que encaja gana.

| # | Condición (datos de los contratos y contadores) | Acción |
|---|---|---|
| 1 | `security.critical > 0` | ESCALATE → C17 `critical_security` (urgente) |
| 2 | Un canario no detectado en la verificación | Invalidar C13 → ESCALATE → C17 `verifier_untrusted` |
| 3 | El verificador determinista rechaza un contrato (afirmación falsa) | Rechazar el contrato + registrar `false_claim` del productor + reintento con sesión nueva; a la 2ª vez, ESCALATE |
| 4 | `finding.root_cause_phase == specification` | C05 al PO, solo con los IDs afectados; las rebanadas dependientes se pausan |
| 5 | `finding.root_cause_phase == design` | Vuelta a `DESIGNING` (rebanadas afectadas) |
| 6 | `finding.root_cause_phase == test` (test del QE defectuoso) | Corrección del test por QE-A4e + **revisión del QE por A4d** (el QE también se equivoca) |
| 7 | `finding.root_cause_phase == implementation` y `attempt < max` | C14 al Developer |
| 8 | El mismo `finding_id` falla 2 veces seguidas (sin progreso) | C16 (+1 nivel) o, si ya es L4, ESCALATE |
| 9 | `attempt ≥ max` | C16 (+1 nivel) o, si ya es L4, ESCALATE |
| 10 | Coste del item ≥ 80 % del presupuesto | C17 `budget_threshold` |
| 11 | Los dos verificadores de L4 discrepan | ESCALATE → C17 `verifier_disagreement` |
| 12 | Error de herramienta o infraestructura (no del agente) | Reintento con backoff (máx. 3); después, ESCALATE `infra` |
| 13 | **Ninguna fila encaja** | **ESCALATE** → C17 `unclassified_exception`. Al resolverla, el humano añade una fila a la tabla |

La fila 13 es la diferencia clave con un LLM: **lo imprevisto no se improvisa, se escala y se convierte en regla.**

## `root_cause_phase`: quién la decide
- La propone el **QE-A4b** en cada hallazgo (es juicio, así que se hace en el Execution Plane).
- No se acepta sin más (P0): el verificador de C13 comprueba que sea coherente con la evidencia. Por ejemplo, `implementation` exige un test que falla sobre código del diff; `specification` exige una referencia a un `REQ/AC` y una discrepancia con la fuente.
- Si el Developer cree que el diagnóstico es erróneo (por ejemplo, que el test está mal), lo indica como un dato (`dispute: test_defect`) en su siguiente C11. La fila 6 lo enruta a revisión del test, **sin** que el Developer vea el razonamiento del QE ni al revés.

## Plantilla de C17 (ejemplo)
```
[{rigor_level}] {work_item}: {reason}
Hallazgos: {findings[].id} — {findings[].requirement_id} — esperado {expected} / obtenido {actual}
Intentos: {attempt}/{max} · Coste: {cost_usd}/{budget_usd}
Opciones (de exceptions.yaml para '{reason}'):
  A) {option_a}   B) {option_b}   C) {option_c}
Evidencia: {evidence_uris}
```

## Reproducibilidad
Las decisiones se registran con `(input_hash, table_version, row_matched)`. La CI vuelve a ejecutar los eventos históricos y comprueba que se obtienen las mismas decisiones (*replay test*).
