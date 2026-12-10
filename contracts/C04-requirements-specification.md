# C04 — RequirementsSpecification

| Campo | Valor |
|---|---|
| Productor | A1 PO / BA |
| Consumidores | QE-A4a (read), Architect (read), Developer (read, implement), QE-A4b (read: **baseline**), Núcleo (validate) |
| Niveles | L1–L4 |
| Estado del workflow | `SPECIFYING` → `SPEC_REVIEW` |
| Inmutable | Sí, una vez `APPROVED`. Es la **fuente de verdad independiente** |

## Propósito
Definir **qué** hay que construir y **cómo se sabrá** que está bien, con IDs estables y trazables. Es la baseline contra la que verifica el QE.

## Payload
```yaml
specification:
  spec_version: "1.2.0"
  user_stories:
    - id: US-AUTH-001
      as_a: string
      i_want: string
      so_that: string
  functional_requirements:
    - id: REQ-AUTH-001
      description: string
      priority: must | should | could
      criticality: low | medium | high | critical    # lo usa POL-012
      source_ref:                                      # obligatorio (POL-016)
        uri: string                                    # transcripción, nota o documento
        quote: string                                  # cita LITERAL; un script comprueba que existe en la fuente
        locator: string | null                         # p.ej. timestamp o párrafo
      acceptance_criteria:
        - id: AC-AUTH-001-1
          statement: string                            # medible y objetivo
  non_functional_requirements:                         # L2+
    - id: NFR-AUTH-001
      category: performance | security | privacy | availability | accessibility | observability | ...
      metric: string                                   # p.ej. "p95 < 300ms"
      threshold: string
  gherkin:
    - feature_file: specifications/features/auth/login.feature
      scenarios: [ { id: SC-AUTH-001, type: happy | negative | edge | boundary | exception | concurrency | recovery, covers: [AC-...] } ]
  business_invariants:                                 # L3+
    - id: INV-PAY-004
      statement: "El saldo nunca es negativo"
      formalization: string | null                     # p.ej. predicado verificable
  business_rules: [ { id: BR-..., statement: string } ]
  constraints: [string]
  dependencies: [ { ref: string, kind: blocking | informative } ]
  data_classification: [PII | PAYMENT | CREDENTIALS | NONE]
  assumptions: [ { id: SUP-..., statement: string, used_in: [REQ-|AC-|SC-|INV-...] } ]  # valores concretos que la fuente no fija (cifras, formatos, datos de ejemplo); declarados, no cuentan como «sin fuente»
  out_of_scope: [string]
  slices:                                              # rebanadas verticales (P3: no es una cascada)
    - id: SL-1
      stories: [US-AUTH-001]
      acceptance_criteria: [AC-AUTH-001-1, AC-AUTH-001-2]
      depends_on: []                                   # el grafo debe ser acíclico (Contract Verifier)
    - id: SL-2
      stories: [US-AUTH-002]
      acceptance_criteria: [AC-AUTH-002-1]
      depends_on: [SL-1]
  jira_links: [ { req: REQ-..., issue: PROJ-... } ]
```

## Validación
- POL-001: cada `REQ` tiene al menos un AC; cada AC es medible (checklist de QE-A4a).
- POL-016: cada `REQ` tiene `source_ref.quote` y **la cita existe literalmente en la fuente** (lo comprueba un script, no un LLM).
- La spec la aprueba el orquestador cuando pasan las comprobaciones automáticas y coincide con la lectura independiente del QE (SPEC-3).
- **Desempate tras 3 rondas (SPEC-5):** si el QE solo objeta elementos **sin fuente**, el orquestador los quita (un criterio sin escenarios se va, un requisito sin criterios se va, las rebanadas se ajustan), publica la spec resultante como nueva versión y la aprueba. Si queda algo que **falta** o **contradice** la fuente, o un hallazgo bloqueante sobre otra cosa, se escala (SPEC-4).
- Cada `assumption` (`SUP-…`) cita en `used_in` IDs que existen; no puede contradecir la fuente.
- **Desempate de lo deducido (SPEC-7):** en la última ronda, lo que el QE echa en falta sin que la fuente lo pida tal cual (`missing_inferred`: deducción suya o contexto) no bloquea. Si no queda nada más, la spec se aprueba (o se aplica SPEC-5 si además hay elementos sin fuente) y esos huecos quedan en el registro.
- **Citas inventadas en la última ronda (SPEC-9):** si la spec solo falla porque alguna cita no está en la fuente, el orquestador quita esos elementos (como en SPEC-5) y la spec resultante la revisa el QE. Antes se escalaba sin más.
- **Arbitraje del Architect (SPEC-8):** si tras las reglas anteriores aún quedan desacuerdos en la última ronda, el Architect decide cada punto (`keep_spec` lo descarta; `change_spec` obliga al PO a una ronda más con sus instrucciones), siempre con cita literal de la fuente. Solo lo que siga en disputa tras el arbitraje se escala a una persona (SPEC-4).
- La prioridad (`priority`) no decide nada (la cola ordena por Jira): si su cita no es literal, el orquestador la descarta en vez de bloquear (SPEC-6).
- Lo que la fuente da como **contexto** (visión del producto, arquitectura, licencias, el porqué) no es un requisito de la entrega.
- Secciones obligatorias según `C02.derived.required_artifacts`.
- Rebanadas: cada AC pertenece a una sola rebanada, el grafo `depends_on` es acíclico y QE-A4a confirma que cada rebanada es verificable por separado.
- Cualquier `rationale` o justificación del PO es `argument`: no llega a QE-A4a (POL-021).

## Relaciones
- **Depende de:** C03, C05 resueltos.
- **Nueva versión:** obligatorio `change_summary` por ID. **Invalida solo** lo que referencia los IDs con cambio semántico ([invalidación por ID](README.md#invalidación-por-id)).
