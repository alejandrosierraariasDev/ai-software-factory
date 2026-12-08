# AI-Native Software Factory — Diseño de roles, contratos y Adaptive SDD

> **⚠ Actualización (2026-12-08):** este documento es la visión inicial. Mandan [PRINCIPIOS.md](PRINCIPIOS.md) y los directorios. Cambios clave: **ya no existe el Orchestrator Agent (LLM)**; el control plane es 100 % determinista (Exception Handler con tabla, Rigor Engine por reglas y análisis estático); agentes sin estado y sin los argumentos de los demás; verificación mecánica de cada afirmación; QE en cada traspaso, con rebanadas verticales y canarios que vigilan al propio QE.


**Base:** `ai_native_software_factory.md` v1.0
**Objetivo de este documento:** concretar roles, responsabilidades, scope, contratos, jerarquía, puntos de intervención humana y el mecanismo de **Adaptive Specification-Driven Development (A-SDD)**, en el que el Orchestrator elige dinámicamente el nivel de ingeniería, y con él los agentes, los gates y los modelos que intervienen.

> **Nota (actualización):** el detalle de cada rol, del orquestador y de los contratos está en `agents/`, `control-plane/` y `contracts/`, que prevalecen sobre este documento. Cambios principales: el QE pasa a tener 5 instancias y 10 dominios; los contratos se renumeran a C01–C25; la regla de modelos pasa a ser "el Verifier va un escalón por encima del Developer".

---

## 0. Diagnóstico del documento original

El documento está bien orientado (separación de planos, verificación independiente, policy as code). Para implementar A-SDD hay que corregir cinco cosas:

| # | Problema en v1.0 | Consecuencia | Cambio propuesto |
|---|---|---|---|
| 1 | El "Orchestrator" mezcla un LLM coordinador con la autoridad de gobierno | Un LLM no determinista acaba decidiendo transiciones: contradice el principio 4 (*Deterministic Decision-Making*) | Partir el orquestador en un **núcleo determinista** (Workflow Engine + Policy Engine), que decide, y un **Orchestrator Agent (LLM)**, que propone, resume y redacta |
| 2 | No hay ninguna función que decida *cuánta* ingeniería necesita un cambio | Todo pasa por el mismo pipeline pesado, o bien nada lo hace | Nuevo componente **Rigor Classifier (Triage)** con un suelo determinista |
| 3 | El Developer hace el diseño técnico | En cambios de alto riesgo, el que diseña también implementa y nadie revisa el diseño | Nuevo rol **Solution Architect**, activado solo en niveles ≥ L2 |
| 4 | QA abarca 7 áreas y dos momentos con objetivos opuestos (revisar la spec y verificar el producto) | Pierde independencia: si el mismo contexto revisa la spec y luego verifica, arrastra sus propios sesgos | Un rol de QA con **dos instancias de contexto separadas**: *Spec Reviewer* y *Independent Verifier* |
| 5 | Existe un contrato directo QA → Delivery | Rompe el hub-and-spoke y la trazabilidad | Delivery **lee** las evidencias del Contract Registry o del bus de eventos, nunca de un agente |

---

## 1. Mapa de roles

```mermaid
flowchart TB
    H["👤 Human — Factory Owner (accountable)"]
    subgraph CP["CONTROL PLANE"]
      direction TB
      subgraph CORE["Núcleo determinista (autoridad)"]
        WE["Workflow Engine<br/>(LangGraph state machine)"]
        PE["Policy Engine<br/>(OPA/Rego)"]
        CR["Contract Registry"]
        EV["Event Store / Audit"]
      end
      subgraph BRAIN["Capa cognitiva (asesora)"]
        OA["Orchestrator Agent (LLM)"]
        RC["Rigor Classifier (LLM + reglas)"]
      end
      HG["Human Gateway"]
      MR["Model Router"]
    end
    subgraph EP["EXECUTION PLANE"]
      PO["A1 Product Owner / BA"]
      AR["A2 Solution Architect (≥L2)"]
      DEV["A3 Software Engineer"]
      QAS["A4a QA — Spec Reviewer"]
      QAV["A4b QA — Independent Verifier"]
      DM["A5 Delivery & Reliability"]
    end
    H <--> HG
    HG <--> OA
    OA -->|propone| WE
    RC -->|propone nivel| WE
    WE <-->|consulta| PE
    WE --> MR
    MR --> PO & AR & DEV & QAS & QAV & DM
    PO & AR & DEV & QAS & QAV & DM -->|contratos| CR
    CR --> EV
```

**Regla de oro:** *los LLM proponen, el núcleo determinista decide y el humano es responsable de lo que el núcleo no puede decidir.*

### 1.1 Tabla resumen

