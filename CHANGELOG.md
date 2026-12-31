# Historial de versiones de la metodología

## Regla de versionado
**Todo cambio en la metodología cambia la versión.** Cada versión es un commit con etiqueta git `vX.Y.Z`, y el fichero [VERSION](VERSION) guarda la versión vigente.

| Tipo | Cuándo | Ejemplo |
|---|---|---|
| **MAJOR** (X) | Cambia una premisa de [PRINCIPIOS.md](PRINCIPIOS.md) o la forma de decidir del orquestador | Permitir IA en el orquestador; quitar el aislamiento de contexto |
| **MINOR** (Y) | Se añade, quita o cambia un agente, un contrato, una regla, un flujo o una pieza del stack | Fusionar contratos; cambiar quién aprueba algo; cambiar el número de intentos |
| **PATCH** (Z) | Redacción, enlaces o erratas sin cambiar el significado | Corregir un enlace roto |

Mientras la primera versión no esté probada con el benchmark, la metodología va en **0.x**. Pasará a **1.0.0** cuando el MVP cumpla sus criterios de éxito.

---

## 0.179.0 — Los fallos de integración se explican y la app sin conexión se prueba bien
Arreglos tras cinco partes bloqueadas de ine-explorer (FACT-96, 98, 99, 103 y 106).
- **INT-1:** si fallan pruebas de integración o de contrato, quien corrige recibe cuáles y por qué, también cuando falla el fichero entero antes de ejecutarlas. Una prueba exige que toda métrica que cuente pruebas fallidas lo tenga.
- **INT-1:** la prueba previa local ejecuta también la integración (F3, alrededor de 1 min en ine-explorer) antes que el navegador y la mutación. Si no se puede hacer, se avisa y se sigue. Las puertas y los umbrales no cambian.
- **SECURE-1:** `secure_browser` en los ayudantes del QE abre la app como página segura; sin eso el navegador desactiva el modo sin conexión. La guía del QE y el repaso de culpa lo saben.
- Diagnósticos comprobados de FACT-96 y FACT-106 (DIAG-1): la app es correcta. Se retira el de FACT-94, ya terminada.
- Pendiente de decisión de la persona: fijar la versión de Node en la CI del producto (FACT-103) y quién añade pasos nuevos a esa CI (FACT-98 y FACT-99).
- Pruebas: `test_every_gate_that_counts_failed_tests_says_which_ones` y `test_offline_tests_open_the_app_as_a_secure_page`.

## 0.178.1 — La vuelta siguiente también cuenta lo que está a punto de desbloquearse
Arreglo de un fallo: la regla ya estaba decidida (WAKE-2, 0.173.0), pero faltaba aplicarla al acabar la vuelta.
- **WAKE-3:** al decidir si se lanza otra vuelta cuenta también una parte bloqueada que cumple pronto su espera. Antes solo la contaba la vuelta en marcha: FACT-94 se bloqueó un minuto antes del final y la fábrica quedó parada más de dos horas y media. El número de desbloqueos automáticos no cambia.
- Diagnóstico comprobado de FACT-94 (DIAG-1): la app es correcta; la prueba del QE buscaba las opciones en la etiqueta del filtro y no en la lista.
- Prueba: `test_a_run_that_ends_counts_the_part_about_to_be_unblocked`.

## 0.178.0 — La CI del producto dice lo rápido antes de lanzar la mutación
Decisión de la persona del 28-12. La mutación (F2) iba la segunda, y las pruebas de navegador, detrás: un fallo de minutos se sabía tras más de una hora.
- **EARLY-1:** al entrar en dev, `qa/run-phases.sh` hace primero las fases rápidas (F1, F3, F4, F5 y F7) y juzga lo ya medido, junto con la evidencia de la fábrica. Si algo suspende, la entrega se rechaza ahí, con todos los fallos rápidos juntos; si no, siguen la mutación y la evaluación completa de siempre.
- El juicio temprano (`evaluate_gates.py --partial`) solo puede rechazar, nunca aprobar. Si falla o no está claro, se hace todo. Los umbrales no cambian y **el paso a pro no se corta nunca**.
- Ensayado con la evidencia real de ine-explorer: habría cortado 21 de los 24 últimos rechazos (los otros 3 eran de la mutación) y ninguna de las 24 últimas entregas en verde. Falta verlo en la CI real.
- No cambia `pipeline.yml`.
- Pruebas: `tests/test_early_cut.py`.

## 0.177.0 — La CI del producto no repite la mutación entera en cada entrega
Decisión de la persona del 28-12. La mutación era el 94 % de la CI (77 de 82 min en FACT-82) y se hacía entera siempre, aunque FACT-81 solo cambió dos ficheros de código. En local ya se reutilizaba (INCR-1, INCR-2); en la CI, no.
- **INCR-3:** al entrar en dev, la CI baja los resultados de la última entrega en verde (`qa/reuse_mutation.py`, fichero de la fábrica) y vuelve a probar lo que cambia y lo que no estaba detectado. Como Stryker solo compara el código y las pruebas, también repite lo que detectaron las pruebas cuyos ayudantes o datos han cambiado.
- Se hace entera si cambian las dependencias, los tipos o la configuración, si no se puede acotar el cambio, si no hay resultados o si algo falla al traerlos. **Al pasar a pro, siempre entera.** Las puertas y los umbrales no cambian.
- Medido sobre el código real de FACT-82 partiendo de los resultados de FACT-81: 12 min 39 s (en el ordenador de la persona, con la misma concurrencia) frente a 76 min 52 s en la CI. De 8.212 mutantes, uno cambia de vivo a detectado, y es de los que siempre se repiten; puntuación 0,9935 frente a 0,9933. Falta confirmar el tiempo en la CI con la primera entrega.
- De las 13 últimas entregas, 10 habrían reutilizado y 3 la habrían hecho entera (cambian los tipos).
- Pruebas: `tests/test_mutation_reuse.py`.

## 0.176.0 — La ruta de una prueba no lleva su suite delante
- **PATH-2:** fallo introducido por PATCH-1 (0.174.0). Al corregir, la fábrica enseñaba al QE sus pruebas con el título `blackbox/tests/…`, y el QE copió esa forma en los casos de la estrategia. La fábrica no encontró el fichero entre las pruebas sobre la app y contó «0 de 5 criterios comprobados en la app» en FACT-80: cinco encargos al QE de añadir pruebas que ya existían, y la CI del producto rechazó una entrega aceptada por el PO.
- El título es ahora la ruta sola, con la suite aparte. La fábrica quita la suite cuando va delante de la ruta, en los ficheros y en los casos (`plain_test_paths`), y reconoce también las estrategias ya guardadas así.
- Prueba: `test_a_test_path_written_with_its_suite_in_front_still_counts_as_on_the_app`.

## 0.175.0 — Una prueba declarada vale se nombre como se nombre
- **DECL-1:** FACT-80 se bloqueó al 80 % porque el Arquitecto cambió una prueba, la declaró con su motivo como `tests/e2e/explorador.spec.ts «sin sustituir nada…»` y la fábrica solo aceptaba la ruta sola o `ruta::caso`: le acusó tres veces de debilitar pruebas sin declararlo. Ahora vale la ruta del fichero seguida de cualquier descripción del caso; un fichero de nombre parecido sigue sin valer.
- Prueba: `test_a_declared_test_counts_however_the_agent_names_its_case`, que recorre las formas de nombrar un caso y las que no deben valer.

## 0.174.0 — Mejoras aprobadas (II): ayudantes de prueba, corregir sobre lo que hay, ver la app al fallar
Segundo lote de la decisión de la persona del 27-12. Las tres atacan lo que más costó de FACT-54 a FACT-79: las pruebas del QE (263 USD) y las rondas del Arquitecto sobre código correcto (234 USD).
- **KIT-1:** la fábrica pone junto a las pruebas de caja negra `fabrica_qe.py`, con ayudantes ya probados en un navegador real: `wait_settled` (espera a que el cambio llegue y termine, contando el reposo desde que llegó), `changes_during` (lo que cambia fotograma a fotograma durante una acción), `table_rows` y `text_of`. Cada QE escribía los suyos y se equivocaba (FACT-70, FACT-79).
- **PATCH-1:** al corregir, el QE recibe sus pruebas actuales (antes las reescribía de memoria) y, del fichero que no cambia, devuelve solo `=`: la fábrica conserva el que tiene. Un fichero que no devuelve se borra, como siempre.
- **EYES-1:** un plugin de la fábrica captura la app en el momento exacto de cada fallo, también cuando la prueba cierra su propio contexto en un `finally`. El verificador recibe esas capturas y la instrucción de mirarlas antes de repartir la culpa. Es el «diagnóstico con navegador» sin esperar al segundo bloqueo: se hace en cada fallo y no cuesta una ronda.
- Probado en la imagen de pruebas real: los ayudantes, 5 de 5 con un cambio que llega con retraso; el plugin deja captura por los dos caminos y ninguna si la prueba pasa.
- Pruebas: `test_the_factory_wait_counts_the_quiet_time_from_when_the_change_arrived`, `test_the_factory_helpers_travel_with_the_tests_and_the_qe_knows_them`, `test_the_qe_fixes_its_tests_on_top_of_them_and_returns_only_what_changes`, `test_whoever_assigns_the_blame_sees_the_app_at_the_moment_of_the_failure`.

## 0.173.0 — Mejoras aprobadas (I): seguir si hay progreso, esperar el desbloqueo, veredicto sin agente
Decisión de la persona del 27-12 («implementa todas las sugerencias»), tras el análisis de FACT-54 a FACT-79: 826 USD, el 30 % en dos partes atascadas (FACT-55 y FACT-79).
- **PROGRESS-1:** con el cupo de intentos agotado, si lo que falla ahora (CI o PO) no es lo que fallaba, se sigue en vez de bloquear, hasta 4 vueltas de más por parte y reanudación. En FACT-79 cada intento arreglaba lo suyo y aparecía otra pega; se bloqueó tres veces en una tarde. El mismo fallo repetido escala como antes.
- **WAKE-2:** si al quedarse sin trabajo hay una parte bloqueada que cumple su espera en pocos minutos, la vuelta la espera y sigue, en vez de acabar y depender del reloj de GitHub. Como mucho 4 esperas por vuelta, nunca horas (COST-1 sigue en pie) y sin tocar el flujo de GitHub.
- **GREEN-1:** con todas las pruebas ejecutadas y pasadas y todos los requisitos verificados, el veredicto lo da la herramienta, sin llamar al verificador (113 USD en 266 llamadas). Cualquier fallo, error u omisión, y la segunda opinión, siguen yendo al agente. Interruptor `green_fast`, encendido en el uso real.
- **SMALL-2:** el troceado cuenta comprobaciones, no frases: un criterio comprueba una sola cosa, y lo que la historia añade de pasada cuenta para el máximo o va a otra entrega.
- Ya estaban y no cambian: el límite de 30 min por llamada del Arquitecto (TIME-1) y el máximo de 4 criterios por parte (SMALL-1). Los arreglos de estilo o cobertura ya no bloquean por sí solos gracias a PROGRESS-1.
- Pruebas: `test_a_different_failure_each_time_is_progress_not_a_block`, `test_the_run_waits_for_a_blocked_part_instead_of_ending`, `test_when_everything_passes_the_verdict_needs_no_agent`, `test_a_criterion_checks_one_thing_so_small_parts_are_really_small`.

## 0.172.0 — El PO ve también las páginas que no son la portada
- **SHOTS-1:** la comprobación visual captura, además de la portada, hasta 3 páginas de la app que tienen algo que la portada no tiene (por sus marcas), a 1280 px (`visual-1280-<página>.png`). El PO las recibe con las demás y se le dice que lo nuevo puede estar en cualquiera. En FACT-79 la pirámide estaba en `/relaciones.html`; el PO solo veía la portada y, con las pruebas en verde, rechazó siete criterios porque «no aparece ninguna pirámide».
- Prueba: `test_the_po_also_sees_the_pages_that_are_not_the_home`.

## 0.171.1 — Se retira el diagnóstico de FACT-79
Al reintentar con 0.171.0 la parte empezó de cero (su mejor entrega tenía 7 fallos y se descartó): el QE escribió pruebas nuevas, ya con WAIT-1, y los 7 requisitos pasaron la verificación. El diagnóstico hablaba de la prueba antigua y en la próxima reanudación habría mandado al QE a corregir algo que ya no existe. Se retira y `diagnoses/README.md` dice cuándo retirar uno.

## 0.171.0 — Diagnóstico comprobado para una parte
Con 0.170.0 el repaso de culpa se hizo antes del Arquitecto, pero no vio el fallo de la espera en la prueba de FACT-79, que ya estaba reproducido en un navegador real: el Arquitecto gastó 80 min más sobre un código correcto.
- **DIAG-1:** un diagnóstico comprobado por quien mantiene la fábrica se escribe en `src/factory/control_plane/diagnoses/<parte>.md`. Al reanudar esa parte va derecho al QE, que corrige sus pruebas, sin repaso de culpa ni Arquitecto y sin gastar su cupo. Se aplica una vez por texto; si no basta, la parte sigue su camino normal. Solo sirve para decir que el fallo es de las pruebas: el código del producto no se toca por esta vía.
- Primer diagnóstico: `FACT-79.md` (la espera `settle()` lee el reposo antes que la condición).
- Prueba: `test_a_checked_diagnosis_goes_straight_to_the_qe_once`.

## 0.170.0 — Esperas de las pruebas y repaso de culpa al reanudar
FACT-79 pasó cuatro rondas bloqueada con la app correcta. Se reprodujo en un navegador real (permiso de la persona del 27-12): la espera de la prueba leía cuánto llevaban quietas las barras y después si el año ya había cambiado; el cambio entraba entre las dos lecturas y la prueba medía con la animación recién empezada. Dependía de milisegundos: en la máquina de la fábrica fallaba y en otra pasaba.
- **WAIT-1:** el QE sabe cómo esperar a que un cambio termine (primero la condición, después el reposo, o las dos en una sola evaluación), y el repaso de culpa reconoce el síntoma (`qe_strategy.md`, `qe_triage.md`).
- **TRIAGE-2:** al reanudar una parte que agotó al Developer, el repaso de culpa (TRIAGE-1) va antes que el Arquitecto o el Developer. Antes solo llegaba tras otra ronda del Arquitecto (10 min y unos 3 USD cada una sobre un código que estaba bien). Si culpa a las pruebas, corrige el QE; si no, sigue como antes.
- Pruebas: `test_the_qe_is_told_how_to_wait_for_a_change_without_measuring_too_early` y `test_on_resume_the_quick_look_goes_before_the_architect`.

## 0.169.0 — Pruebas de navegador en local y mutación «como se encontró»
Dos decisiones de la persona del 27-12.
- **UI-PRE-1:** la prueba previa local ejecuta también F7 (las pruebas de navegador de la app y el barrido de accesibilidad), entre el análisis (F1) y la mutación (F2). En FACT-70, 75, 76, 77 (dos veces) y 78 un fallo de esas pruebas se supo tras una hora de CI. La fase instala ella misma el navegador; si no se puede hacer (entorno, más de 15 min), se avisa y se sigue con el resto. La CI las sigue ejecutando.
- **FOUND-1:** cada tarea deja la mutación global al menos como la encontró. Se añade un segundo trinquete con su propia referencia (`mutation_score_global_as_found`), que empieza en la primera entrega medida tras el cambio y solo sube; el margen (0,05 %) es el ruido de medida. El suelo del 1 % de la mejor marca (MUT-1) se mantiene. Con solo ese suelo, FACT-74 gastó toda la holgura y FACT-70 y FACT-75 se bloquearon por un borde que no habían movido. Vale igual en la CI del producto (evaluador y trinquetes sincronizados).
- Pruebas: `test_the_browser_tests_of_the_app_run_locally_before_the_mutation` y `test_each_task_leaves_the_global_mutation_at_least_as_it_found_it`.

## 0.168.0 — Guardar el estado se reintenta
El 26-12 a las 22:36 UTC una vuelta perdió su registro por un «Bad credentials (401)» pasajero de GitHub al guardar el estado. STATE-1 (0.156.0) ya reintentaba al bajarlo, pero no al guardarlo.
- **STATE-3:** guardar el estado se reintenta hasta 4 veces con pausa creciente; solo falla si GitHub sigue sin responder.
- Prueba: `test_a_passing_github_error_does_not_lose_the_state_when_saving`.

## 0.167.0 — Las pruebas ya guardadas un nivel de más se recolocan
PATH-1 (0.166.0) solo arregla lo que el QE entregue desde ahora; las pruebas de FACT-79 ya estaban guardadas en `blackbox/blackbox/` y al retomar la tarea seguirían sin ejecutarse.
- **PATH-2:** al abrir el espacio de trabajo de una tarea, lo guardado en `<suite>/<suite>/` se sube a su sitio.
- Prueba: `test_tests_already_saved_one_level_too_deep_are_put_back`.

## 0.166.0 — La ruta de una prueba es relativa a su suite
FACT-79 se bloqueó por tercera vez sin que se ejecutara ninguna prueba: el QE devolvió sus ficheros como `blackbox/test_….py` y `blackbox/doubles/ine_mcp.py` con suite «blackbox», quedaron en `blackbox/blackbox/`, la herramienta no encontró los dobles («falta QE_DOUBLE_INE_MCP») y el fallo se atribuyó al Developer.
- **PATH-1:** al recibir un fichero de prueba se quita el nombre de la suite repetido delante de su ruta.
- Prueba: `test_a_test_path_that_repeats_its_suite_does_not_hide_the_doubles`.
- Pendiente: que unas pruebas que no llegan a ejecutarse por la herramienta no cuenten como fallo del Developer.

## 0.165.0 — El QE lee las tablas celda a celda
FACT-79 se bloqueó con la app correcta: la prueba del QE leía una tabla con `text_content()`, que junta las celdas sin nada entre ellas («0-4395.321395.338»), no pudo separar las cifras y las dio por ausentes. El consejo de 0.154.0 (leer el texto de un gráfico con `text_content()`) se aplicó donde no valía.
- **CELL-TEXT-1:** el QE sabe ahora dónde vale cada forma de leer y por qué: `text_content()` solo en elementos con un único texto; en tablas y listas, celda a celda o `inner_text()`.
- Prueba: `test_the_qe_is_told_how_to_read_text_without_breaking_its_own_tests` (cubre también SVG-TEXT-1).
- Confirmado en el registro: con el informe de la CI (0.164.0), la prueba previa de FACT-78 con mutación tardó unos 6 min.

## 0.164.0 — La mutación local parte de lo que ya probó la CI
0.162.0 empeoró lo que quería arreglar. La primera mutación local debía hacerse entera con 75 min de margen, pero en la máquina de la fábrica corren dos tareas a la vez y ni así cabía: el 26-12 se cortó cinco veces, cada entrega perdió 75 min y nunca se guardó nada. Además, el paso de trabajo superó su tiempo y la vuelta acabó en fallo. Se publicó sin haberla probado sobre la app real.
- **INCR-2:** la CI ya hace la mutación entera en cada entrega y deja su informe incremental en la evidencia. La fábrica lo guarda cada vez que baja esa evidencia y, si no tiene ninguno (primera vez o estado perdido), lo trae de la última CI en verde del producto. La prueba previa local nunca empieza de cero.
- Se quita la espera de 75 min: sin nada guardado, la prueba previa tiene su límite de siempre.
- Comprobado sobre ine-explorer real que el informe de la CI se descarga y se guarda. La medición real de cuánto acorta la mutación local no pudo terminarse (el ordenador se quedó sin memoria): queda por confirmar en el registro de la fábrica. En el peor caso, la prueba previa se comporta como antes de 0.162.0.
- Prueba: `test_the_local_mutation_starts_from_what_the_ci_already_tested`.

## 0.163.0 — El estado se guarda en partes
El 26-12 la vuelta de las 01:35 no pudo guardar su estado al terminar: había pasado de 42 MB y GitHub rechaza un fichero así en una sola petición («input too large», 422). La vuelta siguiente arrancó con el estado de cinco horas antes: el código seguía en sus ramas, pero el registro, los puntos de reanudación y las conversaciones de esas horas se perdieron.
- **STATE-2:** el estado cifrado se sube en partes de 20 MB y se recompone al bajarlo. Un estado guardado entero por una versión anterior se sigue leyendo.
- Prueba: `test_a_state_too_big_for_one_request_is_saved_in_parts`.

## 0.162.0 — La mutación local reutiliza lo ya probado
En FACT-76 y FACT-77 la CI tumbó la entrega por mutación del código nuevo (0,87 y 0,85 frente a 0,9) tras casi una hora. La prueba previa local debía cazarlo, pero la mutación de toda la app ya tarda 40 min y no cabe en su límite de 30: se cortaba siempre y nunca la medía. La persona pidió el 24-12 apoyarse más en las pruebas locales que en la CI.
- **INCR-1:** la prueba previa guarda los resultados de la mutación por producto y la siguiente reutiliza los mutantes ya detectados si su código y sus pruebas no cambian (modo incremental de Stryker, que la fase ya admitía). Los mutantes que sobrevivieron, quedaron sin cubrir o se cortaron se vuelven a probar siempre, para no arrastrar supervivientes viejos.
- La primera vez, sin nada guardado, la prueba previa tiene 75 min. Lo guardado viaja con el estado entre vueltas.
- La CI sigue midiendo la mutación entera: las puertas y los umbrales no cambian.
- Prueba: `test_the_local_mutation_reuses_what_it_already_tested`.

## 0.161.0 — Una CI en marcha se espera más de una hora
La CI de FACT-75 tardó 65 min y salió en verde. La fábrica esperaba 60 como mucho: se rindió cuatro minutos antes y bloqueó la parte con «CI en rojo: timeout». La app crece y la mutación ya pasa de 40 min.
- **WAIT-2:** mientras la CI tiene comprobaciones en marcha se la espera hasta 3 h. La hora queda para una CI que ni arranca.
- Prueba: `test_a_ci_still_running_is_waited_for_beyond_the_hour`.

## 0.160.0 — Una repetición no miente por lo que hizo el intento rechazado
FACT-77 se bloqueó con «No coincide con git diff (sin declarar: [dos pruebas]; inexistentes: [src/piramide-resumen.test.ts])». Una entrega rechazada se queda en la rama, y la repetición se compara con el mismo punto de partida. El Arquitecto borró un fichero que el intento anterior había creado (no sale en el diff neto) y no repitió lo que aquel ya había declarado. Decía la verdad y la fábrica lo trató de afirmación falsa.
- **CLAIM-3:** lo declarado en entregas rechazadas del mismo tramo cuenta como declarado, y un fichero tocado y deshecho dentro del tramo no es inventado. Se sigue rechazando lo que nadie declaró y lo que nadie tocó. Es un caso más de CLAIM-2.
- Pruebas: `test_a_retry_is_not_a_liar_for_what_the_rejected_attempt_did` y `test_a_retry_only_has_to_declare_what_the_rejected_attempt_left_out`.

## 0.159.0 — La prueba previa avisa en cuanto una fase sale en rojo
En FACT-76 y FACT-69, tres avisos de lint (primera fase, unos 2 min) tardaron unos 28 min en llegar al Arquitecto: la prueba previa local esperaba a que acabara la mutación (segunda fase) para decir nada.
- **FAST-1:** si una fase ya deja alguna puerta en rojo, la prueba previa lo dice sin lanzar la siguiente. Mismas puertas y umbrales; solo llega antes. En el peor caso se ahorra una mutación entera por cada fallo de la primera fase.
- Prueba: `test_a_preflight_with_a_red_first_phase_does_not_wait_for_the_next`.

## 0.158.0 — Bloqueada por un choque con dev, se reanuda en la integración
FACT-76 se bloqueó al integrar dev con todo aceptado (90 %). Al reanudar con la versión siguiente empezó de cero: análisis, pruebas y desarrollo otra vez, horas de trabajo ya hecho. El bloqueo por choque no guardaba dónde reanudar.
- **SYNC-3:** el bloqueo por choque guarda la entrega aceptada. Al reanudar va directa a integrar dev otra vez, con intentos nuevos del Arquitecto, y el QE verifica el resultado. Es un caso más de RESUME-1 (lo ya hecho no se repite).
- Prueba: `test_blocked_by_a_clash_with_dev_resumes_at_the_merge_not_from_scratch`.

## 0.157.0 — Una marca compuesta cuenta como familia
FACT-75 se bloqueó con «Estrategia del QE inválida dos veces: la marca data-testid "leyenda-entrada-%s" no está en developer_view.test_hooks». La prueba componía la marca con el nombre de cada sector. Una marca así no se podía declarar (no es un nombre válido) y se rechazaba siempre, sin salida para el QE.
- **MARK-FAMILY-1:** una marca compuesta (`"x-%s"`, `f"x-{i}"`, `"x-{}".format(…)`) cuenta por su prefijo fijo. Vale si está declarada la familia o alguna de sus marcas. Si no, la fábrica declara la familia y el Developer recibe que cada elemento lleva el prefijo más su valor. Es un caso más de MARK-AUTO-1 (FACT-55 y FACT-62).
- Pruebas: `test_a_mark_composed_with_a_value_counts_as_its_family` (las cuatro formas de componer) y `test_a_composed_mark_is_declared_as_a_family_for_the_developer`.

