# Contract Verifiers — comprobar mecánicamente lo que afirma cada agente

> **P0:** lo que un agente afirma no vale nada hasta que se verifica. Cada tipo de contrato tiene un **verificador determinista** que contrasta sus afirmaciones con la realidad (repositorio, git, CI, fuentes, otros contratos). Se ejecuta **antes** del Policy Engine. Si falla, el contrato se rechaza y queda registrado como `false_claim` del productor.

## Identidad
| Campo | Valor |
|---|---|
| ID | `contract-verifiers` |
| Plano | Control |
| Tipo | **Código**: una función de verificación por tipo de contrato, con tests. Sin LLM |
| Ubicación | `control-plane/contract-verifiers/<CXX>.py` |

## Verificaciones por contrato

| Contrato | Afirmación del agente | Comprobación mecánica |
|---|---|---|
| **C04** Spec (PO) | "Este requisito sale de la fuente" | `source_ref.quote` existe **literalmente** en la fuente (POL-016) |
| | "IDs estables y únicos" | Unicidad y formato; los IDs de la versión anterior no desaparecen sin `change_summary: removed` |
| | "AC medibles" | Linter: lista de términos prohibidos sin métrica ("rápido", "fácil", "intuitivo"…); cada AC tiene un verbo observable |
| | "Gherkin cubre los AC" | Parser de Gherkin: cada `SC-*` referencia AC existentes y cada AC tiene al menos un escenario |
| | Clasificación de datos | Escaneo por palabras clave y patrones (email, IBAN, DNI…) en la fuente: si aparece PII y C04 dice `NONE`, se rechaza |
| **C07** Spec review (QE) | Hallazgos sobre la spec | Cada hallazgo referencia IDs que existen en esa versión de C04 |
| | Derivación ciega hecha | La sección `blind_derivation` tiene marca de tiempo **anterior** a la lectura de C04 (registro de acceso del Registry) |
| **C08** Estrategia (QE) | "Cubre todo" | POL-002: cada AC, INV y NFR tiene al menos un test, check o nfr_check (cálculo de conjuntos) |
| | Trazabilidad a la spec | Cada test tiene `spec_trace` y lo esperado aparece literalmente en el criterio o escenario citado (sirve también para resolver disputas) |
| **C09** Diseño (Architect) | "Basado en el código real" | Cada `evidence_ref` (fichero::símbolo) existe en el repo, en el SHA base |
| | Componentes afectados | Las rutas existen o se marcan como `add` |
| **C11** Entrega (Developer) | `files_changed` | Igual que `git diff --name-status base..sha` |
| | `tests_skipped_or_modified` | Escaneo del diff: nuevos `skip`/`xfail`/`@Ignore`, asserts eliminados, ficheros de test modificados. Si hay algo **no declarado**, `false_claim` |
| | `dependencies_changed` | Igual que el diff del lockfile; `in_allowlist` comprobado contra la allowlist |
| | `migrations` | Igual que los ficheros de migración del diff; `reversible` exige que exista un `down()` no vacío |
| | `dev_test_results` | Firma de la CI válida y del mismo SHA |
| | No ha tocado rutas prohibidas | El diff no contiene `tests/acceptance/**`, `specifications/**`, `policies/**` ni `.github/**` |
| **C13 / C15** Evidencia (QE) | Cifras y estados | `provenance: harness` + firma (POL-019); recálculo a partir de los JUnit/Allure brutos |
| | `root_cause_phase` | Coherencia con la evidencia (ver [exception-handler](exception-handler.md)) |
| | Canarios | Si el item tenía canarios, deben aparecer como detectados |
| | SHA | Igual que la cabeza de la PR (POL-006) |
| **C19 / C21** | Agregados de la release | Recálculo a partir de los C13/C15/C22 referenciados |
| **C22** Defecto | Enlaces | REQ, PR, SHA y release existen y son coherentes |
| **C23** Evaluación de agentes | Métricas | Recálculo a partir de los resultados brutos del benchmark |

## Qué pasa con un `false_claim`
1. Se rechaza el contrato (no avanza).
2. Se registra `false_claim` (agente, contrato, campo, valor declarado frente al real). Es una métrica clave de A4d.
3. Exception Handler, fila 3: reintento con **sesión nueva**; a la 2ª vez, ESCALATE.
4. **No hay penalización ni reputación** (P0.3): no cambia cuánto se verifica al agente en el futuro, porque la verificación ya es total.

## Por qué esto es lo más importante de P0
Muchos fallos de agentes no son "código malo", sino **afirmaciones falsas**: "he ejecutado los tests", "no he tocado nada más", "esto viene del requisito". Estas comprobaciones son baratas (milisegundos, sin LLM) y eliminan esa clase de fallos.