| Rol | Plano | Tipo | Se activa en | Pregunta a la que responde |
|---|---|---|---|---|
| Workflow Engine | Control | Código | Siempre | ¿Qué estado sigue y quién actúa? |
| Policy Engine | Control | Código (Rego) | Siempre | ¿Está permitida esta transición o acción? |
| Contract Registry | Control | Código + DB | Siempre | ¿Qué artefacto es válido, en qué versión y quién puede leerlo? |
| Rigor Classifier | Control | LLM + reglas | Al entrar el trabajo y al reclasificar | ¿Cuánta ingeniería necesita este cambio? |
| Orchestrator Agent | Control | LLM | Siempre (ligero en L0) | ¿Cómo coordino, resumo y escalo? |
| Human Gateway | Control | Código + UI | Al escalar | ¿Qué decisión necesita al humano? |
| Model Router | Control | Código | Siempre | ¿Qué modelo y qué esfuerzo usa este agente en este nivel? |
| A1 Product Owner / BA | Ejecución | LLM | ≥ L1 | ¿Qué hay que construir y cómo sabremos que está bien? |
| A2 Solution Architect | Ejecución | LLM | ≥ L2 | ¿Cómo se construye sin romper el sistema? |
| A3 Software Engineer | Ejecución | LLM + tools | Siempre | Construirlo |
| A4a QA Spec Reviewer | Ejecución | LLM | ≥ L1 | ¿Es la spec completa, consistente y verificable? |
| A4b QA Independent Verifier | Ejecución | LLM + harness | Siempre (L0 = solo CI) | ¿Lo entregado cumple la spec aprobada? |
| A5 Delivery & Reliability | Ejecución | Código + LLM | Siempre (asíncrono) | ¿Cómo rinde la fábrica y está lista la release? |

---

## 2. Responsabilidades y scope de cada rol

El formato es: **Responsable de**, **Puede**, **No puede**, **Contexto que ve** y **Herramientas**.

### 2.1 Workflow Engine (determinista)
- **Responsable de:** la máquina de estados del work item, los checkpoints, los reintentos, los timeouts y la asignación de tareas a agentes.
- **Puede:** avanzar o retroceder el estado *solo* si el Policy Engine responde `allow`; invocar agentes a través del Model Router; abrir escalados.
- **No puede:** interpretar lenguaje natural ni aceptar un `PASS` sin evidencia.
- **Implementación:** grafo LangGraph con checkpointer en PostgreSQL. **Cada arista del grafo es una consulta a OPA.**

### 2.2 Policy Engine (determinista)
- **Responsable de:** evaluar las políticas POL-001 a POL-010 y además las **políticas de nivel** (qué gates exige cada nivel L0–L4) y el **suelo de rigor** (§4.3).
- **Puede:** devolver `allow`, `deny` o `escalate`, siempre con su motivo.
- **No puede:** modificarse a sí mismo. Las políticas se versionan en Git, con CODEOWNERS humano obligatorio.

### 2.3 Contract Registry
- **Responsable de:** guardar los contratos inmutables y versionados, aplicar los permisos por consumidor, gestionar las relaciones `supersedes` y la caducidad, y validar los esquemas con Pydantic o JSON Schema.
- **Regla:** un agente solo lee los contratos en los que figura como `consumer`. El resto no existe para él (**aislamiento de contexto por diseño**).

### 2.4 Rigor Classifier (Triage)
- **Responsable de:** asignar un nivel L0–L4 a cada work item y recalcularlo cuando llegan señales nuevas.
- **Entradas:** el ticket o la petición, el diff estimado (si existe), metadatos del repositorio (ownership, criticidad de los módulos, densidad histórica de defectos), el estado del error budget y la clasificación de los datos tocados.
- **Salida:** el contrato `RigorAssessment`, con nivel, puntuación por dimensión, confianza y justificación.
- **Puede:** proponer un nivel y proponer **subirlo** en cualquier momento.
- **No puede:** bajar del suelo determinista, ni bajar el nivel de un item en curso. Bajar de nivel es siempre una decisión humana.

### 2.5 Orchestrator Agent (LLM)
- **Responsable de:** coordinar, componer las peticiones a los agentes a partir de contratos, resumir las evidencias, redactar los informes de decisión o excepción para el humano y diagnosticar qué contrato o artefacto ha fallado para lanzar una remediación dirigida (sin reiniciar el workflow).
- **Puede:** proponer transiciones, proponer remediaciones, solicitar reclasificación y preguntar al humano a través del Human Gateway.
- **No puede:** escribir código ni specs, aprobar un gate, ignorar un `deny` de OPA, ni ver el razonamiento privado de los agentes (solo sus `StatusReport` y evidencias).
- **Contexto:** estados, contratos, evidencias y métricas. Es *visibilidad global sin contexto global*.

### 2.6 Human Gateway
- **Responsable de:** la cola de decisiones humanas con SLA, la presentación del `DecisionRequest` (opciones, riesgo, evidencia y recomendación) y el registro firmado del `HumanDecisionRecord`.
- Es **el único canal** entre el humano y la fábrica. El humano no habla directamente con los agentes; así toda decisión queda auditada.

### 2.7 A1 — Product Owner / Business Analyst
- **Responsable de:** elicitación, requisitos funcionales (RF) y no funcionales (RNF), user stories, criterios de aceptación, Gherkin, invariantes de negocio, dependencias, detección de ambigüedades y sincronización con Jira.
- **Puede:** crear y editar issues de Jira en estado borrador y emitir `ClarificationRequest`.
- **No puede:** decidir la solución técnica, modificar una spec ya `APPROVED` (solo puede emitir una nueva versión, que vuelve a revisión), ni resolver por sí mismo una ambigüedad de negocio (eso escala al humano).
- **Escala con el nivel:** L1 genera story + AC + 1–3 escenarios Gherkin; L2 añade RNF y trazabilidad; L3–L4 añaden invariantes formales y casos negativos exhaustivos.
- **Herramientas:** Meet/Notes (lectura), Jira (escritura limitada), repositorio de `specifications/`.

