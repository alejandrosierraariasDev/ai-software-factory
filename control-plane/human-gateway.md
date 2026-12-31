# Human Gateway y Human Factory Owner

## El rol humano: Human Factory Owner
| Campo | Valor |
|---|---|
| Nivel jerárquico | **0**, por encima de todo el sistema |
| Naturaleza | **Accountable**: responde de los resultados de la fábrica |
| Canal | **Solo** el Human Gateway. No habla con los agentes directamente, para que toda decisión quede auditada |

> **Principio: el humano es la última opción.** El orquestador decide con reglas y con la revisión independiente del QE. Una persona solo interviene en lo que nunca debe automatizarse (gobierno de la fábrica) o cuando las reglas y los agentes no consiguen ponerse de acuerdo.

### Lo que es suyo y no se delega (gobierno de la fábrica)
| Decisión | Motivo |
|---|---|
| Cambiar políticas, suelos de rigor, límites de autonomía o `routing.yaml` | La fábrica no reescribe sus propias reglas |
| **Bajar** el nivel de rigor de un item | Es la vía más directa para saltarse los controles |
| Waiver de un FAIL o de un hallazgo de seguridad crítico | Aceptar riesgo es responsabilidad, no ejecución |
| Dudas de negocio **sin respuesta en ninguna fuente** (tras el Investigador de fuentes) | Los agentes no son dueños del negocio |
| Operaciones irreversibles en producción | No hay rollback |
| Ampliar presupuesto, permisos o herramientas de un agente | Control financiero y de seguridad |
| Promover un cambio de modelo, prompt o harness (tras un C16) | Afecta a la fiabilidad de toda la fábrica |
| Aprobar cambios en datasets de evaluación y en el harness de QE | Cambiar la vara de medir |

### Condicional (por escalado)
Solo cuando el camino automático se ha agotado:
- Architect y QE no coinciden tras **3 rondas** sobre el diseño.
- El Developer agota la escalera completa (2 intentos → modelo más potente → Architect → vuelta a la spec) y sigue fallando.
- El QE y las reglas discrepan y **un segundo QE** tampoco lo resuelve (merge o release). Si el segundo QE pide escalar, no llega a la persona: vuelve al Developer con los motivos (MERGE-8, 0.44.0).
- Una disputa sobre un test que ni la spec ni el PO pueden aclarar.
- Un fallo trampa no detectado (el QE no es de fiar en ese item).
- Una excepción que no está en la tabla de reglas del orquestador.
- Presupuesto del item al 80 %.
- Contratos aprobados en conflicto.

### Nunca
- Aprobar specs, diseños, merges o releases cuando las comprobaciones y el QE coinciden, **en cualquier nivel de riesgo**, incluidos pagos y datos personales.
- Arreglos dentro de los intentos permitidos.
- **Subir** de nivel.
- Vueltas atrás automáticas por umbrales.
- Sincronización con Jira, registro de defectos y métricas.

### Informativo (asíncrono, no bloquea)
- `informe de métricas de entrega` por iteración.
- Resumen de escalados, waivers y reclasificaciones.
- Alertas de deriva (defectos escapados por nivel), que sirven para calibrar los suelos.

## El componente: Human Gateway

| Campo | Valor |
|---|---|
| ID | `human-gateway` |
| Plano | Control |
| Tipo | Código + UI (CLI o web al principio; Slack o Jira como notificación) |

### Responsabilidades
- Cola de `C13 DecisionRequest` con SLA y prioridad.
- Presentar la pregunta, las opciones, el riesgo, el coste, las evidencias enlazadas y la recomendación.
- **Registrar** el `C13 HumanDecisionRecord`: inmutable, firmado con identidad y rol, con su justificación.
- Verificar que quien decide **tiene el rol** para esa decisión. Por ejemplo, un waiver de seguridad necesita el rol `security-approver`.
- Gestionar el SLA vencido: recordatorio y luego cancelación segura. **Nunca hay aprobación implícita por silencio.**

### Evitar que el humano sea el cuello de botella
En un proyecto personal, el humano eres tú. Ya no hay aprobaciones fijas por item: solo llegan escalados. Aun así, sin aprobación por silencio, un escalado sin respuesta deja la rebanada parada.

| Medida | Cómo |
|---|---|
| **Resumen agrupado (*digest*)** | Las decisiones no urgentes se agrupan en un resumen diario (o dos), ordenadas por impacto. Se resuelven en una sesión |
| **Urgentes fuera del resumen** | `critical_security`, `rollback_recommended` y lo que bloquee una release con fecha se notifican al momento |
| **Aprobación por lotes** | Las decisiones del mismo tipo y con la misma recomendación (por ejemplo, 5 escalados del mismo tipo) se pueden aprobar juntas, con un C13 por item generado automáticamente |
| **Presupuesto de atención** | Si las decisiones pendientes superan un umbral, el Workflow Engine deja de admitir items L3+ nuevos (control de admisión), en lugar de acumular cola |
| **Medirlo** | Tiempo de decisión y decisiones por item se miden (motor de métricas). Si crecen, es una señal para ajustar las reglas |


