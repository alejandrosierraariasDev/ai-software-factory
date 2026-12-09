# Control Plane — 100 % determinista

**Aquí vive el orquestador.** No está en `agents/` porque no es un agente: es la **autoridad** que gobierna el workflow. Y, por la premisa **P1** ([PRINCIPIOS.md](../PRINCIPIOS.md)), **en el control plane no hay ningún LLM.**

> **Regla de oro:** los agentes (LLM) producen artefactos y juicios en el Execution Plane. El control plane los **verifica mecánicamente**, **decide con reglas** y **escala al humano** lo que las reglas no cubren. Nunca improvisa.

## Por qué el orquestador no va en `agents/`
| Si estuviera en `agents/` | Estando en `control-plane/` |
|---|---|
| Parecería un par de los agentes | Queda claro que los **gobierna** |
| Invita a implementarlo como "el agente más listo que habla con todos" | Es código: tablas, reglas y máquinas de estado reproducibles |
| Sus decisiones serían texto generado por un LLM | Sus decisiones son `(input_hash, versión de la regla, regla aplicada)`, con *replay test* |

## Componentes (todos son código)

| Componente | Responsabilidad | Fichero |
|---|---|---|
| Workflow Engine | Máquina de estados por **rebanada**, contadores, plantillas de petición | [workflow-engine.md](workflow-engine.md) |
| Policy Engine | `allow` / `deny` / `escalate` (OPA; Python en el MVP) | [policy-engine.md](policy-engine.md) |
| **Contract Verifiers** | Comprueban mecánicamente las **afirmaciones** de cada contrato (P0) | [contract-verifiers.md](contract-verifiers.md) |
| **Context Firewall** | Agentes sin estado, eliminación de argumentos, orden de derivación ciega (P2) | [context-firewall.md](context-firewall.md) |
| **Exception Handler** | Tabla de decisión ante fallos; lo no previsto se escala al humano | [exception-handler.md](exception-handler.md) |
| Rigor Engine | Nivel L0–L4 por reglas + análisis estático; sin LLM | [rigor-classifier.md](rigor-engine.md) |
| Contract Registry | Custodia, vistas por consumidor, invalidación por ID, procedencia | [contract-registry.md](contract-registry.md) |
| Model Router | `(agente, nivel) → modelo`, solo para el Execution Plane | [model-router.md](model-router.md) |
| Human Gateway | Canal único con el humano, decisiones firmadas, resumen agrupado | [human-gateway.md](human-gateway.md) |
| Delivery Pipeline (CD) | Ejecuta merge, deploy y rollback | [delivery-pipeline.md](futuro/delivery-pipeline.md) |
| **Motor de métricas** | Calcula todas las cifras (entrega, calidad, agentes); el QE solo las interpreta | [metrics-engine.md](metrics-engine.md) |
| Concurrencia | Reservas de ámbito, cola de merge | [concurrency.md](futuro/concurrency.md) |
| Modelo de seguridad | Prompt injection, mínimo privilegio, sandbox | [security-model.md](futuro/security-model.md) |
| Seguimiento en vivo | Qué paso y qué contrato se hace en cada momento, en Jira y Actions | [seguimiento-en-vivo.md](futuro/seguimiento-en-vivo.md) |

## Flujo de un artefacto por el control plane

```
Agente (LLM, sesión nueva) ─▶ contrato
        │
        ▼
Contract Registry ─ valida el esquema y la procedencia
        │
        ▼
Contract Verifier ─ ¿son ciertas sus afirmaciones? (git, CI, fuentes) ──✗──▶ false_claim ─▶ Exception Handler
        │ ✓
        ▼
Control del QE en el traspaso (P3) ─ el QE lo evalúa (sesión nueva, sin argumentos del productor)
        │
        ▼
Policy Engine ─ allow / deny / escalate ─▶ Workflow Engine ─▶ siguiente paso (plantilla)
                                       └─▶ Exception Handler (tabla) ─▶ remediación | C12 | C13 humano
```

## ¿Dónde se usa juicio (LLM) entonces?
Solo en el **Execution Plane** (`../agents/`), y siempre entra al control plane como **datos estructurados** que luego se verifican:

| Juicio necesario | Quién lo hace | Cómo lo usa el control plane |
|---|---|---|
| Riesgo de cada requisito | QE-A4a (C08 `risk_assessment`) | El Rigor Engine **solo puede subir** el nivel con él |
| Causa raíz de un hallazgo | QE-A4b (`root_cause_phase`) | Se comprueba su coherencia con la evidencia y el Exception Handler enruta con la tabla |
| Clasificación de datos | PO (C04), cruzada con un escaneo mecánico | Regla del suelo |
| Recomendación PASS / FAIL | QE | Es un dato más: decide el Policy Engine con la evidencia del harness |
