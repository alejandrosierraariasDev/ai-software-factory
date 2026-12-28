# Quality gates, presets de calidad y estándar greenfield

Código: `src/factory/quality/` (gates, presets, trinquetes, delivery, evaluador) y `src/factory/control_plane/gate_planning.py`, `pipeline_gate.py`.

## Quién manda sobre los controles

| Quién | Qué puede hacer |
|---|---|
| **Persona** | Fija el **suelo** y el **estándar greenfield** (cambiarlos = cambio de versión de la metodología). Aprueba cualquier relajación y las excepciones por stack. |
| **QE** (dueño) | Propone el plan de gates del producto a partir del suelo y del preset del stack. Puede **endurecer** cuando quiera, sin pedir permiso. |
| **Architect** | Elige el stack. Revisa el plan y solo puede **añadir o endurecer** (p. ej. reglas de arquitectura, límites por endpoint). Lo más laxo se descarta solo. |
| **Orquestador** | Combina las propuestas quedándose con **lo más estricto**, comprueba que nada baja del suelo y aplica las gates en cada paso. |

Los agentes no se pasan argumentos: el Architect ve el plan del QE como **hechos** (lista de gates), nunca su razonamiento.

## Estándar greenfield (obligatorio en todo producto nuevo)

Ni el Architect ni el QE pueden quitar ninguna de estas tipologías; solo añadir encima.

| Paso | Tipologías obligatorias |
|---|---|
| **Entrar en pre** (`feature/*` → `dev`) | lint, complejidad, duplicados, seguridad estática, secretos, dependencias y licencias, arquitectura · **unitarias**, cobertura, **mutación** · integración, contratos · contrato de la API, seguridad de la API, **IDOR**, comportamiento de la API · **carga corta** · **UI exhaustiva** (Playwright / Appium) y accesibilidad · criterios de negocio en la app |
| **Pasar a pro** (`dev` → `main`) | Todo lo anterior y además: **rendimiento exhaustivo** (carga, estrés, picos, resistencia) y **de regresión**, **ZAP activo completo**, **matriz IDOR completa**, **humo de UI**, regresión completa y **aceptación a ciegas del PO**. Si falla, **vuelve a pre**. |

## Suelo (mínimos de la persona, 2026-12-08)

| Frente | Gates |
|---|---|
| Negocio | 100 % de criterios de aceptación verificados en la app · 100 % requisitos verificados · 0 cambios sin requisito · 0 criterios sin test · 0 fallos de comportamiento de la API · (pro) aceptación ciega del PO · 0 fallos en el humo de UI |
| Técnica | Cobertura de código nuevo ≥ 90 % líneas y ramas, y por fichero · mutación de código nuevo ≥ 80 % · ciclomática ≤ 10 · cognitiva ≤ 15 · duplicado ≤ 3 % · 0 avisos de lint · 0 tests inestables · 0 vulnerabilidades altas o críticas · 0 secretos · 0 licencias no permisivas en lo entregado · 0 violaciones de arquitectura · 0 fallos de integración y contratos · 0 errores de Spectral · 0 hallazgos altos de ZAP · 0 IDOR · 0 errores graves de accesibilidad (WCAG AA) · p95 < 2 s · (pro) estrés ≤ 1 % de error, picos p95 < 2 s, resistencia ≤ 10 % de degradación y ≤ 10 % de crecimiento de memoria (tendencia de toda la hora, no principio contra final), regresión ≤ 5 %, ZAP activo e IDOR completo a 0 |
| Integridad | 0 hallazgos bloqueantes · 100 % de fallos trampa detectados · 0 ficheros en rutas prohibidas |

**Una métrica sin medir es un fallo.** Las métricas de negocio e integridad las mide la fábrica; las técnicas, la CI con el preset.

## Trinquetes y parada de línea

- La **mutación** y la **cobertura** globales **nunca bajan** respecto a `dev`.
- **Mutación reutilizada al entrar en pre:** la CI parte de los resultados de la última entrega en verde y vuelve a probar lo que cambia, lo que no estaba detectado y lo que detectaron pruebas cuyos ayudantes o datos han cambiado. Se hace **entera** si cambian las dependencias, los tipos o la configuración, y **siempre al pasar a pro**. Los umbrales no cambian.
- El **rendimiento** (k6) no puede empeorar **más de un 5 %**. Si empeora de forma medida: se rompe la build, **se congela `dev`** del producto (no entra ningún otro item; las ramas en curso siguen trabajando) y **se avisa al Architect**. Solo el arreglo encargado reabre la línea.
- La referencia guarda siempre la **mejor** medida aceptada, para que el rendimiento no se degrade poco a poco.

## Presets de calidad por tecnología