**El Arquitecto toma el código antes de bloquear (0.47.0, ARCH-1).** Cuando el Developer agota sus intentos (FIX-7), la historia no se bloquea ni espera dos horas: en la misma vuelta, el Arquitecto programa él mismo (rol `architect_fix`, el modelo más potente), con los fallos, el contrato real de las dependencias y el código de la mejor entrega, hasta 2 intentos. El orquestador lo supervisa con las mismas reglas (verificación del QE, volver a la mejor entrega, reglas de merge). Solo si el Arquitecto tampoco lo resuelve se bloquea. Una historia ya bloqueada por agotar al Developer se reanuda directamente con el Arquitecto.

**El Arquitecto enseña al Developer (0.48.0, ARCH-2).** Cada vez que el Arquitecto toma el código, entrega también una lección general: cómo reconocer ese tipo de problema, su causa y cómo se resuelve y comprueba. Si su entrega se fusiona, el orquestador la apunta en `qa/lecciones-developer.md` del producto. Desde ahí llega en el encargo del Developer, y en el del Arquitecto que le ayuda, en todas las historias siguientes. Solo se enseña lo que funcionó.

**El verificador ve el código de las pruebas (0.49.0, VER-1).** Cuando algún test falla, el verificador del QE recibe el código de los tests ocultos y de sus dobles. Así puede ver si el fallo está en el propio test y clasificarlo como `test`: entonces FIX-3 lo devuelve al QE para que lo corrija. El Developer y el Arquitecto no ven los tests, así que no pueden arreglarlos.

**Ni el cupo ni un fallo ajeno tiran lo hecho (0.50.0).**
- El aviso «hit your 5-hour limit» se reconoce como pausa por cupo, no como fallo.
- RESUME-2: si un fallo ajeno al código bloquea una historia en desarrollo, se guarda su mejor entrega y se retoma desde ahí, con el Arquitecto si ya lo tenía. Antes se borraba el avance y empezaba de cero.
- WAKE-1: `factory cola --despertar` dice cuándo volver a mirar: al renovarse el cupo o cuando la primera historia bloqueada cumple sus 30 min (antes 2 h).

**El Arquitecto entra también ante entregas mal declaradas (0.51.0).**
- Si el Developer agota las entregas que no pasan la comprobación contra git (EX-03), el Arquitecto toma el código antes de bloquear, como con FIX-7.
- El tipo de cambio (`add`/`modify`) mal puesto ya no es una afirmación falsa: lo sabe git. Sí lo sigue siendo no declarar un fichero, declarar uno inexistente, confundir un borrado o borrar tests sin decirlo.

**La historia completa pasa a producción una sola vez (0.52.0, REL-1; decisión de la persona).**
- Las partes de una historia troceada terminan al fusionarse en pre (dev), con su verificación y la aceptación del PO; en el tablero quedan al 100 % y Finalizadas.
- Las pruebas completas del paso a producción (rendimiento, carga, resistencia de una hora y QE de release) se pasan una sola vez, cuando todas las partes están en pre, y la historia madre sube entera a pro (main). Si fallan, se abre el arreglo como siempre y la historia madre queda bloqueada hasta la versión nueva o el vigilante.
- Las historias que no se trocean siguen igual.

**El despertador (0.53.0, WAKE-1; aprobado por la persona).** Si una vuelta termina sin trabajo inmediato, pero el cupo de Claude está en pausa o hay una historia bloqueada que cumplirá sus 30 min, lanza el flujo `despertador`. Ese flujo espera hasta esa hora, como mucho 5 h 40 min, y relanza la fábrica. Va aparte para no ocupar la fábrica mientras espera, y un despertador nuevo sustituye al anterior. Así no dependemos del cron de GitHub, que se salta casi todas las ejecuciones.

**La web publicada se genera con la app viva (0.54.0, PUB-1; decisión de la persona: «páginas generadas»).**
- GitHub Pages solo sirve ficheros fijos. Si la app monta sus páginas con dependencias vivas, el flujo `pages.yml` ejecuta `qa/generate-pages.py`, que es un fichero de la fábrica.
- El script arranca cada dependencia real con la receta `run` de su contrato grabado y arranca la app (`serve` de `publish.json`; por defecto `npm start`).
- Después descarga las páginas y sus recursos con rutas relativas y comprueba que no son el esqueleto ni les falta lo de `must_contain`.
- Se regenera cada día.

**El Arquitecto entra también cuando lo que no se arregla lo dice la CI o el PO (0.55.0, ARCH-1).** Antes solo entraba si los intentos se agotaban por las pruebas del QE. FACT-11 se bloqueó con «FIX-7: el PO no acepta» sin pasar por él. Ahora la escalera común de remediación (QE, CI y PO) da el código al Arquitecto antes de bloquear. Al relanzar una tarea bloqueada por FIX-7, también la retoma él.

