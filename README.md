# AI-Native Software Factory — Adaptive SDD

**Versión de la metodología: 0.9.1** · ver [CHANGELOG.md](CHANGELOG.md) (todo cambio de metodología cambia la versión).

Fábrica de software con agentes de IA en la que un **orquestador sin IA** decide con reglas, **no se confía en ningún agente**, cada agente trabaja **sin el contexto de los demás** y el **QE vigila cada paso**. Una persona interviene solo como **última opción**.

## Índice
| Fichero / directorio | Contenido |
|---|---|
| [PRINCIPIOS.md](PRINCIPIOS.md) | Las 4 premisas que mandan sobre todo lo demás |
| [MVP.md](MVP.md) | Primera versión: qué entra, benchmark y criterios para crecer |
| [STACK.md](STACK.md) | Tecnologías y qué entra en la primera versión |
| [control-plane/](control-plane/README.md) | El orquestador (código, sin IA): flujo, reglas, comprobadores, cortafuegos de contexto, excepciones, nivel de exigencia, métricas. En `futuro/`: concurrencia, seguridad y despliegue |
| [control-plane/quality-gates.md](control-plane/quality-gates.md) | Quality gates, estándar greenfield, presets de calidad por tecnología, trinquetes y parada de línea |
| [control-plane/gitflow.md](control-plane/gitflow.md) | Ramas (feature → dev → main), reglas de merge, identidad por rol, trazabilidad y Jira solo para el PO |
| `src/factory/` | Implementación (Python): `factory version · doctor · demo · product · run · release · audit · gates · presets · product-init` |
| [agents/](agents/README.md) | Agentes con IA: PO, Investigador de fuentes, Architect, Developer y QE (5 especialistas) |
| [contracts/](contracts/README.md) | Los 16 contratos, su flujo, la invalidación por ID y la matriz productor × consumidor |

Resumen en lenguaje llano de **qué hace cada agente, con quién se relaciona, qué se pasan y quién manda**. El detalle está en cada ficha de `agents/`, en `contracts/` y en `control-plane/`.

## 1. Jerarquía

```
NIVEL 0   Persona (dueño de la fábrica)  ← solo como ÚLTIMA OPCIÓN y para cambiar las reglas
              ▲ escalados
NIVEL 1   ORQUESTADOR (código, sin IA)   ← decide TODO con reglas fijas y reproducibles
          comprueba lo que dicen los agentes · reparte el contexto mínimo · aplica reglas · escala
              ▲ contratos (documentos estructurados)        ▼ peticiones (plantillas)
NIVEL 2   Agentes con IA (pares, ninguno manda sobre otro, ninguno se fía de otro)
          PO · Investigador de fuentes · Architect · Developer · QE (5 especialistas)
              ▼
NIVEL 3   Ayudantes temporales de cada agente (con menos permisos que él)
```

- **Ningún agente habla con otro.** Todo pasa por el orquestador en forma de contrato.
- **Cada vez que se llama a un agente, empieza de cero** (sin memoria ni razonamientos ajenos).
- **Lo que afirma un agente se comprueba** con git, la CI o las fuentes antes de aceptarlo.

## 2. Agentes y su alcance

| Agente | Qué hace | Qué NO hace | Lee | No ve |
|---|---|---|---|---|
| **PO** | Requisitos, criterios de aceptación, requisitos no funcionales e invariantes; divide en rebanadas; **prioriza el backlog con fórmula fija** | Decidir el "cómo"; resolver dudas de negocio por su cuenta | Jira, transcripciones, Confluence/PRD, código actual y specs aprobadas (solo lectura) | Diseños, PR, resultados del QE, razonamientos ajenos |
| **Investigador de fuentes** | Responde las dudas del PO **buscando en las fuentes y con cita literal** | Inventar respuestas (sin cita, se descarta) | La pregunta y las fuentes | El razonamiento del PO |
| **Architect** (solo si hace falta; siempre en el primer item de un producto) | **Elige el stack** y qué ficheros puede tocar el Developer; endurece el plan de gates; diseño, **división en tareas con ficheros permitidos**, modelo de amenazas, plan de despliegue y vuelta atrás | Escribir código, fijar límites de rendimiento (vienen del PO) | Spec aprobada, código, contratos de API, métricas | Razonamientos del PO o del Developer |
| **Developer** | Código **siguiendo el diseño al pie de la letra**, sus tests unitarios y de integración, refactorización dentro de sus ficheros, migraciones previstas, dependencias de la lista aprobada, abre la PR | Desviarse del diseño, ver o tocar tests del QE, hacer merge | Spec, diseño, qué tests debe escribir él | **Ningún test del QE**, razonamiento del QE |
| **QE · revisor de spec y diseño** | Lee las fuentes **a ciegas**, escribe lo que espera y compara con la spec; revisa el diseño igual; escribe la estrategia y los tests (todos ocultos al Developer), cada test trazado a la spec | Corregir la spec él mismo | Fuentes, luego spec y diseño (sin argumentos) | Razonamiento del PO y del Architect |
| **QE · verificador** | Vigila **cada push** (tests automáticos, sin IA); al cerrar la rebanada ejecuta todo **antes** de leer el código y emite hallazgos con su causa | Decidir el merge solo; parar al Developer por su cuenta | Resultados, cambios en el código, spec | Notas, commits y justificaciones del Developer |
| **QE · release y producción** | Informe de si la release está lista; vigila métricas tras desplegar; pide vuelta atrás; analiza fallos escapados; interpreta tendencias | Calcular cifras (lo hace el motor de métricas) | Informes de calidad y métricas ya calculadas | — |
| **QE · evaluador de agentes** | Mide a todos los agentes, también al QE; analiza los fallos trampa | Cambiar el catálogo de trampas (lo mantiene una persona) | Trazas y resultados | — |
| **QE · plataforma** | **Escribe el harness de cada producto** (`qa/phases/`, con el preset de su stack) y mantiene las herramientas de test | Cambiar reglas, verificadores o trampas | Herramientas | — |

