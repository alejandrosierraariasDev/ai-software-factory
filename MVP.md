# MVP — Esqueleto mínimo de punta a punta (L1)

> El resto de la documentación (`control-plane/`, `agents/`, `contracts/`) describe **el destino**. Este fichero describe **el punto de partida**. Todo lo que no aparece aquí está **aplazado**, no descartado.

## Premisas desde el día 1 ([PRINCIPIOS.md](PRINCIPIOS.md))
El MVP ya cumple las cuatro: control plane en Python sin LLM, Contract Verifier de C09 (git diff), sesión nueva por invocación sin argumentos del Developer, verificación ciega (harness antes de leer el código), canarios en las katas y QE en modo watch en cada push.

## Objetivo
Demostrar con un ciclo completo y medible **una sola tesis**:

> *Un QE independiente que verifica contra la especificación detecta defectos que los tests del propio Developer no detectan, a un coste por item razonable.*

Si esa tesis no se sostiene con datos, añadir más agentes no la arreglará.

## Alcance

| Incluido | Aplazado (y cuándo se incorpora) |
|---|---|
| Solo nivel **L1** (todo item entra como L1) | Rigor Engine, L0, L2–L4 → Etapa 2 |
| 3 agentes: **PO**, **Developer**, **QE** (una instancia para revisar la spec y otra para verificar, en **sesiones separadas**) | Architect → Etapa 3 · QE A4c, A4d y A4e → Etapas 3–4 · Delivery → Etapa 4 |
| 6 contratos: **C04, C08, C09, C10, C11, C13** + envelope | Resto de contratos → según la etapa |
| Reglas en **Python** (funciones puras con `pytest`) | OPA → cuando haya muchas reglas estables |
| Workflow en **LangGraph sin pasos con IA**, con estado en SQLite; agentes con **Claude Code (`claude -p`) y tu suscripción** en Docker (ver [STACK.md](STACK.md)) | PostgreSQL, eventos → Etapa 2 |
| **Dos modelos:** `claude-sonnet-5-5` (PO, Developer) y `claude-opus-5-5` (QE) | Haiku, Fable, proveedor secundario → cuando las mediciones lo justifiquen |
| Human Gateway = **CLI** | UI, Slack, resúmenes agrupados → Etapa 2 |
| GitHub (rama + PR en Draft) y CI local | Jira → Etapa 2 · observabilidad → Etapa 4 |
| Benchmark sintético (ver abajo) | Benchmark con proyectos reales |

## Flujo del MVP

```
ticket ─▶ PO ─▶ C04 ─▶ QE (revisión) ─▶ FAIL? ─▶ PO (una corrección)
                         │ PASS
                         ▼
                 QE (estrategia) ─▶ C08 { tests ocultos }
                         │
          ┌──────────────┴─────────────────┐   (en paralelo)
          ▼                                ▼
   Developer implementa             QE materializa los tests
   (+ sus unitarios/integración)    (ocultos al Developer)
          │                                │
          └────────── C09 ──────────────▶ harness ejecuta TODO ─▶ esqueleto de C10 (código)
                                                    │
                                             QE añade el juicio ─▶ C10
                                                    │
              QE recomienda + reglas Python ─▶ coinciden PASS ─▶ merge
                                              └▶ discrepan ─▶ 2º QE
                                              └▶ FAIL ─▶ C11 ─▶ Developer (máx. 2, luego sube de modelo)
                                                  └▶ ESCALATE ─▶ CLI ─▶ C13
```

## Principios que se aplican desde el día 1
Son baratos de incorporar ahora y caros de añadir después:
1. **El código produce la evidencia; el LLM produce el juicio.** El harness genera las cifras de C10; el LLM solo añade los hallazgos.
2. **Todos los tests del QE ocultos:** el Developer escribe los suyos y recibe los fallos por comportamiento.
3. **Invalidación por ID**, no de documentos completos.
4. **`source_ref` verificable:** cada requisito cita un texto literal de la fuente, y un script comprueba que existe.
5. **Ausencia de evidencia ≠ éxito** (POL-012).

## Benchmark sintético (la vara de medir)
- Repositorio `benchmarks/katas/` con **10–20 ejercicios** pequeños (un carrito con descuentos, un parser de fechas, una máquina de estados de pedidos…).
- Cada kata tiene: un enunciado en lenguaje natural (que hace de "transcripción"), una **suite oculta de aceptación** escrita por el humano (ground truth) y **defectos sembrados** documentados.
- Medidas por ejecución:

| Métrica | Qué demuestra |
|---|---|
| Defectos detectados por los tests del Developer frente a los del QE (sobre la suite oculta del humano) | **La tesis del MVP** |
| Falsos positivos del QE | Fiabilidad |
| Ciclos de remediación por item | Coste de no compartir todos los tests |
| Coste y tiempo por item | Viabilidad |
| Tasa de requisitos sin `source_ref` válido | Calidad del PO |

## Criterios para pasar a la siguiente etapa
| Etapa | Se añade | Solo cuando… |
|---|---|---|
| 2 | Rigor Engine (reglas + análisis estático), L0 con allowlist, L2, Jira, PostgreSQL, resúmenes humanos | El MVP completa más del 80 % de las katas y el QE detecta defectos que el Developer no |
| 3 | Architect, L3, mutation sobre el diff, property-based, Fable | Hay items reales donde un defecto de diseño haya escapado en L2 |
| 4 | Motor de métricas, QE A4c (release, producción y métricas de entrega) y A4d (evaluación de agentes), métricas DORA | Hay despliegues reales |
| 5 | L4, segundo verificador de otro proveedor, A4e (plataforma), UI | Hay valor medido en las etapas anteriores |

## Hipótesis que el MVP debe medir (no asumir)
- **POL-011 (diversidad de modelos):** ¿Opus verificando a Sonnet detecta más que Sonnet verificando a Sonnet? Se ejecuta el benchmark con las dos configuraciones.
- **Tamaño del conjunto reservado:** ¿con qué proporción de tests ocultos se equilibran el *teaching to the test* y los ciclos de remediación?
- **Tabla del Exception Handler:** ¿cuántas excepciones caen en `unclassified` y hay que añadir como reglas?
- **Aislamiento de contexto:** ¿detecta el QE más defectos sin los argumentos del Developer? (A/B con y sin Context Firewall)