**Vueltas más cortas (0.56.0; decisión de la persona: «aplícalas todas»).** Las cifras salen de FACT-9 a FACT-14: 28 h activas, de las que el Developer se llevó el 46 %; el 59 % de las CI salía en rojo y F6 ocupaba 17,5 de los 22 min de cada entrada en pre.
- El Developer tiene 2 intentos (antes 3) antes de que el Arquitecto tome el código.
- PRE-1: antes de abrir la PR, el orquestador ejecuta F1–F2 en una copia limpia y evalúa sus gates. Si alguna falla, se trata como un rojo de la CI sin esperar a la CI. Si la prueba no se puede hacer, no decide nada.
- REL-2: el rendimiento (F6) no se exige al entrar en pre cada subtarea; se mide al pasar la historia completa a pro.
- La publicación en Pages tiene un límite de 20 min.

**Si al PO le falta prueba en la app, la añade el QE (0.57.0, ACCEPT-5).** Visto en FACT-11: el PO rechazaba 3 criterios de la caché (caducidad y fecha de obtención) porque sus pruebas pasaban, pero ninguna contra la app desplegada. El Developer y el Arquitecto no pueden arreglar eso con código. Ahora, si todos los criterios rechazados carecen de prueba en la app, el orquestador devuelve el trabajo al QE con esos criterios, para que añada pruebas de caja negra (y, si dependen del tiempo, una configuración que lo haga observable). Después se vuelve a verificar y el PO revisa otra vez. Máximo 2 veces por historia.

**Volver a la mejor entrega solo si se midió con las mismas pruebas (0.58.0, FIX-10).** Visto en FACT-11: la «mejor» entrega tenía 0 fallos, pero con las pruebas viejas. Con las nuevas del QE (ACCEPT-5) el código tenía 5. FIX-9 lo devolvía a la «mejor» y daba al Arquitecto los fallos viejos, que no eran de código, así que no cambió nada tres veces. Ahora cada «mejor» lleva la huella de las pruebas con las que se midió; si el QE las ha cambiado, se descarta y se sigue con los fallos actuales.

**Documentación del producto al pasar a producción (0.59.0, DOCS-1; decisión de la persona).** Antes de la PR dev → main de una historia completa, el Developer escribe el README (qué hace, cómo arrancarla, configuración, dependencias, pruebas, estructura y publicación) y `docs/arquitectura.md` y `docs/operacion.md`. El orquestador comprueba que estén completos y que los comandos citados existan, y los lleva a dev con la CI en verde. Sin documentación completa no se pasa a producción.

**Límite a las correcciones de pruebas del QE (0.60.0, FIX-11).** Visto en FACT-11: el verificador culpaba al test y el QE rehacía sus pruebas sin límite, unos 35 min cada vuelta. Ahora el QE puede corregirlas 2 veces. Si el verificador sigue culpando al test, decide el Arquitecto con el código; a menudo lo que el test pide es razonable, por ejemplo que `npm start` funcione en una copia limpia. Sin intentos del Arquitecto, se bloquea con FIX-11, y la siguiente versión lo retoma con él.

**El QE configura la app bajo prueba (0.61.0, APP-ENV-1).** Visto en FACT-11: para probar en la app desplegada «pasada 1 hora, la caché caduca», el QE necesita arrancarla con una caducidad corta, pero el arnés no le dejaba configurar la app. Acababa escribiendo pruebas `native`, y el PO no las cuenta como probadas en la app. Ahora el QE fija variables de entorno de la app en `app.env.json`, dentro de la suite blackbox. La fábrica las aplica al arrancarla; las direcciones de los dobles las sigue poniendo la fábrica. Si la app aún no lee la variable, la prueba falla y el Developer la añade.

**Una versión nueva da cupo nuevo también al QE (0.62.0, RESUME-3).** Visto en FACT-11: al reanudarse con una versión nueva, conservaba agotadas las veces que el QE puede añadir pruebas en la app (ACCEPT-5) y corregir sus pruebas (FIX-11). Por eso el rechazo del PO por falta de pruebas en la app volvía a ir al código. Ahora, como ya pasaba con los intentos del Developer, la reanudación las pone a cero.

**Integrar preproducción antes de entregar (0.63.0, SYNC-1).** Visto en FACT-11: la subtarea empezó antes de que entraran FACT-14 y FACT-15, y al entregarla su PR chocaba con dev en 4 ficheros. GitHub no lanza la CI en una PR con conflictos y la fábrica esperaba una hora; al agotarse, bloqueaba la subtarea como fallo del producto y la reanudación la empezaba de cero. Ahora, antes de entregar, la fábrica trae dev a la rama del item:
- Si se fusiona sola, entrega.
- Si choca, el Arquitecto resuelve los conflictos conservando lo de los dos lados, y el QE y el PO vuelven a verificar el resultado.
- Tras 2 intentos sin resolverlo, se bloquea con SYNC-1.

**Un bloqueo de la CI no tira lo aceptado (0.64.0, RESUME-4).** Visto en FACT-11: QE y PO ya la habían aceptado, pero la CI agotó su tiempo («timeout») y eso cuenta como problema del producto. El bloqueo borraba el punto de reanudación y la subtarea volvía a empezar por el análisis. Ahora ese bloqueo guarda la entrega como la mejor, y la siguiente versión sigue en desarrollo desde ahí.