### 2.8 A2 — Solution Architect (nuevo, ≥ L2)
- **Responsable de:** el diseño técnico, los ADR, el impacto en contratos de API (OpenAPI), el plan de migración de datos, el threat model (L3+) y el presupuesto de rendimiento.
- **Puede:** leer el repositorio completo (solo lectura) y producir el `TechnicalDesign`.
- **No puede:** implementar, ni cambiar requisitos. Si el diseño exige un cambio de requisito, emite `ClarificationRequest` hacia el PO.
- **Por qué separarlo:** en los niveles altos el defecto más caro es el de diseño, y el Developer no debe auto-aprobar su diseño. Es el mismo principio que *"no apruebas tu propio trabajo"*, aplicado al *cómo*.

### 2.9 A3 — Software Engineer
- **Responsable de:** la implementación, la refactorización, los tests de desarrollo, las ramas, los commits, las PR y la documentación técnica.
- **Puede:** escribir en su rama, abrir PR en Draft, ejecutar tests y CI, y lanzar sub-workers efímeros (por ejemplo para explorar el codebase) con un subconjunto de sus permisos.
- **No puede:** mergear, modificar la baseline de la spec, tocar `quality-platform/`, las políticas o los tests de aceptación de QA, ni marcar su trabajo como verificado.
- **Debe** declarar en `ImplementationSubmission` cualquier **desviación técnica**. Una desviación significativa dispara la reclasificación (§4.4).

### 2.10 A4 — Quality Engineer (un rol, dos instancias)
Un solo rol y una sola política de calidad, pero **dos sesiones con contextos que no se mezclan**:

**A4a Spec Reviewer** (antes del desarrollo)
- Valida que la spec sea completa, consistente, verificable y trazable. Deriva el `VerificationPlan` (qué se va a probar y cómo) **antes** de que exista código.
- Salida: `SpecQualityReport` + `VerificationPlan`.

**A4b Independent Verifier** (después del desarrollo)
- Ejecuta el `VerificationPlan` contra el commit exacto: tests de aceptación propios, contract, property-based, mutation (L3+), rendimiento y seguridad según el nivel.
- **No recibe** el contexto del Developer, solo la PR, el diff, el SHA y la baseline.
- **Puede:** dar FAIL con evidencia y registrar defectos en Jira.
- **No puede:** dar el PASS del workflow (lo da OPA sobre sus evidencias), modificar el código bajo prueba, ni alterar resultados.
- **Independencia de modelo:** el Verifier debe usar un modelo distinto del que usó el Developer en ese item (§5.3).

### 2.11 A5 — Delivery & Reliability Manager
- **Responsable de:** las métricas DORA, de flujo, de calidad, de fiabilidad y de los agentes; los informes por iteración y el *release readiness report*.
- **Split interno:** el **cálculo** de métricas es código determinista (pipelines SQL o Python sobre el Event Store). El LLM solo **interpreta** tendencias y redacta el informe.
- **No puede:** cambiar umbrales de release ni políticas, ni autorizar la release (solo la recomienda).
- **Bucle de calibración:** alimenta al Rigor Classifier con datos como "defectos escapados por nivel". Si los L1 escapan defectos, el suelo se endurece (cambio de política aprobado por el humano).

---

## 3. Jerarquía y separación de poderes

```
NIVEL 0  Human Factory Owner ─────────── accountable · dueño de políticas, riesgo y presupuesto
            │ (solo vía Human Gateway)
NIVEL 1  Núcleo determinista ─────────── AUTORIDAD: Workflow Engine + Policy Engine
            │   ▲ propone
            │   └── Orchestrator Agent · Rigor Classifier  (asesores, sin autoridad)
            │
NIVEL 2  Agentes de ejecución ─────────── PARES, sin jerarquía entre ellos
            │   PO (qué) · Architect (cómo) · Dev (construye) · QA (verifica) · Delivery (mide)
            │
NIVEL 3  Sub-workers efímeros ─────────── heredan un SUBCONJUNTO de permisos del padre;
                                          mueren con la tarea y responden solo al padre
```

**Principios de jerarquía:**
1. **La autoridad no es la inteligencia.** El modelo más capaz (Architect o Verifier en L4) no tiene más poder que un script de 50 líneas de Rego.
2. **Los agentes de nivel 2 no se dan órdenes entre sí.** Toda petición pasa por el Workflow Engine como contrato. Así el Developer no puede "pedirle" a QA que relaje un test.
3. **QA tiene veto (FAIL), pero no aprobación.** Delivery recomienda, pero no autoriza. Solo OPA aprueba, y el humano puede *eximir* (waiver) con registro.
4. **Hacia abajo se delegan permisos, nunca se amplían.** Un sub-worker no puede tener un permiso que su padre no tenga.

### 3.1 RACI por fase

R = Responsible, A = Accountable, C = Consulted, I = Informed, — = no participa.

