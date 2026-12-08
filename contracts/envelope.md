# Envelope — Sobre común de todos los contratos

Todos los contratos (C01–telemetría) comparten este sobre. El contenido específico va en `payload` y se valida contra el esquema de su `type`.

## Campos

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `id` | string | ✔ | ID estable del artefacto (`REQ-AUTH-101`, `QER-2026-001`…) |
| `type` | enum | ✔ | Tipo de contrato (C01…telemetría) |
| `contract_version` | semver | ✔ | Versión del **esquema** del contrato |
| `version` | semver | ✔ | Versión de **esta instancia** del artefacto |
| `work_item` | string | ✔ | Clave de Jira |
| `rigor_level` | 0–4 | ✔ | Nivel vigente al producirse |
| `producer` | string | ✔ | ID del agente o componente |
| `producer_model` | string | si el productor es un LLM | Modelo usado (para POL-011) |
| `consumers[]` | `{agent, permissions[], view}` | ✔ | Quién puede leerlo, qué puede hacer y qué vista recibe |
| `references[]` | `id@version` | ✔ (puede estar vacío) | Contratos de los que depende |
| `status` | enum | ✔ | Ver ciclo de vida |
| `requested_status` | enum | — | Lo que el productor **pide**; el núcleo decide |
| `evidence[]` | Evidence | según el tipo | Evidencias adjuntas |
| `supersedes` | `id@version` | — | Versión a la que sustituye |
| `expires_at` | datetime | — | Caducidad |
| `governance.approval_policy` | string | ✔ | Política que aprueba (`automated_policy`, `human_required`…) |
| `governance.policy_version` | string | lo rellena el núcleo | Versión de la política que lo aprobó |
| `created_at` | datetime | ✔ | — |
| `payload` | object | ✔ | Contenido específico del tipo |
| `provenance` | map `campo → harness \| ci \| script \| llm \| human` | ✔ en C10, C14, informe de métricas | Quién escribió cada campo. Los marcados como `harness`/`ci`/`script` en el esquema **no** los puede escribir un LLM (POL-019) |
| `change_summary` | `[{id, change: added \| removed \| modified, kind: editorial \| semantic}]` | ✔ si hay `supersedes` | Diff semántico por ID para la invalidación selectiva |

### Evidence
| Campo | Descripción |
|---|---|
| `kind` | `test_run`, `ci_run`, `sast`, `mutation`, `contract_test`, `perf`, `human_decision`… |
| `uri` | Ubicación en el evidence repository (append-only) |
| `execution_id` | ID de ejecución |
| `commit_sha` · `spec_version` · `dataset_version` · `harness_version` | Ligaduras de versión (POL-006) |
| `result` | `PASSED` · `FAILED` · `NOT_EXECUTED` |
| `produced_by` | Agente o herramienta. **Nunca el mismo productor del artefacto que se evalúa** |
| `signature` | Firma de la CI o del harness. Las evidencias sin firma no cuentan para los gates |

## Clase de cada campo: hecho, argumento o afirmación (P0, P2)

Cada campo de cada esquema declara su `field_class`. El Context Firewall y los Contract Verifiers actúan según esa clase:

| `field_class` | Qué es | Llega a un evaluador | Verificación |
|---|---|---|---|
| `fact` | Dato observable (SHA, rutas, IDs, valores medidos, *qué* se desvió) | Sí | Contract Verifier cuando es comprobable |
| `claim` | Afirmación del productor sobre la calidad de su trabajo ("tests OK", "cumple REQ-X") | **Solo si está verificada** | Contract Verifier obligatorio; si no se puede verificar, se elimina |
| `argument` | Justificación o persuasión (`reason`, `rationale`, `notes`, `justification`, `alternatives`) | **Nunca** (POL-021) | — (se guarda para el humano y la auditoría) |

```yaml
# extracto del esquema de C09
technical_deviations[]:
  ref:         { field_class: fact }
  description: { field_class: fact }      # QUÉ se desvió, sin valoraciones
  reason:      { field_class: argument }  # POR QUÉ: no llega al QE
tests_skipped_or_modified[]:
  test:        { field_class: fact }
  reason:      { field_class: argument }
dev_test_results: { field_class: claim }  # solo cuenta con firma de la CI
notes:            { field_class: argument }
```

## Principio: el código produce la evidencia, el LLM produce el juicio

| Lo escribe el código (harness, CI, scripts) | Lo escribe el LLM |
|---|---|
| Cifras (tests ejecutados, pasados, fallidos, flaky) | Hallazgos: descripción, severidad, alcance del bloqueo |
| Estado por requisito (derivado del mapeo test → requisito) | Reevaluación de riesgo |
| SHA, PR, versiones, `execution_id` | Recomendación (PASS / FAIL / ESCALATE) y su razón |
| Métricas (DORA, cobertura, mutation score) | Narrativa e interpretación de tendencias |
| Validación de `source_ref` (la cita existe) | Requisitos, diseño, código, tests |

Flujo típico (C10): el harness genera el **esqueleto** → el LLM completa sus campos mediante salida estructurada → el Registry comprueba `provenance` → el Policy Engine evalúa.

## Ciclo de vida

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> SUBMITTED: productor
    SUBMITTED --> APPROVED: núcleo (Policy Engine allow)
    SUBMITTED --> REJECTED: núcleo (deny)
    APPROVED --> SUPERSEDED: nueva versión
    APPROVED --> INVALIDATED: cambio aguas arriba
    APPROVED --> EXPIRED: expires_at / nuevo SHA
    REJECTED --> [*]
```

Reglas:
- **Solo el núcleo** pasa un contrato a `APPROVED`, `REJECTED` o `INVALIDATED`.
- `APPROVED` es **inmutable**. Cualquier cambio crea una versión nueva con `supersedes`.

## Pydantic (base)

```python
from datetime import datetime, timezone
from enum import Enum
from pydantic import BaseModel, Field

class Rigor(int, Enum):
    L0 = 0; L1 = 1; L2 = 2; L3 = 3; L4 = 4

class Status(str, Enum):
    DRAFT = "DRAFT"; SUBMITTED = "SUBMITTED"; APPROVED = "APPROVED"; REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"; INVALIDATED = "INVALIDATED"; EXPIRED = "EXPIRED"

class View(str, Enum):
    FULL = "full"; STRUCTURED = "structured"; DEVELOPER_VIEW = "developer_view"; FINDINGS_VIEW = "findings_view"

class Consumer(BaseModel):
    agent: str
    permissions: list[str]          # read | implement | verify | validate | authorize_transition
    view: View = View.FULL

class Evidence(BaseModel):
    kind: str
    uri: str
    execution_id: str | None = None
    commit_sha: str | None = None
    spec_version: str | None = None
    dataset_version: str | None = None
    harness_version: str | None = None
    result: str                     # PASSED | FAILED | NOT_EXECUTED
    produced_by: str
    signature: str | None = None

class Governance(BaseModel):
    approval_policy: str
    policy_version: str | None = None

class ContractEnvelope(BaseModel):
    id: str
    type: str
    contract_version: str
    version: str
    work_item: str
    rigor_level: Rigor
    producer: str
    producer_model: str | None = None
    consumers: list[Consumer]
    references: list[str] = []
    status: Status = Status.DRAFT
    requested_status: Status | None = None
    evidence: list[Evidence] = []
    supersedes: str | None = None
    expires_at: datetime | None = None
    governance: Governance
    provenance: dict[str, str] = {}          # campo → harness | ci | script | llm | human
    session_id: str                          # sesión NUEVA por invocación (POL-023)
    change_summary: list[dict] = []          # obligatorio si supersedes
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: dict
```