**El suelo tampoco exige rendimiento en preproducción (0.65.0).** Visto en FACT-11: con el rendimiento medido solo al pasar a producción (0.56.0), el evaluador quitaba esas gates y trinquetes en dev, pero no las entradas del suelo. Así, «suelo:load_p95_ms: falta» y otras cinco dejaban la CI en rojo sin que el código pudiera arreglarlo. Ahora también se quitan del suelo en dev; en producción se siguen exigiendo.

**La documentación ya no tumba el paso a producción (0.66.0).** Visto en FACT-1, en el primer paso a producción con DOCS-1. Después de que el Developer escribiera la documentación, la fábrica deshace lo que haya tocado fuera de README y docs/. Para saber qué era, leía `git status --porcelain` con una salida recortada, que se comía la primera letra («EADME.md»). La orden fallaba y la vuelta entera se caía. Ahora usa listas de nombres limpias (`git diff --name-only` y `ls-files --others`): restaura lo modificado y borra lo nuevo.

**Los arreglos de rendimiento del paso a producción los juzga la CI de producción (0.67.0, REL-3).** Visto en FACT-1: el paso a producción falló solo por la memoria en la prueba de resistencia y abrió FACT-1-fix1. Esa prueba solo corre al pasar a producción, así que en dev el QE no podía comprobarla. Marcaba el requisito como «no verificado» y pedía escalar, y el código fue y vino durante más de 3 horas. Ahora, si el paso a producción falló solo por métricas de rendimiento y en el arreglo pasa todo lo que sí se ejecuta en dev (pruebas, verificador, trampas, ningún requisito en rojo), el orquestador lo entrega. Lo juzga la CI del paso a producción, que se repite entera. Un arreglo por cualquier otra cosa sigue necesitando el visto bueno del QE.

**Rendimiento a la medida del producto (0.68.0, SIZE-1; decisión de la persona).** Las pruebas de rendimiento del paso a producción duraban lo mismo para una web pequeña que para una API grande: más de 1 h 30 min, con 1 h solo de resistencia. Ahora, antes de esas pruebas, el Arquitecto y el QE estiman el tamaño del producto (S, M, L o XL) y, si no coinciden, gana el mayor. Las duraciones salen de ese tamaño: S ≈ 25 min de rendimiento (resistencia de 15 min), M ≈ 50 min, L ≈ 1 h 30 min como hasta ahora, XL ≈ 2 h 45 min. Los umbrales de calidad no cambian.

**El Developer sabe de diseño (0.69.0, UI-1; petición de la persona).** FACT-1 llegó a producción funcional y accesible, pero con el aspecto por defecto del navegador. El Developer, y el Arquitecto cuando toma el código, llevan ahora conocimientos de diseñador UX/UI sénior de frontend: tokens, tipografía, maquetación, gráficos editoriales, estados y una revisión final como diseñador. Pendiente: una revisión visual con capturas.

**Autoaprendizaje de la herramienta (0.70.0, LEARN-1; petición de la persona).** La fábrica aprende de su propio uso: bloqueos, tiempo y tokens por agente. Cada llamada a un agente guarda tokens, duración y coste, y la entrega de cada historia muestra el reparto por agente. Las mejoras se hacen sin bajar calidad, estabilidad ni escalabilidad, y amplían el alcance de forma acumulativa, con versión, prueba y apunte. La regla está en el README («Autoaprendizaje») y en CLAUDE.md.

**Pruebas del QE omitidas (0.71.0, SKIP-1).** FACT-19 se bloqueó con 8 de 9 requisitos en verde. Una prueba del QE se omitía y la fábrica se la devolvía al Developer, que no ve esas pruebas. Ahora, si nada falla pero alguna prueba del QE se omite y deja un requisito sin verificar, la prueba vuelve al QE con la lista de las omitidas para que la haga ejecutable en esa fase. Sigue el mismo tope que las demás correcciones del QE: 2, y después decide el Arquitecto.

**Lo que no se mide en dev se aplaza a producción (0.72.0, SKIP-2; decisión de la persona).** A veces una prueba del QE sigue omitida después de sus 2 correcciones, todo lo demás pasa y el verificador está conforme. En ese caso la prueba se aplaza al paso a producción en vez de bloquear. Queda apuntada (`deferred_to_release`) y el PO no juzga sus criterios en dev. El QE de la release la recibe como «pendiente de comprobar en pro»: si una gate la contradice, es `FAIL`; si ninguna la mide, lo anota como riesgo bajo. La persona eligió esta opción sabiendo que hoy la release no mide ese límite concreto.

**La vuelta no se corta a mitad (0.73.0, TIME-1).** GitHub corta cada vuelta de la fábrica a los 330 minutos. Si el corte llegaba a mitad de una llamada larga a un agente, el item volvía a empezar por el análisis. Ahora, en GitHub, la fábrica no empieza una llamada que, tardando su tiempo máximo, acabaría pasado el minuto 320 de la vuelta. Se para como con el cupo de Claude: la rama y el estado quedan guardados, Jira lo dice y el despertador lanza la siguiente vuelta a los pocos minutos, que sigue en ese paso.

