# C16 — AgentEvaluationReport

| Campo | Valor |
|---|---|
| Productor | QE-A4d Agent Evaluator |
| Consumidores | Núcleo (validate: POL-015), Humano (approve una promoción vía C13), QE-A4e (read), Motor de métricas (read) |
| Disparador | Evaluación continua por muestreo · **obligatorio** antes de promover un cambio de modelo, prompt, agente, tool, MCP, harness, política o routing |

## Propósito
Demostrar que los agentes (y la fábrica) siguen siendo fiables, y **bloquear cambios que la degradan**.

## Payload
```yaml
agent_evaluation:
  id: AEV-2026-031
  mode: continuous_sampling | change_regression
  subject:
    agent: software-engineer | product-owner | qe-independent-verifier | rigor-classifier | ...
    baseline_config: { model: claude-opus-5-5, prompt_version: "3.2", tools_version: "1.4" }
    candidate_config: { model: ..., prompt_version: ..., ... } | null
  judge: { model: string, must_differ_from_subject: true }    # POL-011
  benchmark:
    suite: string
    version: string
    golden_datasets: [string]
    seeded_defects: int                 # ground truth determinista
  metrics:                              # cada una con su denominador; nunca una nota única
    - { name: task_success_rate, baseline: 0.86, candidate: 0.89, n: 120, delta_significant: true }
    - { name: defect_introduction_rate, baseline: 0.07, candidate: 0.05, n: 120 }
    - { name: unsupported_claim_rate, ... }
    - { name: contract_compliance_rate, ... }
    - { name: cost_per_successful_task_usd, ... }
    - { name: under_classification_rate, ... }   # solo para el Classifier
  verdict: improves | neutral | degrades
  degraded_metrics: [string]
  recommendation: promote | do_not_promote | needs_human_review
```

## Reglas
- POL-015: `verdict == degrades` en una métrica crítica ⇒ deny de la promoción.
- La promoción **siempre** requiere C13, porque es un cambio de configuración de la fábrica.
- A4d no se evalúa a sí mismo; su evaluación usa ground truth y revisión humana.