| Fase | Human | Núcleo (WE+PE) | Orch. Agent | Classifier | PO | Arch | Dev | QA-S | QA-V | Delivery |
|---|---|---|---|---|---|---|---|---|---|---|
| Triage / nivel | A (si escalado) | A | C | R | C | — | — | — | — | I |
| Especificación | C (ambigüedades) | A | C | — | R | C | — | C | — | I |
| Revisión de spec | A (L3+) | A | I | — | C | C | — | R | — | I |
| Diseño técnico | A (L4) | A | I | — | C | R | C | C | — | I |
| Implementación | — | A | C | — | I | C | R | — | — | I |
| Verificación | — | A | I | — | — | — | I | — | R | I |
| Gate merge | A (waivers) | **R/A** | C | — | — | — | I | C | C | I |
| Release | A (L3+) | R | C | — | — | — | — | — | C | C |
| Métricas | I | I | I | I | — | — | — | — | — | R/A |
| Cambio de políticas | **R/A** | — | C | — | — | — | — | — | — | C |

---

## 4. Adaptive Specification-Driven Development

### 4.1 Idea

No todo cambio merece el mismo rigor. Arreglar una errata no necesita Gherkin, ADR ni mutation testing; un cambio en la autorización de pagos sí. El Orchestrator selecciona un **nivel de ingeniería**, y ese nivel determina:

- **qué agentes** participan,
- **qué artefactos de spec** se exigen,
- **qué gates** aplica el Policy Engine,
- **qué modelos y qué esfuerzo** asigna el Model Router,
- **dónde interviene el humano**.

### 4.2 Los cinco niveles

| | **L0 Fast lane** | **L1 Lightweight** | **L2 Standard SDD** | **L3 Rigorous** | **L4 Critical** |
|---|---|---|---|---|---|
| **Ejemplos** | Errata, copy, bump de dependencia patch, config no sensible | Bugfix acotado, pequeña feature dentro de un módulo | Feature que cruza módulos, endpoint nuevo interno | API pública, cambio de modelo de datos, auth, PII, pagos | Migración irreversible, seguridad crítica, cumplimiento regulatorio |
| **Agentes** | Dev + CI | PO, QA-S (ligero), Dev, QA-V | + Architect (design note) | + Architect (ADR + threat model) | + 2º Verifier de otra familia de modelo |
| **Spec mínima** | Ticket + 1 AC | Story + AC + 1–3 Gherkin | RF, RNF, Gherkin, trazabilidad | + invariantes formales, casos negativos, contratos OpenAPI | + plan de rollback, criterios de canary |
| **Verificación** | Lint, unit, SAST (solo CI) | Aceptación de QA + regresión dirigida | + contract + property-based | + mutation, rendimiento, seguridad, exploratorio | + revisión cruzada por dos verificadores, canary/staged rollout |
| **Remediaciones máx.** | 1 → sube a L1 | 3 | 3 | 2 | 1 |
| **Presupuesto orientativo** | < $0.50 | < $3 | < $15 | < $60 | Definido por el humano |
| **Humano** | Nunca | Solo si escala | Si la ambigüedad es de negocio | Aprueba spec y release | Aprueba spec, diseño, release y rollout |
| **Merge** | Auto si CI pasa | Auto si los gates pasan | Auto si los gates pasan | Auto + aprobación humana de release | Manual |

Los presupuestos son orientativos; calíbralos con datos reales de coste por story (§7.5 del documento original).

### 4.3 Cómo se decide el nivel (algoritmo)

```
nivel_final = max( suelo_determinista , propuesta_LLM )
```

**1. Suelo determinista (Rego, no negociable).** Son reglas sobre hechos verificables:

```rego
package factory.rigor

floor := 4 if { input.touches.data_migration_irreversible }
floor := 4 if { input.touches.paths[_] == "security/crypto/**" }
floor := 3 if { input.data_classes[_] in {"PII", "PAYMENT", "CREDENTIALS"} }
floor := 3 if { input.touches.public_api_contract }
floor := 3 if { input.touches.auth }
floor := 2 if { count(input.touches.modules) > 2 }
floor := 2 if { input.error_budget_remaining < 0.25 }
floor := 1 if { input.type == "feature" }
default floor := 0
```

(Pseudocódigo: en Rego real hay que resolver los conflictos entre reglas, por ejemplo con `max` sobre un conjunto.)

**2. Propuesta del LLM (Rigor Classifier).** Puntúa de 0 a 4 seis dimensiones y devuelve el nivel junto con una confianza:

| Dimensión | Pregunta |
|---|---|
| Blast radius | ¿A cuántos usuarios, servicios o módulos afecta si falla? |
| Reversibilidad | ¿Se puede revertir con un rollback de código? |
| Sensibilidad de datos | ¿Toca PII, dinero o credenciales? |
| Novedad | ¿Sigue un patrón existente o introduce tecnología o diseño nuevos? |
| Ambigüedad | ¿Cuántas preguntas abiertas de negocio quedan? |
| Historial | ¿Qué densidad de defectos tiene la zona tocada? |

**3. Reglas de confianza:**
- Si la confianza es menor de 0.7, se sube un nivel automáticamente (*ante la duda, más rigor*).
- Si la propuesta del LLM supera al suelo en 2 o más niveles, se escala al humano: probablemente falta una regla determinista.