**Una herramienta que no pudo medir se relanza (0.74.0, CI-RETRY-1).** Si la CI del producto falla solo porque una métrica que mide una herramienta quedó «sin evidencia» (vulnerabilidades, secretos, SBOM, licencias), la fábrica relanza una vez los trabajos en rojo antes de devolver la parte a nadie. Por ejemplo, opengrep a veces no puede bajar sus reglas. Si vuelve a fallar, sigue el camino de siempre.

**Una batería del QE que no llega a ejecutarse vuelve al QE (0.75.0, SUITE-1).** Si la app arranca pero las pruebas de caja negra del QE no dejan informe, ningún cambio del Developer puede arreglarlo. La parte vuelve al QE con la salida de pytest y una lista de causas típicas, con el mismo tope que las demás correcciones del QE: 2, y después decide el Arquitecto. La salida de pytest se escribe ahora sin búfer, para que haya algo que leer aunque el contenedor muera a mitad.

**Cada tipo de fallo de un agente lleva su propia cuenta (0.76.0, COUNT-1).** Un corte por tiempo o un fallo de la infraestructura no cuenta como «salida no válida»: esta solo se considera repetida (EX-09) si el agente da dos veces una respuesta sin el formato esperado. Las dos cuentas vuelven a cero cuando la parte se reanuda con una versión nueva.

**Los aprendizajes que se repiten se vuelven automáticos (0.77.0, LEARN-2).** Cuando un fallo repite un aprendizaje ya apuntado, se añade una prueba general que cubre todos los casos. Por ejemplo, todo contador debe decir si vuelve a cero al reanudar (`RESUME_RESETS`) o si se conserva a propósito (`RESUME_KEEPS`). **HANG-1:** cuando un agente se corta por tiempo, el aviso incluye los procesos que seguían en marcha en su contenedor, para saber en qué se quedó colgado.

**El vigilante reintenta a los 30 minutos (0.78.0, UNBLOCK-2; decisión de la persona).** Una parte bloqueada con la misma versión de la fábrica se reintenta a los 30 minutos, no a las 2 horas, con el mismo tope de 2 reintentos por versión. En FACT-16, cada bloqueo costaba 2 horas de espera.

**Si el Arquitecto culpa a las pruebas del QE, van al QE (0.79.0, HELP-4).** Cuando el Arquitecto, al ayudar al Developer, concluye que el fallo está en las pruebas del QE, lo marca (`qe_tests_wrong`). Entonces el orquestador devuelve las pruebas al QE con esa explicación, sin gastar otro intento del Developer. El QE las corrige, o explica por qué son correctas. Se aplica el mismo tope que a las demás correcciones del QE (2). Después vuelve el camino de siempre.

**Si el agente se cae con un modelo, se repite con otro (0.80.0, CRASH-1).** Cuando el contenedor del agente termina con 139 (el cliente de Claude Code se cae sin dejar mensaje), la tarea no se reintenta con el mismo modelo, que volvería a caerse. Se repite con el siguiente: de Fable a Opus. Hasta ahora, siempre que ha pasado ha sido con Fable.

**Relanzar la comprobación sin permiso de Actions (0.81.0, CI-RETRY-2).** Si el token de la fábrica no puede relanzar una ejecución de la CI (`gh run rerun`), se cierra y se reabre la PR. Así GitHub vuelve a lanzar la CI con el permiso de las PR, que la fábrica sí tiene. Antes, ese fallo bloqueaba la parte como error interno (FACT-24).

**Los fallos ajenos al código van al QE, y el QE sabe qué falló (0.82.0, FIX-3 ampliado y FIX-12).** Si el verificador atribuye los fallos a las pruebas, solas o mezcladas con el entorno (`QE_CAUSES`), los corrige el QE, no el Developer. Cuando el QE corrige sus pruebas recibe los hallazgos del verificador, prueba a prueba (`test_findings`). Antes los corregía sin saber qué había fallado.

**Reanudar con quien puede arreglarlo (0.83.0, RESUME-4).** Al reanudar una parte bloqueada con una versión nueva, si todo lo que vio el verificador en su último informe es de las pruebas del QE (o del entorno), la parte se reanuda con el QE y esos hallazgos. Antes se reanudaba con el Arquitecto, que no puede arreglar las pruebas.

**Pruebas que no se rompen (0.84.0, LOCATE-1).** Las pruebas del QE localizan los elementos de la página solo por su papel accesible, su texto visible o una marca de prueba (`data-testid`) que el QE declara y el Developer recibe. Las que buscan por nombre de estilo, id, posición o estructura se rechazan antes de ejecutarse: la spec no fija esos detalles y fallaban con código correcto. `factory analisis` da las cifras de una generación (LEARN-3).