## 0.156.0 — Un fallo de GitHub al bajar el estado no se toma por «no hay estado»
El 25-12 una vuelta de la fábrica tardó dos minutos en bajar el estado, falló por un problema pasajero de GitHub (ese día también falló la publicación de la web) y lo tomó por «aún no hay estado guardado». Arrancó sin productos y paró. Si hubiera seguido y guardado al final, habría borrado el estado de verdad.
- **STATE-1:** solo un 404 significa que no hay estado. Cualquier otro error se reintenta (4 veces, con pausas crecientes) y, si sigue, la vuelta para con un error claro.
- Prueba: `test_a_passing_github_error_is_not_taken_for_no_saved_state`.

## 0.155.0 — Cada choque nuevo con dev tiene sus propios intentos
FACT-76 chocó con dev tres veces en un día, cada vez porque acababa de entrar otra parte (FACT-73, FACT-74). La tercera vez se bloqueó con «SYNC-1: no se pudo resolver el conflicto con dev en src/server.ts» sin que el Arquitecto lo intentara. El tope de dos resoluciones contaba todos los choques de la parte, no los intentos sobre un mismo choque.
- **SYNC-2:** la parte guarda con qué dev resolvió el último choque. Si dev avanzó desde entonces, la cuenta vuelve a empezar; el tope solo frena los reintentos sobre el mismo choque.
- Prueba: `test_each_new_clash_with_dev_gets_its_own_attempts`.

## 0.154.0 — Los `import *` entre pruebas ya no esconden ayudantes que no existen
FACT-70 se bloqueó tres veces más, cada vez por un fallo distinto de las pruebas del QE, no de la app:
- **Un ayudante renombrado.** La fábrica conservó un caso que ya pasaba y que llamaba a `assert_rows_are`, pero el QE había renombrado ese ayudante a `check_rows_are` en el fichero que traía con `import *`. La comprobación de nombres sin definir (UNDEF-1) se rendía ante cualquier `import *`, así que la prueba falló con NameError.
- **El texto de la leyenda.** Una prueba leía el texto de la leyenda con `inner_text()`, que falla en un `<text>` de SVG.

Cambios:
- **STAR-1:** la comprobación de nombres sin definir resuelve los `import *` de otros ficheros de las mismas pruebas, también anidados, y sigue sin opinar ante módulos de fuera. Sirve tanto para lo que entrega el QE como para lo que conserva la fábrica (KEEP-2). Es un caso más de UNDEF-1 (FACT-55).
- **SVG-TEXT-1:** las instrucciones del QE piden `text_content()` para leer el texto de un gráfico.
- Prueba: `test_a_helper_renamed_in_a_file_brought_with_import_star_is_caught`.

## 0.153.0 — Un cambio en el doble solo cuenta si la app lo pide después
FACT-70 se bloqueó dos veces (Developer y QE) en REQ-FILT-3. La prueba ponía el doble del INE en modo `missing` (Madrid sin dato del último trimestre) con la app ya arrancada. La app había descargado y guardado los datos al arrancar (precarga, desde FACT-62) y nunca vio el cambio: «el null de Madrid nunca llega al navegador». Es el mismo tipo que FACT-55 (aprendizaje 163): las pruebas cambiaban los datos y la app nunca los veía.
- **SEEN-1:** las instrucciones del QE llevan la regla general. Tras cambiar el modo de un doble, hay que hacer que la app vuelva a pedir los datos por la vía que ella ofrece (ruta de actualizar o caché corta en `app.env.json`). Después se comprueba en `/__qe/calls` que la llamada llegó, antes de mirar la página.
- Prueba: `test_the_qe_knows_a_double_change_only_counts_if_the_app_asks_again`.

## 0.152.0 — Los ficheros de la fábrica no bloquean al traer dev
FACT-69, desbloqueada sola a los 10 min (UNBLOCK-3), chocó al traer dev en `qa/lecciones-developer.md`. Dos partes habían añadido a la vez su lección al final (ARCH-2). El fichero es de la fábrica y el Arquitecto no puede tocarlo, así que se bloqueó con «SYNC-1: no se pudo resolver el conflicto».
- **MERGE-UNION-1:** al traer dev, la fábrica resuelve sola sus ficheros. Las lecciones se suman (`git merge-file --union`, se quedan las de los dos lados). La evidencia de cada parte (`qa/evidence/`) es la de esta rama. Si solo chocaban esos, la fusión se cierra sin llamar al Arquitecto.
- Prueba: `test_factory_files_that_clash_with_dev_are_resolved_by_the_factory`.

## 0.151.0 — Lo que llega de dev no es de quien entrega
FACT-70 trajo dev, que ya incluía FACT-63, y la entrega siguiente del Arquitecto se rechazó por «false_claim». Los ficheros de FACT-63 salían «sin declarar»: la comprobación contaba todo lo cambiado desde el punto de partida, también lo que trajo la fusión y lo que escribió la fábrica. La parte se bloqueó.
- **CLAIM-2:** la comprobación de la entrega (ficheros, rutas, pruebas debilitadas y dependencias) solo cuenta los commits propios de la rama (`--first-parent`, sin fusiones) que no son de la fábrica (`Factory-Role: orchestrator`). Lo que escribe quien entrega se sigue exigiendo igual.
- Prueba: `test_what_arrives_from_dev_is_not_claimed_by_whoever_delivers`.

## 0.150.0 — El aviso de marca nueva dice cuáles se parecen
FACT-73 se bloqueó porque el QE usó en sus pruebas la marca «ocupados-detalle», y la app tiene «grafico-ocupados-detalle». Al corregir pruebas el código no cambia y no puede pedir marcas nuevas (LOCATE-1). El aviso solo decía que era nueva, y el QE volvió a fallar.
- **MARK-HINT-1:** el aviso propone las marcas existentes que más se parecen (hasta 3).
- Prueba: `test_a_new_mark_while_fixing_tests_names_the_existing_ones_that_look_alike`.

## 0.149.0 — Cualquier rechazo de unión con la rama atrasada es un choque
FACT-69 pasó la CI, pero FACT-63 entró en dev mientras tanto. GitHub rechazó la unión con un mensaje nuevo, «is not mergeable: the merge commit cannot be cleanly created», y la parte se bloqueó por «error interno». Es la tercera vez con un mensaje distinto para lo mismo: PAR-3 (0.98.0) y MERGE-CONFLICT-1 (0.134.0) ya lo habían arreglado con su propio mensaje.
- **MERGE-CONFLICT-2:** se añaden los dos mensajes nuevos. Además, como comprobación general, tras cualquier unión rechazada se pregunta a GitHub si la rama va por detrás o choca con dev (3 lecturas, porque tarda en recalcularlo). Si es así, se trae dev y se entrega otra vez, sin depender del mensaje.
- Prueba: `test_another_part_entering_dev_during_the_ci_brings_dev_and_delivers_again`, con los casos `Unmergeable` y `NewWording` (un mensaje desconocido).

## 0.148.0 — Una parte bloqueada se reanuda aunque la otra siga trabajando
El vigilante reanuda a los 10 min una parte bloqueada (LIGHT-4, 0.108.0), pero solo miraba al empezar cada vuelta de la cola. Con dos partes a la vez, cada hueco libre cogía la siguiente parte lista sin mirar las bloqueadas (PAR-2). Así, la vuelta duraba horas y FACT-62 y FACT-63 estuvieron 4–5 h bloqueadas en vez de 10 min. En las últimas 8 tareas, el 18 % del tiempo fue espera bloqueada.
- **UNBLOCK-3:** al llenar un hueco libre, el vigilante revisa también las bloqueadas. Un hueco vacío se despierta cada 2 min (`REFILL_S`) para mirar, sin esperar a que acabe la otra parte. El límite de 2 desbloqueos por versión no cambia.
- Prueba: `test_a_blocked_part_is_unblocked_while_the_other_keeps_working`.

## 0.147.0 — Sin máquinas dormidas en GitHub
En diciembre se gastaron unos 31 000 min de Actions. Unos 4 100 fueron del despertador (WAKE-1, 0.53.0), que ocupaba una máquina dormida hasta 5 h 40 min para lanzar la siguiente vuelta. Una máquina que espera se cobra igual que una que trabaja.
- **COST-1:** se quita `despertador.yml` y el paso que lo lanzaba. El cron de cada 15 min ya mira la cola, y con ella el cupo renovado y las historias bloqueadas que cumplen su espera. Avisa hasta 15 min más tarde, sin máquina dormida.
- La fábrica sigue 24 h (decisión de la persona). Las comprobaciones del producto ya solo corren en las PR, sin repetirse al integrar.
- Prueba: `test_no_workflow_keeps_a_machine_asleep` recorre todos los flujos y no deja `sleep` de más de 60 s.

## 0.146.0 — La fase cortada guarda lo que ya midió
La 0.145.0 juzga lo ya medido cuando la mutación se pasa de tiempo, pero solo llegaba lo de F1. La cobertura de pruebas se mide en F2 antes de la mutación, y la fase la guarda al salir (`trap EXIT`). La fábrica la mataba de golpe y la perdía. Por eso FACT-64 llevó a la CI ramas sin probar que la prueba previa ya había medido.
- **KEEP-1:** al pasarse de tiempo, la fábrica pide parar a la fase (SIGTERM a todo su grupo de procesos). La fase guarda lo medido y PART-1 lo juzga. Si no para en 2 min, se mata.
- Prueba: `test_a_preflight_that_cannot_finish_says_why` (ampliada).

## 0.145.0 — La prueba previa cortada aprovecha lo que ya midió
Con la 0.143.0, el registro ya dice por qué no se pudo hacer la prueba previa. En la vuelta del 24-12 por la tarde se cortaron las 11, todas en la mutación (F2) y aun con 45 min. Al cortarse se tiraba también lo que F1 ya había medido. Así, los 19 avisos de lint de FACT-69 llegaron a la CI. Encima, al entregar se lanzaba otra vez sobre el mismo código, y el PO y la entrega esperaban ese corte.
- **PART-1:** si F2 se pasa de tiempo, se juzga lo ya medido (lint, complejidad, duplicación…). Si algo falla, vuelve al equipo como cualquier fallo de la prueba previa. Si nada falla, decide la CI (no cuenta como verde).
- Al entregar no se repite una prueba previa que ya se cortó con ese mismo código (evento `preflight`, `skipped`).
- El límite por fase pasa de 45 a 30 min: las que terminan lo hacen en 15–25 min.
- Pruebas: `test_a_preflight_that_cannot_finish_says_why` (ampliada) y `test_a_preflight_cut_short_is_not_waited_for_again_at_delivery`.

## 0.144.0 — Una PR con conflictos no espera una CI que no llega
FACT-69 tenía el visto bueno del PO, pero FACT-62 entró en dev justo antes y su PR quedó en conflicto. GitHub no lanza la CI de una PR con conflictos, y la fábrica la esperó hasta el límite de una hora para luego darla por fallida. La 0.134.0 ya trataba el conflicto como «dev avanzó», pero solo después de la CI.
- **WAIT-1:** mientras espera la CI, si la PR no tiene ninguna comprobación y GitHub dice que choca con dev (`DIRTY`), la fábrica deja de esperar. Trae dev y vuelve a entregar, como con PAR-3.
- `GitHubGateway.conflicted()`.
- Prueba: el caso `NoCi` en `test_another_part_entering_dev_during_the_ci_brings_dev_and_delivers_again`.

## 0.143.0 — La prueba previa no se corta en silencio
Entre el 23 y el 24-12, la prueba previa se cortó 14 veces (FACT-62, 67 y 72), siempre a los ~26 min. El límite era de 25 min por fase, y la de mutación ya tarda ~20 min en la CI; en la nube, dos partes a la vez se reparten la máquina. Cortada, decide la CI, que cuesta ~25 min más por vuelta. Así un lint en rojo de FACT-67 llegó hasta la CI. Las que terminaron tardaron entre 15 y 25 min.
- **TIME-2:** el límite por fase pasa a 45 min.
- Si no se puede hacer, la prueba previa dice por qué: qué fase, si se pasó de tiempo o con qué salió. Queda en el evento `preflight` (`skipped`) y en el registro de la nube. Antes fallaba en silencio.
- Prueba: `test_a_preflight_that_cannot_finish_says_why`.

## 0.142.0 — Borrar una carpeta temporal nunca bloquea una parte
FACT-62 (con la 0.140.0): QE y PO de acuerdo, pero al terminar la prueba previa no se pudo borrar su copia del repositorio («OSError: Directory not empty»: un proceso de las fases seguía escribiendo). La parte se bloqueó por «error interno».
- **TEMP-1:** todas las carpetas temporales de la fábrica toleran errores al borrarse (`ignore_cleanup_errors=True`), como ya hacía la del QE: la prueba previa y el arnés de calidad.
- Prueba general (aprendizaje que se repite): `tests/test_temp_dirs.py` recorre todo `src/factory` y falla si alguna carpeta temporal no lo tolera.

## 0.141.0 — Sin prueba en la app, el QE la añade antes de entregar
FACT-67 (con la 0.138.0): el PO aceptó los 8 criterios, pero uno solo tenía pruebas fuera de la app arrancada. La CI exige todos comprobados en la app («acceptance_criteria_verified_on_app_ratio» 0.875 y «ui_smoke_failures» 1, cifras que calcula la propia fábrica). La parte se bloqueó tras gastar Developer y Arquitecto, que no pueden arreglarlo con código.
- **ACCEPT-6:** si el PO acepta pero algún criterio no aplazado no tiene una prueba de caja negra en verde, la fábrica no entrega. El QE añade esas pruebas, por el mismo camino y con el mismo cupo que ACCEPT-5 (punto del rechazo del PO por falta de pruebas en la app).
- Aprendizaje general: lo que la fábrica sabe que su CI va a rechazar no se entrega; se manda antes a quien puede arreglarlo.
- Prueba: `test_an_acceptance_without_tests_on_the_app_gets_them_before_delivery`.

## 0.140.0 — La CI en rojo dice qué prueba falla, como la prueba previa
FACT-71 (con la 0.138.0): QE y PO dijeron que sí, pero la CI paró la parte con «regression_failures 5». El Developer y el Arquitecto ya habían gastado sus intentos y no sabían qué arreglar. La causa: la página pedía `/data/ocupados-sector/espana.json`, que respondía 503, y cinco pruebas anteriores (explorar el gráfico del IPC y tipografía) exigen una consola limpia.
- **E2E-1:** la prueba previa ya decía qué falla en lint, mutación, cobertura y pruebas unitarias (DETAIL-1, UNIT-1, punto 165). Ahora la CI usa el mismo extractor (`preflight.details` + `annotate`) sobre la evidencia que ya descarga. Así cada gate que falla en la CI lleva lo concreto que falla.
- **Informe de Playwright:** se lee el de la regresión y el del humo. Cada prueba que falla lleva su fichero, su nombre y el mensaje sin colores, para `regression_failures` y `ui_smoke_failures`.
- Repite el aprendizaje del punto 165: «nombrar lo que falla» ya no depende del paso (prueba previa o CI) ni del tipo de gate.
- Prueba: `test_a_red_ci_names_the_ui_test_that_fails`.

## 0.139.0 — La fábrica declara las marcas que el QE usa sin declarar
FACT-62 (con la 0.138.0): al corregir sus pruebas, el QE usó la marca data-testid «enlace-contrato» sin declararla en developer_view.test_hooks. LOCATE-1 rechazó la estrategia tres veces y la parte se bloqueó («estrategia inválida dos veces»). Ya pasó en FACT-55 (punto 154).
- **MARK-AUTO-1:** antes de comprobar cómo localizan las pruebas, la fábrica declara ella misma cada marca que usan las pruebas de caja negra y que falta en la lista (evento `marks_declared`). Si la app ya la tiene, no pasa nada; si es nueva, la pone el Developer (NEWMARK-1), en vez de rechazar.
- Aprendizaje general (repite el punto 154): lo que la fábrica puede deducir de las pruebas no se le pide al agente ni se le rechaza; lo completa el orquestador.
- Prueba: `test_a_mark_the_qe_uses_without_declaring_it_is_declared_by_the_factory`.

## 0.138.0 — Una parte sustituida y terminada cuenta como trabajo pendiente
FACT-41 (con la 0.136.0): FACT-58..61, los trozos de FACT-45, terminaron. FACT-45 solo se cierra dentro de una vuelta, pero la comprobación previa de la nube («¿hay trabajo?») no lo contaba. Como FACT-46..53 dependían de FACT-45, decía «nada pendiente» y la historia se quedó parada.
- **REPLACED-2:** `has_work` cuenta también las partes sustituidas cuyos trozos ya acabaron (`_replaced_ready`, compartido con `close_replaced`).
- Repite el aprendizaje del punto 134 y del 171: cada cosa que una vuelta resuelve debe contar en «¿hay trabajo?». La prueba de RESPLIT-1 lo comprueba en `test_an_unstarted_part_bigger_than_the_limit_is_split_again`.

## 0.137.0 — Las pruebas del dominio se exigen una vez por producto
Decisión de la persona (23-12): aprueba las pruebas propuestas para cada dominio (0.136.0) y que se exijan **una sola vez por producto**, no en cada historia.
- **DOMAIN-1:** al integrar una parte, se apunta qué pruebas del dominio cubrió (evento `domain_covered`, con producto y dominio). A las partes siguientes del mismo producto solo se les piden las que aún faltan, y el encargo del QE solo lista esas.
- Prueba: `test_the_qe_must_cover_the_tests_the_product_domain_requires`, ampliada con la parte siguiente.

## 0.136.0 — La calidad se adapta al dominio de negocio del producto
Decisión de la persona (23-12): en entornos agénticos la calidad debe aclimatarse al dominio de cada producto. Sin dominio declarado, nada cambia; ine-explorer recibirá «datos públicos» al acabar la FACT-41.
- **DOMAIN-1:** la persona elige el dominio al dar de alta el producto (`domain` en products.json), de una lista cerrada (`src/factory/quality/domains.py`). Lo que cambia son los tipos de prueba obligatorios:
  - **Dinero y pagos:** importes exactos, operaciones que no se duplican al repetirse, rastro de cada movimiento y que nadie toque el dinero de otro.
  - **Salud o datos personales:** ningún dato personal se filtra, consentimiento, borrado real y que cada persona solo vea lo suyo.
  - **Datos públicos y estadística:** cifras fieles a la fuente oficial, procedencia y fecha de cada dato, datos que faltan mostrados como tales (nunca como cero), y unidades y periodos sin mezclar.
  - **Herramienta interna o prototipo:** la única que baja del estándar. No exige el rendimiento exhaustivo y de regresión, ni la seguridad dinámica completa, al pasar a producción.
- El QE recibe la lista y declara en `covers` (campo nuevo del caso de prueba en C08) qué caso cubre cada prueba. Si falta alguna, la estrategia vuelve diciendo cuál (evento `domain_tests`); en el último intento se acepta y queda apuntado.
- Pruebas: `tests/test_domains.py` (también comprueba que solo la herramienta interna baja del estándar) y `test_the_qe_must_cover_the_tests_the_product_domain_requires`.

## 0.135.0 — Zonas de riesgo con confianza que se gana y se pierde (idea de gdd, apagada)
Cuarta medida tomada de gdd. Se activa con `gdd` en el producto.
- **ZONE-1:** cada fichero cae en una zona. La **protegida** (`protected_paths` en products.json) la declara la persona: ahí no hay atajo de verificación (LIGHT-3) y la caja negra se repite (evento `zone_protected`). Además nunca gana confianza. Las demás zonas son su carpeta de primer nivel y empiezan en «amarilla».
- Cada cambio integrado deja un evento `zone_change` con las zonas que tocó y si fue limpio, es decir, si ninguna comprobación falló. Tras 10 cambios limpios seguidos se propone la confianza («verde»); un cambio que no fue limpio la quita. Como en gdd, la confianza solo se propone; no relaja nada sola.
- `delivery_figures` añade `zonas`, con las cifras de todo el producto.
- Pruebas: `test_zones_earn_trust_with_clean_changes_and_the_protected_one_never_does` y `test_in_the_protected_zone_a_style_fix_is_verified_again`.

## 0.134.0 — Un conflicto al fusionar la PR se trata como «dev avanzó»
FACT-60 (con la 0.130.0): QE y PO de acuerdo y la CI en verde, pero FACT-59 entró en dev mientras FACT-60 esperaba y dejó conflictos. GitHub rechazó la fusión («Pull Request has merge conflicts»), la fábrica lo trató como «error interno» y la parte se bloqueó.
- **MERGE-CONFLICT-1:** ese rechazo, y el estado `DIRTY` de la PR, se tratan igual que ir por detrás de dev (PAR-3, punto 134): se trae dev, el Arquitecto resuelve los conflictos (SYNC-1) y se entrega otra vez.
- APRENDIZAJE.md: punto 171.
- Prueba: `test_products_delivery.py`, caso `Conflicted` dentro de la prueba de PAR-3, que ahora recorre los tres rechazos de GitHub.

## 0.133.0 — Cada prueba nueva del QE debe fallar sin el cambio (idea de gdd, apagada)
Tercera medida tomada de gdd («probar la puerta antes de fiarse»). Se activa con `gdd` en el producto.
- **PROVE-1:** antes de que el Developer empiece, la app aún no tiene el cambio. La fábrica ejecuta ahí las pruebas del QE: una prueba de algo nuevo que ya pasa no prueba nada y vuelve al QE. Los casos marcados con el campo nuevo `preserves` comprueban lo que ya funcionaba y deben pasar; si fallan, también vuelven. En el último intento se aceptan y queda apuntado (evento `proof`). No se aplica en la primera parte de un producto, porque aún no hay app.
- Contrato C08: campo opcional `preserves` en cada caso de prueba. El prompt del QE lo explica.
- Prueba: `test_a_new_qe_test_must_fail_against_the_app_without_the_change`.

## 0.132.0 — Relevo al tercer fallo de la misma comprobación (idea de gdd, apagada)
Segunda medida tomada de gdd. Se activa con `gdd` en el producto, igual que la 0.131.0.
- **REPEAT-1:** cuando la misma comprobación ha fallado 3 veces o más (eventos `gate_run`), las siguientes llamadas al Developer, al Arquitecto que programa y al QE que corrige llevan un relevo. El relevo dice qué comprobaciones fallan otra vez, pide cambiar de enfoque en vez de repetir y resume lo último que se intentó, como mucho 4 apuntes de 240 caracteres. Además, el modelo sube un nivel (de Sonnet a Opus). Cada llamada ya empieza con contexto limpio, y el relevo es lo único que se arrastra. Se apunta el evento `obstacle_repeated`.
- Como en gdd, la firma del obstáculo es el nombre de la comprobación, no un hash.
- Prueba: `test_the_third_time_the_same_check_fails_the_next_try_gets_a_relay`.

## 0.131.0 — Cifras por comprobación y de quién fue cada fallo (idea de gdd, apagada)
Primera de las cinco medidas tomadas de gdd (Gate-Driven Development, github.com/MarsGotta/gdd), por decisión de la persona. Se activan por producto (`gdd` en products.json) cuando acaben las historias en curso; hasta entonces no cambian nada.
- **GATE-FIG-1:** cada comprobación juzgada (cada requisito del QE y cada gate de la prueba previa) deja un evento `gate_run` con su resultado, el código (`sha`) y el juez (huella de las pruebas o de `qa/`).
- **De quién fue cada fallo,** sin agentes y como `attribute_failures` de gdd: cada fallo se empareja con el siguiente pase de la misma comprobación. Si cambió el código, fue del producto; si solo cambió el juez, de la prueba; si no cambió nada, del entorno; sin pase, queda abierto.
- **Cifras por comprobación** en `delivery_figures` (`comprobaciones`): ejecuciones, fallos por causa, inestable (pasa y falla con el mismo código y el mismo juez) y propuestas. Las propuestas son cuarentena si es inestable, rebajar a «informa» tras 10 ejecuciones seguidas sin cazar nada, y pruebas más fuertes tras 3 fallos de la propia prueba. Las propuestas no cambian nada solas.
- Pruebas: `tests/test_gate_figures.py` y `test_with_gdd_on_each_judged_check_is_logged_and_blamed`.

## 0.130.0 — La corrección del QE se ensaya contra la app antes del verificador
En FACT-55 y FACT-58 la app estaba bien, pero cada corrección del QE arreglaba un fallo de lógica de su prueba y metía otro. FACT-58, por ejemplo, unía las celdas de una fila y después tomaba el último punto del gráfico, que siempre se dibuja distinto, por un segundo resaltado. Cada vuelta costaba unos 20 minutos, un verificador y un desbloqueo.
- **REHEARSE-1 (decisión de la persona):** al corregir, la fábrica ejecuta las pruebas nuevas del QE contra la app arrancada antes de darlas por buenas. Si siguen fallando las que estaba corrigiendo, el QE ve el resultado y lo arregla en el intento siguiente, sin pasar por el verificador. Se ensaya una vez por vuelta de corrección y nunca en el último intento. Si el fallo es de verdad de la app, el QE entrega la prueba igual y lo juzga el verificador.
- APRENDIZAJE.md: punto 167.
- Prueba: `test_a_qe_fix_is_rehearsed_against_the_app_before_the_verifier`.

