# Contracts — Catálogo y relaciones

Los agentes **no conversan**: intercambian **contratos estructurados, versionados y verificables** a través del [Contract Registry](../control-plane/contract-registry.md). Este directorio es la **fuente única** de los contratos. Los esquemas Pydantic/JSON Schema de `contracts/schemas/` se generarán desde estas definiciones.

- Sobre común a todos los contratos: [envelope.md](envelope.md)
- Principio transversal: **el código produce la evidencia y el LLM produce el juicio.** Cada campo lleva `provenance` (ver envelope).
- Topología: **hub-and-spoke**. Productor → Registry → núcleo (Workflow Engine + Policy Engine) → consumidores. **No hay canales directos entre agentes.**

## Cómo viaja un contrato (P0 + P2)
1. El agente lo publica (sesión nueva, `session_id` único).
2. El Registry valida el esquema y la procedencia.
3. El **Contract Verifier** comprueba sus afirmaciones contra git, la CI y las fuentes. Si son falsas: `false_claim`.
4. El **Context Firewall** entrega a cada consumidor solo su vista: un evaluador recibe `fact` y `claim` verificados, nunca `argument`.
5. Control del QE en el traspaso (P3) y decisión del Policy Engine.

## Catálogo (16 contratos)

| ID | Contrato | Productor | Consumidores | Fase |
|---|---|---|---|---|
| [C01](C01-work-item-intake.md) | WorkItemIntake — entrada del item | Persona / Jira | Rigor Engine, PO | Entrada |
| [C02](C02-rigor-assessment.md) | RigorAssessment — nivel de exigencia | Rigor Engine | Orquestador, todos (lectura) | Entrada |
| [C03](C03-agent-request.md) | AgentRequest — petición a un agente (variantes: spec, revisión, implementación, verificación) | Orquestador (plantilla) | El agente destinatario | Todas |
| [C04](C04-requirements-specification.md) | RequirementsSpecification — spec | PO | QE-A4a, Architect, Developer, QE-A4b | Spec |
| [C05](C05-clarification-request.md) | ClarificationRequest — duda | PO / Architect / Developer | Investigador de fuentes → persona solo si no hay respuesta | Spec / Diseño / Dev |
| [C06](C06-review-report.md) | ReviewReport — revisión a ciegas de spec o diseño | QE-A4a | Orquestador, PO, Architect | Spec / Diseño |
| [C07](C07-technical-design.md) | TechnicalDesign — diseño y tareas | Architect | Developer, QE-A4a, QE-A4b | Diseño |
| [C08](C08-quality-strategy.md) | QualityStrategy — estrategia y tests ocultos | QE-A4a | QE-A4b (completa), Developer (solo qué tests escribe él) | Estrategia |
| [C09](C09-implementation-submission.md) | ImplementationSubmission — entrega | Developer | Orquestador, QE-A4b (sin argumentos) | Implementación |
| [C10](C10-quality-evidence-report.md) | QualityEvidenceReport — evidencia (verificación y re-verificación) | Herramienta de tests (cifras) + QE-A4b (hallazgos) | Orquestador, QE-A4c, motor de métricas | Verificación |
| [C11](C11-remediation-request.md) | RemediationRequest — fallos por comportamiento | Orquestador | Developer | Arreglo |
| [C12](C12-reclassification-request.md) | ReclassificationRequest — subir de nivel | Cualquier agente / orquestador | Rigor Engine | Transversal |
| [C13](C13-escalation.md) | Escalation — escalado y decisión de la persona | Exception Handler (plantilla) / persona | Human Gateway / orquestador | Transversal |
| [C14](C14-release-production-report.md) | ReleaseAndProductionReport — release y producción | QE-A4c (+ datos del motor de métricas) | Orquestador (decide por reglas) | Release / Producción |
| [C15](C15-defect-report.md) | DefectReport — defecto | QE-A4b / QE-A4c | Orquestador, Jira, motor de métricas, Developer (vía C11) | Transversal |
| [C16](C16-agent-evaluation-report.md) | AgentEvaluationReport — evaluación de agentes | QE-A4d | Orquestador, persona (cambios de la fábrica), QE-A4e | Calidad de la fábrica |

No son contratos entre agentes: el **informe de métricas de entrega** lo genera el [motor de métricas](../control-plane/metrics-engine.md) (código), y el **estado y el coste** de cada agente los mide el runtime (telemetría), no el propio agente.

## Flujo principal

```mermaid
flowchart TD
    C01[C01 Entrada] --> RE((Rigor Engine)) --> C02[C02 Nivel]
    C02 --> C03a[C03 petición: spec] --> PO((PO)) --> C04[C04 Spec]
    PO -.-> C05[C05 Duda] -.-> INV((Investigador de fuentes)) -.-> PO
    C04 --> QA((QE-A4a a ciegas)) --> C06[C06 Revisión]
    C06 -->|no coincide: una corrección| PO
    C06 -->|coincide y hace falta diseño| AR((Architect)) --> C07[C07 Diseño] --> QA
    C06 -->|coincide| QS((QE-A4a estrategia)) --> C08[C08 Estrategia + tests ocultos]
    C08 --> C03b[C03 petición: implementación] --> DEV((Developer)) --> C09[C09 Entrega]
    C09 --> C03c[C03 petición: verificación] --> QV((QE-A4b)) --> C10[C10 Evidencia]
    QV -.-> C15[C15 Defecto]
    C10 --> GATE{QE y reglas coinciden?}
    GATE -->|fallo| C11[C11 Arreglo] --> DEV
    GATE -->|discrepan| QV2((segundo QE)) --> GATE
    GATE -->|caminos agotados| C13[C13 Escalado] --> H((Persona))
    GATE -->|aprobado| MERGE[merge] --> QC((QE-A4c)) --> C14[C14 Release y producción] --> DEPLOY[deploy]
    ANY((cualquier agente)) -.-> C12[C12 Subir nivel] -.-> RE
    ALL((trazas y trampas)) -.-> QD((QE-A4d)) --> C16[C16 Evaluación de agentes]
```