**La fábrica mira la página (0.85.0, VISUAL-1).** Mientras la app está arrancada para las pruebas, la fábrica la abre a 375 y 1280 px, hace capturas y comprueba que nada se sale por la derecha, que no hay textos largos repetidos y que ningún texto se pisa con otro. Lo que se ve mal vuelve al Developer (sin pasar por el Arquitecto) y el PO mira las capturas al aceptar. Nunca bloquea: tras 2 vueltas se entrega con aviso.

**Vigilante de cuelgues (0.86.0, HANG-2 y CRASH-2).** Cada agente deja un latido cada vez que usa una herramienta. Si pasa 15 min sin ninguna, se corta (antes se esperaba la hora entera) y el motivo dice qué seguía en marcha. Si el cliente se cae, el motivo dice cuánta memoria usaba.

**De quién es el fallo (0.87.0, TRIAGE-1).** Antes de que el Arquitecto tome el código (hasta 1 h), un repaso corto y barato decide de quién es la culpa. Si es de las pruebas del QE o de su entorno, vuelven al QE con los fallos; si es del código o no está claro, sigue el Arquitecto.

**Dos partes a la vez (0.88.0, PAR-1).** Si dos partes de la cola están listas y no dependen una de otra, la fábrica las construye a la vez, cada una en su propia copia del producto. Las pruebas con la app arrancada van por turnos. Si se acaba el cupo o el tiempo de la vuelta, las dos guardan lo suyo y se sigue en la siguiente vuelta.

**La comprobación visual avisa si no da resultado (0.89.0, VISUAL-2).** Si la comprobación visual no deja medidas ni capturas, la fábrica lo apunta y lo avisa en vez de seguir como si todo estuviera bien.

**El hueco libre no espera (0.90.0, PAR-2).** Cuando una parte en paralelo termina, su hueco coge enseguida la siguiente parte lista, sin esperar a que acabe la otra.

**Habilidades de diseño y guía de la petición (0.91.0, DESIGN-1).** Quien programa tiene habilidades de diseño revisadas. Si pides algo visual, adjunta un documento cuyo nombre empiece por `guia-diseno` con paleta, tipografías y referencias: llega tal cual al Developer de cada parte.

**La prueba previa empieza con cada entrega (0.92.0, PRE-2).** El lint y la mutación se comprueban mientras el QE verifica. El PO solo juzga código que ya los pasa.

**La guía de diseño viaja siempre adjunta (0.93.0, DESIGN-2).** Con `factory pedir --archivo guia-diseno.md`, la guía queda como adjunto aunque sea corta.

**Publicar no es una gate, tampoco al fusionar (0.94.0, RELEASE-12).** Un fallo al publicar en Pages no impide pasar a producción. Si el paso a producción de una historia falla, esa historia se bloquea y la fábrica sigue con las demás.

**Menos Fable, menos intentos (0.95.0, COST-1 y BLOCK-1).** El Arquitecto que programa usa Opus y hace un intento por vuelta. Fable solo da la segunda opinión cuando el QE duda. `factory analisis` cuenta cada bloqueo por su causa real.

**Una cifra de datos vivos no se fija (0.96.0, LIVE-1).** Si citas un dato en una petición o guía, la fábrica lo toma como ejemplo. Las pruebas lo comparan con los datos que sirve la app, porque el INE lo actualiza.

**Si dev avanza durante la CI, se entrega otra vez (0.98.0, PAR-3).** Cuando otra parte entra antes, la fábrica trae los cambios y vuelve a entregar sola.

**La cola no reinicia la copia de otra parte (0.99.0, COPY-1).** Con dos partes a la vez, cada una conserva su trabajo hasta entregarlo.

**Una caída del agente dice qué pasaba (0.100.0, CRASH-3).** El motivo de la caída incluye qué programas corrían y cuánto disco temporal quedaba.

**Una prueba del QE que no se ejecuta vuelve al QE (0.101.0, RUN-1).** Si una prueba declarada no aparece en los resultados, la corrige quien la escribió.

**Una prueba puede cubrir varios escenarios (0.102.0, TRACE-2).** Si todos son del mismo criterio, la estrategia del QE es válida.

**Las rebanadas no recortan la entrega (0.103.0, SCOPE-1).** Cada parte se construye y se verifica con todos sus criterios, aunque la spec venga en rebanadas.

**Ningún agente pasa de 30 minutos y las partes son más pequeñas (0.104.0, TIME-1 y SMALL-1).** Decisión de la persona: cada llamada dura como mucho 30 minutos y cada parte tiene 4 criterios como mucho.

**Una parte pendiente demasiado grande se vuelve a trocear (0.105.0, RESPLIT-1).** La parte vieja queda sustituida y se cierra sola cuando terminan sus trozos.

**La prueba previa dice exactamente qué arreglar (0.106.0, DETAIL-1).** Junto a cada cifra que falla van el fichero, la línea y el aviso, mutante o rama concreta; nadie tiene que volver a medir.

**El PO sabe que las capturas usan datos simulados (0.107.0, SHOTS-1).** No rechaza por cifras inventadas de las pruebas; juzga el aspecto y el comportamiento.

