# Context Firewall — aislamiento de contexto entre agentes

> **P2:** cada agente trabaja a ciegas respecto al razonamiento de los demás, para ser crítico de verdad y no heredar sus sesgos.

## Identidad
| Campo | Valor |
|---|---|
| ID | `context-firewall` |
| Plano | Control |
| Tipo | **Código**, dentro del Contract Registry y del runtime de agentes. Sin LLM |

## El problema: sesgo de anclaje
Si el verificador lee *"he implementado el login así porque la spec es ambigua y esta interpretación es la más razonable"*, ya no evalúa desde cero: evalúa **desde el marco del Developer**. Lo mismo pasa si el Spec Reviewer lee la spec del PO antes de formarse su propia idea de lo que pedía el negocio. Un argumento bien escrito convence, aunque sea incorrecto.

## Mecanismos

### 1. Agentes sin estado (sesión nueva por invocación)
- Cada invocación arranca con un contexto **construido desde cero** por el runtime: instrucciones de sistema + artefactos autorizados (vistas) + la tarea.
- Sin historial de conversación, ni siquiera el propio: en la remediación N, el Developer no ve sus intentos 1…N-1, solo el código actual, la spec y los hallazgos.
- Sin memoria persistente por agente. El conocimiento estable (estándares, ADR) va en documentos versionados, igual para todos.

### 2. Hechos sí, argumentos no
Cada campo de cada esquema de contrato se clasifica:

| Clase | Ejemplos | ¿Llega a un agente que **evalúa** ese artefacto? |
|---|---|---|
| `fact` | Ficheros cambiados, SHA, resultados de tests, IDs, valores medidos, *qué* desviación hubo (dónde, respecto a qué) | **Sí** |
| `argument` | `reason`, `rationale`, `justification`, `notes`, `description` persuasiva, `alternatives` descartadas | **No** (lo elimina el Registry) |
| `claim` | "Tests pasados", "cumple REQ-X" | Solo si está **verificado** por un Contract Verifier; si no, se elimina |

Los argumentos **no se pierden**: quedan en el Registry para el humano y para auditoría. Lo que no hacen es **viajar** hacia un evaluador.

Ejemplos aplicados:
| Productor → evaluador | Lo que se elimina |
|---|---|
| Developer (C09) → QE-A4b | `technical_deviations[].reason`, `tests_skipped_or_modified[].reason`, `notes` |
| PO (C04) → QE-A4a | `assumptions[].statement` se queda (es un hecho declarado); cualquier `rationale` se elimina |
| Architect (C07) → QE-A4a/A4b | `key_decisions[].rationale`, `alternatives` |
| QE-A4b (C10) → Developer (C11) | Razonamiento del QE, `risk_reassessment.reason`; solo esperado/obtenido/evidencia |
| QE-A4a (C08) → Developer | **Todos** los tests y datos de prueba del QE, `pyramid_rationale` |

### 3. Derivación ciega (*blind-first*)
El evaluador forma su criterio **antes** de ver el artefacto que evalúa. El Registry lo **impone en el orden de acceso**: no entrega el artefacto hasta recibir la derivación propia.

| Evaluador | Paso 1 (ciego) | Paso 2 | Paso 3 |
|---|---|---|---|
| QE-A4a (spec) | Lee **solo la fuente** (transcripción, ticket) y publica `blind_derivation`: sus propios requisitos, AC e invariantes esperados | Recibe C04 | Compara: lo que falta, lo que sobra, lo que se interpreta distinto (los hallazgos van a C06) |
| QE-A4a (diseño) | Con C04 aprobada, lista los riesgos técnicos y RNF que el diseño **debe** abordar | Recibe C07 | Comprueba la cobertura |
| QE-A4b (implementación) | El harness ejecuta todos los tests (ocultos del QE, del Developer, fallos trampa) | Recibe resultados + diff | Lee el código **después** de tener los resultados |

### 4. Sin canales laterales
- Los comentarios de un agente en una PR no se incluyen en el contexto de otro agente evaluador.
- Los mensajes de commit del Developer se tratan como `argument`: no llegan al QE (el QE ve el diff, no el relato).
- Los agentes no tienen acceso a los logs de prompts de otros agentes.

### 5. Diversidad (complementaria, no suficiente)
La diversidad de modelos (POL-011) es una capa adicional que **se mide**. El aislamiento de contexto es la defensa principal: dos instancias del mismo modelo con contextos distintos están mucho menos correlacionadas que dos modelos distintos leyendo el mismo argumento.

## Política
- `POL-021 Context isolation`: el Registry rechaza cualquier petición de contexto que incluya campos `argument` hacia un consumidor con permiso `verify` o `validate`.
- `POL-022 Blind-first`: C06 y C10 sin una derivación o ejecución previa registrada (por marca de tiempo de acceso) ⇒ rechazados.
- `POL-023 Stateless agents`: cada invocación tiene un `session_id` nuevo; reutilizarlo ⇒ error del runtime.
