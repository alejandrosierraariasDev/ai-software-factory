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

Catálogo

| ID | Contrato | Productor | Consumidores | Niveles | Fase |
|---|---|---|---|---|---|
| [C01](C01-work-item-intake.md) | WorkItemIntake | Humano / Jira | Rigor Engine | todos | Triage |
| [C02](C02-rigor-assessment.md) | RigorAssessment | Rigor Engine | Núcleo, todos (lectura) | todos | Triage |
| [C03](C03-specification-request.md) | SpecificationRequest | Núcleo | PO | ≥L1 | Spec |
| [C04](C04-requirements-specification.md) | RequirementsSpecification | PO | QE-A4a, Architect, Developer, QE-A4b | ≥L1 | Spec |
| [C05](C05-clarification-request.md) | ClarificationRequest | PO / Architect / Developer | Núcleo → Humano o PO | ≥L1 | Spec / Diseño / Dev |
| [C06](C06-specification-validation-request.md) | SpecificationValidationRequest | Núcleo | QE-A4a | ≥L1 | Spec review |
| [C07](C07-specification-quality-report.md) | SpecificationQualityReport | QE-A4a | Núcleo, PO, Architect | ≥L1 | Spec review |
| [C08](C08-quality-strategy.md) | QualityStrategy | QE-A4a | QE-A4b (full, con los tests reservados), Developer (`developer_view`, sin ningún test), núcleo | todos (L0 = plantilla) | Strategy |
| [C09](C09-technical-design.md) | TechnicalDesign | Architect | Developer, QE-A4a, QE-A4b, Humano (L4) | ≥L2 | Diseño |
| [C10](C10-approved-implementation-request.md) | ApprovedImplementationRequest | Núcleo | Developer | todos | Dev |
| [C11](C11-implementation-submission.md) | ImplementationSubmission | Developer | Núcleo, QE-A4b (`structured`) | todos | Dev |
| [C12](C12-independent-verification-request.md) | IndependentVerificationRequest | Núcleo | QE-A4b | todos | Verificación |
| [C13](C13-quality-evidence-report.md) | QualityEvidenceReport | QE-A4b | Policy Engine, Exception Handler, A4c, Motor de métricas | todos | Verificación |
| [C14](C14-remediation-request.md) | RemediationRequest | Núcleo (hallazgos de QE-A4b) | Developer | todos | Remediación |
| [C15](C15-reverification-report.md) | ReverificationReport | QE-A4b | Policy Engine, Exception Handler, Motor de métricas | todos | Remediación |
| [C16](C16-reclassification-request.md) | ReclassificationRequest | Cualquier agente / núcleo | Rigor Engine | todos | Transversal |
| [C17](C17-decision-request.md) | DecisionRequest | Exception Handler (plantilla) | Human Gateway | por escalado | Transversal |
| [C18](C18-human-decision-record.md) | HumanDecisionRecord | Humano | Núcleo (y el solicitante) | por escalado | Transversal |
| [C19](C19-release-quality-assessment.md) | ReleaseQualityAssessment | QE-A4c | Núcleo, QE-A4c (C20) | release | Release |
| [C20](C20-release-readiness-report.md) | ReleaseReadinessReport | QE-A4c | Núcleo (decide por reglas) | release | Release |
| [C21](C21-production-quality-report.md) | ProductionQualityReport | QE-A4c | Núcleo, Motor de métricas | post-deploy | Producción |
| [C22](C22-defect-report.md) | DefectReport | QE-A4b / QE-A4c | Núcleo, Jira, Motor de métricas, Developer (vía C14) | todos | Transversal |
| [C23](C23-agent-evaluation-report.md) | AgentEvaluationReport | QE-A4d | Núcleo, Humano, A4e | continuo | Factory quality |
| [C24](C24-delivery-performance-report.md) | DeliveryPerformanceReport | Motor de métricas + QE-A4c | Humano (informativo) | iteración | Mejora continua |
| [C25](C25-status-report.md) | StatusReport | Cualquier agente | Workflow Engine, Exception Handler | todos | Operativo |

## Flujo principal

```mermaid
flowchart TD
    C01[C01 WorkItemIntake] --> RC((Rigor Engine))
    RC --> C02[C02 RigorAssessment]
    C02 -->|L0| C10
    C02 -->|L1+| C03[C03 SpecificationRequest]
    C03 --> PO((PO))
    PO --> C04[C04 RequirementsSpecification]
    PO -.-> C05[C05 ClarificationRequest]
    C04 --> C06[C06 SpecValidationRequest]
    C06 --> QA((QE-A4a))
    QA --> C07[C07 SpecQualityReport]
    C07 -->|FAIL| PO
    C07 -->|PASS, L2+| AR((Architect))
    AR --> C09[C09 TechnicalDesign]
    C07 -->|PASS, L1| QA2((QE-A4a strategy))
    C09 --> QA2
    QA2 --> C08[C08 QualityStrategy]
    C08 --> C10[C10 ApprovedImplementationRequest]
    C10 --> DEV((Developer))
    DEV --> C11[C11 ImplementationSubmission]
    C11 --> C12[C12 IndependentVerificationRequest]
    C12 --> QV((QE-A4b))
    QV --> C13[C13 QualityEvidenceReport]
    QV -.-> C22[C22 DefectReport]
    C13 --> PE{Policy Engine}
    PE -->|FAIL| C14[C14 RemediationRequest]
    C14 --> DEV
    DEV -->|nuevo C11| QV
    QV --> C15[C15 ReverificationReport]
    C15 --> PE
    PE -->|ESCALATE| C17[C17 DecisionRequest]
    C17 --> H((Humano))
    H --> C18[C18 HumanDecisionRecord]
    PE -->|PASS| MERGE[merge]
    MERGE --> C19[C19 ReleaseQualityAssessment]
    C19 --> C20[C20 ReleaseReadinessReport]
    C20 --> DEPLOY[deploy]
    DEPLOY --> C21[C21 ProductionQualityReport]
    C21 -.-> C22
    C13 & C15 & C19 & C21 & C22 --> C24[C24 DeliveryPerformanceReport]
    ANY((cualquier agente)) -.-> C16[C16 ReclassificationRequest] -.-> RC
    ALL((trazas)) -.-> C23[C23 AgentEvaluationReport]
```