**Una fábrica más ligera (0.108.0, LIGHT-1 a LIGHT-4).** Decisión de la persona: el QE corrige sus pruebas con Sonnet y como mucho 2 veces por parte; un arreglo solo de estilo, cobertura o mutación no repite la caja negra; y el vigilante desbloquea a los 10 minutos.

**Lo oculto para lectores de pantalla no cuenta como texto que se pisa (0.109.0, SRONLY-1).** La comprobación visual mide solo lo que se ve.

**Un corte por tiempo dice de verdad qué seguía en marcha (0.110.0, TOP-1).** La pista «seguía en marcha» nunca se guardaba porque la orden a Docker fallaba; ya funciona.

**La mutación global tiene un margen del 1 % (0.111.0, MUT-1).** Decisión de la persona: el producto puede quedar hasta un 1 % por debajo de su mejor marca; lo nuevo sigue necesitando el 90 %.

**Un ID citado con su texto sigue valiendo (0.112.0, CITE-1).** Si un agente cita «SC-X-1-1-1: descripción», cuenta el ID.

**Correcciones del QE más fiables (0.113.0, QEFIX-1 y KEEP-1).** Decisión de la persona: la última corrección del QE va con Opus, y ninguna corrección puede tocar una prueba que ya pasaba.

**Una versión nueva repone las correcciones del QE (0.114.0, QUOTA-1).** Los desbloqueos de la misma versión siguen sin reponerlas.

**Ningún agente lanza la mutación y el cupo del QE cuenta por versión (0.115.0, SLOW-1 y QUOTA-2).**

**El QE corrige con el mapa real de la app y las pruebas que ya pasaban se restauran solas (0.116.0, MAP-1 y KEEP-2).**

**Las marcas que el QE necesita al corregir las pone el Developer (0.117.0, NEWMARK-1).**

**Las pruebas del QE con ayudantes inexistentes se devuelven antes de ejecutarse (0.118.0, UNDEF-1).**

**Un criterio citado solo con su texto se reconoce (0.119.0, CITE-2).**

**Al corregir, el QE no pierde cobertura y puede usar las marcas que la app ya tiene (0.120.0, COVER-1 y MARKS-2).**

**Tras un rechazo, la estrategia del QE la repite Opus, con 3 intentos (0.121.0, RETRY-1).** Decisión de la persona.

**Al corregir, el QE ve las pruebas de partes anteriores que ya pasaron (0.122.0, PRIOR-1).**

**Lo que no llegó a ejecutarse nunca se aplaza a producción (0.123.0, DEFER-1).**

**Con el cupo gastado, cada desbloqueo da al QE una corrección más (0.124.0, EXTRA-1).** Decisión de la persona.

**Un fichero de pruebas que el QE quitó no vuelve (0.125.0, GONE-1).**

**Una corrección del QE no pierde la configuración de la app (0.126.0, KEEP-3).** Decisión de la persona.

**La prueba previa dice qué prueba unitaria falla o es inestable (0.127.0, UNIT-1).**

**Un aplazamiento a producción termina cuando sus pruebas ya pasan (0.128.0, DEFER-2).**

**La prueba previa dice qué pruebas impiden medir la mutación (0.129.0, DRY-1).**

**La corrección del QE se ensaya contra la app antes del verificador (0.130.0, REHEARSE-1).** Decisión de la persona.

**Cifras por comprobación y de quién fue cada fallo (0.131.0, GATE-FIG-1, idea de gdd).** Decisión de la persona; apagada hasta acabar las historias en curso.

**Relevo al tercer fallo de la misma comprobación (0.132.0, REPEAT-1, idea de gdd).** Apagado hasta acabar las historias en curso.

**Cada prueba nueva del QE debe fallar sin el cambio (0.133.0, PROVE-1, idea de gdd).** Apagado hasta acabar las historias en curso.

**Un conflicto al fusionar la PR se trata como «dev avanzó» (0.134.0, MERGE-CONFLICT-1).**

**Zonas de riesgo (0.135.0, ZONE-1, idea de gdd).** La persona declara la zona protegida de cada producto (`protected_paths`); la confianza de las demás solo se propone. Apagado hasta acabar las historias en curso.

**Dominio de negocio del producto (0.136.0, DOMAIN-1).** La persona lo elige al dar de alta el producto, de la lista cerrada de `src/factory/quality/domains.py`; las pruebas de cada dominio las propuso Claude.

**Pruebas del dominio, una vez por producto (0.137.0, DOMAIN-1).** Decisión de la persona; aprueba también las pruebas propuestas para cada dominio.

**Una parte sustituida y terminada cuenta como trabajo pendiente (0.138.0, REPLACED-2).**

**La fábrica declara las marcas que el QE usa sin declarar (0.139.0, MARK-AUTO-1).**

**La CI en rojo dice qué prueba falla (0.140.0, E2E-1).**

**Sin prueba en la app, el QE la añade antes de entregar (0.141.0, ACCEPT-6).**

**Borrar una carpeta temporal nunca bloquea una parte (0.142.0, TEMP-1).**

