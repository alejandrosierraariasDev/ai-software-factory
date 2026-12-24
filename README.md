# AI-Native Software Factory — Adaptive SDD

**Versión de la metodología: 0.147.0** · ver [CHANGELOG.md](CHANGELOG.md) y [APRENDIZAJE.md](APRENDIZAJE.md) (todo cambio de metodología cambia la versión).

Fábrica de software con agentes de IA en la que un **orquestador sin IA** decide con reglas, **no se confía en ningún agente**, cada agente trabaja **sin el contexto de los demás** y el **QE vigila cada paso**. Una persona interviene solo como **última opción**.

## Autoaprendizaje: la fábrica mejora con su propio uso
Además de construir productos, la fábrica **aprende de cómo los construye**. Cada producto, como ine-explorer, es también un banco de pruebas de la propia herramienta. Lo que se aprende va a la fábrica, nunca a mano al producto.

**Qué se vigila en cada generación:**
1. **Bloqueos y fallos:** cada parada, bucle o bloqueo se arregla en la fábrica y se apunta en [APRENDIZAJE.md](APRENDIZAJE.md). Se apuntan qué se vio, la causa raíz, la versión que lo arregla, el aprendizaje general y el tipo.
2. **Dónde se va el tiempo:** minutos por agente, vueltas entre agentes y duración de la integración continua y de las pruebas largas.
3. **Dónde se van los tokens:** tokens y coste por agente en cada llamada (0.70.0). La entrega de cada historia muestra el reparto, así que se ve qué agente o qué bucle gasta más.
4. **Calidad del resultado:** lo que la persona ve y las pruebas no miden, como el diseño (0.69.0). Si algo no se especifica ni se mide, no se construye.

**Cómo se convierte en mejora:**
- Antes de arreglar, se mira si un aprendizaje anterior ya lo cubría y no se aplicó en todas partes.
- **Un aprendizaje que se repite se vuelve automático (0.77.0).** Si un fallo nuevo es un caso más de un aprendizaje ya apuntado, no basta con arreglar este caso. Se añade una comprobación general, normalmente una prueba que recorre todos los casos y no solo el que falló. Así la fábrica no puede volver a olvidarlo. En APRENDIZAJE.md el apunte nuevo enlaza el anterior y nombra esa prueba. Ejemplo: tras los puntos 96 y 110, una prueba exige que todo contador nuevo diga si vuelve a cero al reanudar.
- Toda optimización conserva la **calidad**, la **estabilidad** y la **escalabilidad**: se recorta lo que sobra (esperas, bucles sin tope, pruebas sobredimensionadas), nunca los umbrales ni las comprobaciones.
- Al cerrar cada generación se escribe su análisis en APRENDIZAJE.md: patrones, arreglos pendientes, mejoras y cifras de bloqueos, tiempo y tokens. Las mejoras aprobadas pasan a versiones nuevas.
- Cada mejora **amplía el alcance** de la herramienta de forma acumulativa, con su versión en [CHANGELOG.md](CHANGELOG.md), su prueba automática y su apunte. No se cambia nada al azar ni se pierde lo que ya funcionaba.

## Cómo se usa

**Pedir algo.** Da igual cómo lo tengas; todo acaba como un ticket en el proyecto de Jira del producto y la fábrica lo hace sola:

| Lo que tienes | Qué haces |
|---|---|
| Una idea, escrita de corrido | `factory pedir "Quiero una página que…"` |
| Un documento funcional o una transcripción (texto, Markdown, subtítulos, Word o PDF) | `factory pedir --archivo reunion.vtt --archivo funcional.docx` |
| Un ticket que ya está en Jira | Nada: la fábrica lo recoge sola |

Después, **sin hacer nada más**: un PO trocea la petición en entregas pequeñas (las crea en Jira), y la fábrica las construye de una en una, por prioridad, hasta producción. En Jira cada historia avanza por un **tablero**: Por hacer → Análisis (PO) → Revisión QE → Arquitectura → Desarrollo → Verificación → Release (publicada en GitHub Pages) → Entrega (cifras) → Finalizada, o Bloqueada. El campo **Agente** dice quién la tiene y su **completitud** («Developer · 55 %»; 100 % = desplegada en GitHub Pages, y dentro de desarrollo sube con los requisitos en verde), y cada paso deja una sola línea. Lo que se dicen los agentes no va a Jira: se lee con `factory conversaciones FACT-2 --bajar`.

