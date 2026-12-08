# Principios rectores de la fábrica

Las cuatro premisas que mandan sobre cualquier otra decisión de diseño. Si un componente las incumple, el componente está mal, no la premisa.

> **P0 (premisa principal): No fiarse de los agentes.** Ningún agente, **incluido el QE**, es de confianza. Lo que un agente afirma no vale nada hasta que se verifica de forma independiente o mecánica.

| # | Premisa | En una frase |
|---|---|---|
| **P0** | Zero trust | Los agentes **afirman**; solo la **evidencia** cuenta |
| **P1** | Orquestador determinista | **Cero LLM** en el control plane |
| **P2** | Aislamiento de contexto | Cada agente trabaja **a ciegas** respecto al razonamiento de los demás |
| **P3** | El QE vigila cada paso | Calidad **continua por incrementos**, no una fase al final (no es una cascada) |

---

## P0 — Zero trust: no fiarse de ningún agente

### Reglas
1. **Afirmación ≠ evidencia.** "Tests pasados", "no he tocado tests", "cumple el requisito" son afirmaciones. Solo cuentan si se comprueban mecánicamente o las confirma otro agente que no ha visto el razonamiento del primero.
2. **Todo contrato pasa por un verificador determinista** ([contract-verifiers](control-plane/contract-verifiers.md)) antes de que el núcleo lo acepte. Por ejemplo: la lista de ficheros que declara el Developer se compara con el `git diff` real; una cita de la spec se busca en la transcripción.
3. **No hay reputación.** La profundidad de la verificación depende **del riesgo del cambio**, nunca de lo bien que lo haya hecho el agente antes. Un agente con 100 éxitos seguidos se verifica igual que uno nuevo.
4. **También se desconfía del QE.** El verificador se verifica con **defectos canario**: fallos sembrados al azar y en secreto en items reales. Si el QE no los detecta, su evidencia pierde validez ([d-agent-evaluator](agents/04-quality-engineer/d-agent-evaluator.md)).
5. **Mínimo privilegio y efímero.** Cada invocación recibe credenciales y permisos solo para esa tarea, que caducan con ella.
6. **Los agentes no deciden nada.** Producen artefactos y recomendaciones. Las decisiones las toma el código (políticas) o el humano.

---

## P1 — Orquestador determinista: cero LLM en el control plane

### Reglas
1. Workflow Engine, Policy Engine, Rigor Engine, Exception Handler, Contract Registry, Contract Verifiers, Model Router y Delivery Pipeline son **código**. Con la misma entrada, producen la misma salida.
2. **Toda decisión del control plane es reproducible:** se puede volver a ejecutar desde el Event Store y debe dar el mismo resultado (*replay test* en la CI).
3. **El juicio que necesita un LLM se hace en el Execution Plane** y entra al control plane como **datos estructurados** de un contrato. Por ejemplo, el riesgo de un requisito lo evalúa el QE (C08), y el Rigor Engine solo aplica reglas sobre esos datos.
4. **Los diagnósticos de fallo son tablas de decisión**, no razonamiento: el QE clasifica cada hallazgo con una `root_cause_phase` (dato), y el Exception Handler enruta según una tabla.
5. **Los textos para el humano (C17) se generan con plantillas.**

### Qué cambia respecto al diseño anterior
| Antes | Ahora |
|---|---|
| Orchestrator Agent (LLM) para excepciones | [Exception Handler](control-plane/exception-handler.md): tabla de decisión determinista |
| Rigor Classifier con propuesta LLM + sondeo de impacto con Haiku | [Rigor Engine](control-plane/rigor-classifier.md): reglas + **análisis estático** (grafo de dependencias, CODEOWNERS, mapa de criticidad, historial de git) + datos de C04 y C08 que **solo pueden subir** el nivel |

---

## P2 — Aislamiento de contexto: trabajar a ciegas

### Reglas
1. **Agentes sin estado.** Cada invocación es una **sesión nueva**, sin memoria de invocaciones anteriores, ni siquiera de las suyas. En una remediación, el Developer recibe la spec, los hallazgos y el código, no su conversación previa.
2. **Hechos sí, argumentos no.** Cada campo de un contrato se clasifica como `fact` o `argument` ([context-firewall](control-plane/context-firewall.md)). El Registry **elimina los argumentos** antes de entregar un artefacto a un agente que lo va a **evaluar**. El verificador ve *qué* hizo el Developer, no *por qué cree que está bien*.
3. **Derivación ciega antes de leer.** Un evaluador forma su propio criterio **antes** de ver el artefacto que evalúa:
   - QE-A4a lee la **fuente original** (transcripción) y escribe sus propias expectativas **antes** de leer la spec del PO; después compara (*dual derivation*).
   - QE-A4b ejecuta los tests y obtiene resultados **antes** de leer el código.
4. **Sin memoria compartida** entre agentes. Solo el Contract Registry, con vistas por consumidor.
5. **Sin canal lateral:** los agentes no se escriben entre sí; los comentarios en las PR de un agente no se muestran a otro agente evaluador.

---

## P3 — El QE vigila cada paso (no es una cascada)

### Reglas
1. **Cada traspaso tiene un control del QE.** Ningún artefacto de un agente llega al siguiente sin pasar por su verificador determinista **y** por un control del QE adecuado al tipo de artefacto ([tabla](agents/04-quality-engineer/README.md#el-qe-vigila-cada-paso)).
2. **Trabajo en rebanadas verticales (*slices*).** Un item se divide en rebanadas pequeñas (por story o grupo de AC), cada una verificable por separado. Cada rebanada recorre el ciclo completo (spec → tests → código → verificación) y **varias avanzan solapadas**: mientras el Developer construye la rebanada 1, el PO especifica la 2 y el QE prepara los tests de la 3.
3. **Verificación continua en cada push.** El QE ejecuta en modo *watch* un subconjunto rápido (los tests de la rebanada y los canarios) en **cada commit**, no solo al final. Una deriva se detecta en minutos.
4. **Parada temprana.** Si la rebanada 1 revela una mala interpretación, se detienen las rebanadas siguientes que dependen de ella, antes de construir sobre un error.
5. **El QE vigila y produce evidencia, pero no decide.** Sus resultados entran como datos al Policy Engine (P1).

```
             rebanada 1        rebanada 2        rebanada 3
PO        ██ spec          ██ spec          ██ spec
QE        ░░ rev+tests ░░  ░░ rev+tests ░░  ░░ rev+tests ░░   ← el QE está en TODAS las fases
Dev            ████ build+push·push·push
QE-watch       ▲    ▲    ▲   (cada push)        ...
QE-verif                ██ verif
                        ↑ si falla aquí, se paran las rebanadas dependientes
```

---

## Coste de estas premisas (y por qué compensa)
| Premisa | Coste | Mitigación |
|---|---|---|
| P0 | Más verificaciones, canarios | Los verificadores deterministas son casi gratis; los canarios son pocos y muestreados |
| P1 | Las tablas de reglas requieren mantenimiento y no cubren lo imprevisto | Un caso imprevisto se **escala al humano** (es más seguro que dejar improvisar a un LLM) y se añade a la tabla |
| P2 | Más tokens: cada sesión arranca de cero | Prompt caching del prefijo estable (spec, diseño) |
| P3 | Más invocaciones del QE | Las comprobaciones por push son subconjuntos rápidos; la verificación completa es una por rebanada |
