# C03 — AgentRequest — petición del orquestador a un agente

Un solo contrato con varias **variantes**; cada variante comparte el sobre común ([envelope.md](envelope.md)).

## Variante: SpecificationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine (plantilla determinista) |
| Consumidores | PO (read, implement) |
| Niveles | L1–L4 |
| Estado del workflow | → `SPECIFYING` |

### Propósito
Encargar al PO la especificación, con el alcance de artefactos que exige el nivel.

### Payload
```yaml
request:
  work_item_ref: C01@version
  rigor_ref: C02@version
  required_artifacts:              # según el nivel
    user_story: true
    acceptance_criteria: true
    gherkin_min_scenarios: 1 | 3 | ...
    nfr: bool                      # L2+
    business_invariants: bool      # L3+
    rollback_business_criteria: bool   # L4
  authorized_sources: [uri]        # lo que el PO puede leer
  related_specs: [C04-id@version]
  prior_feedback_ref: C06@version | null   # si es una ronda posterior a un FAIL
  round: int
  max_rounds: int
```

### Relaciones
- **Depende de:** C01, C02 y, en rondas posteriores, C06.
- **Respuesta esperada:** C04 (o C05 si hay ambigüedad).

## Variante: SpecificationValidationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine (cuando el PO entrega C04) |
| Consumidores | QE-A4a (read, validate) |
| Niveles | L1–L4 |
| Estado del workflow | → `SPEC_REVIEW` |

### Propósito
Pedir al QE que valide la especificación **antes** del desarrollo. El material de origen lo describe como "PO → QE", pero en esta arquitectura lo emite el núcleo, para mantener el hub-and-spoke.

### Payload
```yaml
validation_request:
  spec_ref: C04@version
  rigor_ref: C02@version
  related_specs: [C04-id@version]
  defect_history_refs: [C15-id]       # defectos previos del área
  quality_policy_version: string       # checklist aplicable al nivel
  round: int
  max_rounds: int
```

### Relaciones
- **Depende de:** C04 y C02.
- **Respuesta esperada:** C06.

## Variante: ApprovedImplementationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine |
| Consumidores | Developer (read, implement) |
| Niveles | Todos |
| Estado del workflow | → `IMPLEMENTING` |

### Propósito
Autorizar formalmente la implementación. Solo se emite si los contratos previos exigidos por el nivel están `APPROVED`.

### Payload
```yaml
implementation_request:
  spec_ref: C04@version | null          # null en L0 (basta con el ticket)
  design_ref: C07@version | null
  strategy_ref: C08@version             # el Developer recibe developer_view
  rigor_ref: C02@version
  repository: string
  base_branch: main
  branch_name: feat/PROJ-101
  definition_of_done: [string]
  dependency_allowlist_ref: uri
  limits:
    budget_usd: number
    max_remediations: int
    max_diff_factor: 3 | 2              # frente a la estimación; si se supera, C12
    timeout_minutes: int
```

### Validación (precondición, Policy Engine)
- Para L1+: C04 APPROVED y C06 PASS. Para L2+: también C07 APPROVED. Para L3+: también C13 de aprobación de la spec. Para L4: también C13 de aprobación del diseño. Siempre: C08 APPROVED.

### Relaciones
- **Respuesta esperada:** C09.

## Variante: IndependentVerificationRequest

| Campo | Valor |
|---|---|
| Productor | Workflow Engine |
| Consumidores | QE-A4b (read, verify); en L4, también el 2º verificador (otro proveedor, ciego) |
| Niveles | Todos (en L0 solo ejecuta los gates de CI) |
| Estado del workflow | → `VERIFYING` |

### Propósito
Pedir la verificación independiente de un **commit exacto** contra la baseline aprobada.

### Payload
```yaml
verification_request:
  mode: initial | reverification
  baseline:
    spec_ref: C04@version
    design_ref: C07@version | null
    strategy_ref: C08@version           # vista full, con los tests reservados
  scope_ids: [REQ-..., TC-...] | all    # re-verificación limitada por ID o por impacto
  target:
    submission_ref: C09@version          # vista structured
    pull_request: 45
    commit_sha: abc123
    previous_commit_sha: string | null   # en re-verificación, para el análisis de impacto
  previous_report_ref: C10@version | null
  open_findings: [FIND-...]              # en re-verificación
  harness_version: "2.1.0"
  environment: staging
  limits: { budget_usd: number, timeout_minutes: int }
  verifier_model_constraint: "!= <developer_model>"   # POL-011
```

### Relaciones
- **Respuesta esperada:** C10 (initial) o C10 (reverification).