## Invalidación por ID

Un contrato `APPROVED` es inmutable. Cuando se publica una versión nueva (`supersedes`), **no se invalida el documento entero aguas abajo**, solo lo que depende de los **IDs que han cambiado**. Si no, corregir una errata en un requisito obligaría a rehacer el diseño, la estrategia, la implementación y la verificación completos.

### Algoritmo (lo ejecuta el Contract Registry)
1. **Diff semántico por ID** entre `vN` y `vN+1`: `REQ-*`, `AC-*`, `INV-*`, `NFR-*`, `BR-*` en C04; secciones en C09; `TC-*` en C08. Cada ID queda como `added`, `removed`, `modified` o `unchanged`.
2. **Clasificación del cambio** de cada ID modificado: `editorial` (redacción sin cambio de significado) o `semantic`. La propone el productor y la **confirma QE-A4a** en una revisión ligera. Un `editorial` no invalida nada.
3. **Propagación** por el grafo de referencias: se invalidan solo los elementos que referencian IDs `semantic`, `added` o `removed`.
4. El item vuelve al **primer estado afectado**, con el **alcance reducido** a esos IDs.

### Qué invalida cada cambio
| Si cambia… | Se invalida (solo lo que referencia los IDs cambiados) | El item vuelve a |
|---|---|---|
| C02 (sube de nivel) | Nada; se **añaden** los contratos y gates que exige el nuevo nivel | El primer estado que falte |
| `REQ`/`AC` en C04 | Sus `TC-*` en C08, sus entradas `requirements[]` en C13 y las secciones de C09 que los referencian | `SPEC_REVIEW` (solo esos IDs) |
| `INV`/`NFR` en C04 | Sus `invariant_checks` / `nfr_checks` en C08 y su verificación en C13 | `SPEC_REVIEW` (solo esos IDs) |
| Sección de C09 | Los `TC-*` de C08 que la referencian; la implementación solo si cambian `components_affected` o `constraints_for_developer` | `QUALITY_STRATEGY` |
| `TC-*` en C08 | Los resultados de esos tests en C13/C15 | `VERIFYING` (solo esos tests) |
| Nuevo commit en la PR | C13/C15 del SHA anterior (POL-006); se re-verifica **por impacto** del diff | `VERIFYING` |
| Rebase en la cola de merge | Igual que un commit nuevo | `VERIFYING` (por impacto) |
| C18 con waiver | Nada; queda **anotado** en C13, C19 y C20 | — |

### Ejemplo
Se cambia `AC-AUTH-001-2` (semántico) y se corrige la redacción de `REQ-AUTH-003` (editorial) en C04 v1.3:
- invalida `TC-AUTH-014` y `TC-AUTH-015` (que referencian AC-AUTH-001-2) y la entrada REQ-AUTH-001 de C13;
- REQ-AUTH-003: sin efecto;
- el Developer recibe un C14 limitado a AC-AUTH-001-2 y QE-A4b re-verifica solo esos tests más la regresión por impacto.

## Cadena de trazabilidad

Todo contrato referencia (`references[]`, con `id@version`) los contratos de los que depende. Esto permite reconstruir la cadena completa:

```
C01 → C02 → C04 (REQ-*, AC-*, INV-*) → C07 → C09 → C08 (TC-*) → C10 → C11 (SHA, PR) → C13 (EXEC-*, FIND-*) → [C14 → C11' → C15] → C19 → C20 → C21 → C22
```

Prueba de que funciona: dado un defecto de producción (C22), se tiene que poder llegar en un solo query al requisito, al test que debió detectarlo, al commit, a la decisión de calidad y a la release.

## Matriz productor × consumidor

P = produce · C = consume · v = consume una vista restringida · — = sin acceso

| | Hum | Rigor Engine | WE/PE/EH | PO | Arch | Dev | A4a | A4b | A4c | A4d | A4e |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C01 | P | C | C | C | — | — | — | — | — | C | — |
| C02 | — | P | C | C | C | C | C | C | C | C | — |
| C04 | — | — | C | P | C | C | C | C | C | C | — |
| C07 | — | — | C | C | C | — | P | — | — | C | — |
| C08 | — | — | C | — | — | v | P | C | C | C | — |
| C09 | — | — | C | — | P | C | C | C | — | C | — |
| C11 | — | — | C | — | — | P | — | v | — | C | — |
| C13 | — | — | C | — | — | v | — | P | C | C | C |
| C14 | — | — | P | — | — | C | — | — | — | C | — |
| C17 | C | — | P | — | — | — | — | — | — | — | — |
| C18 | P | C | C | C | C | C | C | C | C | — | — |
| C23 | C | — | C | — | — | — | — | — | — | P | C |
