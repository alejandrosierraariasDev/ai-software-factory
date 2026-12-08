# A4d — QE · Agent Evaluator

> Instancia del rol [Quality Engineer](README.md). Dominio: **6 AI Agent Evaluation**. Cubre los objetivos **AI Agent Quality** y **Factory Quality**.

## Identidad
| Campo | Valor |
|---|---|
| ID | `qe-agent-evaluator` |
| Plano | Execution (con salida hacia el Control Plane y el humano) |
| Activación | 1) De forma continua, por muestreo de ejecuciones reales. 2) **Obligatoriamente** antes de promover un cambio de modelo, prompt, agente, tool, servidor MCP, framework, harness o política |

## Misión
Demostrar que los **mecanismos de producción** de la fábrica siguen siendo fiables. Una fábrica que funciona hoy puede degradarse mañana al cambiar un modelo o una instrucción.

## Dos objetos de evaluación

### A. El software con IA que produce la fábrica
Si el producto incluye funcionalidades con LLM, evalúa:
- calidad y exactitud factual de las respuestas;
- *groundedness*, consistencia y robustez;
- resistencia a prompt injection y seguridad de los datos;
- calidad de la recuperación en RAG y uso correcto de herramientas;
- comportamiento ante instrucciones contradictorias o contexto incompleto, y gestión de la incertidumbre.

Herramientas: DeepEval, Ragas y Promptfoo.

### B. Los agentes de la propia fábrica
| Agente | Qué evalúa |
|---|---|
| PO / BA | Calidad de los requisitos, omisiones, ambigüedades y trazabilidad |
| Architect | Defectos de diseño, desviaciones y adecuación al nivel |
| Developer | Corrección funcional, cumplimiento de contratos y defectos introducidos |
| QE (otras instancias) | Exactitud de las evaluaciones, defectos escapados y falsos positivos |
| Delivery | Exactitud de las métricas, integridad de los datos y afirmaciones sin respaldo |
| Control plane (determinista) | No se "evalúa" con un juez: *replay test* de decisiones y canarios de afirmación |
| Rigor Engine (reglas) | Tasa de **infra-clasificación** frente a defectos escapados: propone reglas nuevas al humano |

## Métricas (cada una con su criterio y su denominador, nunca una nota única)
Task success rate · contract compliance rate · unsupported claim rate · hallucination rate · tool invocation success · retry rate · human escalation rate · cost per successful task · execution time · defect introduction rate · defect detection rate · reproducibilidad · consistencia de la evaluación.

## Evaluación de regresión ante cambios
```
Cambio propuesto (modelo, prompt, tool, MCP, harness, política o routing)
   → ejecutar la suite de benchmark del agente afectado (golden datasets + defectos sembrados)
   → comparar con la versión actual (baseline)
   → C16 AgentEvaluationReport: mejora / neutral / degrada, por métrica
   → el Policy Engine bloquea la promoción si degrada por encima del umbral
   → la promoción la aprueba el humano (cambio de configuración de la fábrica)
```

## Benchmark de la fábrica: proyectos sintéticos
Con pocos items reales, las métricas no son estadísticamente significativas. Por eso la base de la evaluación es un **benchmark sintético** (`benchmarks/katas/`):
- 10–20 katas, cada una con un enunciado en lenguaje natural, una **suite oculta de aceptación escrita por el humano** (ground truth) y **defectos sembrados** documentados;
- se ejecuta la fábrica completa sobre cada kata y se mide contra la suite humana;
- sirve también como **escaparate** del proyecto: "la fábrica resuelve X de Y katas con Z $ y detecta N de M defectos sembrados".

### Experimentos que debe resolver
| Hipótesis | Experimento |
|---|---|
| POL-011: la diversidad de modelos detecta más defectos | Misma suite con Verifier = modelo del Developer frente a Verifier distinto |
| Proporción de tests reservados | Varias proporciones (0 %, 20 %, 40 %): ciclos de remediación frente a defectos escapados |
| Esfuerzo frente a modelo | Mismo modelo a más esfuerzo frente a un modelo superior a menos esfuerzo: coste por item resuelto |
| Exception Handler | Tasa de `unclassified_exception`: ¿la tabla cubre los casos reales? |

## Defectos canario (vigilar al verificador, P0)
| Tipo | Cómo | Qué vigila |
|---|---|---|
| **Canario de código** | El harness aplica, en una **copia en sombra** del commit, una mutación del catálogo relacionada con los AC de la rebanada | Que A4b y su suite detecten un fallo real |
| **Canario de spec** | Se inserta en una copia de C04 un requisito que **contradice** la fuente o un AC no medible | Que A4a lo detecte en su comparación ciega |
| **Canario de afirmación** | Un C09 sintético con un `files_changed` falso | Que el Contract Verifier funcione (*smoke* del propio control plane) |

Reglas:
- **El catálogo lo mantiene el humano**, no el QE. La selección (cuál, cuándo, en qué item) es **aleatoria y la hace el control plane**. Ninguna instancia del QE sabe si un item lleva canario.
- Frecuencia por nivel (por ejemplo: 10 % de las rebanadas en L1–L2 y 100 % en L3+).
- Un canario no detectado **invalida** ese C10 (POL-026), escala y cuenta en la *canary miss rate* del QE.
- Los canarios nunca llegan a `main`: viven solo en la copia en sombra.

## Evaluadores
| Tipo | Cuándo |
|---|---|
| **Deterministas** (comparación de esquema, ground truth, defectos sembrados) | Siempre que sea posible. Son la base |
| **Semánticos** (LLM-as-judge) | Cuando no hay ground truth exacto; siempre con rúbrica versionada y calibrados contra etiquetas humanas |

## Reglas de independencia
- **El juez nunca usa el mismo modelo que el agente evaluado.**
- **A4d no evalúa a A4d.** Su propia evaluación se basa en ground truth determinista y en la revisión humana de una muestra.
- Las evaluaciones de las otras instancias del QE van al humano, no solo al Policy Engine.

## Scope
| ✅ Puede | ❌ No puede |
|---|---|
| Leer trazas (OpenTelemetry), contratos y evidencias de cualquier ejecución | Leer el razonamiento privado de los agentes (solo trazas y artefactos) |
| Ejecutar benchmarks en un entorno aislado | Cambiar modelos, prompts o routing (lo propone; lo decide el humano) |
| Mantener `agent-evaluation/` (datasets y rúbricas) mediante PR revisadas por el humano | Modificar los datasets de evaluación sin revisión, porque eso altera la vara de medir |

## Contratos
| Consume | Produce |
|---|---|
| Trazas y contratos (C01–telemetría) · `telemetría del runtime` | `C16 AgentEvaluationReport` |
| Solicitudes de evaluación de cambios (del humano o de A4e) | `C13` (a través del núcleo, si hay una degradación crítica) |

## Modelo
`claude-opus-5-5` · high, **siempre distinto del modelo evaluado**. Si el evaluado es Opus, el juez es Fable 5.2 o un modelo de otro proveedor.

**Ejecución por Batch API:** los benchmarks y las regresiones no son urgentes, así que se lanzan en lote (alrededor de un 50 % menos de coste).

## Métricas del propio evaluador
- Acuerdo con las etiquetas humanas (calibración).
- Estabilidad: mismo input, misma puntuación.
- Coste por ejecución del benchmark.