## 3. Flujo de una rebanada y contratos

| Paso | De → a | Contrato | Quién da el visto bueno |
|---|---|---|---|
| 1 | Persona/Jira → orquestador | Entrada del item | — |
| 2 | Orquestador → PO | Petición de spec | — |
| 3 | PO → orquestador | **Spec** (con citas literales y rebanadas) | Comprobaciones automáticas + **QE a ciegas**; hasta 3 rondas |
| 3b | PO → Investigador (vía orquestador) | Pregunta / respuesta con cita | Script: la cita existe |
| 4 | Architect → orquestador (si hace falta) | **Diseño** + tareas + amenazas + despliegue | Comprobaciones automáticas + **QE a ciegas**; hasta 3 rondas |
| 5 | QE → orquestador | **Estrategia y tests ocultos** (trazados a la spec) | Comprobación automática de cobertura y trazas |
| 6 | Developer → orquestador | **Entrega** (PR, lo que ha cambiado) | Script: coincide con git y con los ficheros permitidos; tests automáticos en cada push |
| 7 | QE verificador → orquestador | **Informe de evidencia** (cifras de la herramienta + hallazgos del QE) | **El QE y las reglas deben coincidir**; si discrepan, un segundo QE |
| 8 | Orquestador → Developer | **Fallos por comportamiento** (sin el test) | 2 intentos y después la escalera |
| 9 | QE release → orquestador | **Informe de release** | Reglas del orquestador + QE coincidentes |
| 10 | Pipeline → producción | Despliegue | Vuelta atrás automática por umbrales |
| 11 | QE producción → orquestador | **Informe de producción** y fallos escapados | — |

## 4. Reglas de desacuerdo (todas automáticas)

| Situación | Qué pasa |
|---|---|
| PO y QE no coinciden en la spec | Nueva versión del PO con las diferencias; hasta 3 rondas |
| Architect y QE no coinciden en el diseño | Igual, 3 rondas |
| Duda de negocio | Investigador de fuentes; persona solo si no hay respuesta en ninguna fuente |
| El Developer no consigue arreglarlo | 2 intentos → modelo más potente → Architect → vuelta a la spec |
| El Developer dice que un test está mal | **La spec manda:** un script comprueba si lo esperado sale literalmente de la spec; si no aclara, vuelve al PO |
| El QE aprueba y las reglas no, o al revés | Segundo QE distinto, sin ver al primero |
| Un agente afirma algo falso | Se rechaza y se repite en una sesión nueva; a la segunda, se escala |
| El QE no detecta un fallo trampa | Su informe no vale y se escala |

## 5. Dónde entra una persona

**Siempre (gobierno de la fábrica):** cambiar reglas, umbrales o modelos; relajar cualquier quality gate (endurecer lo hace el QE solo); bajar el nivel de exigencia de un item; aceptar un fallo conocido; ampliar presupuesto o permisos; mantener el catálogo de fallos trampa; operaciones irreversibles en producción.

**Solo como última opción:** cuando se agota alguno de los caminos de la tabla anterior, o cuando pasa algo que no está en las reglas (y entonces se añade una regla nueva).

**Nunca:** aprobar specs, diseños, merges o releases cuando las comprobaciones y el QE coinciden, **ni siquiera en pagos o datos personales**.