### 4.4 Reclasificación dinámica (en vuelo)

El nivel **no es fijo**. Estas señales disparan `ReclassificationRequest`:

| Señal | Origen | Efecto |
|---|---|---|
| El Dev declara una desviación técnica que toca migraciones, auth o API pública | ImplementationSubmission | Recalcular el suelo, normalmente al alza |
| Se agota el número de remediaciones del nivel | Workflow Engine | +1 nivel, o escalar si ya es L4 |
| QA-V encuentra un defecto de severidad alta | QualityEvidenceReport | +1 nivel para el resto del item |
| El diff real es mayor de lo estimado (por ejemplo > 3× los ficheros) | GitHub | Recalcular |
| El error budget se agota durante el sprint | Observabilidad | Subir el suelo de todos los items de ese servicio |
| PO detecta ambigüedad de negocio | ClarificationRequest | Pausa + humano (el nivel no cambia) |

**Subir de nivel:** es automático, y el trabajo ya hecho se reutiliza. Solo se añaden los artefactos y gates que faltan; el workflow no se reinicia.
**Bajar de nivel:** solo lo decide el humano, con un `HumanDecisionRecord`.

### 4.5 Máquina de estados

```mermaid
stateDiagram-v2
    [*] --> TRIAGE
    TRIAGE --> IMPLEMENTING: L0
    TRIAGE --> SPECIFYING: L1+
    SPECIFYING --> SPEC_REVIEW
    SPEC_REVIEW --> SPECIFYING: FAIL
    SPEC_REVIEW --> HUMAN_SPEC_APPROVAL: L3+
    SPEC_REVIEW --> DESIGNING: L2
    SPEC_REVIEW --> IMPLEMENTING: L1
    HUMAN_SPEC_APPROVAL --> DESIGNING
    DESIGNING --> HUMAN_DESIGN_APPROVAL: L4
    DESIGNING --> IMPLEMENTING: L2-L3
    HUMAN_DESIGN_APPROVAL --> IMPLEMENTING
    IMPLEMENTING --> VERIFYING
    VERIFYING --> GOVERNANCE_GATE
    GOVERNANCE_GATE --> REMEDIATING: FAIL (intentos < max)
    REMEDIATING --> VERIFYING
    GOVERNANCE_GATE --> RECLASSIFY: señal de riesgo / intentos agotados
    RECLASSIFY --> SPECIFYING: hace falta spec adicional
    RECLASSIFY --> DESIGNING: hace falta diseño
    GOVERNANCE_GATE --> ESCALATED: ESCALATE
    ESCALATED --> REMEDIATING: decisión humana
    ESCALATED --> CANCELLED
    GOVERNANCE_GATE --> READY_TO_MERGE: PASS
    READY_TO_MERGE --> MERGED: L0-L2 auto
    READY_TO_MERGE --> HUMAN_RELEASE_APPROVAL: L3+
    HUMAN_RELEASE_APPROVAL --> MERGED
    MERGED --> MONITORING
    MONITORING --> [*]
```

`HUMAN_*` y `ESCALATED` son estados en los que el workflow queda **suspendido con checkpoint**: cero coste mientras se espera.

---

## 5. Un modelo distinto por agente (Model Router)

### 5.1 Principios
1. **El modelo depende del rol *y* del nivel.** El Model Router resuelve `(agente, nivel) → (modelo, esfuerzo)`. Es la segunda dimensión del "adaptive".
2. **Mucho razonamiento donde el error es caro y difícil de detectar** (spec, diseño, verificación). **Velocidad y coste bajo donde el error lo detecta un gate determinista** (L0, extracción, métricas).
3. **Diversidad de modelos para la independencia.** Si el mismo modelo implementa y verifica, sus errores están correlacionados: comparten puntos ciegos. El Verifier usa siempre un modelo distinto del Developer, y en L4 uno de otra familia o proveedor.
4. **Lo determinista no usa LLM.** Workflow Engine, Policy Engine y el cálculo de métricas son código.
5. **Configurable y medido.** Las asignaciones son la hipótesis inicial. Las métricas de agentes (§7.5: task success, defect introduction, coste por story) deciden si se cambian.

### 5.2 Modelos de referencia (precios por millón de tokens, entrada/salida)

| Modelo | ID | Precio | Perfil |
|---|---|---|---|
| Claude Fable 5.2 | `claude-fable-5-2` | $8 / $40 | El más capaz: razonamiento profundo y trabajo largo. Caro y lento |
| Claude Opus 5.5 | `claude-opus-5-5` | $4 / $20 | Muy capaz en coding agéntico y razonamiento. Buen equilibrio |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | $2 / $10 | Rápido y capaz para coding y agentes del día a día |
| Claude Haiku 5.5 | `claude-haiku-5-5` | $0.10 / $0.50 | Muy barato y rápido: clasificación, extracción, volumen |

Todos tienen contexto de 1M tokens, lo que es útil para que el PO procese transcripciones largas y para que el Architect lea el repositorio. El esfuerzo se controla con `output_config.effort` (`low` … `max`).

### 5.3 Asignación agente × nivel