Cada preset ordena las pruebas en fases (F1 estática → F2 unitarias y mutación → F3 integración → F4 contrato y seguridad de la API → F5 comportamiento de la API → F6 rendimiento → F7 interfaz → F8 negocio) y fija la configuración de cada herramienta. Ver todo con `factory presets --stack <stack>`.

| Capa | Python | TypeScript | C# / .NET | Java / Spring Boot | Kotlin |
|---|---|---|---|---|---|
| Base | 3.12+ | Node | .NET 10 LTS, MTP | JDK 25, Boot 4, Maven y Gradle | Kotlin 2.4, Gradle |
| Lint y tipos | ruff ALL, mypy strict, complexipy | ESLint + sonarjs, tsc strict | analizadores `latest-all`, SonarAnalyzer, Roslynator, **SonarQube** | ErrorProne, NullAway, Spotless, Checkstyle, PMD, Modernizer, enforcer | detekt 2.0 alfa fijado, ktfmt, `allWarningsAsErrors` |
| Unitarias | pytest + Hypothesis | Vitest | xUnit v3, NSubstitute, Shouldly | JUnit 6, AssertJ, Mockito | JUnit 6, Kotest assertions, MockK |
| Cobertura | coverage.py + diff-cover | v8 + diff-cover | MTP coverage + ReportGenerator + diff-cover | JaCoCo + diff-cover | Kover + delta-coverage |
| Mutación | mutmut ≥ 90 %, 0 supervivientes sin justificar | Stryker break 90 | Stryker.NET break 90 | PIT **STRONGER** 80 bloquea; ALL nocturno informa | PIT **solo informa** (sin ArcMutate) |
| Arquitectura | import-linter | dependency-cruiser | ArchUnitNET | ArchUnit + Spring Modulith | Konsist |
| Integración | testcontainers, respx/WireMock, Pact v3 | testcontainers, WireMock/MSW, Pact | Testcontainers, WebApplicationFactory, WireMock.Net, PactNet | Testcontainers 2 + slices, WireMock, Pact-JVM | Testcontainers 2, WireMock, Pact-JVM, Ktor testApplication |
| API | Spectral + Schemathesis + ZAP + IDOR + Bruno | Spectral + ZAP + IDOR + Bruno | OpenAPI en build + Spectral + ZAP + IDOR + Alba/Bruno | springdoc + Spectral + ZAP + IDOR + RestTestClient/REST-Assured | Spectral + ZAP + IDOR + REST-Assured/Ktor |
| Rendimiento | k6 v2 | k6 v2 + Lighthouse CI | k6 (BenchmarkDotNet solo micro) | k6 (JMH solo micro) | k6 |
| Interfaz | Playwright (runner TS) + axe | Playwright + axe | Playwright .NET + axe, bUnit si Blazor | Playwright (runner TS) + axe | Playwright; Android: Compose tests, Roborazzi, Appium |

**Común a todos:** Opengrep (OWASP), Betterleaks (todo el historial), SBOM CycloneDX, licencias permisivas solo en lo que se entrega (las herramientas de test pueden ser MPL/LGPL en una lista aprobada) · unitarias en orden aleatorio, 0 reintentos, 3 ejecuciones para detectar inestables, sin red ni reloj real · móvil (Android/iOS) siempre con el preset de su backend.

**Prohibidos en .NET:** Moq, FluentAssertions ≥ 8 y NBomber ≥ 5 (licencias o recogida de datos).

**Excepción aprobada:** en Kotlin y Android la mutación solo informa (sin ArcMutate el ruido del bytecode impide bloquear).

## En el repositorio del producto

En el **primer item** de cada producto el Architect fija el stack, el QE y el Architect el plan de gates y el QE escribe `qa/phases/<stack>/F1.sh … F8.sh` con la configuración del preset. Las métricas que mide la fábrica (negocio e integridad) viajan en la rama como `qa/evidence/<item>.json`, firmadas por el orquestador, y la CI las evalúa junto a las suyas. `qa/run-phases.sh`, `qa/evaluate_gates.py` y el pipeline son de la fábrica: se reescriben en cada arranque.

`factory product-init` crea `qa/` (del QE): `gates.json` con el plan, el suelo, las excepciones y los trinquetes; `evaluate_gates.py`, una copia exacta del evaluador de la fábrica sin dependencias; y el pipeline. **Lo rápido, primero (0.178.0, EARLY-1).** Al entrar en `dev`, `run-phases.sh` ejecuta F1, F3, F4, F5 y F7, juzga lo ya medido y solo lanza F2 (mutación) si nada suspende. Ese juicio solo rechaza: para aprobar hacen falta todas las fases y la evaluación completa. Por eso ninguna fase puede depender de lo que deje otra. Al pasar a pro se ejecutan todas, siempre.

El pipeline comprueba en cada PR que el plan no baja del suelo y, cuando el Architect declara el stack (`qa/stack.json`), exige todas las fases del preset.