**Cuándo te necesita.** Nunca por Jira. Lo que la fábrica no resuelve sola queda **Bloqueado** con una línea de motivo; el orquestador lo reintenta solo con cada versión nueva y, si lleva más de 30 minutos bloqueado, lo revisa y lo desbloquea (como mucho dos veces por versión). Para quitar un bloqueo a mano: `factory desbloquear FACT-2`. Para **pausar** un ticket, ponle la etiqueta `pausa`.

**Cuánto tarda cada historia.** Al terminar una historia, la fábrica comenta en su ticket el tiempo que ha trabajado en ella. Al cerrar una petición dividida, comenta el total: la división más todas sus partes. Solo cuenta el trabajo real: las pausas por cupo de Claude y las esperas entre vueltas no suman.

**Si se acaba el cupo de Claude.** No es un fallo ni te necesita: todo se queda como está (el ticket sigue en su estado, sin etiquetas) y la fábrica apunta en el registro de conversaciones a qué hora sigue. Cuando se renueva el cupo (a las 5 horas, o a la hora que diga Claude si es el límite semanal), retoma la entrega **en el paso exacto** en el que se cortó, sin repetir lo ya hecho.

**Dónde trabaja.** En GitHub Actions (también con el portátil apagado). Cada vuelta lanza la siguiente mientras quede trabajo; además hay un aviso programado cada 15 minutos, que GitHub no siempre cumple. `factory pedir` la despierta al momento.

**Configuración inicial (una vez):**

| Paso | Orden |
|---|---|
| 0. Instalar la orden `factory` (desde la carpeta de la fábrica) | `make install` |
| 1. Comprobar herramientas | `factory doctor` |
| 2. Dar de alta el producto | `factory product add <nombre> --create` y `factory product set-jira <nombre> --jira <CLAVE>` |
| 3. Token de Claude de tu suscripción | `claude setup-token` |
| 4. Llevar la fábrica a la nube | `factory nube configurar` (pide el token de Claude y uno de GitHub; ver [gitflow](control-plane/gitflow.md#la-fábrica-en-la-nube)) |

**Otras órdenes** (normalmente no hacen falta):

| Para | Orden |
|---|---|
| Completitud de cada subtarea (100 % = desplegada) y bloqueos | `factory progreso` |
| Ver quién hizo qué en un ticket | `factory audit --item <CLAVE-1>` (antes, `factory nube bajar` para traer el registro de la nube) |
| Productos registrados | `factory product list` |
| Ver todas las órdenes | `factory --help` |

## Índice
| Fichero / directorio | Contenido |
|---|---|
| [PRINCIPIOS.md](PRINCIPIOS.md) | Las 4 premisas que mandan sobre todo lo demás |
| [MVP.md](MVP.md) | Primera versión: qué entra, benchmark y criterios para crecer |
| [STACK.md](STACK.md) | Tecnologías y qué entra en la primera versión |
| [control-plane/](control-plane/README.md) | El orquestador (código, sin IA): flujo, reglas, comprobadores, cortafuegos de contexto, excepciones, nivel de exigencia, métricas. En `futuro/`: concurrencia, seguridad, despliegue y seguimiento en vivo |
| [control-plane/quality-gates.md](control-plane/quality-gates.md) | Quality gates, estándar greenfield, presets de calidad por tecnología, trinquetes y parada de línea |
| [control-plane/gitflow.md](control-plane/gitflow.md) | Ramas (feature → dev → main), reglas de merge, identidad por rol, trazabilidad y Jira solo para el PO |
| `src/factory/` | Implementación (Python): `factory version · doctor · demo · pedir · nube · product · audit · gates · presets · product-init` (ver [Cómo se usa](#cómo-se-usa)) |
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
| **PO** | **Trocea cada petición en entregas pequeñas** (triaje, comprobado con reglas); requisitos, criterios de aceptación, requisitos no funcionales e invariantes; divide en rebanadas; **prioriza el backlog con fórmula fija** | Decidir el "cómo"; resolver dudas de negocio por su cuenta | Jira, transcripciones, Confluence/PRD, código actual y specs aprobadas (solo lectura) | Diseños, PR, resultados del QE, razonamientos ajenos |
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
| 3 | PO → orquestador | **Spec** (con citas literales y rebanadas) | Comprobaciones automáticas + **QE a ciegas**; una revisión y una corrección, nunca bloquea |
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
| PO y QE no coinciden en la spec | Una corrección del PO con las diferencias; lo que quede pasa como aviso |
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