| Agente | L0 | L1 | L2 | L3 | L4 | Por qué |
|---|---|---|---|---|---|---|
| **Rigor Classifier** | Sonnet 5.5 · low | ← | ← | ← | ← | Clasificación estructurada y frecuente. El suelo determinista compensa sus errores |
| **Orchestrator Agent** | Haiku 5.5 | Sonnet 5.5 · medium | Opus 5.5 · medium | Opus 5.5 · high | Opus 5.5 · high | En L0 solo enruta. En niveles altos diagnostica fallos y redacta decisiones para el humano |
| **A1 PO / BA** | — | Sonnet 5.5 · medium | Opus 5.5 · high | Opus 5.5 · high | Opus 5.5 · xhigh | Detectar ambigüedad y casos negativos exige razonamiento. Las transcripciones largas aprovechan el contexto de 1M |
| ↳ extracción de transcripciones | — | Haiku 5.5 | Haiku 5.5 | Haiku 5.5 | Haiku 5.5 | Sub-worker: limpia y extrae decisiones de Meet. Es volumen, no juicio |
| **A2 Architect** | — | — | Opus 5.5 · high | Fable 5.2 · high | Fable 5.2 · high | El defecto de diseño es el más caro. Se usa pocas veces, así que el coste de Fable está justificado |
| **A3 Software Engineer** | Sonnet 5.5 · low | Sonnet 5.5 · medium | Opus 5.5 · high | Opus 5.5 · xhigh | Opus 5.5 · xhigh | Coding agéntico. `xhigh` es el punto óptimo para tareas largas y difíciles |
| ↳ exploración del codebase | Haiku 5.5 | Haiku 5.5 | Sonnet 5.5 · low | Sonnet 5.5 · low | Sonnet 5.5 · low | Leer mucho y resumir poco. No contamina el contexto del Dev |
| **A4a QA Spec Reviewer** | — | Sonnet 5.5 · medium | Sonnet 5.5 · high | Opus 5.5 · high | Opus 5.5 · xhigh | Revisión crítica de la spec y diseño del plan de verificación |
| **A4b QA Verifier** | (solo CI) | Opus 5.5 · medium ¹ | Opus 5.5 · high ¹ | Fable 5.2 · high | Fable 5.2 · high **+ 2º verificador de otro proveedor** | ¹ Distinto del Dev: si el Dev usa Sonnet, verifica Opus. En L3+ verifica un modelo más capaz que el que implementó |
| **A5 Delivery** — cálculo | código | código | código | código | código | Las métricas no las calcula un LLM |
| **A5 Delivery** — narrativa | Haiku 5.5 | Haiku 5.5 | Sonnet 5.5 · medium | Sonnet 5.5 · medium | Sonnet 5.5 · high | Interpretar tendencias y redactar. Volumen moderado |
| **Agent Evaluator** (LLM-as-judge de la fábrica) | Opus 5.5 · high, siempre de distinto modelo que el agente evaluado | | | | | Benchmarks de la propia fábrica (§9 original) |

**Regla del Model Router:** `verifier_model != developer_model` para el mismo work item. El Router lo garantiza y el Policy Engine lo comprueba (nueva política **POL-011 Model Independence**).

### 5.4 Configuración (ejemplo)

```yaml
# control-plane/model-router/routing.yaml
version: 1.0.0
providers:
  anthropic: { sdk: anthropic }
  secondary: { sdk: openai }        # solo para el 2º verificador en L4 (diversidad de proveedor)

defaults:
  fallback_on_refusal: true          # server-side fallbacks en modelos que lo soportan
  max_cost_per_item_usd: { L0: 0.5, L1: 3, L2: 15, L3: 60, L4: null }

routes:
  rigor_classifier:  { "*": { model: claude-sonnet-5-5, effort: low } }
  product_owner:
    L1: { model: claude-sonnet-5-5, effort: medium }
    L2: { model: claude-opus-5-5,   effort: high }
    L3: { model: claude-opus-5-5,   effort: high }
    L4: { model: claude-opus-5-5,   effort: xhigh }
  architect:
    L2: { model: claude-opus-5-5,   effort: high }
    L3: { model: claude-fable-5-2,  effort: high }
    L4: { model: claude-fable-5-2,  effort: high }
  software_engineer:
    L0: { model: claude-sonnet-5-5, effort: low }
    L1: { model: claude-sonnet-5-5, effort: medium }
    L2: { model: claude-opus-5-5,   effort: high }
    L3: { model: claude-opus-5-5,   effort: xhigh }
    L4: { model: claude-opus-5-5,   effort: xhigh }
  qa_verifier:
    L1: { model: claude-opus-5-5,   effort: medium }
    L2: { model: claude-opus-5-5,   effort: high }
    L3: { model: claude-fable-5-2,  effort: high }
    L4:
      - { model: claude-fable-5-2,  effort: high }
      - { provider: secondary, model: "<modelo-de-otra-familia>" }

constraints:
  - rule: verifier_model_differs_from_developer_model
    on_violation: reroute            # si el Dev se escaló a Opus, el Verifier sube a Fable
```

---

## 6. Contratos entre roles

### 6.1 Topología: hub-and-spoke con registro