## 0.129.0 — La prueba previa dice qué pruebas impiden medir la mutación
FACT-55 (con la 0.127.0): Stryker no pudo medir la mutación porque una prueba unitaria fallaba en su ejecución inicial. En la copia aparte del proyecto que usa Stryker, la portada publicada no coincidía byte a byte, aunque con vitest normal la prueba pasaba. La prueba previa solo cuenta lo que se mide y dio verde, y la CI paró la parte («mutación sin evidencia») tras unos 20 minutos.
- **DRY-1:** si la mutación no se mide porque hay pruebas que fallan en la ejecución inicial de Stryker, la prueba previa lo da como fallo y nombra esas pruebas, con su mensaje. El Developer lo arregla sin esperar a la CI.
- APRENDIZAJE.md: punto 166.
- Prueba: `test_preflight_says_which_tests_stop_the_mutation_run`.

## 0.128.0 — Un aplazamiento a producción termina cuando sus pruebas ya pasan
FACT-55 (con la 0.127.0): las 8 pruebas del QE pasaron y los 3 requisitos quedaron verificados, pero un aplazamiento a pro (SKIP-2) de una vuelta anterior, con la 0.122.0, seguía valiendo. El PO no juzgó ningún criterio, la parte se integró con 0 % de criterios comprobados en la app y la CI del producto la paró.
- **DEFER-2:** una prueba que pasa en la verificación actual deja de estar aplazada, aunque una vuelta anterior la aplazara.
- APRENDIZAJE.md: punto 165.
- Prueba: `test_a_deferral_from_an_earlier_round_ends_when_its_tests_pass`.

## 0.127.0 — La prueba previa dice qué prueba unitaria falla o es inestable
FACT-55 (con la 0.126.0): el QE dio la parte por buena y el PO la aceptó, pero la prueba previa a la PR solo dijo «flaky_tests 1, unit_test_failures 1». El Developer no supo qué prueba arreglar y la parte se bloqueó.
- **UNIT-1:** como DETAIL-1 (punto de la 0.106.0) con lint, mutación y cobertura, cada prueba unitaria que falla lleva su fichero, su nombre y el mensaje (informes JSON `vitest-run*.json`), y se dice si es inestable (falla en N de M ejecuciones).
- APRENDIZAJE.md: punto 164.
- Prueba: `test_preflight_names_the_unit_test_that_fails_or_is_flaky`.

## 0.126.0 — Una corrección del QE no pierde la configuración de la app
FACT-55 (con la 0.125.0): la app ya estaba bien, pero en su corrección extra el QE rehízo sus pruebas y quitó `app.env.json`, que bajaba la caché de la app de 1 hora a 3 segundos. Sus pruebas cambiaban los datos y nunca los veían aparecer, y la parte se bloqueó con los desbloqueos de la versión gastados.
- **KEEP-3 (decisión de la persona):** si una corrección del QE quita la configuración de la app que ya había, la fábrica conserva la anterior y lo apunta (evento `app_env_kept`). El QE puede cambiarla, pero no perderla sin querer. Es la excepción a GONE-1, que vale para ficheros de pruebas, no para la configuración.
- APRENDIZAJE.md: punto 163.
- Prueba: `test_a_qe_fix_keeps_the_app_configuration_it_already_had`.

## 0.125.0 — Un fichero de pruebas que el QE quitó no vuelve
FACT-55 (con la 0.124.0): al corregir, el QE pasó sus casos a otro fichero. La protección de las pruebas que ya pasaban (KEEP-2) resucitó entero el fichero antiguo, que usaba un doble que ya no existe; sus casos fallaron al preparar y se gastaron las dos correcciones.
- **GONE-1:** KEEP-2 solo protege los casos de los ficheros que el QE mantiene; un fichero que el QE quitó no vuelve. Mismo tipo de fallo que UNDEF-1 (punto 157): lo restaurado no puede traer nada que el QE ya quitó.
- APRENDIZAJE.md: punto 162.
- Prueba: `test_a_test_file_the_qe_removed_does_not_come_back`.

## 0.124.0 — Con el cupo gastado, cada desbloqueo da al QE una corrección más
FACT-55 (con la 0.123.0): la app ya era correcta (el verificador confirmó que el gráfico muestra exactamente los datos recibidos) y solo fallaba la lógica de una prueba del QE (dos meses con el mismo valor se confundían), con el arreglo descrito por el verificador. Con sus 2 correcciones gastadas, la parte iba al Arquitecto, que no puede tocar pruebas, y esperaba a otra versión de la fábrica.
- **EXTRA-1 (decisión de la persona):** si al reanudar lo que falla es solo de las pruebas del QE y su cupo está gastado, el desbloqueo le da UNA corrección más, con Opus, en vez de pasar al Arquitecto. Como hay como mucho `MAX_AUTO_UNBLOCKS` desbloqueos por versión, son como mucho 2 correcciones extra por versión. Una versión nueva repone el cupo (QUOTA-2).
- APRENDIZAJE.md: punto 161.
- Pruebas: `test_the_qe_fixes_its_tests_at_most_twice_per_part_even_after_unblocking` y `test_the_qe_corrections_come_back_with_a_new_version_even_without_a_retry_event`, actualizadas.

## 0.123.0 — Lo que no llegó a ejecutarse nunca se aplaza a producción
FACT-55 (con la 0.122.0) ya tenía las pruebas del QE en verde y la aceptación del PO, pero tras reanudar el ejecutor no recogió el fichero de pruebas del QE (`blackbox/tests/blackbox/test_fact55_ipc.py`): ninguna se ejecutó. Con el cupo de correcciones gastado, SKIP-2 lo aplazó todo a pro y la parte se integró con 0 requisitos verificados; la CI del producto la paró («requisitos verificados 0 %», «humo 5»).
- **DEFER-1:** SKIP-2 solo aplaza lo omitido a propósito. Nunca aplaza una prueba que no llegó a ejecutarse (RUN-1: vuelve al QE) y nunca aplaza si ningún requisito quedó verificado.
- APRENDIZAJE.md: punto 160.
- Prueba: `test_tests_that_never_ran_are_not_deferred_to_release`.

## 0.122.0 — Al corregir, el QE ve las pruebas de partes anteriores que ya pasaron
FACT-55 (con la 0.121.0) ya abría la página correcta, pero se bloqueó porque la prueba buscaba el aviso de cambios por la palabra «cambio» (el aviso dice «Dato revisado…» / «Dato nuevo…») y el de último dato por «último dato», que también está en las fichas de la portada. El QE no sabía el texto «de siempre»; las pruebas de FACT-43, que ya pasaron, lo tenían.
- **PRIOR-1:** al corregir, el QE recibe las pruebas de caja negra de partes anteriores del producto que más se parecen a lo que falla (por las palabras de los hallazgos), hasta `PRIOR_CHARS` caracteres, con la instrucción de copiar de ellas los textos, páginas y marcas «de siempre».
- APRENDIZAJE.md: punto 159.
- Prueba: `test_a_qe_fix_sees_the_passing_tests_of_earlier_parts`.

## 0.121.0 — Tras un rechazo, la estrategia del QE la repite Opus, con 3 intentos
FACT-55 se bloqueaba una y otra vez con «estrategia del QE inválida dos veces», cada vez por un descuido distinto de Sonnet al corregir (criterio citado por su texto, criterio sin casos, lo esperado que no sale literal del escenario, localizar por estructura).
- **RETRY-1 (decisión de la persona):** si la fábrica rechaza la estrategia del QE, el intento siguiente lo hace su modelo (Opus), y hay 3 intentos en vez de 2 (`MAX_STRATEGY_ATTEMPTS`). El primer intento de una corrección sigue con Sonnet (LIGHT-1).
- APRENDIZAJE.md: punto 158.
- Pruebas: `test_strategy_invalid_three_times_says_why_and_retries_with_opus` y la de marcas nuevas (modelos).

## 0.120.0 — Al corregir, el QE no pierde cobertura y puede usar las marcas que la app ya tiene
FACT-55 (con la 0.119.0) se bloqueó con «estrategia del QE inválida dos veces»: al reescribir su estrategia para corregir, el QE dejó el criterio AC-IPC-3-1 sin casos, y usó la marca «tabla-ipc», que la app ya tenía (sale en su mapa) pero no estaba en la estrategia anterior, así que LOCATE-1 la tomó por nueva.
- **COVER-1:** al corregir, los casos de la estrategia verificada para los criterios que se quedan sin ninguno se conservan (evento `coverage_kept`).
- **MARKS-2:** las marcas que ya existen son las de la estrategia verificada más las que la app ya tiene según su mapa (`visual.page_marks`).
- APRENDIZAJE.md: punto 157.
- Prueba: `test_a_qe_fix_keeps_coverage_and_may_use_marks_the_app_already_has`.

## 0.119.0 — Un criterio citado solo con su texto se reconoce
FACT-55 (con la 0.118.0) se bloqueó porque el QE puso en `acceptance_criterion` el texto del criterio, sin su ID, y la estrategia se rechazó dos veces (`trace_unknown_ac`). Es el mismo fallo que CITE-1 (0.112.0, punto 148) en otra forma.
- **CITE-2:** antes de verificar la estrategia, `resolve_criteria` cambia por su ID el criterio citado solo con su texto: lo reconoce por el texto del criterio o, si no, por los escenarios citados (cada escenario es de un solo criterio). Lo que no se reconoce sigue rechazándose.
- APRENDIZAJE.md: punto 156 (enlaza el 148).
- Prueba: `test_a_criterion_cited_only_by_its_text_is_recognised`.

## 0.118.0 — Las pruebas del QE que usan ayudantes inexistentes se devuelven antes de ejecutarse
FACT-55 (con la 0.117.0, 2 de 3 requisitos en verde) se bloqueó porque la corrección del QE llamaba a `settle_baseline` y `reset_double`, que no estaban definidos: todas sus pruebas acabaron en NameError y ninguna llegó a mirar la app. Se gastaron las dos correcciones sin que el verificador viera nada. El mapa de la app (MAP-1) sí incluía la página «Relaciones», pero la portada salía dos veces.
- **UNDEF-1:** antes de ejecutar las pruebas del QE, la fábrica busca en cada fichero Python los nombres que se usan sin definirlos ni importarlos (`harness.undefined_names`, con `symtable`; con `import *` no se comprueba). Si hay alguno, la estrategia se devuelve al QE con los nombres que faltan.
- KEEP-2 no restaura una prueba que ya pasaba si al restaurarla aparecen nombres sin definir (usa ayudantes que el QE ya quitó).
- MAP-1: cada página sale una sola vez («/» e «/index.html» son la misma).
- APRENDIZAJE.md: punto 155.
- Pruebas: `test_a_qe_test_that_calls_an_undefined_helper_is_caught_before_running`, `test_qe_tests_that_use_undefined_helpers_are_sent_back`, `test_the_map_lists_each_page_once`.

## 0.117.0 — Las marcas que el QE necesita al corregir las pone el Developer
FACT-55 se bloqueó otra vez («estrategia del QE inválida dos veces»): al corregir sus pruebas, el QE pidió marcas `data-testid` que la app no tiene (`aviso-cambios`, `aviso-ultimo-dato`) y LOCATE-1 se lo rechazó tres veces. Además, el segundo intento se comparaba con las marcas del primero, que ya era un intento rechazado.
- **NEWMARK-1:** al corregir, si en el segundo intento lo único que falla es que pide marcas nuevas, la fábrica acepta sus pruebas y la parte va al Developer, que recibe las marcas en `developer_view.test_hooks`. Evento `new_marks`.
- Las marcas «que ya tenías» son las de la estrategia verificada (`marks_before` en el estado), no las del intento rechazado.
- APRENDIZAJE.md: punto 154.
- Prueba: `test_marks_the_qe_still_needs_when_fixing_go_to_the_developer`.

## 0.116.0 — El QE corrige sus pruebas con el mapa real de la app
Con la 0.115.0 el QE recuperó sus correcciones, pero FACT-55 y FACT-56 se volvieron a bloquear. FACT-55: el QE se inventó marcas `data-testid` que la app no tiene (LOCATE-1) porque no sabe qué hay en cada página; antes abría la portada y el gráfico está en «Relaciones». FACT-56: KEEP-1 rechazó dos veces la corrección porque el QE insistía en tocar la prueba de TC-CRUCE-8, que ya pasaba.
- **MAP-1:** la comprobación de la fábrica que corre con la app arrancada (la visual) recorre también sus páginas desde la portada (mismo origen, hasta 12) y guarda `pages.json`: página, título, encabezados y marcas `data-testid`. Al corregir sus pruebas, el QE recibe ese mapa y se le pide abrir la página correcta y localizar solo con lo que aparece.
- **KEEP-2:** la regla de no tocar las pruebas que ya pasaban (decisión de la persona) ya no rechaza la corrección: la fábrica deja tal cual la función de cada caso que ya pasaba y aplica el resto (`harness.restore_functions`). Evento `tests_kept`.
- APRENDIZAJE.md: punto 153.
- Pruebas: `test_the_qe_gets_the_real_map_of_the_app_when_fixing_its_tests` (con navegador real) y `test_a_qe_fix_may_not_touch_a_test_that_already_passed` (ahora restaura y comprueba el mapa).

## 0.115.0 — Ningún agente lanza la mutación y el cupo del QE cuenta por versión
FACT-56: el Developer lanzó Stryker y se quedó esperando a que acabara («until grep -qE "Final mutation" …»): agotó dos veces sus 30 minutos. FACT-55: la vuelta con la versión vieja desbloqueó la parte justo antes de terminar y la vuelta con la 0.114.0 la tomó sin evento de reintento, así que QUOTA-1 no repuso el cupo del QE.
- **SLOW-1:** el guardián de los agentes revisa también las órdenes de Bash (`guard --commands`) y bloquea ejecutar la prueba de mutación (Stryker, mutmut, cosmic-ray, scripts `*mutat*`) y las fases de calidad (`qa/run-phases`, `qa/phases/`); leerlas sigue permitido. Al agente se le dice que la fábrica las mide y que pruebe solo lo que toca.
- **QUOTA-2:** el estado de la parte guarda la versión de la fábrica con la que se gastó el cupo del QE (`qe_fix_version`); al reanudar con otra versión, el cupo se repone aunque no haya evento de reintento. La versión se lee con `factory.version.methodology_version`.
- APRENDIZAJE.md: puntos 151 y 152.
- Pruebas: `test_no_agent_launches_the_mutation_run_or_the_quality_phases`, `test_the_qe_corrections_come_back_with_a_new_version_even_without_a_retry_event`.

## 0.114.0 — Una versión nueva repone las correcciones del QE
FACT-55 tenía el fallo en las pruebas del QE y había gastado sus 2 correcciones. Con LIGHT-2 (0.108.0) ni una versión nueva de la fábrica se las reponía: se reanudaba con el Arquitecto, que no puede tocar esas pruebas, y volvía a bloquearse sin salida.
- **QUOTA-1:** al reanudar, si desde el último bloqueo hubo un reintento con otra versión (`auto_retry`), el QE vuelve a tener sus correcciones (RESUME-4). Un desbloqueo de la misma versión sigue sin reponerlas (LIGHT-2).
- APRENDIZAJE.md: punto 150.
- Prueba: `test_a_new_factory_version_gives_the_qe_its_corrections_back`.

## 0.113.0 — Correcciones del QE más fiables y pistas legibles
FACT-55 se bloqueó: las pruebas del QE abrían la portada en vez de «Relaciones»; la primera corrección (Sonnet) lo arregló y la segunda lo volvió a romper. FACT-57 se cortó por tiempo y la pista «seguía en marcha» solo guardó el preámbulo de shell de Claude Code.
- **QEFIX-1 (decisión de la persona):** la primera corrección del QE, con Sonnet; la última (`MAX_TEST_FIXES`), con su modelo (Opus).
- **KEEP-1 (decisión de la persona):** al corregir, una prueba que ya pasaba no se puede cambiar ni quitar: se compara su función en los ficheros Python de caja negra (`harness.test_functions`) y, si cambió, la corrección se rechaza y el QE la repite tocando solo lo que falla.
- **TOP-2:** `running_lines` guarda el final de cada orden (`MAX_COMMAND_CHARS`), donde va la orden real.
- Se mantiene el paso al Arquitecto tras las correcciones del QE: puede disputar una prueba defectuosa y, sin él, la parte solo esperaría bloqueada.
- APRENDIZAJE.md: punto 149.
- Pruebas: `test_a_qe_fix_may_not_touch_a_test_that_already_passed`, `test_what_was_running_keeps_the_end_of_each_command` y la de correcciones del QE (modelos).

## 0.112.0 — Un ID citado con su texto sigue valiendo
FACT-56 se bloqueó porque el QE citó «SC-CRUCE-1-1-1: se lee la sección 'cruce' del documento…» y la estrategia se rechazó dos veces («no pertenece a AC-CRUCE-1-1»).
- **CITE-1:** `models.cited_ids` saca los IDs citados (AC-…, SC-…) aunque vengan con su texto. `SpecTrace` normaliza al leerse el criterio y los escenarios, así que todo lo que los usa (verificador de la estrategia, disputas, aceptación) ve solo IDs. Un escenario de otro criterio sigue sin valer.
- Sigue al arreglo del PO de 0.34.0 (que citaba el criterio con su texto): ahora es general, en el contrato.
- APRENDIZAJE.md: punto 148.
- Prueba: `test_a_cited_scenario_or_criterion_may_carry_its_text`.

## 0.111.0 — La mutación global tiene un margen del 1 %
Decisión de la persona. FACT-54 funcionaba y se bloqueó con la mutación global en 0,994 frente a 1,0: sobrevivían 8 mutantes sin importancia (`""`, `"Stryker was here!"`). FACT-43 se atascó por lo mismo.
- **MUT-1:** el trinquete de `mutation_score_global` tolera un 1 % por debajo de la mejor marca (`ratchet.MUTATION_TOLERANCE`). La referencia sigue siendo la mejor medida (el margen no se acumula) y lo nuevo sigue necesitando el 90 % (gate). La cobertura global sigue sin margen.
- Los trinquetes son de la fábrica: `refresh_managed_files` pone al día los de `qa/gates.json` del producto (se escribían al crearlo y no cambiaban nunca) y la prueba previa usa siempre los vigentes.
- APRENDIZAJE.md: punto 147.
- Pruebas: `test_global_mutation_may_drop_at_most_one_percent_of_its_best`, `test_the_product_always_gets_the_current_ratchets` y `test_preflight_uses_the_factory_ratchets_not_the_old_copy_in_the_product`.