## Invalidación por ID

Un contrato `APPROVED` es inmutable. Cuando se publica una versión nueva (`supersedes`), **no se invalida el documento entero aguas abajo**, solo lo que depende de los **IDs que han cambiado**. Si no, corregir una errata en un requisito obligaría a rehacer el diseño, la estrategia, la implementación y la verificación completos.

### Algoritmo (lo ejecuta el Contract Registry)
1. **Diff semántico por ID** entre `vN` y `vN+1`: `REQ-*`, `AC-*`, `INV-*`, `NFR-*`, `BR-*` en C04; secciones en C07; `TC-*` en C08. Cada ID queda como `added`, `removed`, `modified` o `unchanged`.
2. **Clasificación del cambio** de cada ID modificado: `editorial` (redacción sin cambio de significado) o `semantic`. La propone el productor y la **confirma QE-A4a** en una revisión ligera. Un `editorial` no invalida nada.
3. **Propagación** por el grafo de referencias: se invalidan solo los elementos que referencian IDs `semantic`, `added` o `removed`.
4. El item vuelve al **primer estado afectado**, con el **alcance reducido** a esos IDs.

### Qué invalida cada cambio
| Si cambia… | Se invalida (solo lo que referencia los IDs cambiados) | El item vuelve a |
|---|---|---|
| C02 (sube de nivel) | Nada; se **añaden** los contratos y gates que exige el nuevo nivel | El primer estado que falte |
| `REQ`/`AC` en C04 | Sus `TC-*` en C08, sus entradas `requirements[]` en C10 y las secciones de C07 que los referencian | `SPEC_REVIEW` (solo esos IDs) |
| `INV`/`NFR` en C04 | Sus `invariant_checks` / `nfr_checks` en C08 y su verificación en C10 | `SPEC_REVIEW` (solo esos IDs) |
| Sección de C07 | Los `TC-*` de C08 que la referencian; la implementación solo si cambian `components_affected` o `constraints_for_developer` | `QUALITY_STRATEGY` |
| `TC-*` en C08 | Los resultados de esos tests en C10 | `VERIFYING` (solo esos tests) |
| Nuevo commit en la PR | C10 del SHA anterior (POL-006); se re-verifica **por impacto** del diff | `VERIFYING` |
| Rebase en la cola de merge | Igual que un commit nuevo | `VERIFYING` (por impacto) |
| C13 con waiver | Nada; queda **anotado** en C10, C14 | — |

### Ejemplo
Se cambia `AC-AUTH-001-2` (semántico) y se corrige la redacción de `REQ-AUTH-003` (editorial) en C04 v1.3:
- invalida `TC-AUTH-014` y `TC-AUTH-015` (que referencian AC-AUTH-001-2) y la entrada REQ-AUTH-001 de C10;
- REQ-AUTH-003: sin efecto;
- el Developer recibe un C11 limitado a AC-AUTH-001-2 y QE-A4b re-verifica solo esos tests más la regresión por impacto.

## Cadena de trazabilidad

Todo contrato referencia (`references[]`, con `id@version`) los contratos de los que depende. Esto permite reconstruir la cadena completa:

```
C01 → C02 → C04 (REQ-*, AC-*, INV-*) → C06 → C07 → C08 (TC-*) → C09 (SHA, PR) → C10 (EXEC-*, FIND-*) → [C11 → C09' → C10] → C14 → C15
```

Prueba de que funciona: dado un defecto de producción (C15), se tiene que poder llegar en un solo query al requisito, al test que debió detectarlo, al commit, a la decisión de calidad y a la release.

## Matriz productor × consumidor

P = produce · C = consume · v = consume una vista restringida · — = sin acceso

| | Persona | Rigor Engine | Orquestador | PO | Investigador | Arch | Dev | A4a | A4b | A4c | A4d | A4e |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| C01 | P | C | C | C | — | — | — | — | — | — | C | — |
| C02 | — | P | C | C | — | C | C | C | C | C | C | — |
| C03 | — | — | P | C | C | C | C | C | C | C | — | — |
| C04 | — | — | C | P | — | C | C | C | C | C | C | — |
| C05 | C (último recurso) | — | C | P | C | P | P | — | — | — | C | — |
| C06 | — | — | C | v | — | v | — | P | — | — | C | — |
| C07 | — | — | C | — | — | P | C | C | C | — | C | — |
| C08 | — | — | C | — | — | — | v | P | C | C | C | — |
| C09 | — | — | C | — | — | — | P | — | v | — | C | — |
| C10 | — | — | C | — | — | — | v | — | P | C | C | C |
| C11 | — | — | P | — | — | — | C | — | — | — | C | — |
| C12 | — | C | P | P | — | P | P | P | P | P | — | — |
| C13 | P/C | — | P/C | — | — | — | — | — | — | — | — | — |
| C14 | — | — | C | — | — | — | — | — | — | P | C | — |
| C15 | — | — | C | — | — | — | v | — | P | P | C | — |
| C16 | C | — | C | — | — | — | — | — | — | — | P | C |