- **Agente → núcleo:** cada salida es un contrato que se escribe en el Contract Registry, y se emite un evento.
- **Núcleo → agente:** cada petición es un contrato que referencia (por ID y versión) los artefactos que el agente puede leer.
- **Agente → agente:** **no hay comunicación directa.** La "comunicación" es leer un artefacto del registro en el que se figura como consumer. Esto sustituye la fila QA → Delivery del documento original.
- **A2A** se reserva para el futuro, cuando haya agentes externos a la fábrica (Fase 5). Dentro de la fábrica, el registro y los eventos son suficientes y más auditables.

### 6.2 Sobre común (envelope)

```python
# contracts/schemas/envelope.py
from enum import Enum
from pydantic import BaseModel, Field
from datetime import datetime

class Rigor(int, Enum):
    L0 = 0; L1 = 1; L2 = 2; L3 = 3; L4 = 4

class Status(str, Enum):
    DRAFT = "DRAFT"; SUBMITTED = "SUBMITTED"; APPROVED = "APPROVED"
    REJECTED = "REJECTED"; SUPERSEDED = "SUPERSEDED"; EXPIRED = "EXPIRED"

class Consumer(BaseModel):
    agent: str
    permissions: list[str]                 # read | implement | verify | validate | authorize_transition

class Evidence(BaseModel):
    kind: str                              # test_run | sast | mutation | ci_run | human_decision ...
    uri: str
    commit_sha: str | None = None
    spec_version: str | None = None
    result: str                            # PASSED | FAILED | NOT_EXECUTED
    produced_by: str                       # agente o herramienta (no se puede auto-certificar)

class ContractEnvelope(BaseModel):
    id: str                                # p.ej. REQ-AUTH-101
    type: str                              # ver tabla 6.3
    version: str                           # semver
    work_item: str                         # Jira key
    rigor_level: Rigor
    producer: str
    producer_model: str                    # trazabilidad de modelo (POL-011)
    consumers: list[Consumer]
    references: list[str] = []             # IDs@versión de los contratos de los que depende
    status: Status
    evidence: list[Evidence] = []
    supersedes: str | None = None
    expires_at: datetime | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    payload: dict                          # validado contra el esquema específico de `type`
```

### 6.3 Matriz de contratos (revisada)

| # | Contrato | Productor → Consumidor(es) | Niveles | Gate que lo valida |
|---|---|---|---|---|
| C1 | `WorkItemIntake` | Human/Jira → Classifier | todos | esquema |
| C2 | `RigorAssessment` | Classifier → Núcleo | todos | suelo Rego, confianza |
| C3 | `SpecificationRequest` | Núcleo → PO | ≥L1 | — |
| C4 | `RequirementsSpecification` | PO → Núcleo → (QA-S, Arch, Dev, QA-V) | ≥L1 | POL-001 |
| C5 | `ClarificationRequest` | PO/Arch/Dev → Núcleo → Human | ≥L1 | — |
| C6 | `SpecQualityReport` + `VerificationPlan` | QA-S → Núcleo (el plan, solo a QA-V) | ≥L1 | POL-002 |
| C7 | `TechnicalDesign` (+ADR, threat model) | Arch → Núcleo → (Dev, QA-V) | ≥L2 | completitud por nivel |
| C8 | `ApprovedImplementationRequest` | Núcleo → Dev | todos | spec `APPROVED` |
| C9 | `ImplementationSubmission` | Dev → Núcleo | todos | POL-005, POL-006 |
| C10 | `IndependentVerificationRequest` | Núcleo → QA-V | todos (L0: CI) | — |
| C11 | `QualityEvidenceReport` | QA-V → Núcleo | todos | POL-003, 004, 009, 011 |
| C12 | `RemediationRequest` | Núcleo → Dev (con evidencia del fallo) | todos | contador de intentos |
| C13 | `ReclassificationRequest` | cualquier agente/núcleo → Classifier | todos | sube: auto · baja: humano |
| C14 | `DecisionRequest` | Orch. Agent → Human Gateway | por escalado | — |
| C15 | `HumanDecisionRecord` | Human → Núcleo (inmutable, firmado) | por escalado | identidad + rol |
| C16 | `ReleaseReadinessReport` | Delivery → Núcleo | todos | POL-008 |
| C17 | `DeliveryPerformanceReport` | Delivery → Human (vía Gateway) | iteración | — |
| C18 | `StatusReport` | cualquier agente → Orch. Agent | todos | — (operativo) |

**Reglas transversales:**
- Los contratos `APPROVED` son **inmutables**. Cambiar algo crea una versión nueva con `supersedes`, y los consumidores aguas abajo quedan invalidados (por ejemplo, una spec nueva invalida la `QualityEvidenceReport` anterior).
- Toda `Evidence` lleva `commit_sha` y `spec_version` (POL-006), y `produced_by` nunca puede ser el mismo productor del artefacto evaluado.
- Un agente **solicita** un estado; el núcleo lo **otorga**.

---

## 7. Intervención humana: dónde sí y dónde no

### 7.1 Siempre humano (no delegable)