## Tests ocultos del QE: valen para cualquier stack

El Architect puede elegir cualquier stack; los tests del QE no dependen de esa decisión.

| Tipo | Cómo se escribe | Dónde se ejecuta |
|---|---|---|
| **Caja negra** (la base, siempre) | pytest con el kit del QE: `httpx` para la API, Playwright para la web, `jsonschema`, `hypothesis` | Contra la app **arrancada con su `compose.yaml`**, desde el contenedor del QE (`factory-qe-kit`) unido a la red de la app (`APP_URL=http://qe-app:8080`: un alias de red, porque Chromium toma «app» por el dominio `.app` y le obliga a HTTPS) |
| **Nativos** (solo si algo no se ve desde fuera) | En el framework del stack: pytest, Vitest, xUnit/TRX, JUnit 6 (Maven o Gradle), Kotlin | En una **copia desechable** del repositorio, dentro de un contenedor con las herramientas del stack; se borra al acabar |

**Contrato de empaquetado (obligatorio para el Developer):** `Dockerfile` y `compose.yaml` con un servicio `app` en el puerto 8080, `GET /health` y su `healthcheck`; las dependencias como otros servicios, sin secretos reales. Si la app no arranca, todos sus tests de caja negra cuentan como **error**. Los resultados salen de informes JUnit XML o TRX, nunca de lo que diga un agente. Las apps móviles se prueban por su backend aquí; su interfaz, con Appium en la CI.

## Aceptación a ciegas del PO (en cada item)

Después de que el QE y las reglas coincidan, una instancia nueva del PO, sin ver el código, revisa cada criterio de aceptación con la **evidencia de la app** (los tests de caja negra, cada uno con su ID). El orquestador lo comprueba: cada criterio necesita su revisión, solo se puede citar evidencia que existe y un "acepto" con evidencia en rojo o sin evidencia cuenta como **rechazo** (reglas ACCEPT-1..3). Si rechaza, vuelve al Developer con la misma escalera de intentos. La aceptación y la proporción de criterios verificados en la app viajan en la evidencia de la fábrica y se exigen al pasar a producción.

## Paso a producción (dev → main)

Se lanza sola al terminar cada entrega:
1. Condiciones (RELEASE-1..3): el item está en `dev` y la línea no está parada.
2. PR `dev → main`: la CI ejecuta las pruebas **exhaustivas** y evalúa las gates de `main`, con la evidencia de la fábrica de todos los items de `dev` (de cada métrica, el peor valor).
3. **QE de release** (sin ver el código) lee el informe; si las gates están en verde y él no, decide un **segundo QE con otro modelo** (RELEASE-6/7/8).
4. Todo de acuerdo: merge en `main` y etiqueta `release-<item>`.
5. **Algo en rojo: no se sube.** La fábrica abre sola el item de arreglo `<item>-fix1` con los fallos como fuente, lo pasa por todo el flujo y vuelve a intentar la release (hasta dos arreglos; después, una persona). Si el fallo es de rendimiento, además **se congela `dev`** y **se avisa al Architect** hasta que entra el arreglo.

La referencia de los trinquetes (mejor medida aceptada) la guarda la fábrica tras cada merge en verde y la escribe en `qa/baseline.json` al empezar cada item, firmada por el orquestador.

## Informe de delivery (código, sin IA)

`quality/delivery.py`: tiempo de entrega, intentos del Developer, llamadas a agentes, escalados, ciclos de arreglo, número de tests, vulnerabilidades y **riesgo de no llegar a la fecha** (reglas DELIVERY-1..5 con la fecha de Jira y lo que tardan las rebanadas).

**Harness al día con el preset (0.45.0).** Cada herramienta del preset tiene una versión. El producto guarda en `qa/phases/preset-revisions.json` con qué versión escribió el QE sus scripts. Cuando la definición de una herramienta sube, el siguiente item empieza con el QE rehaciendo **solo esa parte** de sus scripts, y el plan de gates del producto sube al suelo vigente: solo se añade, nunca se quita ni se relaja nada.

**Contrato real grabado de las dependencias (0.46.0).** Cuando la app depende de un servicio externo (por ejemplo, el MCP oficial del INE), nadie se inventa ese servicio. La fábrica graba una vez sus herramientas y un recorrido real con sus respuestas (`factory dependencia <url> --llamadas … --salida productos/<producto>/dependencies/<nombre>.json`). Lo guarda en la fábrica y el orquestador lo copia a `qa/dependencies/` de la rama de cada historia; si llega a mitad de una historia, el QE rehace sus pruebas con él. El Developer, el Arquitecto y el QE reciben ese contrato. El cliente de la app, el simulador del Developer y el doble del QE deben responder con las mismas herramientas y formas.
