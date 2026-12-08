# Model Router

## Identidad
| Campo | Valor |
|---|---|
| ID | `model-router` |
| Plano | Control |
| Tipo | Código. Sin LLM |
| Responsabilidad | Resolver `(agente, instancia, nivel, contexto del item) → (proveedor, modelo, esfuerzo, presupuesto)` **solo para los agentes del Execution Plane** (el control plane no usa LLM, POL-028) |

## Principios
1. **El modelo depende del rol *y* del nivel.** Es la segunda dimensión del "adaptive".
2. **Mucho razonamiento donde el error es caro y difícil de detectar** (spec, diseño, verificación). **Velocidad y coste bajo donde el error lo atrapa un gate determinista.**
3. **Fable 5.2 solo en L3–L4.** Es el modelo más caro y se reserva para donde un error es más grave.
4. **La independencia de modelo (POL-011) es una *hipótesis*, no un dogma.** Los modelos de la misma familia comparten datos de entrenamiento y sus errores pueden estar correlacionados. La independencia real viene de verificar contra la spec y de **ejecutar** tests. POL-011 se mantiene mientras el benchmark (A4d) no demuestre que no aporta; si no aporta, se elimina y se ahorra coste.
5. **Lo determinista no usa LLM.**
6. **Configuración versionada.** Un cambio en `routing.yaml` requiere un C23 sin degradación y un C18 (POL-015).
7. **Empezar con dos modelos.** En el MVP: Sonnet (PO, Developer) y Opus (QE). Haiku, Fable y el proveedor secundario se añaden cuando las mediciones lo justifiquen.

## Catálogo

| Modelo | ID | $/M tokens (entrada / salida) | Uso (destino) |
|---|---|---|---|
| Claude Fable 5.2 | `claude-fable-5-2` | 8 / 40 | **Solo L3–L4:** Architect, Verifier, Spec Reviewer |
| Claude Opus 5.5 | `claude-opus-5-5` | 4 / 20 | Developer L3+, PO L2+, Verifier L1–L2, Spec Reviewer L1, juez |
| Claude Sonnet 5.5 | `claude-sonnet-5-5` | 2 / 10 | Developer L0–L2, PO L1, Spec Reviewer L2, test-generator |
| Claude Haiku 5.5 | `claude-haiku-5-5` | 0.10 / 0.50 | Exploración del código (sub-workers), cribado de logs, informes L0–L1 |
| Proveedor secundario | configurable | — | 2º verificador en L4; juez cuando el evaluado es Fable |

## Matriz agente × nivel

| Agente / instancia | L0 | L1 | L2 | L3 | L4 |
|---|---|---|---|---|---|
| A1 PO | — | Sonnet · medium | Opus · high | Opus · high | Opus · xhigh |
| A2 Architect | — | — | Opus · high | Fable · high | Fable · high |
| A3 Developer | Sonnet · low | Sonnet · medium | **Sonnet · high** | Opus · xhigh | Opus · xhigh |
| A4a QE Spec Reviewer ² | — | Opus · medium | Sonnet · high | Fable · medium | Fable · high |
| A4b QE Verifier ¹ | CI | Opus · medium | **Opus · high** | Fable · high | Fable · high + 2º proveedor |
| ↳ test-generator | — | Sonnet · medium | ← | ← | ← |
| A4c QE Release/Prod | — | Sonnet · medium | Sonnet · medium | Opus · high | Opus · high |
| A4d QE Agent Evaluator | Opus · high (≠ evaluado), por **Batch API** | | | | |
| A4e QE Platform Steward | Opus · high (diseño) / Haiku (análisis) / Sonnet (informes) | | | | |

¹ **El Verifier va un escalón por encima del Developer** (Sonnet → Opus → Fable → proveedor secundario), mientras POL-011 siga vigente. En L2 el Developer baja a Sonnet · high para que el Verifier sea Opus y Fable quede reservado para L3+.
² **El Spec Reviewer usa un modelo distinto del PO** en cada nivel (diversidad de interpretación, no necesariamente superior).

## Optimizaciones de coste

| Optimización | Dónde | Efecto |
|---|---|---|
| **Prompt caching** de C04, C09 y la `developer_view` de C08 (prefijo estable: instrucciones de sistema → spec → diseño → contenido variable) | PO→QE, Developer, Verifier y remediaciones | La spec se envía muchas veces por item; con caché, cada lectura cuesta una fracción de la entrada. Atención: la caché es **por modelo**, así que el routing heterogéneo reduce la reutilización entre agentes |
| **Batch API** | A4d (benchmarks y regresión de agentes), informes de tendencias de A4c | Alrededor de un 50 % menos en trabajo no urgente |
| **Esfuerzo antes que modelo** | Todas las rutas | Antes de subir de modelo, probar el mismo modelo con más esfuerzo; un mismo modelo además conserva la caché |
| **Control plane sin LLM** | Todo el control plane | Las peticiones, los diagnósticos y los C17 se generan con plantillas y tablas: coste de LLM cero en la orquestación |
| **Sesiones nuevas + caché** | Todos los agentes (P2) | Cada invocación arranca de cero, pero el prefijo estable (instrucciones de sistema + spec + diseño) se cachea, así que el aislamiento no multiplica el coste de entrada |
| **Sub-workers baratos para leer** | Exploración del código, impact probe, cribado de logs | Evitan llenar el contexto caro con lecturas |

## `routing.yaml`

```yaml
version: 1.2.0
mvp_mode: true                       # true ⇒ solo sonnet y opus; el resto se mapea al más cercano
hypotheses:
  POL-011: { status: under_measurement, benchmark: factory-katas-v1 }
constraints:
  - { rule: "verifier.model != developer.model",          on_violation: upgrade_verifier, enabled_by: POL-011 }
  - { rule: "spec_reviewer.model != product_owner.model", on_violation: swap_reviewer,    enabled_by: POL-011 }
  - { rule: "judge.model != evaluated.model",             on_violation: use_secondary_provider }
  - { rule: "model == claude-fable-5-2 ⇒ level >= 3",     on_violation: downgrade_to_opus }
upgrade_path: [claude-haiku-5-5, claude-sonnet-5-5, claude-opus-5-5, claude-fable-5-2, secondary]
caching:
  stable_prefix: [system_instructions, spec, design, developer_view]
batch:
  routes: [qe-agent-evaluator, delivery-narrative]
budgets_usd: { L0: 0.5, L1: 3, L2: 10, L3: 60, L4: null }
```