**La prueba previa no se corta en silencio (0.143.0, TIME-2).** Límite de 45 min por fase.

**Una PR con conflictos no espera la CI (0.144.0, WAIT-1).** Se trae dev y se entrega otra vez.

**La prueba previa cortada aprovecha lo medido (0.145.0, PART-1).** No se repite al entregar el mismo código; límite de 30 min por fase.

**La fase cortada guarda lo medido (0.146.0, KEEP-1).** Se le pide parar antes de matarla.

**Sin máquinas dormidas (0.147.0, COST-1).** Sin despertador: lo despierta el cron de cada 15 min.

**Desbloqueo sin esperar a la otra parte (0.148.0, UNBLOCK-3).** El hueco libre mira las bloqueadas cada 2 min.

**Cualquier rechazo de unión con la rama atrasada es un choque (0.149.0, MERGE-CONFLICT-2).**

**El aviso de marca nueva propone las parecidas (0.150.0, MARK-HINT-1).**

**Lo que llega de dev no es de quien entrega (0.151.0, CLAIM-2).**

**Los ficheros de la fábrica no bloquean al traer dev (0.152.0, MERGE-UNION-1).**

**Un cambio en el doble solo cuenta si la app lo pide después (0.153.0, SEEN-1).**

**Los `import *` entre pruebas ya no esconden ayudantes que no existen (0.154.0, STAR-1).**

**Cada choque nuevo con dev tiene sus propios intentos (0.155.0, SYNC-2).**

**Un fallo de GitHub al bajar el estado no se toma por «no hay estado» (0.156.0, STATE-1).**

**Una marca compuesta cuenta como familia (0.157.0, MARK-FAMILY-1).**

**Bloqueada por un choque con dev, se reanuda en la integración (0.158.0, SYNC-3).**

**La prueba previa avisa en cuanto una fase sale en rojo (0.159.0, FAST-1).**

**Una repetición no miente por lo que hizo el intento rechazado (0.160.0, CLAIM-3).**

**Una CI en marcha se espera más de una hora (0.161.0, WAIT-2).**

**La mutación local reutiliza lo ya probado (0.162.0, INCR-1).**

**El estado se guarda en partes (0.163.0, STATE-2).**

**La mutación local parte de lo que ya probó la CI (0.164.0, INCR-2).**

**El QE lee las tablas celda a celda (0.165.0, CELL-TEXT-1).**

**La ruta de una prueba es relativa a su suite (0.166.0, PATH-1).**

**Las pruebas guardadas un nivel de más se recolocan (0.167.0, PATH-2).**

**Guardar el estado se reintenta (0.168.0, STATE-3).**

**Pruebas de navegador en la prueba previa local (0.169.0, UI-PRE-1).** Decisión de la persona del 27-12: F7 se ejecuta en local antes de la mutación; la fase instala el navegador.

**Cada tarea deja la mutación global como la encontró (0.169.0, FOUND-1).** Decisión de la persona del 27-12: además del margen del 1 % de la mejor marca (MUT-1), la nota no puede quedar por debajo de la que tenía el producto al empezar la tarea (margen de medida 0,05 %).

**El repaso de culpa va antes de reanudar (0.170.0, TRIAGE-2).** Una parte que agotó al Developer no vuelve al Arquitecto sin que antes se repase si el fallo es de las pruebas; el QE sabe cómo esperar a que un cambio termine (WAIT-1).

**Diagnóstico comprobado para una parte (0.171.0, DIAG-1).** Quien mantiene la fábrica puede dejar escrito que el fallo de una parte es de sus pruebas, tras reproducirlo; al reanudar, el QE las corrige con ese texto. No sirve para tocar el producto.

**El PO ve también las páginas que no son la portada (0.172.0, SHOTS-1).**

**Mejoras aprobadas por la persona el 27-12 (0.173.0).** Seguir mientras el fallo sea otro (PROGRESS-1, hasta 4 vueltas de más); la vuelta espera el desbloqueo corto (WAKE-2; desde 0.178.1 también cuenta al decidir si se lanza la siguiente, WAKE-3); veredicto sin agente con todo en verde (GREEN-1); un criterio, una comprobación (SMALL-2).

**Mejoras aprobadas por la persona el 27-12, segundo lote (0.174.0).** Ayudantes de prueba de la fábrica (KIT-1); el QE corrige sobre sus pruebas y devuelve solo lo que cambia (PATCH-1); el verificador ve la app en el momento de cada fallo (EYES-1).

**Integración en la prueba previa local (0.179.0, INT-1).** F3 se ejecuta en local tras el análisis y antes del navegador y la mutación, y cada prueba de integración que falla llega con su nombre y su motivo. El modo sin conexión se prueba con la app abierta como página segura (SECURE-1).

**DECL-1 (0.175.0).** Una prueba declarada en `tests_skipped_or_modified` cuenta si empieza por la ruta del fichero, aunque después describa el caso con otras palabras.

**PATH-2 (0.176.0).** La ruta de una prueba es relativa a su suite; la fábrica quita la suite si va delante y no la muestra pegada a la ruta.
