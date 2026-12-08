# Workflow Engine (determinista)

## Identidad
| Campo | Valor |
|---|---|
| ID | `workflow-engine` |
| Plano | Control |
| Tipo | **Código** (LangGraph con checkpointer; en el MVP, una máquina de estados con SQLite). **Sin LLM** |
| Autoridad | Decide las transiciones, cada una con `allow` del Policy Engine |

## Responsabilidades
- La máquina de estados **por rebanada** (*slice*) y la coordinación entre rebanadas de un item.
- Componer las peticiones (C03, C06, C10, C12, C14) con **plantillas**.
- Invocar agentes **siempre con una sesión nueva** (P2), a través del Context Firewall y del Model Router.
- Pasar cada contrato por **Contract Verifier → control del QE → Policy Engine** (P0, P3).
- Contadores de autonomía, reservas de ámbito, cola de merge, órdenes al delivery pipeline.
- Invalidación por ID.
- Enviar las excepciones al [Exception Handler](exception-handler.md).
- Registrar cada decisión con `(input_hash, versión de la regla, regla aplicada)` para el *replay test*.

## Regla fundamental
```
on_contract(c):
    if not registry.validate_schema(c):          reject(c)
    if not contract_verifier[c.type](c):         exception_handler(false_claim, c)    # P0
    if qe_check_required(c.type):                 dispatch(qe_check_for[c.type], c)     # P3: el QE vigila el traspaso
    decision = policy_engine.evaluate(item, transition, evidence)
    match decision:
        allow    → commit(next_state); dispatch(next_agent, template(next_request))     # sesión nueva
        deny     → exception_handler(deny_reason)
        escalate → human_gateway(template_C17(reason))
```

## No es una cascada: rebanadas verticales

### Rebanadas (*slices*)
- El PO divide el item en **rebanadas verticales**, cada una un subconjunto de stories y AC que se puede verificar por separado (`C04.slices`).
- El QE-A4a comprueba que cada rebanada es **verificable de forma independiente** y que el orden de dependencias es correcto.
- Cada rebanada recorre su propio ciclo y **varias avanzan solapadas** (con un límite de WIP).

### Ciclo de una rebanada

```mermaid
stateDiagram-v2
    [*] --> SPECIFYING
    SPECIFYING --> SPEC_CHECK: C04 (rebanada)
    state SPEC_CHECK {
        [*] --> verifier_c04: Contract Verifier
        verifier_c04 --> qe_blind: QE-A4a deriva a ciegas desde la fuente
        qe_blind --> qe_compare: luego recibe C04 y compara
        qe_compare --> [*]
    }
    SPEC_CHECK --> SPECIFYING: FAIL (C07)
    SPEC_CHECK --> DESIGNING: PASS, L2+
    SPEC_CHECK --> STRATEGY: PASS, L1
    DESIGNING --> DESIGN_CHECK: C09
    state DESIGN_CHECK {
        [*] --> verifier_c09: Contract Verifier
        verifier_c09 --> qe_design: QE-A4a revisión de diseño a ciegas
        qe_design --> [*]
    }
    DESIGN_CHECK --> DESIGNING: FAIL
    DESIGN_CHECK --> STRATEGY: PASS
    STRATEGY --> BUILD: C08 (verificado: cobertura y tests reservados)
    state BUILD {
        [*] --> fork_b
        state fork_b <<fork>>
        fork_b --> IMPLEMENTING
        fork_b --> TEST_MATERIALIZATION
        IMPLEMENTING --> QE_WATCH: cada push
        QE_WATCH --> IMPLEMENTING: señal temprana (no bloquea salvo deriva grave)
        IMPLEMENTING --> join_b: C11
        TEST_MATERIALIZATION --> join_b
        state join_b <<join>>
        join_b --> [*]
    }
    BUILD --> VERIFYING: Contract Verifier de C11 OK
    VERIFYING --> GATE: C13 (verificado: procedencia, canarios, SHA)
    GATE --> SECOND_VERIFY: QE y reglas discrepan
    SECOND_VERIFY --> GATE: otro QE (sesión y modelo distintos)
    GATE --> REMEDIATING: FAIL implementación
    REMEDIATING --> VERIFYING: nuevo C11 (sesión nueva)
    GATE --> SPECIFYING: FAIL root_cause=specification → para las rebanadas dependientes
    GATE --> DESIGNING: FAIL root_cause=design
    GATE --> ESCALATED: ESCALATE (Exception Handler)
    GATE --> MERGE_QUEUE: PASS
    MERGE_QUEUE --> VERIFYING: el rebase cambia el SHA
    MERGE_QUEUE --> MERGED
    MERGED --> [*]
```

### Solapamiento y parada temprana
```
rebanada 1:  SPEC ▸ CHECK ▸ STRATEGY ▸ BUILD(watch…) ▸ VERIFY ▸ GATE ▸ MERGE
rebanada 2:        SPEC ▸ CHECK ▸ STRATEGY ▸ BUILD(watch…) ▸ VERIFY ▸ …
rebanada 3:              SPEC ▸ CHECK ▸ …
```
- **Límite de WIP:** como máximo N rebanadas en `BUILD` a la vez (por ejemplo, 2), para no construir mucho sobre algo sin verificar.
- **Parada temprana:** si una rebanada da FAIL con `root_cause_phase ∈ {specification, design}`, se **pausan** las rebanadas que dependen de los IDs afectados y se replanifican. Las independientes siguen.
- **Release del item:** cuando todas sus rebanadas están en `MERGED`, se pasa a release (C19 → C20 → deploy → C21).

### QE en modo *watch* (cada push)
- En cada push del Developer, el harness ejecuta **sin LLM** un subconjunto rápido: los tests ocultos de la rebanada y los fallos trampa.
- El resultado es una **señal temprana** (`watch_signal`). No bloquea la implementación, pero:
  - si un test oculto o un invariante falla en **3 pushes seguidos**, se pausa y se notifica al Developer **por comportamiento**, sin revelar el test;
  - si desaparecen tests o asserts, parada inmediata;
  - si el diff sale del ámbito reservado o toca rutas prohibidas, se detiene de inmediato (Contract Verifier en modo continuo).

## Contadores de autonomía (por rebanada)
| | L0 | L1 | L2 | L3 | L4 |
|---|---|---|---|---|---|
| Intentos de arreglo antes de subir de nivel | 2 | 2 | 2 | 2 | 2 |
| Rondas PO ↔ QE-A4a | — | 3 | 3 | 2 | 2 |
| Rebanadas en BUILD simultáneas | 1 | 2 | 2 | 1 | 1 |
| Rechazos del Contract Verifier antes de escalar | 2 | 2 | 2 | 1 | 1 |
| Coste orientativo por item | $0.50 | $3 | $10 | $60 | humano |

## Lo que NO hace
- No usa LLM para nada: ni para componer, ni para resumir, ni para diagnosticar.
- No reutiliza sesiones de agentes.
- No acepta un `requested_status` ni una afirmación sin verificación mecánica o independiente.