## 0.110.0 — Un corte por tiempo dice de verdad qué seguía en marcha
FACT-54 se bloqueó porque el Arquitecto agotó dos veces sus 30 min arreglando cobertura y mutación, y no había forma de saber en qué se le iba el tiempo: `docker top … -o etime,args` falla siempre («Couldn't find PID field in ps output»). Las pistas de HANG-1, HANG-2 y CRASH-3 nunca se habían guardado.
- **TOP-1:** `runner.TOP_FIELDS = ("-o", "pid,etime,args")` y `running_lines` quita la cabecera y el PID. Comprobado contra Docker real.
- Las pruebas simulan `docker top` como Docker: sin la columna PID, falla (`_docker_top`). Así una simulación permisiva no vuelve a esconder el fallo (sigue al punto 115).
- APRENDIZAJE.md: punto 146.
- Pruebas: `test_timeout_stops_the_container_and_says_why`, `test_an_agent_that_stops_using_tools_is_cut_long_before_the_hour` y `test_a_crash_says_what_was_running_and_how_much_temporary_disk_was_left`, ahora con el Docker simulado estricto.

## 0.109.0 — Lo oculto para lectores de pantalla no cuenta como texto que se pisa
FACT-54, aceptada por el PO, se bloqueó: la comprobación visual contaba la lista de datos del gráfico para lectores de pantalla (oculta con `clip-path: inset(50%)`) como texto que pisaba «Fuente:». El Developer agotó dos veces sus 30 min y el Arquitecto le pidió quitarla de la accesibilidad.
- **SRONLY-1:** `visual_check.js` no mide lo oculto solo a la vista (patrón «sr-only»: `clip-path: inset(50%)`, `clip: rect(0 0 0 0)` o una caja de 1 px que recorta), ni como texto que se pisa ni como repetido. Lo que de verdad se pisa se sigue detectando.
- APRENDIZAJE.md: punto 145.
- Prueba: `test_text_hidden_for_screen_readers_does_not_count_as_overlapping` (con navegador Playwright si está instalado; si no, comprueba el script).

## 0.108.0 — Una fábrica más ligera
Decisión de la persona («hay que hacer esto más ligero»). FACT-43 costó 37 $ y dos días: el 45 % en que el QE corrigiera sus pruebas 10 veces con Opus, y cada arreglo de estilo repetía la verificación de caja negra.
- **LIGHT-1:** el QE escribe sus pruebas con su modelo, pero las **corrige con Sonnet** (`QE_FIX_MODEL`).
- **LIGHT-2:** **2 correcciones del QE por parte**, no por desbloqueo: `test_fixes` ya no se repone al reanudar (pasa a `RESUME_KEEPS`). Agotadas, se reanuda con el código (Arquitecto) y no con el QE.
- **LIGHT-3:** si la prueba previa solo falla en estilo, complejidad, duplicación, cobertura o mutación (`QUALITY_ONLY`) sobre una entrega que el QE ya aprobó, tras el arreglo **no se repite la caja negra**: se vuelve a la prueba previa y al PO. La CI lo comprueba todo al integrar.
- **LIGHT-4:** el vigilante desbloquea a los **10 minutos** (antes 30).
- APRENDIZAJE.md: punto 144.
- Pruebas: `test_a_style_only_fix_does_not_repeat_the_black_box_verification`, `test_a_failure_the_app_shows_is_verified_again`, `test_the_qe_fixes_its_tests_at_most_twice_per_part_even_after_unblocking`, `test_watchdog_unblocks_after_ten_minutes_at_most_twice_per_version` y la de correcciones del QE (modelos).

## 0.107.0 — El PO sabe que las capturas usan datos simulados
FACT-43, con el QE y la prueba previa en verde, se bloqueó porque el PO rechazó dos veces que «el IPC pasa de 100 a 266,7 en dos años». Esas cifras eran los datos inventados del doble del QE, con los que la fábrica hace las capturas; no la web publicada.
- **SHOTS-1:** el encargo del PO dice que las capturas usan los datos simulados de las pruebas: no se rechaza por cifras poco creíbles ni por cuántos periodos salen, se juzga el aspecto y el comportamiento (`workflow.SIMULATED_DATA`).
- `verify_acceptance(shots=…)`: citar una captura ya no cuenta como «evidencia que no existe», pero una captura sola no aprueba un criterio.
- APRENDIZAJE.md: punto 143.
- Prueba: `test_the_po_may_cite_screenshots_and_knows_their_figures_are_simulated` y la de capturas del flujo completo.

## 0.106.0 — La prueba previa dice exactamente qué arreglar
FACT-43 se bloqueó cuatro veces por tiempo con todo aprobado: al Arquitecto solo le llegaban las cifras de la prueba previa («4 avisos», «mutación 0,989, ref. 1,0», «cobertura de ramas 0,9976, ref. 1,0») y volvía a lanzar Stryker para saber qué fallaba. Agotaba los 30 minutos.
- **DETAIL-1:** `preflight.details` lee los informes que la prueba previa ya ha generado (ESLint JSON, registro de tsc, informe de mutación de Stryker y lcov). Cada gate que falla lleva su lista concreta: fichero, línea y qué falla (aviso, mutante que sobrevive o rama sin probar), hasta `MAX_DETAILS` por tipo.
- APRENDIZAJE.md: punto 142.
- Prueba: `test_preflight_says_exactly_what_to_fix_so_nobody_measures_again`.

## 0.105.0 — Una parte sin empezar que es demasiado grande se vuelve a trocear
Decisión de la persona: las partes FACT-44 a FACT-53 se trocearon con la regla vieja (de 5 a 7 criterios) y se vuelven a trocear con la nueva (4 como mucho, 0.104.0).
- **RESPLIT-1:** una parte troceada que nadie ha empezado (sin tiempo de trabajo, en «por hacer») y que tiene más de `rules.MAX_CRITERIA` criterios se vuelve a trocear.
  - El PO la reparte en partes nuevas bajo la misma historia. Los trozos sin dependencia interna heredan las dependencias de la vieja.
  - La vieja queda `sustituida`: no se construye y se cierra sola cuando terminan sus trozos. Quien dependía de ella sigue esperando hasta entonces, sin tocar su descripción.
  - Si el PO no consigue trocearla en dos intentos, la parte se construye tal cual (`troceo-intentado`).
- APRENDIZAJE.md: punto 141.
- Prueba: `test_an_unstarted_part_bigger_than_the_limit_is_split_again`.

## 0.104.0 — Ningún agente pasa de 30 minutos y las partes son más pequeñas
Decisión de la persona tras FACT-42: el Arquitecto pasó más de 60 minutos con una parte de 7 criterios. Ningún rol puede pasar de 30 minutos, y las tareas tienen que ser más pequeñas para que no haga falta.
- **TIME-1:**
  - `roles.MAX_CALL_S = 1800`: el tiempo máximo de cada llamada. Baja el Developer y el arnés del QE (antes 60 min) y el Arquitecto que programa (antes 40 min).
  - Un corte por tiempo (`AgentError.timed_out`) se repite una vez, no tres. EX-10 bloquea la parte al segundo corte («la tarea es demasiado grande»). Una caída sigue repitiéndose hasta tres veces (EX-06).
- **SMALL-1:** el PO trocea en partes de **4 criterios como mucho** (antes 8; mejor 2 o 3) y hasta **20 partes** (antes 12). El encargo del PO lo dice y la regla SLICE-5 lo comprueba.
- APRENDIZAJE.md: punto 140.
- Prueba: `test_no_agent_works_more_than_30_minutes_and_parts_are_small`, que recorre todos los roles.

## 0.103.0 — Las rebanadas no recortan la entrega
FACT-42 se bloqueó con 3 de 7 requisitos en verde. Su spec venía en cuatro rebanadas y el sobre decía `slice_id: SL-1`. El Developer entregó solo SL-1 («el enlace y el gráfico son de SL-2 y SL-3»). El Arquitecto y el QE de triaje culparon a las pruebas por verificar «criterios de otras rebanadas» y mandaron rehacerlas. El QE de estrategia sí sabía que la entrega se verifica entera; los demás roles no. Se gastaron dos intentos del Developer, una vuelta del QE y la toma del Arquitecto.
- **SCOPE-1:** la regla está en las reglas comunes (`_common.md`), que reciben todos los roles. Las rebanadas solo ordenan el trabajo: cada entrega se construye y se verifica con la spec entera. Nadie da por bueno un criterio, ni culpa a las pruebas, porque sea «de otra rebanada».
- APRENDIZAJE.md: punto 139.
- Prueba: `test_every_role_knows_slices_do_not_cut_the_delivery`, que recorre el encargo real de todos los roles.

## 0.102.0 — Una prueba puede cubrir varios escenarios del mismo criterio
Con la 0.101.0, FACT-40 volvió al QE para arreglar la prueba que no se ejecutaba. Al rehacer la estrategia, el QE citó «SC-RESP-1-1-1, SC-RESP-1-1-2, SC-RESP-1-1-3» en una prueba. La fábrica solo aceptaba un escenario por prueba, rechazó la estrategia dos veces («no pertenece a AC-RESP-1-1») y bloqueó la parte. Cubrir varios escenarios del mismo criterio con una prueba es legítimo.
- **TRACE-2:**
  - `SpecTrace.scenarios()` separa los escenarios citados.
  - `verify_strategy` acepta varios si todos son del criterio citado, y lo esperado tiene que salir literalmente de alguno de ellos.
  - `resolve_dispute` mira todos los escenarios citados.
- APRENDIZAJE.md: punto 138.
- Prueba: `test_one_test_may_cover_several_scenarios_of_the_same_criterion`, con varios escenarios válidos, uno ajeno y uno esperado que no sale de ninguno.

## 0.101.0 — Una prueba del QE que no se ejecuta vuelve al QE
FACT-40 pasó 9 de 9 pruebas, pero REQ-RESP-5 quedó sin verificar: su prueba TC-REGR-1 (`tests/_qe_hidden/regresion_suite.spec.ts`) no salió en los resultados, ni pasada ni fallada, porque la suite no recoge ese fichero. El segundo QE pidió escalar (MERGE-8), la parte volvió al Developer y se bloqueó al agotar sus intentos, con «Último fallo:» vacío. El Developer no ve esa prueba.
- **RUN-1:**
  - `_skipped_only` cuenta también las pruebas que la estrategia declara y que no salen en los resultados, cuando su requisito queda sin verificar y no falla nada más.
  - Esas pruebas van al QE con su fichero (`NOT_COLLECTED`).
  - El encargo del QE le dice que el ejecutor no recoge el fichero y que revise qué nombres y carpetas busca.
- APRENDIZAJE.md: punto 137.
- Prueba: `test_a_qe_test_that_never_ran_goes_back_to_the_qe_not_the_developer`.

## 0.100.0 — Una caída del agente dice qué pasaba
FACT-40 se cayó 4 veces seguidas en 7 minutos. El Developer, con Opus, terminaba con código 139, «sin mensaje del agente» y unos 500 MB de memoria. Después el Arquitecto terminó con 143. Antes de esto, las caídas 139 se achacaban a Fable (CRASH-1), pero ahora pasan también con Opus. No había ninguna pista de por dónde empezar.
- **CRASH-3:**
  - El vigilante apunta cada minuto qué corre en el contenedor (`docker top`) y cuánto disco temporal queda en /home/agent y /tmp. Si el contenedor se cae, el motivo lo incluye (`crash_clues`).
  - El contenedor arranca con `--init`, que recoge los procesos hijos; el cliente de Claude Code deja de ser el PID 1.
- APRENDIZAJE.md: punto 136.
- Prueba: `test_a_crash_says_what_was_running_and_how_much_temporary_disk_was_left`.

## 0.99.0 — La cola no reinicia la copia de una parte que trabaja
FACT-39 tenía 8 de 8 requisitos en verde y el visto bueno del PO, pero al abrir su PR GitHub dijo «No commits between dev and feature/FACT-39». Su commit nunca llegó a GitHub. Al reintentarse empezó desde el análisis y perdió todo el trabajo. La causa: al llenar el hueco que deja una parte terminada (PAR-2), la cola miraba si dev tenía la base común con `sync_clone`, sin número de copia. Eso hace checkout, reset --hard y clean -fdx en la copia 0, aunque otra parte estuviera trabajando en ella. Lo mismo explica que FACT-26 empezara de cero.
- **COPY-1:**
  - `has_base` pregunta a GitHub con `GitHubGateway.has_file("qa/stack.json", ref="dev")` y no toca ninguna copia local.
  - Solo la sesión de cada parte pone al día su copia, con su número.
- APRENDIZAJE.md: punto 135.
- Prueba: `test_nothing_in_the_queue_resets_a_copy_where_a_part_may_be_working` recorre el código de la cola y falla si llama a `sync_clone`.

## 0.98.0 — Si dev avanza durante la CI, se trae y se entrega otra vez
FACT-35 tenía el visto bueno del PO y la CI en verde, pero FACT-36 entró en dev mientras esperaba. Su rama quedó atrás y GitHub no la fusionó («GraphQL: 5 of 5 required status checks are expected»). La parte se bloqueó por un «error interno». Es una carrera que trajeron las dos partes a la vez (PAR-1/PAR-2).
- **PAR-3:**
  - Antes de fusionar, `GitHubPublisher.deliver` mira si la PR va atrás (`GitHubGateway.behind`, mergeStateStatus BEHIND).
  - También reconoce la negativa de GitHub por ese motivo (`BEHIND_MESSAGES`).
  - En los dos casos devuelve `behind`. La fábrica trae dev, vuelve a pasar la prueba previa y entrega otra vez, como mucho `MAX_DEV_MOVED` = 3 veces.
  - El contador nuevo `dev_moved` vuelve a cero al reanudar. Lo exigió la prueba general de LEARN-2.
- APRENDIZAJE.md: punto 134.
- Prueba: `test_another_part_entering_dev_during_the_ci_brings_dev_and_delivers_again`, con las dos formas: la PR va atrás o GitHub niega la fusión.

## 0.97.0 — Los datos vivos, en todos los que juzgan
Con la 0.96.0, el QE corrigió las pruebas de FACT-33 y la subtarea llegó al 85 %. Pero el PO no la aceptó: su criterio decía «+1,7 %» y la aceptación del PO no tenía la regla LIVE-1. La prueba de la 0.96.0 miraba una lista de cinco roles escrita a mano.
- **LIVE-1** pasa a la aceptación del PO, al QE de paso a producción, al Arquitecto que ayuda (marca `qe_tests_wrong`) y a los QE que comparan la spec con la fuente.
- La prueba ya no usa una lista: recorre todos los roles del PO y del QE que deciden si algo cumple, más los del Arquitecto que programan o ayudan. Solo deja fuera los que no juzgan cifras: troceado, tamaño, gates y arnés.
- APRENDIZAJE.md: punto 133.

## 0.96.0 — Una cifra de datos vivos no se fija
FACT-33 (titular y dato clave) se bloqueó con el código bien: la spec y la prueba exigían el dato clave «+1,7 %», que venía de la guía de diseño, y el INE ya daba +0,2 %. El verificador lo culpó al código y el Arquitecto gastó dos rondas sin poder arreglarlo.
- **LIVE-1:** la regla está en el PO, el QE que escribe pruebas, el verificador, el repaso de culpa y el Arquitecto que programa:
  - Una cifra de una fuente que se actualiza no se fija como valor exacto. Se describe por lo que es y se comprueba contra los datos que sirve la app.
  - Si solo falla eso, la culpa es de la prueba.
- `factory --help` se rompía por un «%» sin escapar en la ayuda de `progreso`. La construcción de la línea de órdenes pasa a `build_parser()`.
- APRENDIZAJE.md: punto 132.
- Pruebas:
  - `test_every_role_that_judges_a_figure_knows_live_data_change` recorre los cinco roles;
  - `test_every_command_help_renders` recorre la ayuda de cada orden.

## 0.95.0 — Menos Fable, menos intentos, bloqueos bien contados
Del 9 al 18-12, 1.391 llamadas costaron 271 $. Fable hizo el 5 % de las llamadas y se llevó el 51 % del coste. Casi todo fue el Arquitecto que programa: 52 llamadas, 127 $ y 144 M de tokens de caché releídos. La persona pide dejar Fable para casos excepcionales, bajar los intentos por vuelta y ahorrar más de un 10 % de tokens y coste. Además, el análisis contaba 45 de 85 bloqueos como «pruebas del QE», cuando fueron 5. La clave «QE» también atrapaba «el QE pide escalar», que significa que el código no pasa.
- **COST-1:**
  - El Arquitecto que programa usa Opus con esfuerzo medio en vez de Fable con esfuerzo alto, y tiene un tope de 40 min en vez de 60.
  - El Arquitecto que ayuda baja a esfuerzo medio.
  - La escalera de modelos del Developer termina en Opus (`MODEL_LADDER` sin Fable).
  - Fable solo queda para el segundo QE que desempata (`rules.FABLE`, `FABLE_EXCEPTIONS`).
  - Intentos por vuelta:
    - el Arquitecto, 1 en vez de 2;
    - las vueltas extra por progreso (FIX-8), 1 en vez de 2;
    - los rechazos visuales, 1 en vez de 2.
  - Las correcciones del QE no se recortan, porque recortarlas daría más bloqueos por pruebas.
- **BLOCK-1:** `block_cause` mira solo el motivo de la fábrica, con claves precisas, y añade estas causas: especificación incompleta, entrega mal declarada, rechazo del PO, CI, cupo de Claude y segunda opinión del QE. Lo que el Arquitecto añade al escalar solo cuenta si nada más encaja.
- APRENDIZAJE.md: puntos 130 y 131.
- Pruebas:
  - `test_fable_is_only_for_the_second_opinion` recorre todo el código y todos los roles;
  - `test_each_block_is_counted_by_its_real_cause` cubre cada forma de motivo que ha escrito la fábrica;
  - se ajustan las pruebas de la escalera de arreglos.

## 0.94.0 — Publicar no es una gate, tampoco al fusionar
FACT-25 pasó sus gates de paso a pro (54 min en verde), pero el merge de dev a main se negó con «GIT-3: CI no está en verde». La razón: un fallo pasajero de GitHub al publicar dev en Pages («Fetching artifact metadata failed»). La excepción tumbó dos vueltas seguidas de la fábrica, y FACT-30, recién pedida, no llegó a trocearse.
- **RELEASE-12:**
  - `GitHubGateway.ci_green` deja fuera la publicación en Pages, como ya hacía la espera de la CI (RELEASE-9, 0.42.x). Antes un juez la ignoraba y el otro no.
  - `WorkQueue.close_parents`: si el paso a producción de una historia lanza un error, esa historia se bloquea con el motivo y la cola sigue con lo demás. El cupo y el tiempo de vuelta siguen parando la vuelta, como antes.
- APRENDIZAJE.md: punto 129.
- Pruebas:
  - `test_every_ci_verdict_ignores_the_pages_publication` pasa el mismo rollup por los dos jueces de la CI;
  - `test_an_error_releasing_one_story_does_not_stop_the_queue`.
  
  Las dos fallan sin el arreglo.

## 0.93.0 — La guía de diseño viaja siempre adjunta
Al preparar la petición de diseño se vio que `factory pedir` copia en la descripción los documentos de menos de 20 000 caracteres. La guía de diseño (10 KB) no habría quedado adjunta, así que no se habría reconocido como guía ni habría llegado a las partes (DESIGN-1, 0.91.0).
- **DESIGN-2** (`intake.submit`): un documento cuyo nombre empieza por `guia-diseno` se adjunta siempre, sea cual sea su tamaño.
- APRENDIZAJE.md: punto 128.
- Prueba: `test_a_short_design_guide_still_travels_as_an_attachment` (falla sin el arreglo).

## 0.92.0 — La prueba previa empieza con cada entrega
En FACT-26, FACT-27 y FACT-28 la prueba previa a la PR (lint, mutación) se hacía después de que el PO aceptara. Al fallar (4 avisos de lint, mutación 0,66 frente al 0,9 exigido) se repetían el Developer, el QE y el PO: unos 9 minutos de prueba y una ronda entera por cada fallo.
- **PRE-2:** en cuanto el Developer entrega, la prueba previa arranca sobre ese commit exacto en un hilo aparte, a la vez que el QE verifica. Antes de llamar al PO, el orquestador mira su resultado. Si falla, vuelve al Developer por la misma escalera que la CI y el PO no gasta una ronda. Al entregar no se repite si el código no cambió desde la entrega que la pasó; solo cambia la evidencia de la fábrica.
- `preflight.run(..., sha=)` prueba un commit concreto aunque la rama siga avanzando.
- APRENDIZAJE.md: punto 127.
- Pruebas: `test_what_fails_the_pre_pr_check_goes_back_before_the_po_spends_a_round` (falla sin el arreglo) y `test_preflight_tests_the_exact_commit_even_if_the_branch_moved_on`, con git real.

## 0.91.0 — Habilidades de diseño para quien programa
El usuario pidió que el Developer use habilidades de diseño (catálogo open-design) y que una guía de diseño con paleta y referencias guíe la próxima historia.
- **DESIGN-1:** 8 habilidades de diseño revisadas, con commit fijo y licencia MIT o Apache-2.0, en `src/factory/agents/skills/`: frontend-design, design-tokens, color-system, dark-mode-design, data-visualization, critique-typography, critique-composition y animation-principles. Se montan de solo lectura en `~/.claude/skills` del Developer y del Arquitecto cuando programa (`runner.SKILLED_ROLES`), y su lista de herramientas incluye `Skill`. Descartadas las que ejecutan código de internet o instalan paquetes; el README dice por qué.
- **Guía de diseño de la petición:** un adjunto cuyo nombre empieza por `guia-diseno` llega tal cual al Developer, en la sección «Guía de diseño de la petición», y también a cada parte de la petición troceada. Antes las partes no veían los adjuntos de la petición madre.
- `ui_design.md`, sección 6: qué habilidad usar en cada caso. La guía manda sobre gustos y habilidades; la especificación y las pruebas mandan sobre todo.
- Comprobado con el Claude Code real del contenedor: lista las 8 habilidades.
- APRENDIZAJE.md: punto 126.
- Pruebas: `tests/test_design_skills.py` (cada habilidad bien formada, documentada con su licencia y sin órdenes de instalar o ejecutar nada de internet; montaje solo para quien programa), `test_each_part_gets_the_design_guide_of_its_request` y `test_the_developer_receives_the_design_guide_of_the_request`.

## 0.90.0 — El hueco libre no espera
En FACT-25, al terminar FACT-26 su hueco se quedó parado: FACT-28 y FACT-29 no dependían de nada, pero esperaron a que el Arquitecto acabara FACT-27.
- **PAR-2** (`WorkQueue._build_together`): las partes en paralelo ya no van por parejas cerradas. En cuanto una termina, su hueco coge la siguiente parte lista (troceada y con sus dependencias terminadas). También entra así una parte cuya dependencia acaba de terminar en la misma vuelta.
- APRENDIZAJE.md: punto 125.
- Pruebas: `test_a_free_slot_takes_the_next_ready_part_without_waiting_for_the_other` (falla sin el arreglo) y `test_ready_parts_are_built_at_the_same_time_each_in_its_own_copy`, ajustada: la parte dependiente entra cuando termina su dependencia.

## 0.89.0 — La comprobación visual se ejecuta de verdad
En la nube, FACT-26 se verificó con la 0.85.0 y el PO no recibió ni capturas ni medidas, sin ningún aviso.
- **Causa:** el fichero de la comprobación se llamaba `zz_factory_visual.py` y pytest solo recoge `test_*.py`, así que nunca se ejecutó. La prueba de la 0.85.0 solo miraba que el fichero estuviera en la suite.
- **Arreglo:** ahora se llama `test_zz_factory_visual.py`. Probado con la imagen real del QE contra la web publicada: encuentra la fuente repetida y los años pegados y hace las dos capturas.
- **VISUAL-2:** si la comprobación no deja resultado, se avisa y se apunta en vez de callar. Si la app no sirve una página, deja un resultado vacío.
- APRENDIZAJE.md: punto 124.
- Pruebas: `test_pytest_really_collects_the_check` (pasa la recogida de pytest de verdad; falla sin el arreglo) y `test_a_check_that_left_no_result_is_reported`.

## 0.88.0 — Dos partes a la vez
En FACT-16, FACT-19 (12,8 h) y FACT-22 (15,7 h) no dependían una de otra y se hicieron seguidas.
- **PAR-1** (`WorkQueue._partners`, `_build_together`): si hay otra parte ya troceada y con sus dependencias terminadas, la cola construye las dos a la vez (`FACTORY_PARALLEL`, 2 por defecto). Cada una trabaja en su propia copia del producto (`ProductStore.clone_dir(name, slot)`), con su propia sesión y sus propios agentes.
- Las pruebas con la app arrancada van de una en una (`HARNESS_TURN`): el compose del producto publica el puerto 8080 y dos a la vez chocarían. Son minutos frente a horas de agentes.
- El registro y los puntos de reanudación esperan al otro en vez de fallar si escriben a la vez (`timeout=60`).
- Si el cupo de Claude o el tiempo de la vuelta se acaban en una parte, se espera a que la otra guarde lo suyo y se para igual que con una sola. Sin la base común del producto en dev no hay paralelo.
- APRENDIZAJE.md: punto 123.
- Pruebas: `test_ready_parts_are_built_at_the_same_time_each_in_its_own_copy` (falla sin el arreglo), `test_when_the_quota_runs_out_in_one_part_the_other_still_finishes`, `test_without_common_base_nothing_goes_in_parallel` y `test_each_parallel_slot_has_its_own_copy_of_the_product`.

## 0.87.0 — De quién es el fallo, antes de gastar una hora
En FACT-16 el Arquitecto gastó 381 min y el 70 % de los tokens tomando el código, casi siempre cuando el fallo era de las pruebas del QE.
- **TRIAGE-1** (`Factory._triage`, rol `qe_triage`, `BlameOutput`): agotado el Developer y antes de que el Arquitecto tome el código, un repaso corto y barato (Sonnet, esfuerzo bajo, 15 min como mucho) mira los fallos, las pruebas del QE y el código, y dice de quién es la culpa. Si es de las pruebas o del entorno, vuelven al QE con los fallos y el motivo; si es del código o no está claro, sigue el Arquitecto. Si el repaso falla, se sigue como antes.
- APRENDIZAJE.md: punto 122.
- Pruebas: `test_before_the_architect_a_quick_look_sends_test_faults_to_the_qe` (falla sin el arreglo) y `test_when_the_code_is_at_fault_the_architect_still_takes_over`.

## 0.86.0 — Vigilante de cuelgues y caídas
En FACT-16 el agente pasó tres veces una hora sin responder y se esperó la hora entera; y el cliente se cayó con código 139 sin dejar pistas.
- **HANG-2** (`DockerClaudeRunner`): cada vez que el agente usa una herramienta deja un latido en su contenedor (ganchos antes y después de cada herramienta). Un vigilante lo mira cada minuto y, si pasan 15 min sin ninguna herramienta, corta al agente y dice qué seguía en marcha. Antes se esperaban 60 min.
- **CRASH-2**: el vigilante apunta también la memoria que usa el contenedor; si el cliente se cae, el motivo dice con cuánta memoria se cayó y queda en el registro de la vuelta, para encontrar la causa de las caídas 139.
- APRENDIZAJE.md: punto 121.
- Pruebas: `test_every_tool_use_leaves_a_heartbeat_and_the_guard_stays`, `test_an_agent_that_stops_using_tools_is_cut_long_before_the_hour` y `test_a_crash_says_how_much_memory_the_agent_was_using` (fallan sin el arreglo).

## 0.85.0 — La fábrica mira la página
FACT-16 pasó todas las pruebas y en la web la fuente salía dos veces y los años del eje se pisaban en el móvil: nadie miraba la página.
- **VISUAL-1** (`quality/visual.py`, `visual_check.js`): mientras la app está arrancada para las pruebas de caja negra, la fábrica añade su propia prueba (no del QE) que hace capturas a 375 y 1280 px y comprueba que nada se sale por la derecha, que ningún texto largo se repite y que ningún texto se pisa ni se pega con otro (también las etiquetas de los gráficos). Se probó contra la web real de FACT-16 y encuentra los dos fallos, sin falsos avisos en escritorio.
- Lo que se ve mal vuelve al Developer, sin gastar rondas del Arquitecto. Nunca bloquea la historia: tras 2 vueltas se entrega y se avisa.
- El PO recibe las capturas en su carpeta de trabajo y las mira al aceptar.
- APRENDIZAJE.md: punto 120.
- Pruebas: `test_what_looks_wrong_goes_back_to_the_developer_and_the_po_sees_the_screenshots`, `test_what_looks_wrong_never_blocks_the_story`, `test_the_harness_adds_the_check_and_keeps_the_screenshots` (fallan sin el arreglo) y `test_each_kind_of_visual_problem_is_reported_in_plain_words`.

## 0.84.0 — Pruebas que no se rompen y análisis automático
En FACT-16, 6 de los 8 bloqueos fueron pruebas del QE que buscaban por clase CSS, posición o estructura: el Arquitecto gastó el 70 % de los tokens sobre código correcto.
- **LOCATE-1** (`verifiers/locators.py`, `Factory._locator_problems`): las pruebas de caja negra solo localizan por papel accesible, texto visible o marcas `data-testid` declaradas en `developer_view.test_hooks` (`TestHook`). Si no, la estrategia se rechaza con el motivo; hay un tercer intento cuando solo falla eso. Al corregir pruebas no se pueden pedir marcas nuevas.
- El Developer recibe las marcas en «Qué tests escribes tú» y debe ponerlas (regla 8 de `developer.md`); el QE tiene la regla 5 en `qe_strategy.md`.
- **LEARN-3** (`cli.py`): `factory analisis FACT-…` saca coste, minutos y tokens por agente y bloqueos por causa; `delivery_figures` guarda `bloqueos_por_causa`.
- APRENDIZAJE.md: puntos 118 y 119 y análisis de FACT-16.
- Pruebas: `test_every_fragile_way_to_locate_is_rejected`, `test_role_text_and_declared_marks_are_accepted`, `test_qe_tests_that_locate_by_internal_details_are_sent_back` (falla sin el arreglo), `test_the_generation_analysis_is_computed_not_written_by_hand`.

## 0.83.0 — Reanudar con quien puede arreglarlo
FACT-23 se reanudó con la 0.82.0 y volvió al Arquitecto (1 h cada vez), aunque los fallos eran de las pruebas del QE.
- **RESUME-4** (`Factory._resume_in_development` y `_qe_findings`): si los hallazgos del último informe del verificador son todos de causa `QE_CAUSES` y alguno es «test», la parte se reanuda en `strategy`, en modo corrección y con esos hallazgos, no con el Arquitecto.
- APRENDIZAJE.md: punto 117.
- Prueba: `test_blocked_on_qe_test_faults_resumes_with_the_qe` (falla sin el arreglo).

## 0.82.0 — Los fallos ajenos al código van al QE, y el QE sabe qué falló
FACT-23 tenía 6/6 requisitos en verde y acabó bloqueada. El verificador culpaba a las pruebas del QE, pero la parte iba al Developer, y el QE corregía sin ver los hallazgos.
- **FIX-3** (`rules.remediation_step`): pasa al QE si las causas son «test», solas o con «environment» (`QE_CAUSES`). Si alguna es del código, se arregla primero el código.
- **FIX-12** (`Factory.remediate` y `strategy`): al corregir sus pruebas, el QE recibe los hallazgos del verificador (`test_findings`: prueba, causa, entrada, qué se esperaba y qué pasó), con la advertencia de no usar git en `/work`.
- APRENDIZAJE.md: punto 116.
- Pruebas (fallan sin el arreglo): `test_failures_outside_the_code_never_go_to_the_developer` (LEARN-2, todas las combinaciones) y `test_the_qe_is_told_what_failed_in_its_tests`.

## 0.81.0 — Relanzar la comprobación sin permiso de Actions
FACT-24 (aceptada por el PO) se bloqueó por un error interno: el relanzamiento de la 0.74.0 (`gh run rerun`) pide un permiso que el token de la fábrica no tiene.
- **CI-RETRY-2** (`GitHubGateway.rerun_failed(pr, failed)`): si `gh run rerun` falla, se cierra y se reabre la PR, y la CI vuelve a lanzarse (evento `reopened`).
- APRENDIZAJE.md: punto 115.
- Prueba: `test_without_permission_to_rerun_the_pr_is_reopened` (falla sin el arreglo).

## 0.80.0 — Si el agente se cae con un modelo, se repite con otro
FACT-23 se bloqueó porque el contenedor del agente terminó con 139 sin dejar mensaje. Ya había pasado en FACT-19 y FACT-22, siempre con Fable.
- **CRASH-1** (`DockerClaudeRunner.run`): si el contenedor termina con 139 y el modelo tiene alternativa (`CRASH_FALLBACK`: Fable → Opus), se repite la llamada con esa alternativa en una sesión nueva. `AgentResult.model` registra el modelo que respondió.
- APRENDIZAJE.md: punto 114.
- Prueba: `test_a_crashing_client_is_retried_with_the_next_model` (falla sin el arreglo).

## 0.79.0 — Si el Arquitecto culpa a las pruebas del QE, van al QE
En FACT-22, FACT-23 y FACT-24 el Arquitecto vio que el fallo estaba en las pruebas del QE, pero HELP-2 solo lo anotaba y el Developer seguía gastando intentos.
- **HELP-4:**
  - `ArchitectHelpOutput.qe_tests_wrong` y el prompt `architect_help.md`.
  - Si el Arquitecto lo marca, `implement` no llama al Developer: pasa a `strategy` en modo corrección (`fixing_tests`) con el texto del Arquitecto (`qe_blamed`) en el prompt del QE.
  - Tope: `MAX_TEST_FIXES`.
- APRENDIZAJE.md: punto 113.
- Prueba: `test_when_the_architect_blames_the_qe_tests_they_go_back_to_the_qe` (falla sin el cambio).

## 0.78.0 — El vigilante reintenta a los 30 minutos
FACT-16 llevaba 25 h, la mayoría en esperas. Cada bloqueo dejaba la parte quieta 2 h antes de que el vigilante la reintentara.
- **UNBLOCK-2** (`queue.STUCK_S`): de 2 h a 30 min, con el mismo tope de 2 desbloqueos por versión (`MAX_AUTO_UNBLOCKS`). Decisión de la persona.
  - El despertador (WAKE-1) usa la misma hora, así que también vuelve a mirar a los 30 min.
- `cloud.decrypt`: con una clave equivocada, openssl acepta el relleno 1 de cada 256 veces y no daba error (prueba intermitente en la CI). Ahora se exige además la cabecera gzip del estado.
- APRENDIZAJE.md: punto 112.
- Prueba: `test_watchdog_unblocks_after_half_an_hour_at_most_twice_per_version` (falla sin el cambio).

## 0.77.0 — Un aprendizaje que se repite se vuelve automático
El punto 110 repetía el 96 (un contador que no volvía a cero al reanudar). Además, el desarrollador de FACT-24 estuvo una hora colgado sin dejar ninguna pista.
- **LEARN-2 (regla, en CLAUDE.md y README):** si un fallo es un caso más de un aprendizaje ya apuntado, se convierte en una comprobación general (una prueba que recorre todos los casos), y el apunte enlaza el anterior.
  - Primera aplicación: `RESUME_RESETS` y `RESUME_KEEPS` en workflow.py.
  - La prueba `test_every_counter_is_reset_on_resume_or_kept_on_purpose` exige que todo contador de `SliceState` esté en una de las dos.
  - Ya encontró dos olvidados: `sync_attempts` y `strategy_attempts`.
- **HANG-1** (`DockerClaudeRunner`): al cortar por tiempo, antes de parar el contenedor se lee `docker top`, y el aviso dice qué procesos seguían en marcha.
- APRENDIZAJE.md: punto 111.

## 0.76.0 — Cada tipo de fallo de un agente lleva su cuenta
FACT-24 se bloqueó por «salida no válida repetida» (EX-09) con una sola salida sin formato. El fallo anterior era un corte por tiempo (infraestructura), pero los dos sumaban en el mismo contador.
- **COUNT-1** (`Factory._agent_failure`):
  - Los fallos de infraestructura cuentan en `infra_failures` y alimentan EX-06/EX-07.
  - Las salidas no válidas cuentan en `invalid_outputs` y alimentan EX-08/EX-09.
- RESUME-1 pone a cero los dos contadores al reanudar con una versión nueva. Antes, el contador heredado bloqueaba la parte al primer tropiezo (patrón del punto 96).
- APRENDIZAJE.md: punto 110.
- Pruebas (fallan sin el arreglo): `test_a_timeout_and_one_bad_output_are_not_a_repeated_bad_output` y `test_a_new_version_also_clears_the_agent_failure_counters`.

## 0.75.0 — Una batería del QE que no llega a ejecutarse vuelve al QE
FACT-22 se bloqueó: la app arrancaba, pero la batería de caja negra del QE no dejaba informe («los tests no llegaron a ejecutarse»). Todo volvía al Developer, que no ve esas pruebas.
- **SUITE-1:**
  - `Factory._suite_not_run` se activa cuando no hay fallos y todos los errores son «los tests no llegaron a ejecutarse». Entonces la causa es la prueba: la corrige el QE (`fix_test`, tope `MAX_TEST_FIXES` y después FIX-11).
  - El prompt del QE incluye la salida de pytest y las causas típicas: sintaxis, importaciones, dependencias que faltan en el kit, conftest, pruebas sin tiempo límite.
  - Si la app no arranca, no aplica: eso sí es del código.
- El arnés de caja negra ejecuta pytest con `PYTHONUNBUFFERED=1`, para que `pytest.log` tenga contenido aunque el contenedor muera.
- APRENDIZAJE.md: punto 109.
- Prueba: `test_a_qe_suite_that_did_not_run_is_the_qe_s_problem` (falla sin el arreglo).

## 0.74.0 — Si una herramienta no pudo medir, se vuelve a medir
FACT-20 tenía el visto bueno del QE y del PO, pero la CI dio «vulnerabilities_high_critical sin evidencia»: opengrep no dejó informe (código 7) porque no pudo bajar sus reglas. Ya había pasado en FACT-17. La parte volvía al Arquitecto, que no podía arreglar nada.
- **CI-RETRY-1** (`GitHubPublisher.deliver`):
  - Si todas las gates en rojo son métricas de herramienta (`TOOL_METRICS`: vulnerabilidades, secretos, SBOM, licencias) «sin evidencia», relanza una vez los trabajos en rojo (`GitHubGateway.rerun_failed`, `gh run rerun --failed`).
  - Antes de volver a esperar, comprueba que la CI ha arrancado (`_restarted`).
  - Si persiste, sigue el camino de siempre.
- APRENDIZAJE.md: punto 108.
- Prueba: `test_github_publisher_reruns_once_when_a_tool_could_not_measure` (falla sin el arreglo).

## 0.73.0 — La vuelta no se corta a mitad de una llamada
GitHub corta la vuelta a los 330 min (`timeout-minutes` del paso de la cola). Si el corte llegaba a mitad de una llamada larga a un agente, el item volvía a empezar por el análisis (14-12, 13:08).
- **TIME-1:**
  - `DeadlineRunner` no empieza una llamada si `ahora + timeout_s` pasa del límite y lanza `TimeBudgetReached`, una subclase de `UsageLimitReached`: se trata como la pausa por cupo, con la rama y el estado guardados.
  - En GitHub (`GITHUB_ACTIONS`), `factory cola` fija el límite en el minuto 320 de la vuelta (`HARD_STOP_MIN`, `FACTORY_DEADLINE`).
  - Al pararse, deja una pausa de 1 min para que el despertador lance la siguiente vuelta.
  - Jira: «Se acaba el tiempo de esta vuelta: lo hecho queda guardado y sigo en la siguiente». Evento `time_budget`.
- No cambia ningún flujo de GitHub.
- APRENDIZAJE.md: punto 107 (cierra un arreglo pendiente de la generación 1).
- Prueba: `tests/test_time_budget.py`.

## 0.72.0 — Lo que no se puede medir en dev se aplaza al paso a pro (decisión de la persona)
FACT-19 se volvió a bloquear: el QE corrigió 2 veces su prueba «≤ 1,10 × la versión anterior» y seguía omitida, porque en dev no tiene la versión anterior para medirla.
- **SKIP-2** (`Factory._deferred_to_release`, en `gate`):
  - Se activa cuando la prueba sigue omitida tras `MAX_TEST_FIXES` correcciones del QE, contadas por los eventos `skipped_tests` (valen tras reanudar), nada falla, el verificador está conforme y los canarios se detectan.
  - Se integra con el evento `deferred_to_release`.
- **PO:** no juzga en dev los criterios aplazados (`verify_acceptance(..., deferred=)`) y se le dice que los comprobará la release.
- **Release:**
  - `Registry.events_of_kind` reúne lo aplazado desde que empezó la historia;
  - los hechos de `qe_release` incluyen `pendiente_de_comprobar_en_pro`;
  - el prompt de `qe_release` es `FAIL` si una gate lo contradice y riesgo bajo si ninguna lo mide.
- APRENDIZAJE.md: punto 106.
- Prueba: `test_a_test_still_skipped_after_the_qe_fixes_is_judged_at_release` (falla sin el arreglo).

## 0.71.0 — Una prueba del QE omitida vuelve al QE
FACT-19, el gráfico de FACT-16, se bloqueó con 8 de 9 requisitos en verde:
- una prueba de aceptación del QE se omitía y dejaba el requisito sin verificar;
- la remediación la mandaba al Developer, que no ve las pruebas del QE;
- tras 2 intentos suyos y 2 del Arquitecto, se bloqueó.
- **SKIP-1** (`Factory._skipped_only`, `remediate`):
  - Se activa si ningún requisito falla, alguno queda sin verificar y las únicas pruebas que no pasan están omitidas, sin fallos ni errores.
  - La causa pasa a ser la prueba: la corrige el QE (`fix_test`), con el tope de `MAX_TEST_FIXES` y después el Arquitecto (FIX-11).
  - El QE recibe las pruebas omitidas con su motivo y la instrucción de hacerlas ejecutables en esa fase. Si miden algo propio de producción, comprueba lo que sí se puede medir ahí.
  - Evento `skipped_tests`.
- APRENDIZAJE.md: punto 105.
- Prueba: `test_a_skipped_qe_test_goes_back_to_the_qe_not_the_developer` (falla sin el arreglo).

## 0.70.0 — Autoaprendizaje: la fábrica mide dónde gasta (petición de la persona)
La fábrica debe aprender de su propio uso: bloqueos, tiempo y tokens. Hasta ahora no guardaba los tokens ni el coste de cada agente.
- **LEARN-1:**
  - `AgentResult.usage` devuelve tokens de entrada, de caché y de salida, segundos y coste.
  - Cada evento `agent_call` lo guarda en `usage` (orquestador, release y triaje).
  - `delivery_figures`, la entrega de cada historia, muestra `tokens_por_agente`, `minutos_por_agente` y `coste_usd`.
- **README:** sección «Autoaprendizaje»:
  - qué se vigila: bloqueos, tiempo, tokens y calidad visible;
  - cómo se convierte en mejora: sin bajar calidad, estabilidad ni escalabilidad;
  - el alcance crece de forma acumulativa, con versión, prueba y apunte.
- **CLAUDE.md:** regla obligatoria de autoaprendizaje.
- **APRENDIZAJE.md:**
  - las cifras de cierre incluyen tokens y coste por agente;
  - tipos nuevos `mejora / rendimiento` y `mejora / coste`;
  - punto 104.
- Pruebas: `tests/test_learning.py`.

## 0.69.0 — El Developer sabe de diseño UX/UI (petición de la persona)
FACT-1 llegó a producción funcional y accesible, pero con el aspecto por defecto del navegador: unos 900 caracteres de CSS, sin tipografía, color ni maquetación.
- **UI-1:** `prompts/ui_design.md` con los conocimientos de un diseñador UX/UI sénior de frontend:
  - tokens de diseño (color con contraste AA, escala tipográfica con `clamp()`, espaciado 4/8);
  - maquetación con jerarquía, primero para móvil;
  - gráficos y tablas editoriales (etiquetas directas, anotaciones, cifras tabulares);
  - enlaces, foco, movimiento, modo oscuro y acabado;
  - una lista de revisión final con capturas a 375, 768 y 1280 px.
- `Role.extra_prompts`: el Developer y el Arquitecto que toma el código (`architect_fix`) lo llevan en su sistema.
- APRENDIZAJE.md: punto 103 y patrón «funcional pero feo» en el análisis de la generación 1. Pendiente: revisión visual con capturas y criterios estéticos comprobables.
- Prueba: el Developer y el Arquitecto llevan los conocimientos de diseño; el QE verificador, no.

## 0.68.1 — Análisis de la generación 1
FACT-1 (ine-explorer) en producción el 14-12. APRENDIZAJE.md: análisis de la generación (cifras, patrones, arreglos pendientes y mejoras).

## 0.68.0 — Rendimiento a la medida del producto (decisión de la persona)
Las pruebas de rendimiento del paso a producción (F6 en main) duraban lo mismo para cualquier producto: en ine-explorer, una web pequeña sin API propia, más de 1 h 30 min de las ~1 h 45 min de la CI de la release, con 1 h solo de resistencia.
- **SIZE-1** (`Releaser.size`, antes de la documentación y la PR dev → main):
  - Si el producto no tiene `qa/size.json`, el Arquitecto (`architect_size`) y el QE (`qe_size`) estiman cada uno su tamaño, S, M, L o XL, con el motivo. Si no coinciden, el orquestador toma el mayor (`sizes.bigger`).
  - Si algún `qa/phases/*/F6.sh` no lee `QA_SOAK_DURATION`, el QE del harness lo adapta (2 intentos; si no lo consigue, se bloquea con SIZE-1).
  - Va a dev en `feature/<historia>-size`, con la CI en verde; se hace una sola vez.
- **Tabla de la fábrica** `qa/sizes.json` (fichero gestionado):

  | Tamaño | Carga | Estrés | Picos | Resistencia | Ventana del p95 | Calentamiento |
  |---|---|---|---|---|---|---|
  | S | 2m | 2m | 2m | 15m | 150 s | 120 s |
  | M | 5m | 5m | 5m | 30m | 300 s | 300 s |
  | L (por defecto) | 5m | 10m | 10m | 1h | 600 s | 300 s |
  | XL | 10m | 15m | 15m | 2h | 1200 s | 300 s |

  `qa/run-phases.sh` exporta `QA_SIZE`, `QA_LOAD_DURATION`, `QA_STRESS_DURATION`, `QA_SPIKE_DURATION`, `QA_SOAK_DURATION`, `QA_SOAK_WINDOW_S` y `QA_SOAK_WARMUP_S`.
- `qe_harness.md`: F6 lee las duraciones de esas variables, nunca fijas. Los umbrales no cambian con el tamaño.
- `Releaser._to_dev`: lo común de llevar a dev la documentación y el tamaño.
- Tablero: «Arquitecto (tamaño del producto)» y «QE (tamaño del producto)».
- Pruebas: `tests/test_sizes.py` (gana el mayor; `run-phases.sh` exporta las duraciones de S y, sin tamaño, las de L; la release fija el tamaño, adapta F6 y lo lleva a dev una sola vez).
- APRENDIZAJE.md: punto 102.

## 0.67.0 — Los arreglos de rendimiento del paso a producción los juzga la CI de producción
Visto en FACT-1: el paso a producción falló solo por `soak_memory_growth_ratio` (0,207 > 0,1). El arreglo FACT-1-fix1 se verifica en dev, donde la prueba de resistencia no corre. El QE daba REQ-REL-1 = NOT_VERIFIED y ESCALATE (MERGE-2 → al código) en cada vuelta: 2 intentos del Developer y 2 del Arquitecto en más de 3 h, uno de ellos agotando su hora. Al final, la vuelta de la fábrica llegó a su límite de 330 min.
- **REL-3** (`Factory._verified_at_release`): si el item es `<historia>-fixN` y su `release_failed` tiene solo métricas de `PERF_METRICS`, la puerta de merge lo deja pasar. Requisitos: verificador sin violaciones, trampas detectadas, ningún requisito VERIFIED_FAILED y ningún test en rojo o con error. Lo juzga la CI de la release, que se repite entera.
- Pruebas: el arreglo de la memoria se entrega aunque el QE pida escalar; un arreglo por mutación (visible en dev) sigue bloqueándose.
- APRENDIZAJE.md: punto 101.

## 0.66.0 — La documentación ya no tumba el paso a producción
Visto en FACT-1: al terminar sus 8 subtareas empezó el paso a producción, y DOCS-1 (0.59.0) se cayó con `git checkout -- EADME.md`. `Releaser.document` sacaba los ficheros tocados fuera de README y docs/ leyendo `git status --porcelain` con `[3:]`, pero el ayudante `git` hace `strip()` de la salida. Con ello se perdía el espacio inicial de « M README.md» y, con él, la primera letra. Los ficheros nuevos («??») tampoco se pueden deshacer con checkout.
- `document()` usa `git diff --name-only HEAD` (se restauran con `checkout HEAD --`) y `git ls-files --others --exclude-standard` (se borran).
- Prueba: el README ya existía y el Developer toca `package.json` y deja un borrador. Solo entra la documentación. Sin el arreglo, la prueba reproduce «EADME.md».
- APRENDIZAJE.md: punto 100.

## 0.65.0 — El suelo tampoco exige rendimiento en preproducción
Visto en FACT-11: la CI de su PR salía en rojo con `suelo:load_p95_ms`, `perf_regression_ratio`, `stress_error_rate`, `spike_p95_ms`, `soak_degradation_ratio` y `soak_memory_growth_ratio` («falta»). `--perf-at-release` (0.56.0) quitaba esas gates y trinquetes en dev, pero no sus entradas del suelo (`plan["floor"]`), y `below_floor` las daba por ausentes. Ni el Developer ni el Arquitecto podían arreglarlo desde el código.
- `standalone_evaluator`: con `--perf-at-release` en dev también se filtran las entradas de `floor` de `PERF_METRICS`. En main siguen exigiéndose.
- El evaluador del producto se renueva en cada entrega (GATE-4).
- Prueba: el plan de `test_speedups` lleva suelo de rendimiento; sin el arreglo, falla.
- APRENDIZAJE.md: punto 99.

## 0.64.0 — Un bloqueo de la CI no tira lo aceptado
Visto en FACT-11: QE y PO ya la habían aceptado, pero la CI de su PR no arrancó por conflictos con dev (resuelto en la 0.63.0). El «timeout» contaba como problema del producto y el bloqueo salía sin `resume_at`, así que se borraba el punto de reanudación y la subtarea volvía a empezar por el análisis.
- **RESUME-4:** en `_after_ci_failure`, un bloqueo por problema del producto o por `blocked` guarda `resume_at="implement"` y `best` (la entrega, con 0 fallos y una nota de la CI). La siguiente versión sigue en desarrollo desde ahí (RESUME-1).
- Prueba: `test_product_problem_in_ci_escalates` comprueba que se guarda la entrega.
- APRENDIZAJE.md: punto 98.

## 0.63.0 — Integrar preproducción antes de entregar
Visto en FACT-11: tras ser aceptada, su PR chocaba con dev en `src/render.ts`, `src/server.ts` y sus tests, porque FACT-14 y FACT-15 entraron mientras tanto. GitHub no lanza la CI en una PR con conflictos, así que `_wait` esperaba una hora para acabar en «timeout». Eso se trataba como fallo del producto: bloqueo sin reanudación, y la subtarea empezaba de cero.
- **SYNC-1:** `GitWorkspace.integrate("origin/dev")` en el nodo `merge`, antes de entregar.
  - Si dev ya está en la rama, o se fusiona sola, se entrega.
  - Si hay conflictos, el Arquitecto (`architect_fix`) resuelve los marcadores conservando los dos lados, se confirma la fusión y vuelve a `verify` (QE, reglas y PO sobre el resultado).
  - `MAX_SYNC_ATTEMPTS = 2`; quedan marcadores → se aborta la fusión y se bloquea con SYNC-1.
- Prueba e2e: dev avanzó con otro item que tocó el mismo fichero → conflicto → el Arquitecto lo resuelve → segunda verificación → se entrega con lo de los dos.
- APRENDIZAJE.md: punto 97.

## 0.62.0 — Una versión nueva da cupo nuevo también al QE
Visto en FACT-11: se reanudó con la 0.61.0 (que da al QE `app.env.json`), pero el estado guardado traía `app_tests_requests` agotado. El rechazo del PO por falta de pruebas en la app no volvió al QE (ACCEPT-5), sino al código.
- **RESUME-3:** `_resume_in_development` pone a cero `app_tests_requests` (ACCEPT-5) y `test_fixes` (FIX-11), igual que los intentos del Developer (RESUME-1).
- Prueba: bloqueada con ACCEPT-5 agotado → la versión nueva reanuda → el PO rechaza por falta de pruebas en la app → va al QE → se entrega. Sin el arreglo, se bloquea con «FIX-7: el PO no acepta».
- APRENDIZAJE.md: punto 96.

## 0.61.0 — El QE configura la app bajo prueba
Visto en FACT-11: tras ACCEPT-5 y FIX-10, el PO seguía rechazando AC-CACHE-2-1, 2-2 y 3-1, porque sus pruebas seguían siendo `native` (`en_la_app: false`). Para ver «pasada 1 hora» en la app desplegada hace falta arrancarla con una caducidad corta, y el arnés de caja negra no dejaba al QE configurar la app.
- **APP-ENV-1:** `app.env.json` en la suite blackbox, con las variables de entorno de la app bajo prueba (p. ej. `{"CACHE_TTL_SECONDS": "3"}`). `doubles_override` las añade al servicio `app`; las direcciones de los dobles las pone la fábrica y el QE no las puede cambiar.
- **Prompts:** `qe_strategy.md` (los criterios de tiempo o estado interno se prueban en blackbox, a escala, con `app.env.json`; solo `native` no cuenta para el PO) y el aviso de ACCEPT-5.
- Prueba: el QE fija la caducidad, y no puede pisar la dirección del doble.
- APRENDIZAJE.md: punto 95.

## 0.60.0 — Límite a las correcciones de pruebas del QE
Visto en FACT-11: el verificador culpaba al test (FIX-3) y el QE rehacía sus pruebas una y otra vez, unos 35 min cada vuelta. FIX-3 no tenía límite, aunque estaba apuntado como riesgo desde FACT-15.
- **FIX-11:** el QE puede corregir sus pruebas `MAX_TEST_FIXES = 2` veces (`test_fixes` en el estado). A la tercera, decide el Arquitecto, que toma el código con los fallos (ARCH-1). Si no le quedan intentos, se bloquea con FIX-11 y la siguiente versión lo retoma con el Arquitecto.
- Prueba e2e: tres fallos atribuidos al test → 2 correcciones del QE → el Arquitecto → se entrega. Sin el arreglo, el QE sigue corrigiendo.
- APRENDIZAJE.md: punto 94.

## 0.59.0 — El Developer documenta el producto al pasar a producción
Decisión de la persona: el Developer crea el README y la documentación necesaria (qué hace la aplicación, cómo arrancarla, etc.) en el paso de pre a pro.
- **DOCS-1:**
  - **Rol nuevo `developer_docs`** (prompt `developer_docs.md`). Solo escribe `README.md` y `docs/`, y solo con lo que sale del repositorio.
  - **Cuándo:** en `Releaser.release`, antes de abrir la PR dev → main, `document()` crea `feature/<historia>-docs`.
  - **README:** secciones Qué hace, Cómo arrancarla, Configuración, Dependencias externas, Pruebas, Estructura del código y Publicación.
  - **Además:** `docs/arquitectura.md` y `docs/operacion.md`.
  - **Comprobación del orquestador (`docs_problems`):** que estén las secciones y los ficheros, y que existan los `npm run …` citados. 2 intentos.
  - **Integración:** la rama pasa la CI de entrada en pre, con la evidencia de negocio del código ya verificado, y se fusiona en dev.
  - **Una vez por historia:** el evento `docs_merged` evita repetirla en los reintentos. Si no queda completa, el paso a producción se para (DOCS-1).
- **Pruebas:** comprobación de secciones y comandos, flujo completo con un repositorio git real y parada por documentación incompleta.
- **Tablero:** etiqueta «Developer (documentación)».
- APRENDIZAJE.md: punto 93.

## 0.58.0 — Volver a la mejor entrega solo con las mismas pruebas
Visto en FACT-11, tras ACCEPT-5:
- la «mejor» entrega guardada (0 fallos) se había medido con las pruebas anteriores;
- con las pruebas nuevas del QE, el código tenía 5 fallos (la app no arranca con `npm start` en una copia limpia: no compila antes);
- FIX-9 vio «empeora» (5 > 0), devolvió el código a la mejor y dio al Arquitecto los fallos viejos del PO;
- el Arquitecto no cambió nada en 3 intentos y la historia se bloqueó.

Cambios:
- **FIX-10:** cada «mejor» guarda la huella de las pruebas ocultas con las que se midió (`_tests_hash`). Si al remediar la huella no coincide, se descarta (evento `best_discarded`) y la referencia pasa a ser la entrega actual con sus fallos actuales.
- Prueba e2e: el QE rehace las pruebas → más fallos que la mejor anterior → no hay FIX-9 y el Developer recibe el fallo nuevo. Sin el arreglo, la prueba falla.
- APRENDIZAJE.md: punto 92.

## 0.57.0 — Si al PO le falta prueba en la app, la añade el QE
Visto en FACT-11: el PO rechazó AC-CACHE-2-1, 2-2 y 3-1 porque sus pruebas pasaban, pero ninguna se ejecutaba contra la app desplegada (`en_la_app: false`). El rechazo iba al Developer y luego al Arquitecto, que no pueden arreglarlo con código, y la historia se bloqueaba.
- **ACCEPT-5:** si todos los criterios rechazados por el PO carecen de prueba en la app, el orquestador vuelve a la estrategia del QE (`fixing_tests`) con la lista (`app_tests_needed`). El QE añade pruebas de caja negra; si el comportamiento depende del tiempo, prepara una configuración que lo haga observable, y si la app no la admite, la prueba falla y la añade el Developer. Después se vuelve a verificar y a pasar por el PO. Máximo 2 veces (`APP_TESTS_REQUESTS`).
- Prueba e2e: la primera estrategia sin pruebas en la app → el PO rechaza → el QE añade caja negra → se entrega, con un solo intento del Developer.
- APRENDIZAJE.md: punto 91.

## 0.56.0 — Vueltas más cortas, a partir de las cifras de la generación
Medido en FACT-9 a FACT-14 (28 h activas):
- el Developer se llevó el 46 % (49 intentos de ~16 min);
- 17 de 29 CI salieron en rojo, con ~27 min por ciclo;
- F6 (rendimiento) ocupaba 17,5 de los 22 min de cada entrada en pre;
- el Arquitecto resolvió en 28 min lo que el Developer no había resuelto en 476.

Cambios:
- **Arquitecto antes:** `max_attempts` del Developer pasa de 3 a 2 antes de que el Arquitecto tome el código (ARCH-1).
- **PRE-1, prueba previa a la PR** (`control_plane/preflight.py`):
  - en una copia limpia de la rama, F1 y F2 (estático, licencias, tests, cobertura y mutación, lo que más tumbaba la CI);
  - sus gates y trinquetes se evalúan con el mismo evaluador que la CI;
  - en rojo, vuelve al Developer sin abrir PR; si no se puede hacer, decide la CI.
  - Probado contra ine-explorer real: 2 min 19 s, en verde, y detecta un umbral no alcanzado.
- **REL-2, rendimiento al pasar la historia completa a pro:**
  - `run-phases.sh` salta F6 en dev con `QA_PERF_AT_RELEASE=1`;
  - `evaluate_gates.py --perf-at-release` no exige en dev las gates ni los trinquetes de rendimiento;
  - en main se exige todo. La entrada en pre pasa de ~22 a ~5 min.
- **Pages:** límite de 20 min (llegó a tardar 152).
- APRENDIZAJE.md: punto 90.

## 0.55.0 — El Arquitecto entra también si el que no acepta es el PO o la CI
Visto en FACT-11: se bloqueó con «FIX-7: el PO no acepta» sin que el Arquitecto tomara el código. ARCH-1 solo se aplicaba cuando los intentos se agotaban por las pruebas del QE (y tras EX-03).
- **ARCH-1 en la escalera común (`_ladder`):** cualquier FIX-7 (QE, CI o PO) pasa el código al Arquitecto mientras le queden intentos, y solo después se bloquea.
- **Reanudar:** una tarea bloqueada por FIX-7 la retoma el Arquitecto.
- Prueba: el PO rechaza con un único intento del Developer → entra el Arquitecto y se entrega.
- APRENDIZAJE.md: punto 89.

## 0.54.0 — La web publicada se genera con la app viva
Visto al terminar FACT-10: la web de ine-explorer en GitHub Pages solo mostraba el título. La app monta la página en el servidor consultando el MCP del INE, y Pages publicaba el esqueleto estático. Las pruebas pasaban porque arrancan el servidor en un contenedor; nadie miraba la web publicada. Decisión de la persona: «páginas generadas».
- **PUB-1, `qa/generate-pages.py`:** nuevo fichero de la fábrica en el producto (MANAGED).
  - Arranca cada dependencia real con la receta `run` de su contrato (`command`, `env`, `port`, `path`) y la app (`publish.json` `serve`, o `npm start`).
  - Descarga `pages` (por defecto `/`) y sus recursos con rutas relativas.
  - **Falla** si la página queda igual al esqueleto o le falta algo de `must_contain`.
- **`pages.yml`:**
  - genera las páginas tras construir;
  - instala uv para arrancar dependencias;
  - se regenera cada día (cron 06:17 UTC) desde `dev`.
- **Contrato del MCP del INE:** receta `run` (`uvx --from git+https://github.com/es-ine/mcp@36cba9cd… ine-mcp`, `MCP_TRANSPORT=http`, puerto 8000, `/mcp`). Probado en local: genera la página con datos reales (IPC a octubre de 2026, salarios al 2T 2026).
- APRENDIZAJE.md: punto 88.

## 0.53.0 — El despertador
Aprobado por la persona. Completa WAKE-1 de la 0.50.0: el cron de GitHub apenas se ejecuta, y con todo bloqueado o el cupo en pausa la fábrica se quedaba parada horas.
- **`fabrica.yml`:** sin trabajo para otra vuelta, el paso «¿Cuándo volver a mirar?» calcula la espera con `factory cola --despertar` y lanza `despertador.yml`.
- **`despertador.yml` (nuevo):** espera esos segundos, como mucho 5 h 40 min, y lanza `fabrica.yml`.
  - Tiene su propio grupo de concurrencia, con `cancel-in-progress`: un despertador nuevo sustituye al anterior.
  - No ocupa el grupo `fabrica`, así que una versión nueva arranca enseguida.
- APRENDIZAJE.md: el punto 85 queda completo.

## 0.52.0 — La historia completa pasa a producción una sola vez
Decisión de la persona: las pruebas de rendimiento tardan mucho si se repiten con cada subtarea. Con FACT-1 en 8 partes eran 8 horas solo de resistencia; se pasan una vez, al subir la historia completa a producción.
- **REL-1:** una parte de una historia troceada (etiqueta `parte-de-…`) termina al fusionarse en pre (dev). No pasa las pruebas largas y queda al 100 % y Finalizada.
- **`WorkQueue.release_parent`:** cuando todas las partes están en pre, el orquestador ejecuta `run_with_release` para la historia madre una sola vez. Eso incluye las gates de producción, la resistencia y el QE de release. Si falla, abre los arreglos, bloquea la madre y no la repite en cada vuelta.
- **Sin cambios** para las historias que no se trocean.
- APRENDIZAJE.md: punto 87.

## 0.51.0 — El Arquitecto entra también ante entregas mal declaradas
FACT-10 se bloqueó al 30 % tras tres entregas del Developer rechazadas antes de verificarse (EX-03). Se estaba reescribiendo el cliente del MCP inventado. Los rechazos fueron dos:
- marcó como «nuevos» dos ficheros que ya existían;
- borró una prueba de integración del cliente antiguo sin declararlo.

Cambios:
- **El tipo `add`/`modify` lo sabe git:** equivocarlo ya no es una afirmación falsa. Lo siguen siendo un fichero sin declarar, uno inexistente, un borrado mal declarado y los tests borrados sin decirlo.
- **ARCH-1 se amplía:** al agotar las entregas mal declaradas, el Arquitecto toma el código en la misma vuelta antes de bloquear.
- APRENDIZAJE.md: punto 86.

## 0.50.0 — Ni el cupo ni un fallo ajeno tiran lo hecho
Visto en FACT-10 durante la noche: la cuenta de Claude agotó su cupo de 5 horas en pleno desarrollo. Tres fallos encadenados:
- **El aviso nuevo, «You've hit your 5-hour limit», no se reconocía.** Se trataba como un fallo del agente (EX-07) y bloqueaba la historia en vez de pausar. `_LIMIT` ahora acepta cualquier «hit your … limit».
- **RESUME-2: el bloqueo por un fallo ajeno en desarrollo borraba el avance guardado.** No marcaba `resume_at`, y la vuelta siguiente empezaba de cero por el PO. Ahora, con mejor entrega, se marca `resume_at=implement` y se retoma desde ahí; si el Arquitecto ya tenía el código, sigue él.
- **WAKE-1: nadie volvía a mirar.** El cron de GitHub apenas se ejecuta (3 veces en 2 días) y con todo bloqueado no se lanzaba otra vuelta. `WorkQueue.next_wake()` y `factory cola --despertar` dan cuándo volver a mirar: al renovarse el cupo o cuando la primera historia bloqueada cumple sus 2 h y el vigilante aún puede desbloquearla.
- **Pendiente:** el despertador en `fabrica.yml` espera la aprobación de la persona.
- APRENDIZAJE.md: punto 85.

## 0.49.0 — El verificador ve el código de las pruebas
FACT-10 se bloqueó dos veces: tres intentos del Developer y cuatro del Arquitecto, todos rechazados en el refresco (REQ-SRC-5).
- **Causa, reproducida en local con la prueba y el doble del QE:** el test pulsa cualquier botón o enlace cuyo texto contenga «refresc», y el nombre de tabla que el propio test inventa, «Tabla B… (refrescada)», lo contiene. Al refrescar, el test sale de la app hacia ine.es y nunca ve la tabla nueva.
- **El producto lo hacía bien.** El verificador avisó varias veces de que no podía leer los tests, y sin ellos no podía clasificar el fallo como `test`.
- **VER-1:** si algún test falla, el encargo del verificador incluye el código de los tests ocultos y de sus dobles (`GitWorkspace.hidden_sources`, hasta 60 000 caracteres). `qe_verifier.md` le pide revisar el test antes de culpar al código: selectores que atrapan sus propios datos, tiempos, estado entre tests, el doble y la spec.
- Un fallo de test lleva a FIX-3: lo corrige el QE.
- APRENDIZAJE.md: punto 84.

## 0.48.0 — El Arquitecto enseña al Developer
Decisión de la persona: que el Arquitecto enseñe al Developer cómo se resuelven estos problemas, para el futuro.
- **ARCH-2:** el rol `architect_fix` devuelve `ArchitectFixOutput`, el resultado del Developer más `lesson`. La lección explica, en general, cómo reconocer el problema, su causa y cómo se resuelve y comprueba.
- La lección se apunta en `qa/lecciones-developer.md` del producto solo si la entrega se fusiona, en el mismo commit que la evidencia.
- `developer_lessons()` la añade al encargo del Developer y al del Arquitecto que le ayuda en todas las historias siguientes; si hay muchas, se envían las últimas (8000 caracteres).
- Prompts `architect_fix.md` y `developer.md` actualizados; `control-plane/human-gateway.md` también.
- APRENDIZAJE.md: punto 83.

## 0.47.0 — El Arquitecto toma el código antes de bloquear
Decisión de la persona: FACT-10 llevaba muchas horas bloqueada tras agotar al Developer (4 de 5 requisitos). Que entre el Arquitecto a desbloquearla y que el orquestador lo supervise de inmediato.
- **ARCH-1:** agotados los intentos del Developer (FIX-7), el Arquitecto programa él mismo en la misma vuelta, hasta 2 intentos.
  - Usa el rol nuevo `architect_fix`: `claude-fable-5-2`, esfuerzo alto, mismas herramientas y rutas que el Developer, prompt `architect_fix.md`.
  - Firma los commits como «Factory Architect».
  - El orquestador lo supervisa con sus reglas de siempre: verificación, volver a la mejor entrega, merge.
  - Solo si tampoco lo resuelve se bloquea.
- **Reanudación:** una historia bloqueada por agotar al Developer se reanuda directamente con el Arquitecto, sin otros tres intentos del Developer.
- **Configuración y tablero:** `SliceConfig.architect_attempts` (2). En el tablero aparece como «Arquitecto (toma el código)». `control-plane/human-gateway.md` actualizado.
- APRENDIZAJE.md: punto 82.

## 0.46.1 — El contrato no reinicia los intentos al volver atrás
La 0.46.0 rehacía las pruebas del QE cada vez que copiaba el contrato a la rama. Al volver a la mejor entrega (FIX-9), esa entrega era anterior al contrato: se copiaba otra vez, el QE rehacía sus pruebas y los intentos del Developer volvían a cero. FACT-10 podía no acabar nunca.
- `contracts_hash`: el estado guarda con qué contratos hizo el QE sus pruebas. Solo se rehacen si el contrato es nuevo para el QE.
- Al volver a una entrega anterior, el contrato se vuelve a poner en la rama sin rehacer nada.
- El reinicio con una versión nueva conserva la huella.
- Sin contratos, la huella está vacía y no cambia nada.
- APRENDIZAJE.md: punto 81.

## 0.46.0 — Contrato real grabado de las dependencias
FACT-10 volvió a bloquearse. El Developer probaba contra un simulador del MCP del INE inventado por él y el QE contra otro inventado por el QE. Cada arreglo dejaba la página sin datos en las pruebas del QE. La causa estaba más atrás: el ticket enlazaba el MCP oficial (`https://github.com/es-ine/mcp`) con un enlace-tarjeta de Jira y la fábrica lo perdía al leerlo. El producto se construyó contra una herramienta, `ine_datos`, que el servicio real no tiene.
- **Lectura de Jira:** `adf_text` conserva la URL de los enlaces (`link`) y de las tarjetas (`inlineCard`, `blockCard`, `embedCard`).
- **Grabador:**
  - `factory.integrations.mcp_record` abre una sesión MCP (Streamable HTTP) y guarda `tools/list` y una serie de llamadas con sus respuestas literales.
  - Nuevo comando `factory dependencia <url> --llamadas --fuente --arranque --salida`.
- **Contrato en la fábrica:** el contrato se guarda en `productos/<producto>/dependencies/`, porque el producto solo acepta cambios hechos por la fábrica.
  - El orquestador lo copia a `qa/dependencies/` de la rama de cada historia, antes de que el QE escriba sus pruebas (`_sync_contracts`).
  - Si llega con una historia ya a medias, el QE rehace sus pruebas y su doble con él antes del siguiente intento del Developer.
  - Lo reciben:
    - el QE, en `contratos_reales_grabados`;
    - el Developer y el Arquitecto, en «Dependencias: contrato real grabado».
- **Agentes:** `developer.md`, `qe_strategy.md` y `architect_help.md` cambian. El cliente, el simulador y el doble deben reproducir el contrato y no inventarse el servicio.
- **ine-explorer:** grabado el MCP oficial (commit 36cba9cd), con el recorrido de los 5 pasos para el IPC (tabla 76125) y los salarios (ETCL, tabla 6030).
- APRENDIZAJE.md: punto 80.

## 0.45.2 — Una entrega deshecha se explica, para no repetirla
FACT-10 gastó cuatro rondas con la misma entrega. La entrega rompía la página entera y FIX-9 la deshizo, como debía. Después, el Arquitecto recibía las notas de esa entrega descartada y veía que el código no las tenía. Diagnosticaba «tus cambios no se integraron» y mandaba aplicarla de nuevo, con lo que la historia acabó bloqueada.
- Al deshacer (FIX-9), el estado guarda `discarded`: cuántos requisitos dejaba en rojo frente a la mejor, los fallos que provocó y lo que dijo el Developer.
- El Arquitecto recibe `DISCARDED_NOTE`: «la última entrega se deshizo porque empeoraba. El código es la mejor entrega; no la repitas». El Developer recibe la misma nota. Se olvida tras la siguiente entrega.
- APRENDIZAJE.md: punto 79.

## 0.45.1 — El kit del QE confía en webs públicas con la cadena incompleta
FACT-10 se bloqueó, entre otras cosas, por REQ-SRC-2: «el enlace a la tabla del INE responde 200». El kit de los tests ocultos (Python) fallaba con `CERTIFICATE_VERIFY_FAILED`. Causa: www.ine.es no envía el certificado intermedio de la FNMT. Los navegadores lo completan y Python no. El fallo era del entorno, pero contaba como intento del Developer.
- `docker/qe-kit.Dockerfile`: añade al almacén del sistema y al de certifi los intermedios públicos de Mozilla (CCADB), como hace Firefox (`docker/ca-intermediates.py`). La construcción falla si la descarga llega incompleta. `SSL_CERT_FILE` y `REQUESTS_CA_BUNDLE` apuntan al almacén del sistema.
- APRENDIZAJE.md: punto 78.

## 0.45.0 — La prueba de resistencia mide tendencia y memoria
En la resistencia de FACT-8 y FACT-9 salieron degradaciones del 75 % y el 54 % con un p95 de 7–11 ms. Con solo dos puntos, el principio y el final, no se puede distinguir el ruido de una fuga lenta. Decisión de la persona: medir la tendencia y la memoria a lo largo de la hora.
- **Preset `k6 v2 (resistencia)`, revisión 2:**
  - p95 por ventanas de 10 minutos (al menos 6) y memoria residente del proceso de la app cada minuto.
  - Una recta por mínimos cuadrados para cada serie.
  - `soak_degradation_ratio` sale de la recta y no de los extremos.
  - Métrica nueva: `soak_memory_growth_ratio`.
  - Las series se guardan en `reports/soak-series.json`.
- **Suelo:** gate `soak_memory_growth_ratio ≤ 0,10` en el paso a producción.
- **Harness al día:**
  - `Tool.revision`. El producto guarda en `qa/phases/preset-revisions.json` con qué versión de cada herramienta se escribieron sus scripts.
  - Si alguna herramienta es más nueva, el item siguiente empieza con el QE rehaciendo solo esa parte (`_harness_refresh`).
  - `raise_plan_to_floor` sube el `qa/gates.json` del producto al suelo vigente. Solo añade, nunca relaja.
- `control-plane/quality-gates.md` actualizado.
- APRENDIZAJE.md: punto 77.

## 0.44.0 — Si el segundo QE pide escalar, vuelve al Developer
FACT-10 se bloqueó esperando a una persona con «QE1=PASS QE2=ESCALATE reglas=FAIL» (MERGE-7). El primer QE pedir escalar ya no para la historia (MERGE-2), pero el segundo sí: era incoherente con la premisa de que la persona es el último recurso.
- **MERGE-8:** si el segundo QE responde ESCALATE, la historia vuelve al Developer con los motivos de las reglas. A la persona solo llega el desacuerdo real entre dos QE y las reglas.
- `control-plane/human-gateway.md` actualizado.
- APRENDIZAJE.md: punto 76.

## 0.43.1 — El QE de release conoce el ruido de medida
Con la CI de la release de FACT-9 en verde, el QE de release la rechazó por `soak_degradation_ratio = 0,54` con un p95 de 7 ms. La regla vigente (GATE-3) lo declara ruido de medida, pero al QE no se le daban las reglas. El arreglo resultante (FACT-9-fix4) habría ido a los agentes, que no tienen nada que cambiar.
- Hechos del QE de release: `umbrales_y_reglas` (`release_rules`) con la regla del ruido y, por cada medida relativa de latencia, si está dentro del ruido.
- `qe_release.md`: lo que las reglas declaran ruido no es motivo de FAIL, ni tampoco el número de intentos del item, que analiza el Delivery Manager.
- **RELEASE-14:** si el paso a producción lo paró el QE con la CI en verde, el arreglo no va a los agentes. Se espera a la CI del commit actual y se repite el paso a producción con las reglas vigentes. `release_failed` guarda ahora su `detail`.
- APRENDIZAJE.md: punto 75.

## 0.43.0 — main no exige «al día» y los arreglos obsoletos se cierran
Había dos PR del producto que no se podían fusionar:
- **«Release FACT-9» (dev→main) quedaba «BEHIND».** La protección de main exigía que dev estuviera al día con main, pero cada merge de release deja en main un commit que dev no tiene. Desde la segunda release la PR queda bloqueada; la de FACT-8 hubo que fusionarla a mano.
- **«FACT-8-fix2» seguía abierta con conflictos** aunque FACT-8 ya estaba en producción.

Cambios:
- `protect_branches`: «al día con la base» solo en dev. main sigue exigiendo PR y todos los checks en verde, y solo recibe de dev, así que «al día» ahí no aporta nada.
- `Releaser._tidy` → `GitHubGateway.close_stale_fixes`: al pasar una historia a producción, se cierran sus PR de arreglo aún abiertas.
- APRENDIZAJE.md: punto 74.

## 0.42.9 — El choque de medidas llega al orquestador
Con 0.42.8, el arreglo de FACT-9 volvió a los agentes. El evaluador sale con «Métrica X con valores distintos en varios ficheros» sin la marca `##[error]`, y `log_errors` no recogía esa línea. El fallo quedó como «gates de paso a pro (main)», sin su porqué, y RELEASE-10 no podía ver que era de la fábrica.
- `GitHubGateway.log_errors` recoge también esa línea del evaluador.
- `factory_fix`: si los fallos guardados solo traen el nombre del check en rojo, vuelve a leer la CI de la release, igual que cuando faltan las medidas (RELEASE-12).
- APRENDIZAJE.md: punto 73.

## 0.42.8 — Lo que mide una fase manda sobre la evidencia de respaldo
El paso a producción de FACT-9 se paró con «Métrica perf_regression_ratio con valores distintos en varios ficheros». La evidencia de la fábrica llevaba el 0 de respaldo (GATE-2, cuando aún no había referencia de rendimiento), y F6 ya lo medía de verdad. Es el mismo choque de FACT-8-fix1 (0.41.1), ahora en la evidencia de la historia.
- `qa/run-phases.sh`: de `metrics/factory-evidence.json` se quita todo lo que ya midieron las fases. La medida real manda.
- `factory_caused`: ese choque es un fallo de la fábrica (RELEASE-10). El orquestador lleva el script al día sin pasar el arreglo a los agentes.
- APRENDIZAJE.md: punto 72.

## 0.42.7 — La completitud no vuelve a 0 al reintentar y se ve el paso a producción
Al reintentar una historia con una versión nueva, el tablero la ponía al 0 % aunque se retoma donde iba. Y durante las pruebas completas del paso a producción (más de 1 h) seguía sin moverse.
- `Board.recall`: si la vuelta no sabe aún la completitud de una historia, la lee del campo Agente de Jira. Solo un análisis nuevo del PO la pone de nuevo al principio.
- Mientras corren las pruebas del paso a producción, la historia pasa a «Release» (95 %).
- APRENDIZAJE.md: punto 71.

## 0.42.6 — La CI solo ha acabado si su lista de checks es estable
Nada más subir el arreglo de FACT-9, GitHub mostraba solo los trabajos rápidos de la CI (gitflow, stack, plan), ya en verde. La puerta de calidad dependía de ellos y aún no existía. La fábrica lo tomó por CI verde e intentó fusionar, y la regla GIT-3 lo frenó: error interno y bloqueo.
- **GIT-4:** `GitHubPublisher._wait` y `Releaser._wait` dan la CI por acabada solo si los checks son del commit subido (`pr_head`) y la lista es la misma en dos lecturas seguidas.
- APRENDIZAJE.md: punto 70.

## 0.42.5 — Las herramientas que instalan las fases en local no son entrega
En FACT-9 el Arquitecto mandó al Developer ejecutar las fases (`qa/phases/typescript/F1–F3.sh`) antes de entregar. Esos scripts instalan sus herramientas en `.qa-tools/` (eslint, jscpd, depcruise, cyclonedx). La verificación lo tomó como ficheros y dependencias sin declarar y fuera de su tarea, y las tres entregas se rechazaron.
- `.qa-tools` pasa a la lista de restos de las fases (`SCRATCH`). Se borra antes de verificar la entrega.
- La plantilla del producto ignora `.qa-tools/` en `.gitignore`.
- APRENDIZAJE.md: punto 69.

## 0.42.4 — Si dev ya está en main, la release está hecha
La PR de release de FACT-8 (dev→main, con su CI en verde) se fusionó fuera de la fábrica. La fábrica intentó abrir otra y GitHub respondió «No commits between main and dev»: error interno y bloqueo.
- **RELEASE-13:** si `origin/dev` ya está contenida en `origin/main`, no hay nada que subir. Se pone la etiqueta `release-<item>`, se registra `released` y sigue la entrega.
- APRENDIZAJE.md: punto 68.

## 0.42.3 — El arreglo hecho levanta la parada de línea
Con 0.42.2, el orquestador vio la CI de la release de FACT-8 en verde y dio el arreglo 2 por hecho. Pero la parada de línea que ese arreglo debía cerrar siguió abierta, y la release se bloqueó con «1 incidentes abiertos».
- `Releaser._close_freeze(fix)` se usa en los dos caminos del arreglo de la fábrica (RELEASE-10 y RELEASE-12).
- Antes de la release, si la parada de línea es de un arreglo que ya está en dev, se levanta.
- APRENDIZAJE.md: punto 67.

## 0.42.2 — Antes de arreglar, esperar a la CI de la release que aún corre
El último fallo de release de FACT-8 venía de leer checks antiguos (antes de RELEASE-11). La CI buena, ya con el suelo de ruido, seguía corriendo y el arreglo de la fábrica no tenía medidas, así que el arreglo 2 fue a los agentes.
- **RELEASE-12:** cuando el fallo no guarda medidas, `factory_fix` espera a la CI de la release del commit actual de dev. Si acaba en verde, no hay nada que arreglar: el arreglo se da por hecho y se repite el paso a producción. Si no, decide con las medidas y fallos de esa CI.
- APRENDIZAJE.md: punto 66.

## 0.42.1 — Las líneas del registro de la CI no cuentan como fallos propios
El bloqueo de FACT-8 con 0.41.1 traía, junto al fallo de la resistencia (ruido), la línea «CI: [F6] no hay referencia de rendimiento». RELEASE-10 la contaba como un fallo del producto, así que el arreglo habría vuelto a ir al Developer.
- `factory_caused`: si hay gates en rojo, se juzgan solo las gates (y Pages). Las líneas «CI: …» del registro las explican. Solo cuentan cuando no hay ninguna gate, por ejemplo cuando la construcción falla.
- APRENDIZAJE.md: punto 65.

## 0.42.0 — La release solo mira los checks del commit que sube
El arreglo de la fábrica (`FACT-8-fix1`, RELEASE-10) entró en dev con la CI en verde. Pero la release se repitió en el mismo segundo y leyó los checks rojos del commit ANTERIOR, porque GitHub aún no había movido la PR. Así abrió `FACT-8-fix2`, y como en ese momento no había medidas, ese arreglo fue al Developer.
- **RELEASE-11:** `Releaser._wait(pr, head)` solo acepta checks cuando la PR ya apunta al commit de dev que se sube (`GitHubGateway.pr_head`). Lo mismo al esperar la PR del arreglo de la fábrica.
- El evento `release_failed` guarda las medidas de esa CI, también de las fases en rojo. RELEASE-10 decide con ellas, no con la CI que haya en ese momento.
- APRENDIZAJE.md: punto 64.

## 0.41.1 — El arreglo de la fábrica solo copia lo que mide la fábrica
El primer arreglo con RELEASE-10 (`FACT-8-fix1`) se paró en la CI de dev: «Métrica perf_regression_ratio con valores distintos en varios ficheros». La evidencia copiada de FACT-8 traía el 0 de la primera entrega (GATE-2), y F6 ya lo medía porque dev tiene app.
- Al copiar la evidencia, solo se llevan las métricas de negocio e integridad (según `qa/gates.json`); lo técnico lo vuelven a medir las fases.
- APRENDIZAJE.md: punto 63.

## 0.41.0 — Lo que rompió la fábrica en una release lo arregla la fábrica
Con 0.40.1 FACT-8 se bloqueó en el arreglo `FACT-8-fix1`. Las causas del fallo de la release (ruido de medida en la resistencia y la publicación en Pages) se habían convertido en requisitos para el Developer, que no puede tocar `.github/` ni medir el ruido, y gastó sus 3 intentos sin poder hacer nada. Los arreglos de verdad (GATE-3, GATE-4, RELEASE-9) ya estaban en la fábrica, pero no llegaban a dev sin una entrega.
- **RELEASE-10:** antes de dar un arreglo de release al Developer, el orquestador comprueba si TODO lo que la paró es de la fábrica y ya no cuenta con las reglas vigentes: la publicación en Pages, o un empeoramiento de latencia dentro del ruido (con las medidas de esa CI). Si es así, lleva él a dev, en `feature/<historia>-fixN`, los ficheros vigentes de la fábrica y la evidencia de la historia. Lo hace por PR con la CI en verde, sin agentes, y repite la release. Si algo falla, el arreglo sigue el camino normal.
- APRENDIZAJE.md: punto 62.

## 0.40.1 — Un fichero que no está en UTF-8 no para la fábrica
FACT-8 se bloqueó con «error interno de la fábrica: UnicodeDecodeError». La entrega del Developer en el arreglo del paso a producción traía un fichero con bytes que no son UTF-8, y al leer `git diff` para comprobar lo declarado, Python se paraba.
- Toda salida de programas externos (git, gh, el agente, pdftotext, el arnés) se lee con `errors="replace"`: un byte raro se sustituye y no rompe nada.
- APRENDIZAJE.md: punto 61.

## 0.40.0 — Los arreglos del paso a producción se ven en su historia
Mientras la fábrica trabajaba en `FACT-8-fix1`, el tablero no se movía: FACT-8 seguía en «Por hacer» al 0 %, porque el arreglo no tiene ticket propio en Jira.
- Un arreglo `<historia>-fixN` mueve su historia en el tablero, con el agente «… · arreglo N del paso a producción». La completitud se queda en el 90 % (ya pasó dev, el PO y la CI) hasta el despliegue.
- APRENDIZAJE.md: punto 60.

## 0.39.0 — La publicación en Pages no es una gate del paso a producción
Con 0.37.0 el bloqueo de FACT-8 traía un segundo motivo: «CI: Get Pages site failed». El flujo `pages` corre en cada push a dev y falla mientras Pages no está activado. Pero Pages lo activa la Entrega, que va después del paso a producción, y ese paso contaba el flujo como un check en rojo: un círculo que no podía cerrarse.
- **RELEASE-9:** el paso a producción no espera ni cuenta el flujo de publicación en Pages (workflow `pages`, job `publicar`). Lo sigue haciendo la Entrega: activa Pages y relanza la publicación.
- APRENDIZAJE.md: punto 59.

## 0.38.0 — El ruido de medida no para un paso a producción
Con 0.37.0 FACT-8 entró en dev. En las pruebas exhaustivas del paso a producción, 38 de 39 gates salieron en verde. La única en rojo fue `soak_degradation_ratio` = 0,76 frente a un máximo de 0,10: la web responde en unos 11 ms, y pasar de unos 6 a unos 11 ms entre el principio y el final de la prueba de resistencia da un 76 % «relativo». Eso abría un arreglo de rendimiento que el Developer no puede hacer.
- **GATE-3:** los empeoramientos relativos de latencia (`soak_degradation_ratio`, `perf_regression_ratio` y el trinquete de `load_p95_ms`) solo cuentan si la latencia empeorada pasa de 50 ms de p95. Por debajo de eso es ruido del ejecutor, y se marca «dentro del ruido de medida». Lo aplican igual el evaluador de la fábrica y el del producto.
- **GATE-4:** los ficheros de la fábrica en el producto (`qa/evaluate_gates.py`, `qa/run-phases.sh` y los flujos) viajan con cada entrega en su versión vigente. Antes solo se escribían al arrancar el producto, así que un arreglo del evaluador no llegaba nunca.
- **RELEASE-8:** una versión nueva de la fábrica da un cupo nuevo de arreglos de release (como RESUME-1) y sigue en el arreglo en curso. Antes, una historia bloqueada por agotar los arreglos se rendía de entrada con la versión siguiente.
- APRENDIZAJE.md: punto 58.

## 0.37.0 — La fábrica aporta las medidas que el Developer no puede dar
Con 0.35.0 FACT-8 pasó la verificación del QE y la aceptación del PO, pero la CI la paró tres veces (FIX-7) por dos gates «sin evidencia» que el Developer no podía cerrar desde sus ficheros, y que él mismo explicó:
- `ui_smoke_failures` es de negocio, y el arnés del QE descarta lo que miden los scripts para ella («la aporta la fábrica»), pero la fábrica no la aportaba. **GATE-1:** la evidencia firmada de la fábrica la incluye: son los criterios que la caja negra del QE no pudo comprobar en la app arrancada.
- `perf_regression_ratio` necesita una referencia (`load_p95_ms` en `qa/baseline.json` o una app en dev), y la primera entrega del producto no tiene ninguna. **GATE-2:** en la primera entrega, y sin referencia, la fábrica aporta 0 (no hay nada con lo que empeorar). Desde la segunda entrega la mide F6 contra la referencia de dev.
- APRENDIZAJE.md: punto 57.

## 0.36.0 — Completitud por subtarea y el Architect ayuda al Developer tras cada fallo
Decisiones del usuario (2026-12-11): quiere ver el porcentaje de completitud de cada subtarea y sus bloqueos, y no la lista de estados que faltan. Ese porcentaje lo calcula el orquestador, que lo vigila todo el tiempo. Además, el Developer escala al Architect y el Architect al orquestador; el Architect ayuda tras cada fallo.
- **Completitud** (control_plane/board.py): el 100 % es «desplegada en GitHub Pages», y después el Delivery Manager saca las cifras. Cada fase vale un tramo: análisis 5 %, revisión del QE 10 %, arquitectura 15 %, desarrollo y verificación del 30 al 80 % según los requisitos en verde, PO conforme 85 %, comprobaciones automáticas 90 %, despliegue 95 % y desplegada 100 %. En una vuelta nunca baja, y una historia bloqueada conserva lo que ya tenía hecho. Se ve en el campo Agente («Developer · 55 %»), en la línea de cada paso y con la orden `factory progreso`, que da una línea por subtarea, el total de la historia y el motivo de cada bloqueo.
- **Ayuda del Architect** (rol nuevo `architect_help`, Opus, solo lectura):
  - Regla HELP-1: tras cada fallo (verificación, integración continua, PO o entrega mal declarada) el Architect da diagnóstico y pasos concretos, que llegan al Developer como «Ayuda del Arquitecto».
  - Regla HELP-3: puede conceder ficheros que falten, solo los que el Developer puede tener.
  - Regla HELP-2: lo que no se arregla en el código lo escala al orquestador. Queda apuntado, el Developer sigue con sus intentos, y si la escalera se agota, el motivo del bloqueo lo incluye.
- APRENDIZAJE.md: punto 56.

## 0.35.0 — Las dependencias se leen del fichero, no línea a línea
Con 0.34.0 FACT-8 se bloqueó en 4 minutos (EX-03): el comprobador de dependencias del Developer tomaba cada línea nueva de `pyproject.toml` (`name = "ine-explorer"`, `testpaths = [...]`…) como una dependencia sin declarar. El Developer no entendía qué faltaba y gastó sus tres entregas; antes había subido además `src/ine_explorer.egg-info/`.
- El verificador de la entrega lee `pyproject.toml`, `package.json` y `requirements*.txt` en los dos commits y compara solo los nombres de paquete (dependencias, opcionales, grupos, `build-system.requires`, Poetry). El aviso dice exactamente qué paquetes faltan por declarar.
- Los `*.egg-info` que deja instalar el paquete en local se limpian antes de guardar la entrega, como `metrics/` o la web construida.
- APRENDIZAJE.md: punto 55.

## 0.34.0 — Un fallo de forma del PO no lo paga el código (ACCEPT-4)
Con 0.33.0 FACT-8 pasó la verificación del QE y el PO aceptó TODOS los criterios, pero escribió «AC-PORT-1-1: texto…» en vez del ID. La regla no los encontró («el PO no lo revisó»), el rechazo fue a la escalera del Developer, que ya estaba en su último intento, y se bloqueó.
- El ID del criterio se reconoce aunque el PO copie el texto detrás.
- Regla ACCEPT-4: si el PO solo se dejó criterios sin revisar, repite él la revisión (una vez) con la lista; no se gasta un intento del Developer.
- RESUME-1 también tras un rechazo del PO que agota la escalera.
- APRENDIZAJE.md: punto 54.

## 0.33.0 — «Sin evidencia» dice qué crear; el bloqueo por CI también se retoma
Con 0.32.0 FACT-8 pasó por primera vez la verificación del QE y la aceptación del PO, pero la CI la paró 3 veces por una sola gate: `regression_failures` sin evidencia (F7 no encontró tests de interfaz). El Developer creyó que `e2e/` y `playwright.config.ts` no estaban entre sus ficheros (sí lo estaban), abrió una disputa y no entregó nada.
- Un fallo de CI «sin evidencia» llega al Developer explicado: falta algo que la fase espera (mira su cabecera), créalo tú, estos son tus ficheros permitidos, una disputa no cierra una gate. El prompt del Developer lo dice también.
- RESUME-1 se aplica también al bloqueo por la CI: con QE y PO ya conformes, la próxima versión sigue en desarrollo desde esa entrega.
- APRENDIZAJE.md: punto 53.

## 0.32.0 — Bloqueada en desarrollo, se retoma en desarrollo (RESUME-1)
Cada versión nueva reintentaba FACT-8 desde cero: spec, stack, plan de gates, scripts de fases y estrategia otra vez (≈1 h) y el código anterior se tiraba. Cada vuelta además salía distinta (otra spec, otro plan), así que el Developer nunca acumulaba lo aprendido.
- Regla RESUME-1: si una historia se bloquea por agotar los intentos del Developer (FIX-7), la fábrica guarda en GitHub su mejor entrega y el punto en que se quedó. Con la versión nueva sigue en desarrollo, desde esa entrega y con sus fallos, la misma spec, stack y pruebas, y un cupo de intentos nuevo. Si dev ya trae otra base común o el orden de pasos cambió, empieza de cero como antes.
- APRENDIZAJE.md: punto 52.

## 0.31.0 — Si una entrega empeora, se vuelve a la mejor (FIX-9)
Con 0.30.1, FACT-8 llegó a 8 de 9 pruebas bien (un solo requisito en rojo) y FIX-8 le dio otra vuelta; en ella el Developer rompió la portada (502) y todo volvió a fallar. Se bloqueó con la peor entrega en la rama y la mejor perdida.
- La fábrica guarda la mejor entrega verificada (menos requisitos en rojo). Si una entrega deja más requisitos en rojo que la mejor, la rama vuelve a la mejor y el Developer sigue desde ella con sus fallos (regla FIX-9). Gasta el mismo cupo (intentos y, agotados, las vueltas extra).
- APRENDIZAJE.md: punto 51.

## 0.30.1 — La web construida no entra en la entrega
FACT-8 (con 0.30.0) se bloqueó por «entregas que no pasan la verificación»: al comprobarse con `npm run build` (como pide 0.28.0), el Developer dejaba `dist/` en el repositorio y se subía sin declarar y fuera de su tarea; a la tercera, escalado.
- Antes de guardar la entrega se borra lo no versionado de la carpeta de publicación de `qa/publish.json` (además de los restos de las fases). Nunca `src`, `qa` ni `.git`.
- APRENDIZAJE.md: punto 50.

## 0.30.0 — Si el Developer avanza, no se corta (FIX-8)
FACT-8 pasó por fin la CI, pero la verificación funcional la bloqueó tras 3 intentos aunque iba mejorando (de 0 a 3 de 6 requisitos en verde; lo que quedaba era cómo filtrar una tabla del INE).
- Regla FIX-8: agotados los intentos, si la última entrega dejó menos requisitos en rojo que la anterior, el Developer tiene otra vuelta (con el modelo más potente que ya usaba), hasta 2 vueltas extra. Sin progreso, se escala como antes (FIX-7).
- APRENDIZAJE.md: punto 49.

## 0.29.0 — Una corrección rota de la spec ya no bloquea (SPEC-11)
FACT-8 se bloqueó en el análisis: la única corrección del PO dejó la spec rota (un criterio «AC-PLACEHOLDER» y criterios en la rebanada equivocada) y, tras quitar lo inválido (SPEC-9), no quedaba nada válido.
- Regla SPEC-11: si tras SPEC-9 la spec sigue sin ser válida, el orquestador sigue con la última versión válida de la spec de ese item (la que el QE ya revisó), con avisos. Solo se escala si no hubo nunca una versión válida.
- APRENDIZAJE.md: punto 48.

## 0.28.1 — Lo que faltaba a FACT-8 para entrar en dev
Con 0.28.0 la CI de FACT-8 pasó de 11 gates en rojo a 2; las dos que quedaban no dependían del código:
- `acceptance_criteria_verified_on_app_ratio`: la fábrica ya comprueba cada criterio contra la app arrancada (caja negra del QE) pero solo lo escribía con el nombre del item completo; ahora también con el de la entrega.
- `regression_failures`: la fase F7 del QE pide tests de interfaz en `e2e/` y el Developer no lo sabía. Su encargo trae ahora la cabecera de cada script de fase (qué mide y qué espera encontrar) y puede ejecutar también F4–F8.
- Una historia que empieza de nuevo sustituye su propia rama `feature/<item>` en GitHub (antes: «non-fast-forward» y bloqueo). dev y main siguen sin poder forzarse.
- APRENDIZAJE.md: puntos 46 y 47.

## 0.28.0 — Los mínimos de calidad son parte del desarrollo, no deuda
Decisión del usuario (2026-12-10): el Developer trabaja con los estándares desde el principio; los intentos de la CI son una red de seguridad, no la forma de llegar al mínimo.
- El encargo del Developer trae «Mínimos de calidad»: los umbrales técnicos de `qa/gates.json` para dev (sin los que no aplican), el comando de construcción de `qa/publish.json` y los comandos para medirse con las mismas herramientas que la CI (fases F1–F3 del QE + `qa/evaluate_gates.py`).
- Regla del Developer: el código nace dentro de los umbrales (tests a la vez que el código, cobertura y mutación por fichero, funciones simples); no entrega mientras algo medible salga mal.
- Lo que dejan sus mediciones (metrics/, reports/, coverage/, .stryker-tmp/) lo borra la fábrica antes del commit.
- APRENDIZAJE.md: punto 45.

## 0.27.0 — La CI vuelve siempre al Developer; sin API no hay pruebas de API
FACT-8 pasó todas las pruebas de la fábrica, pero la CI del producto lo paró: el Developer ya había gastado sus intentos con el QE y no llegó a ver los fallos de la CI. Además, la CI exigía pruebas de API a una web estática.
- Los fallos de la CI tienen su propio cupo: cada vuelta en rojo devuelve el trabajo al Developer, con una ronda nueva de intentos, hasta 3 vueltas.
- El Developer recibe también las líneas de error del registro de la CI (p. ej. «Missing script: build»), no solo el nombre de la gate.
- Excepción aprobada por la persona (2026-12-10): si el producto es una web estática sin API (siempre, con la regla de GitHub Pages), las pruebas de API no aplican: contrato OpenAPI, contratos entre servicios, seguridad de API, accesos indebidos (IDOR) y comportamiento de la API. Quedan en `exemptions` de `qa/gates.json` y vuelven si hay API.
- APRENDIZAJE.md: puntos 43 y 44.

## 0.26.1 — El preparador de Jira recupera «Por hacer»
Al limpiar el proyecto, el flujo de FACT se quedó sin «Tareas por hacer» y las historias nuevas nacían en Análisis.
- `factory jira preparar`: si el flujo no tiene un estado de la categoría «por hacer», recupera el global (o lo crea) y lo hace inicial, con su transición global. Las historias nuevas empiezan siempre en «Por hacer».
- APRENDIZAJE.md: punto 42.

## 0.26.0 — Tablero de Jira, conversaciones fuera de Jira, GitHub Pages y vigilante
Decisión del usuario (2026-12-10): no se veía qué agente tenía cada historia ni en qué estado estaba, salvo leyendo comentarios. Entran las mejoras M1 a M6, todas a la vez.
- **Tablero de Jira (M1):**
  - Estados: Por hacer → Análisis (PO) → Revisión QE → Arquitectura → Desarrollo → Verificación → Release → Entrega → Finalizada, y Bloqueada.
  - Campo «Agente» con el agente que tiene la historia, y una sola línea al recibirla.
  - `factory jira preparar` crea los estados, transiciones globales (una llamada para mover) y el campo.
  - El estado lo mueve cada llamada a un agente según su rol (`board.ROLE_STATE`). Las vueltas atrás se ven.
- **Nuevo orden de pasos:** la spec (PO y revisión del QE) va primero y después la Arquitectura (stack, gates, scripts y pruebas del QE). El Arquitecto recibe la especificación revisada. Las historias empezadas con el orden anterior empiezan de nuevo (`FLOW = 2`).
- **Conversaciones fuera de Jira (M2):**
  - Lo que se dicen agentes y orquestador va a `<FACTORY_HOME>/conversaciones/<clave>.log`, que viaja con el estado cifrado, y a la terminal.
  - `factory conversaciones FACT-2 [--bajar] [--lineas N]`.
  - Los avisos del orquestador (`notify`) ya no comentan en Jira.
- **Menos llamadas a Jira (M3):** solo el orquestador habla con Jira, por su API. Mover son 2 llamadas (transición global ya leída y agente + línea en una edición), y ninguna si nada cambia.
- **Trocear se premia (M4):** el PO prefiere entregas de medio día (3 a 5 criterios). Las partes se crean como **subtareas** de la petición y se construyen de una en una.
- **Cero personas (M5):**
  - SLICE-1 ya no escala: las dudas del troceado se resuelven con el supuesto más razonable y quedan en el registro.
  - Lo que no se resuelve pasa a **Bloqueada** (la etiqueta `fabrica-necesita-persona` sigue por dentro). `factory desbloquear FACT-2` lo quita.
  - Las líneas del tablero no cuentan como respuestas de una persona.
- **Release y Entrega:**
  - Al entrar en dev, la fábrica publica la web en **GitHub Pages**: activa Pages, deja publicar desde `dev`, espera al flujo `pages.yml` y deja la URL en la línea de Finalizada.
  - Después calcula las cifras de la historia (llamadas por agente, rondas, vueltas al Developer, fallos, tiempo) y pasa a Finalizada. Así las dependencias se cumplen.
- **Solo GitHub Pages:**
  - Regla fija para el Arquitecto: web estática sin servidor en producción y datos externos al construir o desde el navegador.
  - `StackDecisionOutput.publish_build` y `publish_dir` son obligatorios y se guardan en `qa/publish.json`.
  - La fábrica añade al producto `.github/workflows/pages.yml`.
- **Vigilante (M6):**
  - Lo que lleva más de 2 h Bloqueado con la misma versión, el orquestador lo revisa (diagnóstico en el registro) y lo desbloquea, como mucho 2 veces por versión.
  - Más de 2 h en el mismo estado mientras se trabaja queda avisado en el tablero.
- **Repeticiones del Developer:** cuando una entrega está mal declarada, la repetición se compara con el mismo punto de partida y no gasta intentos del Developer (las afirmaciones falsas tienen su propio límite).
- APRENDIZAJE.md: mejoras M1 a M6 y puntos 40 y 41.

## 0.25.1 — El motivo de un fallo del agente no se pierde
A raíz de FACT-2 (2026-12-10): se escaló dos veces con «Contenedor terminó con 1:» y el motivo vacío. Claude Code deja el error en el JSON de su salida normal, y la fábrica solo guardaba la salida de errores.
- **Runner:** el motivo ahora incluye la salida de errores y, del JSON, `subtype`, `api_error_status`, `result` y `errors`; si la salida no es JSON, su final. No cambia ninguna decisión, solo el texto del motivo.
- APRENDIZAJE.md: punto 39.

## 0.25.0 — El navegador de las pruebas llega a la app
A raíz de FACT-2 (2026-12-10): todas las pruebas de navegador fallaban con `ERR_SSL_PROTOCOL_ERROR`. Chromium toma el nombre `app` por el dominio `.app`, que está en su lista de HTTPS obligatorio, así que nunca abría `http://app:8080`.
- **Arnés de caja negra:** la app sigue llamándose `app` en el `compose.yaml` del producto, pero tiene además un alias de red, `qe-app`. Los tests reciben `APP_URL=http://qe-app:8080`, y el compose extra se aplica siempre, haya dobles o no.
- **QE (estrategia):** lee siempre `APP_URL` y nunca pone un nombre fijo.
- Comprobado con Docker y Chromium: `qe-app` abre la app y `app` falla con el mismo error que en la nube.
- APRENDIZAJE.md: punto 38.

## 0.24.0 — Manda git en el arnés del QE
A raíz de FACT-4 (2026-12-10): se escaló porque el QE declaró un fichero (`zap-rules.tsv`) que git no veía cambiado.
- **HARNESS-1** acepta el arnés aunque la lista de ficheros declarada no coincida con git. La diferencia queda como aviso en el evento, y manda git.
- **HARNESS-2** solo escala si el QE escribió fuera de `qa/phases/` o falta algún script de fase.
- APRENDIZAJE.md: punto 37.

## 0.23.0 — Ir rápido y sin bloqueos
Decisión del usuario (2026-12-10). Tras dos días sin nada construido, el 70 % de las llamadas a agentes eran el PO y el QE discutiendo la spec. El usuario aprobó los cuatro cambios:
- **La especificación nunca bloquea (SPEC-10):** el QE revisa una vez y el PO corrige una vez. La corrección pasa a construirse sin otra revisión, y lo que señaló el QE queda como aviso en el ticket.
  - En la ronda final, lo que no pasa la verificación se quita (SPEC-9, generalizado) y el resto sigue.
  - Se retiran el arbitraje del Architect (SPEC-8, rol `architect_arbiter`), SPEC-5 y SPEC-7.
  - `max_rounds` pasa de 3 a 2.
- **Base común primero:** mientras `dev` no tenga `qa/stack.json`, la cola solo construye la primera historia, y las demás esperan. Después parten de esa base, sin volver a decidir el stack ni hacer el arnés. Una historia que se empezó con stack propio se reinicia sobre la base.
- **Los fallos vuelven al Developer:**
  - Si el QE pide escalar (MERGE-2), la historia vuelve al Developer con los motivos.
  - La escalera (FIX) es de 3 intentos, y el último con un modelo más potente.
  - Los fallos de spec o de diseño también los arregla el Developer; los de test, el QE.
  - Las afirmaciones falsas escalan a la tercera (tabla de excepciones 1.1.0).
- **Reintento automático:**
  - Cada escalado al construir guarda la versión de la fábrica (`build_escalated`).
  - Con una versión nueva, la cola quita la espera y lo reintenta sola; lo que espera respuestas de una persona, no.
  - Cada push a `main` arranca una vuelta.
- APRENDIZAJE.md: puntos 34 a 36.

## 0.22.0 — Dobles de prueba controlables para las dependencias externas
Decisión del usuario (2026-12-10), a raíz de FACT-5: las pruebas tienen que poder simular que el INE falla.
- **Architect:** `StackDecisionOutput.dependencies` declara cada dependencia externa y la variable de entorno de la que la app lee su URL. Se guarda en `qa/dependencies.json`.
- **Developer:** recibe esas dependencias como obligatorias: la URL sale siempre de la variable, sin valor fijo en el código.
- **QE:** recibe las dependencias y el contrato de los dobles.
  - Puede escribir `doubles/<dependencia>.py` en la suite de caja negra: un servidor con `PORT`, `PATH`, control en `/__qe/…` y salud en `GET /__qe/health`.
  - Sus tests encuentran el doble en `QE_DOUBLE_<DEP>`.
- **Harness:** arranca cada doble como servicio `double-<dep>` con un compose adicional, apunta la variable de la app a él y no ejecuta los dobles como tests.
- Probado con Docker real: app y doble, apagando y encendiendo la dependencia.
- APRENDIZAJE.md: puntos 31 (resuelto), 32 y 33.

## 0.21.1 — La fábrica aguanta las caídas de Jira
- Jira dio errores 503 durante horas y rompió dos vueltas. Las llamadas a Jira reintentan los errores pasajeros (429 y 5xx, y fallos de red) con esperas de 5 s a 2 min.
- Si al final de una vuelta no se puede saber si queda trabajo, se lanza otra vuelta igualmente.
- APRENDIZAJE.md: puntos 30 y 31.

## 0.21.0 — Rutas con `**`, reintento del Developer con motivos, kit del QE y SPEC-9
Primera vuelta con las pruebas ocultas ejecutándose de verdad. Fallos de la fábrica que aparecieron:
- **Rutas:** `**/` vale por cero o más carpetas, como en git (`src/app/**/*.py` incluye `src/app/web.py`). Por esto FACT-2 se paraba con entregas válidas.
- **Reintento del Developer:**
  - recibe los motivos del rechazo;
  - el motivo de la parada los lista, en lugar de «afirmaciones falsas».
- **Pruebas nativas:** si el QE pone la carpeta de los nativos en la ruta, ya no se duplica.
- **Kit del QE:** los navegadores de Playwright se instalan en `/ms-playwright`, legibles por el usuario `qe`.
- **SPEC-9:** en la última ronda, lo que solo falla por una cita que no está en la fuente se quita y el QE revisa el resto. Antes se escalaba.
- APRENDIZAJE.md: puntos 24 a 29.

## 0.20.2 — El kit del QE puede escribir su informe en la nube
- Las seis historias llegaban a las pruebas ocultas con la app arrancada, pero las de caja negra daban «error» sin informe. Causa: el contenedor del kit del QE (uid 1000) no podía escribir en la carpeta de informes, creada por el runner de GitHub (uid 1001). En local los dos uid coinciden y no se veía.
- Las carpetas de informes se abren a cualquier usuario antes de lanzar el contenedor (caja negra y nativos).
- La salida de pytest se guarda (`/out/pytest.log`). Si no hay informe, su final va en el `detail` de cada resultado.
- APRENDIZAJE.md: puntos 22 y 23.

## 0.20.1 — Las pruebas dicen por qué fallan y la limpieza no rompe la verificación
- La copia temporal de las pruebas ocultas puede tener ficheros de root creados por los contenedores. Ahora se borra con un contenedor, y un fallo al limpiar ya no tumba la verificación. Por esto se pararon FACT-3 y FACT-4.
- C10 `TestResult.detail`: el mensaje de cada fallo, sacado del informe JUnit. Si los tests no llegan a ejecutarse, el motivo y las últimas líneas del registro de la app. FACT-5 escaló con 7 «error» sin ningún motivo.
- Prompt del verificador: si la app no arranca, es `implementation` (FAIL para el Developer), no `environment` ni ESCALATE.
- APRENDIZAJE.md: puntos 20 y 21.

## 0.20.0 — El Architect arbitra la spec antes de recurrir a una persona (SPEC-8)
Decisión del usuario (2026-12-09), a raíz de FACT-7: «el arquitecto debe resolver esa cuestión».
- Nuevo rol `architect_arbiter` y nodo `arbitrate`. En la última ronda, si tras SPEC-5 y SPEC-7 aún hay desacuerdos, el Architect decide cada punto en disputa:
  - `keep_spec`: la objeción se descarta y deja de bloquear.
  - `change_spec`: el PO hace una ronda más aplicando las instrucciones tal cual.
- Cada decisión lleva una cita literal de la fuente, comprobada con código. Si falla, se reintenta una vez con los motivos. Lo que siga en disputa después del arbitraje se escala a una persona (SPEC-4).
- APRENDIZAJE.md: puntos 17 a 19.

## 0.19.0 — Lo que el QE deduce no bloquea la spec en la última ronda (SPEC-7)
Decisión del usuario (2026-12-09). FACT-2 y FACT-4 se paraban porque el QE echaba en falta cosas que él mismo reconocía como dudosas («puede ser solo contexto», «es una deducción mía»). Sus citas sí eran literales; lo dudoso era lo que deducía de ellas.
- C06 `comparison.missing_inferred`: lo que falta pero la fuente no pide tal cual (deducción del QE o contexto). `missing_in_spec` queda para lo que la fuente pide tal cual.
- **SPEC-7:** en la última ronda, `missing_inferred` no bloquea. Si no queda nada más, la spec se aprueba (o SPEC-5 si además hay elementos sin fuente) y los huecos quedan en el registro (`falta_deducido:`). Antes de la última ronda el PO los recibe para mejorar la spec.
- Prompt de qe_compare: ante la duda, va a `missing_inferred`.

## 0.18.1 — La copia para las pruebas ocultas aguanta enlaces rotos
- FACT-5 se paró en la verificación: la copia del producto seguía los enlaces de un entorno virtual que había dejado un agente, y estaban rotos. Ahora los enlaces se copian como enlaces y los borradores de los agentes (`.scratch`, `.qs`) no se copian.
- APRENDIZAJE.md: puntos 13 a 16.

## 0.18.0 — Registro de aprendizaje
Decisión del usuario: aprender y arreglar cada fallo, y dejarlo registrado para analizarlo al final de cada generación.
- Nuevo [APRENDIZAJE.md](APRENDIZAJE.md): por cada fallo, qué se vio, causa raíz, versión que lo arregla, aprendizaje y tipo (fábrica, agente, regla, plataforma). Al cerrar una generación, su análisis: patrones, pendientes, mejoras y cifras.
- Rellenado con los 12 fallos de la generación 1 (ine-explorer, FACT-1).
- `CLAUDE.md`: es obligatorio apuntar cada fallo y revisar antes si un aprendizaje anterior ya lo cubría.

## 0.17.2 — Retomar una entrega cortada sin perder la rama
FACT-3 se paró con «bad object»: la vuelta anterior murió por un error sin subir su rama a GitHub, y la siguiente retomó el paso guardado apuntando a commits que ya no existían.
- La rama del item se sube a GitHub ante **cualquier** corte (cupo, parada de GitHub o error), no solo por cupo.
- Al retomar, si faltan los commits del avance guardado, se descarta ese avance y el item empieza de nuevo (evento `resume_discarded`).

## 0.17.1 — Un error interno ya no tumba la vuelta
- La limpieza del harness (0.16.0) fallaba si el agente dejaba una **carpeta** suelta (p. ej. un repositorio git de prueba en `.scratch/demo`): ahora se borran también las carpetas.
- Si un item falla por un error no previsto, la cola lo escala con el motivo («error interno de la fábrica: …», detalle en el registro como `internal_error`) y sigue con los demás, en vez de terminar la vuelta con error y sin lanzar la siguiente.

## 0.17.0 — Cada vuelta en la nube lanza la siguiente
El cron de cada 15 minutos casi nunca se cumplía (GitHub retrasa o se salta las ejecuciones programadas): en un día solo arrancó una vez sola. Ahora, al terminar bien una vuelta, si queda trabajo y no hay pausa por cupo, la propia vuelta lanza la siguiente (`gh workflow run`, permiso `actions: write`). El cron sigue como red de seguridad (por ejemplo, para salir de una pausa por cupo).

## 0.16.0 — Los restos del harness se limpian y la estrategia del QE se reintenta con los motivos
Tras 0.15.0, FACT-2 y FACT-3 se pararon por dos fallos de la fábrica:
- **Harness (FACT-2):** al probar sus scripts, el QE dejó cachés y entornos en `.scratch/` (cientos de ficheros) y la fábrica lo escaló como «fuera de qa/phases». Ahora el orquestador borra lo que el agente deja fuera de `qa/phases/` sin declararlo antes de confirmar, y lo apunta en el registro (`harness_cleanup`). Si el agente **declara** ficheros fuera de su carpeta, se escala como antes.
- **Estrategia del QE (FACT-3):** la spec tenía dos rebanadas y el QE solo cubrió los criterios de la primera; el reintento no sabía qué había fallado y lo repitió. Ahora el QE recibe la lista de criterios que debe cubrir (todos, de todas las rebanadas), el reintento recibe los motivos del rechazo y, si vuelve a fallar, el motivo de la parada los incluye.

## 0.15.1 — El motivo de una parada llega siempre a Jira
- Al pararse una historia, el comentario de la cola dice siempre el **motivo** (recortado a 3000 caracteres si es largo; el detalle completo sigue en el registro). Antes el motivo iba en otro aviso que se perdía si era demasiado largo: Jira rechaza comentarios de más de ~32 000 caracteres y la fábrica solo lo apuntaba en el registro.
- Todo comentario de la fábrica se recorta antes de enviarlo (8000 caracteres) en vez de perderse.
- El paso de escalado ya no comenta por su cuenta: lo hace la cola, una sola vez, con el motivo (también si se para al pasar a producción).

## 0.15.0 — Desempate de la spec sin persona
Las 6 historias de FACT-1 se paraban porque PO y QE no convergían en 3 rondas: el PO concretaba de más (cifras y formatos que la fuente no da) y el QE pedía lo que la fuente da solo como contexto. Decisión del usuario: reglas de desempate.
- **Supuestos (C04 `assumptions`, `SUP-…`):** los valores concretos que la fuente no fija se declaran como supuestos y no cuentan como «sin fuente».
- **El contexto no es un requisito:** la visión del producto, la arquitectura, las licencias o el porqué no se convierten en criterios (PO) ni en expectativas (lectura a ciegas del QE).
- **SPEC-5:** tras 3 rondas, si el QE solo objeta lo que no tiene fuente, el orquestador lo quita de la spec, publica la versión resultante y la aprueba. Si falta o se contradice algo de la fuente, se escala como antes (SPEC-4). C06 indica los IDs exactos de lo que no tiene fuente.
- **SPEC-6:** la prioridad del PO sin cita literal se descarta en vez de bloquear (no decide nada: la cola ordena por Jira).
- **Cola:** antes de construir se lee el ticket directamente; si ya espera a una persona o está en pausa, se salta. Antes, por el retraso del buscador de Jira, cada historia escalada se volvía a intentar en la misma vuelta.
- **Stack del producto:** la fábrica decide si hay que elegir el stack mirando el repositorio (`qa/stack.json` en `dev`), no el registro local. Antes el registro lo daba por fijado aunque el item que lo eligió no se hubiera integrado.

## 0.14.0 — El harness del QE se reintenta solo y los tiempos máximos por rol
- **Tiempo máximo por rol:** 30 minutos por llamada en general; 60 para los que escriben mucho código (Developer y el QE cuando escribe los scripts de las fases).
- **Si un agente no responde a tiempo,** se para su contenedor (antes seguía escribiendo en la copia del producto) y el motivo dice «El agente X no respondió en N min», en lugar del comando de Docker cortado.
- **El harness del QE es un paso aparte:** si falla por infraestructura se reintenta solo ese paso, sin repetir la elección del stack ni el plan de gates, y descartando lo que dejara a medias el intento cortado. Antes el reintento iba por error a «escalar» y el ticket pedía una persona «sin motivo registrado» (FACT-23).

## 0.13.1 — Seguimiento en vivo, apuntado para más adelante
- Nueva idea pendiente en [control-plane/futuro/seguimiento-en-vivo.md](control-plane/futuro/seguimiento-en-vivo.md): que la fábrica diga en Jira y en Actions en qué paso y con qué contrato está en cada momento. No cambia nada del funcionamiento actual.

## 0.13.0 — `.env` editable en local y el Architect reintenta con los motivos
- **`.env` en local:** el Architect puede dejar al Developer crear y editar `.env` (y la plantilla `.env.example`). El `.env` nunca se sube: además del `.gitignore`, la verificación de la entrega rechaza cualquier `.env` o `.env.*` subido, salvo `.env.example`. `qa/` y `.github/` siguen prohibidos.
- **Reintento del Architect con motivos:** si su elección de stack o de rutas no cumple las reglas, el segundo intento recibe los motivos del rechazo (antes repetía a ciegas y escalaba).

## 0.12.0 — Contador de tiempo de trabajo por historia
- Cada rato de trabajo de la fábrica en un ticket (división y construcción) se apunta en el registro al acabar, también si se corta por cupo o porque GitHub termina la vuelta.
- Al terminar una historia se comenta en Jira su tiempo de trabajo; al cerrar una petición dividida, el total (división y todas sus partes). Las pausas por cupo de Claude y las esperas entre vueltas no cuentan.

## 0.11.2 — Una petición se trocea una sola vez
- El buscador de Jira tarda unos segundos en ver las etiquetas nuevas, y la cola volvía a trocear la misma petición en la misma vuelta (partes repetidas). Ahora un ticket ya tratado no se repite en esa vuelta, y antes de trocear se lee el ticket directamente para ver sus etiquetas reales.

## 0.11.1 — `factory nube configurar` ya no falla con el propietario de GitHub
- GitHub no admite variables cuyo nombre empiece por `GITHUB_`: el propietario de los repositorios se guarda en la nube como `FACTORY_GITHUB_OWNER` (en tu `.env` sigue siendo `GITHUB_OWNER`).

## 0.11.0 — Pausa por cupo de Claude y reanudación exacta
- Si se agota el cupo de la suscripción de Claude, la fábrica **no escala**: todo se queda como está, comenta en el ticket a qué hora sigue y se reanuda sola cuando se renueva el cupo (si Claude no lo dice, prueba cada 30 minutos).
- **Reanudación en el paso exacto:** el avance de cada entrega se guarda paso a paso; también la rama del item en GitHub y los tests ocultos, cifrados en el estado. El paso a producción tampoco repite lo hecho ni abre arreglos de más.

## 0.10.1 — La orden `factory`, sin `uv run`
- `make install` deja la orden `factory` en el sistema; funciona desde cualquier carpeta y siempre lee la configuración de la fábrica.
- `run`, `release` y `cola` pasan a ser internas (las usa la nube): fuera de la ayuda y de la documentación.

## 0.10.0 — La fábrica trabaja sola desde Jira
- **Entrada única:** `factory pedir` admite texto libre, documentos funcionales y transcripciones (texto, Markdown, subtítulos, Word y PDF). Todo acaba como ticket en Jira, con la petición literal; los tickets escritos a mano entran igual.
- **Triaje y troceado automáticos:** un PO nuevo decide si cada petición es una entrega pequeña o la trocea; reglas SLICE-1..6. Las partes se crean en Jira con su contexto completo y sus dependencias.
- **Cola:** de uno en uno, por prioridad y antigüedad, respetando dependencias; mueve los tickets a «En curso» y «Finalizada» y comenta lo que pasa. Etiquetas `pausa` y `fabrica-necesita-persona`; las respuestas de las personas en los comentarios son fuente para el PO.
- **En la nube:** GitHub Actions cada 15 minutos (`factory nube configurar`), con tu suscripción de Claude; registros públicos mínimos y estado cifrado en la rama `fabrica-estado`.
- README con la sección **Cómo se usa**.

## 0.9.1 — Arreglo: los agentes reales arrancan
- El esquema de salida que se envía a Claude Code ya no lleva la anotación interna de la fábrica (`field_class`); Claude Code lo valida en modo estricto y rechazaba todos los agentes. Comprobados los 12 esquemas con Claude Code real y los tres modelos dentro de la imagen de agentes.

## 0.9.0 — Preparada para cualquier stack y para producción
- **Tests ocultos del QE para cualquier stack:** caja negra contra la app arrancada con `docker compose` (kit propio del QE: pytest, httpx, Playwright) y, si hace falta, nativos del stack en una copia desechable (pytest, Vitest, xUnit, JUnit/Maven/Gradle, Kotlin). Resultados por JUnit XML o TRX.
- **Contrato de empaquetado** obligatorio para el Developer: `Dockerfile` + `compose.yaml` con el servicio `app` en el 8080 y `/health`.
- **Aceptación a ciegas del PO en cada item** (ACCEPT-1..3), comprobada contra la evidencia; rechazar vuelve al Developer.
- **Paso a producción** (`factory release` y automático tras cada item): pruebas exhaustivas, QE de release con segundo QE en desacuerdo, merge y etiqueta; si falla, **vuelve a pre como `<item>-fixN`** automáticamente (y parada de línea si es rendimiento).
- **Trinquetes reales:** la mejor medida aceptada se guarda tras cada merge y viaja a la CI en `qa/baseline.json`; una regresión de rendimiento congela `dev` y avisa al Architect hasta que entra el arreglo.
- Nuevas imágenes: `make qe-image` (kit del QE) y `make images`.

## 0.8.0 — La fábrica trabaja sobre los repositorios de producto
- **Registro de productos:** la fábrica (padre) gestiona varios productos (hijos) desde un solo sitio (`factory product add | list | set-jira`); la copia local de cada producto la gestiona la fábrica y siempre se iguala a GitHub.
- **Entrega por GitHub:** rama, PR con historial, espera a la CI del producto y merge con el commit verificado. Si la CI falla, las gates suspensas vuelven al Developer como hallazgos; si el fallo no es suyo, se escala.
- **Arranque de producto:** dos agentes nuevos. El Architect elige el stack y las rutas del Developer (reglas STACK-1..2) y el QE escribe el harness de fases (HARNESS-1..2); el plan de gates se fija con QE + Architect en ese momento. Decide el Architect, sin aprobación humana.
- **Evidencia de la fábrica en la rama:** las métricas de negocio e integridad viajan a la CI del producto.
- **Jira:** el ticket es la fuente autorizada del item (leído en nombre del PO) y el orquestador comenta en él al entregar o escalar.
- El pipeline del producto evalúa las gates solo en la PR, y es un fichero gestionado por la fábrica.

## 0.7.2 — Repositorios públicos con ramas protegidas
- Fábrica y producto pasan a públicos para poder proteger `dev` y `main` sin pagar; protección activa también para administradores.
- Las personas firman con la dirección anónima de GitHub; la fábrica sigue su propio gitflow por PR.

## 0.7.1 — Protección de ramas
- Script `scripts/protect_branches.sh` y aviso: proteger ramas en repositorios privados requiere GitHub Pro.

## 0.7.0 — Herramientas, gitflow, trazabilidad y quality gates
- **Implementación inicial (`src/factory/`):** contratos, comprobadores, cortafuegos de contexto, reglas, registro, flujo en LangGraph, lanzador de agentes (Claude Code local o **en Docker para todos los agentes**), vigilante de escrituras, harness de tests ocultos, CLI y demo sin IA.
- **Gitflow:** `feature/<item>` → `dev` (pre) → `main` (pro); `hotfix/*` entra por `dev`. Solo el orquestador mergea. Prohibido en `dev`/`main`: push directo, force-push, borrado y merge sin CI verde. `dev` → `main` al **completar cada item**.
- **Repositorios separados:** fábrica (`ai-software-factory`) y producto (`ine-explorer`), privados.
- **Identidad y trazabilidad:** una cuenta bot; cada commit firmado por su rol con líneas de rol, item, sesión, modelo y contrato; las PR llevan el historial (fecha, rol, actor, acción, regla); las personas con su propia identidad.
- **Jira solo para el PO** (leer, comentar, mover y crear tickets), siempre ejecutado por el orquestador.
- **Segundo QE** en discrepancias: otro modelo distinto.
- **Quality gates:** las especifica el QE; el Architect solo añade o endurece; relajar = persona. Cubren negocio (lo que quería el PO, en la app desplegada), técnica e integridad. Suelo muy estricto.
- **Estándar greenfield obligatorio** por paso (pre y pro), con pro mucho más exhaustivo en seguridad, usuario y rendimiento.
- **Presets de calidad por tecnología** (Python, TypeScript, .NET, Java/Spring, Kotlin, Android, iOS), con la configuración de cada herramienta, tras investigar el estado actual de las herramientas.
- **Trinquetes:** mutación y cobertura globales nunca bajan; rendimiento ≤ 5 % peor o **parada de línea** (se congela `dev` y se avisa al Architect).
- **Aceptación a ciegas del PO** antes de producción; **informe de delivery** por código (sin IA), con riesgo de fecha.
- Configuración: `.env.example`, `.gitignore`, CI de GitHub, imagen Docker de agentes, `Makefile`.

## 0.6.0 — Stack y limpieza del repositorio
- **Stack:** Python; Claude Code en modo no interactivo con la suscripción (tras una interfaz `AgentRunner` para poder pasar al Agent SDK con clave de API); LangGraph sin IA; **reglas en Python primero** y OPA más adelante; Pydantic; SQLite; CLI; Docker por agente; GitHub Actions; Pytest + Hypothesis.
- **Contratos de 25 a 16:** las peticiones a agentes en uno solo (C03), la re-verificación dentro del informe de evidencia (C10), el escalado y la decisión humana juntos (C13), y la release y la producción juntas (C14). El estado y el coste de los agentes pasan a medirse por telemetría, y las métricas de entrega las genera el motor de métricas.
- Borrado el documento de visión inicial; el mapa de la fábrica pasa al README.
- `rigor-classifier` se llama ahora `rigor-engine`; concurrencia, seguridad y despliegue se mueven a `control-plane/futuro/`.
- README del QE reducido; quitados los restos de diseños anteriores.

## 0.5.0 — Definición de cada agente (entrevista)
- **PO:** lee Jira, transcripciones, Confluence/PRD y código (solo lectura); prioriza con una fórmula fija; divide en rebanadas.
- **Nuevo agente: Investigador de fuentes.** Responde las dudas del PO con una cita literal.
- **Architect:** solo interviene por reglas; divide en tareas con los ficheros permitidos; añade modelo de amenazas y plan de despliegue; **el diseño se sigue al pie de la letra**.
- **Developer:** escribe tests unitarios y de integración; **no ve ningún test del QE**; 2 intentos y después una escalera (modelo más potente, Architect, spec, persona).
- **QE:** el merge exige que **coincidan el QE y las reglas** (si no, revisa un segundo QE); en las disputas **manda la spec**; fallos trampa en 1 de cada 10 rebanadas y en todas las delicadas.
- **Eliminado Delivery & Reliability:** lo absorben el QE de release y producción y el motor de métricas.
- **La persona es la última opción:** no hay aprobaciones fijas ni muestreo de specs.

## 0.4.0 — Las cuatro premisas
- **P0:** no fiarse de ningún agente (comprobadores de contratos, fallos trampa, sin reputación).
- **P1:** orquestador sin IA (desaparece el Orchestrator Agent; Exception Handler con tabla; Rigor Engine por reglas).
- **P2:** aislamiento de contexto (sesión nueva, sin argumentos ajenos, derivación a ciegas).
- **P3:** el QE vigila cada traspaso, con rebanadas verticales.

## 0.3.0 — Mejoras de la primera revisión crítica
- MVP; la evidencia la produce el código y el juicio el LLM; tests públicos y reservados; invalidación por ID; clasificación en dos fases; citas literales en la spec; pipeline de despliegue, concurrencia y modelo de seguridad.

## 0.2.0 — Estructura en directorios
- `agents/`, `contracts/` (C01–C25) y `control-plane/`; QE con 5 instancias y 10 dominios.

## 0.1.0 — Visión inicial
- Adaptive SDD con niveles L0–L4, roles y orquestador.