| Decisión | Motivo |
|---|---|
| Cambiar políticas, umbrales, suelos de rigor o la tabla de routing de modelos | La fábrica no puede reescribir sus propias reglas (principio 4) |
| **Bajar** el nivel de rigor de un item | Es la vía más directa para saltarse los controles |
| Waiver de un FAIL o de un hallazgo de seguridad crítico | Aceptar un riesgo es *accountability*, no ejecución |
| Decisiones de negocio ambiguas (priorizar, elegir entre interpretaciones) | Los agentes no son dueños del negocio |
| Aprobar la spec en L3–L4 y el diseño en L4 | Coste de error alto y difícil de revertir |
| Release a producción en L3–L4 | Impacto en cliente |
| Operaciones irreversibles en producción (migraciones destructivas, borrados) | No hay rollback |
| Ampliar presupuesto de coste o de reintentos | Control financiero |
| Ampliar los permisos o herramientas de un agente | Superficie de ataque |

### 7.2 Humano condicional (por escalado)

| Disparador | Ejemplo |
|---|---|
| Confianza del Classifier < 0.7 en un item que sale ≥ L3 | "No tengo claro si esto toca PII" |
| LLM y suelo discrepan en 2 o más niveles | Posible regla de suelo que falta |
| Remediaciones agotadas en L4, o reclasificación por encima de L4 | No queda nivel superior |
| Contratos en conflicto (dos specs aprobadas contradictorias) | Requiere arbitraje |
| Presupuesto del item al 80 % | Seguir, parar o ampliar |
| Error budget agotado y release pendiente | Velocidad frente a fiabilidad |

### 7.3 Nunca humano (autonomía completa)

- El flujo completo de L0, y de L1–L2 cuando no hay escalados.
- PR en Draft, commits, ramas, generación de tests y ejecución de CI.
- Bucles de remediación dentro de los límites.
- **Subir** el nivel de rigor.
- Sincronización con Jira, registro de defectos y su vinculación a historia, PR y commit.
- Cálculo de métricas e informes.
- Merge de L0–L2 cuando OPA da PASS.

### 7.4 Humano informativo (asíncrono, no bloquea)
- `DeliveryPerformanceReport` por iteración.
- Resumen semanal de escalados, waivers y reclasificaciones (sirve para calibrar los suelos).
- Alertas de deriva: si sube la tasa de defectos escapados por nivel, el humano decide si endurece las políticas.

### 7.5 Cómo se le presenta una decisión al humano

```yaml
decision_request:
  id: DEC-0042
  work_item: PAY-311
  rigor_level: L3
  reason: retry_limit_exceeded
  question: "QA-V rechaza 2 veces por violación del invariante INV-PAY-04 (saldo nunca negativo) en concurrencia."
  options:
    - id: A
      action: "Escalar a L4: rediseño con Architect (Fable) y bloqueo optimista"
      estimated_cost_usd: 18
    - id: B
      action: "Waiver temporal + feature flag desactivado en prod"
      risk: "alto"
    - id: C
      action: "Cancelar el item"
  recommendation: A
  evidence: [ "QER-311-v2", "QER-311-v3", "mutation-report-311" ]
  sla: 24h
```

---

## 8. Ajustes al roadmap

| Fase | Cambio respecto a v1.0 |
|---|---|
| **1** | Construir **solo L1 y L2**, más el Model Router con dos modelos. El núcleo determinista (LangGraph + OPA) va desde el día 1: es la pieza que no se puede añadir después. Classifier = solo reglas de suelo. |
| **2** | Contract Registry con el envelope común + Jira/GitHub. Añadir **L0** (fast lane, demuestra el ahorro) y el Classifier LLM. |
| **3** | **L3**: Architect, mutation y property-based, POL-011 de independencia de modelo. Reclasificación en vuelo. |
| **4** | Delivery Intelligence + **calibración del Classifier** (defectos escapados por nivel → ajuste de suelos). Comparar el coste por story según el routing de modelos. |
| **5** | **L4** con un segundo verificador de otro proveedor, canary y Human Gateway con UI. A2A con agentes externos. |

### Benchmark específico de A-SDD (añadir a `tests/agent-evaluation/`)
- **Precisión del Classifier:** dataset de cambios etiquetados por un humano con su nivel correcto. Métrica clave: **tasa de infra-clasificación** (es la peligrosa; la sobre-clasificación solo cuesta dinero).
- **Coste por nivel frente a defectos escapados por nivel:** demuestra que el rigor adaptativo ahorra sin perder calidad.
- **Inyección de defectos:** sembrar bugs conocidos y medir en qué nivel los detecta la fábrica.

---

## 9. Riesgos principales y mitigaciones

| Riesgo | Mitigación |
|---|---|
| El Classifier infra-clasifica | Suelo determinista, regla de confianza, reclasificación en vuelo y auditoría post-hoc de defectos escapados |
| *Gaming* del nivel (dividir un cambio grande en varios L0) | Una regla de suelo agrega los items relacionados (misma épica o mismos ficheros en una ventana de 24 h) |
| Errores correlacionados entre Dev y QA | POL-011 de independencia de modelo, contextos separados y el plan de verificación escrito *antes* del código |
| Coste disparado en L3–L4 | Presupuesto por nivel, aviso al 80 % y Fable solo en Architect y Verifier |
| El Orchestrator LLM "decide" de facto | No tiene permisos de escritura sobre el estado; solo emite propuestas que OPA evalúa |
| Deriva de modelos (cambia la versión del proveedor) | Versionado de `routing.yaml` y re-ejecución del benchmark de la fábrica antes de cambiar de modelo |
