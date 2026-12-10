# Registro de aprendizaje de la fábrica

**Para qué sirve:** cada vez que la fábrica falla mientras genera un producto, el fallo se **arregla** y se **apunta aquí**. Al terminar la generación, este registro se analiza para sacar aprendizajes, arreglos pendientes y mejoras.

El [CHANGELOG](CHANGELOG.md) dice *qué cambió* en cada versión. Este registro dice *por qué hizo falta*: qué se vio, cuál era la causa de fondo y qué enseña.

## Cómo se rellena

**Al ocurrir un fallo:** se añade una entrada a la generación en curso, en este orden:
1. **Qué se vio:** el síntoma, tal como lo vio la persona o la fábrica (ticket, comentario, registro).
2. **Causa raíz:** la de verdad, no el síntoma.
3. **Arreglo:** la versión que lo corrige (`vX.Y.Z`), o «pendiente».
4. **Aprendizaje:** la regla general que deja, aplicable más allá de este caso.
5. **Tipo:**
   - `fábrica`: fallo del código del orquestador.
   - `agente`: un agente no siguió su contrato y la fábrica no lo absorbió.
   - `regla`: una regla de decisión faltaba o era incorrecta.
   - `plataforma`: GitHub, Jira o Claude se comportan distinto de lo esperado.

**Al cerrar la generación:** se escribe su análisis con estas partes:
- **Patrones:** fallos que se repiten.
- **Arreglos pendientes.**
- **Mejoras propuestas.**
- **Cifras:**
  - número de paradas;
  - cuántas fueron fallos de la propia fábrica y cuántas de la historia;
  - tiempo de trabajo.

Las mejoras aprobadas se convierten en versiones nuevas.

---

## Generación 1 — ine-explorer, a partir de FACT-1 (desde 2026-12-08)

| # | Fecha | Qué se vio | Causa raíz | Arreglo | Aprendizaje | Tipo |
|---|---|---|---|---|---|---|
| 1 | 12-08 | `factory nube configurar` falla con HTTP 422 | GitHub no admite variables de Actions que empiezan por `GITHUB_` | v0.11.1 | Comprobar las restricciones de nombres de la plataforma antes de elegir un nombre | plataforma |
| 2 | 12-08 | FACT-1 troceado dos veces (FACT-8..14 duplicados) | El buscador de Jira tarda unos segundos en ver las etiquetas recién puestas | v0.11.2 | Nunca fiarse del buscador para el estado recién escrito: leer el ticket directamente | plataforma |
| 3 | 12-08 | FACT-16 parado por `.env.example`; el Arquitecto repitió el mismo error | El `.env` estaba prohibido sin matices, y el reintento no recibía el motivo del rechazo | v0.13.0 | **Todo reintento debe llevar los motivos del rechazo** | regla / fábrica |
| 4 | 12-08 | FACT-23 parado «sin motivo registrado» | El harness del QE tardó más de 30 min; su reintento iba a «escalar» sin motivo y el motivo se recortaba a 300 caracteres | v0.14.0 | Cada paso con agente necesita su propio tiempo máximo y su propio reintento. Un motivo nunca puede quedar vacío | fábrica |
| 5 | 12-09 | FACT-2..7 parados: el PO y el QE no convergen en 3 rondas | El PO concretaba de más (cifras sin fuente) y el QE pedía el contexto como requisito | v0.15.0 | Hacen falta reglas de desempate. El contexto no es un requisito, y lo que no tiene fuente se declara como supuesto | regla / agente |
| 6 | 12-09 | FACT-2 parado sin motivo en Jira | El aviso con el motivo pasaba de 32 000 caracteres y Jira lo rechazaba sin que nadie se enterase | v0.15.1 | Recortar todo lo que se envía a un sistema externo, y poner el motivo en el mensaje que siempre sale | plataforma |
| 7 | 12-09 | FACT-2 parado: «fuera de qa/phases» con cientos de ficheros | Al probar sus scripts, el QE dejó cachés y entornos en `.scratch/` | v0.16.0 | Lo que un agente deja sin declarar fuera de su carpeta son restos: se limpian, no se escalan | agente / fábrica |
| 8 | 12-09 | FACT-3 y FACT-4: «Estrategia del QE inválida dos veces» | La spec tenía dos rebanadas y el QE solo cubrió la primera. El reintento iba a ciegas (otra vez el punto 3) | v0.16.0 | Decirle al agente explícitamente qué tiene que cubrir. El aprendizaje del punto 3 no se aplicó en todos los reintentos | agente / fábrica |
| 9 | 12-09 | La fábrica solo arrancó una vez sola en un día | El cron de GitHub Actions se salta casi todas las ejecuciones programadas | v0.17.0 | No depender del cron: cada vuelta lanza la siguiente si queda trabajo | plataforma |
| 10 | 12-09 | La vuelta termina con `IsADirectoryError` y no lanza la siguiente | La limpieza del punto 7 no sabía borrar carpetas (el QE dejó un repositorio git de prueba) | v0.17.1 | Un error en un item no debe tumbar toda la vuelta: se escala ese item y se sigue. Probar los arreglos con casos reales (carpetas, repositorios anidados) | fábrica |
| 11 | 12-09 | FACT-3 parado: «bad object» | La vuelta del punto 10 murió sin subir su rama, y la siguiente retomó el avance guardado apuntando a commits que ya no existían | v0.17.2 | Guardar la rama ante cualquier corte. Al retomar, comprobar que el avance guardado sigue siendo válido | fábrica |
| 12 | 12-09 | FACT-2 parado otra vez: «falta» en la spec | El QE pide como «falta» cosas que él mismo reconoce como posible contexto (web en español, pública y sin cuentas). El desempate solo quita lo que no tiene fuente | v0.19.0 | El desempate no cubre lo que «falta» cuando es dudoso | regla / agente |
| 13 | 12-09 | FACT-5 parado en la verificación: «No such file or directory: .venv/bin/python3» | Al copiar el producto para las pruebas ocultas se seguían los enlaces, y los entornos virtuales que dejan los agentes los tienen rotos | v0.18.1 | Copiar los enlaces como enlaces y no llevar los borradores de los agentes. Los restos que git ignora también afectan | fábrica |
| 14 | 12-09 | FACT-4 parado otra vez por «falta» | Igual que el punto 12: el QE pide un caso negativo de la caché y reconoce que «es una deducción mía, no una frase literal de la fuente» | v0.19.0 | Se confirma el patrón del punto 12: lo que «falta» sin cita literal bloquea igual que lo que falta de verdad. Las citas sí eran literales; lo dudoso era la deducción, así que el QE tiene que separar «la fuente lo pide» de «lo deduzco yo» | regla / agente |
| 15 | 12-09 | Cada historia vuelve a preparar los scripts de calidad (30–60 min cada vez) | La herramienta de trabajo y los scripts solo cuentan cuando llegan a dev, y ninguna historia ha llegado aún | pendiente | Lo común a todas las historias de un producto (herramientas y scripts) debería integrarse en dev una vez, antes de la primera historia | fábrica |
| 16 | 12-09 | ✅ El arranque encadenado funciona: la vuelta terminó y lanzó la siguiente sola | — | v0.17.0 | — | — |
| 17 | 12-09 | Una vuelta terminó con «cola vacía» y no lanzó la siguiente | Retuve las historias poniéndoles la etiqueta mientras acababa la vuelta vieja, y la comprobación final no las vio. Quitar una etiqueta en Jira no despierta a la fábrica: solo lo hace el cron, que no es fiable | pendiente | Hace falta algo que despierte a la fábrica cuando una persona quita la etiqueta (un aviso de Jira o la propia `factory`) | plataforma / fábrica |
| 18 | 12-09 | FACT-7 parado: la spec de accesibilidad es más estricta y más estrecha que la fuente (cualquier animación; zoom en un solo tamaño) | PO y QE discrepan en cuestiones técnicas que ninguno de los dos tiene autoridad para zanjar | v0.20.0 | Decisión del usuario: las cuestiones técnicas las resuelve el Arquitecto, no una persona. Antes de escalar una disputa, que arbitre el rol con autoridad sobre el tema | regla |
| 19 | 12-09 | ✅ FACT-3 y FACT-6 llegan por primera vez a la verificación con código escrito | — | — | — | — |
| 20 | 12-09 | FACT-3 y FACT-4 parados en la verificación: «PermissionError» al borrar la carpeta temporal | Los contenedores de las pruebas dejan ficheros de root en la copia, y la fábrica (sin root) no puede borrarlos | v0.20.1 | Lo que crea un contenedor se limpia con un contenedor. Un fallo al limpiar nunca debe invalidar un resultado | fábrica |
| 21 | 12-09 | FACT-5: las 7 pruebas acaban en «error» y el QE escala sin saber por qué | La herramienta solo guardaba «error», sin el motivo ni el registro de la app. El QE no pudo diagnosticar; sospechaba que faltaba compilar antes de arrancar | v0.20.1 | Todo resultado negativo debe llevar su porqué (mensaje del test y registro de la app). Si la app no arranca, es trabajo del Developer y no motivo para escalar | fábrica / agente |
| 22 | 12-10 | Las seis historias llegan a las pruebas ocultas, la app arranca, pero las pruebas de caja negra dan «error» sin informe | El contenedor del kit del QE corre con el uid 1000 y el runner de GitHub con el 1001: el contenedor no podía escribir su informe en la carpeta de salida. En local los dos uid coinciden, así que las pruebas locales no lo veían | v0.20.2 | Las pruebas de la fábrica deben reproducir el entorno real (otro usuario, otra máquina). Cuando falta un informe, guardar siempre la salida de la herramienta | fábrica |
| 23 | 12-10 | El QE recomienda ESCALATE cuando todo da «error» | Sin motivo en los resultados (punto 21) no puede saber de quién es el fallo | v0.20.1–0.20.2 | Un verificador sin datos solo puede escalar: darle siempre el porqué | fábrica / agente |
| 24 | 12-10 | ✅ Primera vez que las pruebas ocultas se ejecutan de verdad contra el código (FACT-2: fallos reales que vuelven al Developer) | — | v0.20.2 | — | — |
| 25 | 12-10 | FACT-2 parado: «Afirmaciones falsas del Developer repetidas» | El Architect concedió `src/ine_explorer/**/*.py` y la fábrica no aceptaba `src/ine_explorer/web.py`: su comprobación no trataba `**/` como «cero o más carpetas». Además, el reintento del Developer no recibía el motivo y el mensaje decía «afirmaciones falsas» | v0.21.0 | Las reglas de rutas tienen que entender los patrones igual que quien los escribe (git o glob). **Tercera vez** que un reintento va sin motivo (puntos 3, 8 y este): hay que revisar *todos* los reintentos, no solo el que falla | fábrica |
| 26 | 12-10 | FACT-4: pruebas nativas en `tests/_qe_hidden/tests/_qe_hidden` | El QE escribió la ruta con la carpeta incluida y la fábrica la volvió a anteponer | v0.21.0 | Aceptar las dos formas de ruta, en vez de esperar que el agente adivine la convención | fábrica |
| 27 | 12-10 | FACT-4: «Playwright: Executable doesn't exist» | El navegador se instaló como root en `/root/.cache` y el kit corre con el usuario `qe` | v0.21.0 | Instalar las herramientas en una ruta común y legible por cualquier usuario | fábrica |
| 28 | 12-10 | FACT-3 parado en la última ronda: «quote_not_found» | El PO escribió una cita que no está en la fuente justo en la última ronda, y eso se escalaba sin más | v0.21.0 | Lo que no tiene cita literal se quita, igual que lo que no tiene fuente (SPEC-5) | regla |
| 29 | 12-10 | Cada historia vuelve a elegir el stack y a preparar los scripts (FACT-3: ~35 min) | Igual que el punto 15: nada llega a dev | pendiente | Sigue pendiente: es el mayor coste de tiempo | fábrica |
| 30 | 12-10 | Dos vueltas rotas entre las 5 y las 8 de la mañana (error 503 de Jira); tampoco pude quitar etiquetas | Jira Cloud tuvo una caída temporal, la fábrica no reintentaba y la comprobación final de la vuelta cortaba la cadena | v0.21.1 | Toda llamada a un servicio externo reintenta los errores pasajeros (429 y 5xx). Si no se sabe si queda trabajo, lanzar otra vuelta igualmente | plataforma |
| 31 | 12-10 | FACT-5: las pruebas fallan con «MCP_CONTROL_URL no definido» | Para probar qué pasa cuando el INE falla, el QE necesita apagar o estropear el servicio MCP, y la fábrica no le da ninguna forma de controlarlo | v0.22.0 (decisión del usuario: doble controlable) | Las pruebas de fallos de dependencias necesitan un doble de prueba controlable, previsto en el contrato | fábrica / regla |
| 32 | 12-10 | Cada historia inventa su forma de conectarse al INE (`MCP_URL`, `INE_MCP_URL`, puertos distintos) y ninguna arranca el servicio en su compose | Las historias se construyen por separado sobre un dev vacío, sin un contrato común de dependencias | v0.22.0 (en parte) | El Architect declara las dependencias externas y su variable. Sigue pendiente la base común en dev (puntos 15 y 29) | fábrica / regla |
| 33 | 12-10 | Jira devuelve 503 durante horas (desde las 05:00 UTC) | Incidencia de Atlassian | — | Con los reintentos de la v0.21.1 la fábrica espera; no se puede hacer más | plataforma |
| 34 | 12-10 | El usuario: «han pasado dos días y aún no se ha construido nada; los agentes solo hablan entre ellos». De 299 llamadas a agentes, 207 (70 %) fueron la discusión de la spec entre el PO y el QE; el Developer, 28 | Regla de spec demasiado estricta (hasta 3 rondas, arbitraje y escalado por cualquier matiz); cada historia monta su propio stack; cualquier fallo para la historia hasta que alguien la relanza | v0.23.0 | Hay que medir dónde se va el tiempo **antes** de que lo note el usuario. El rigor que no deja avanzar no aporta calidad: pasa a aviso | fábrica / regla |
| 35 | 12-10 | 24 decisiones de stack y arneses para 6 historias, y cada historia se conecta al INE a su manera | Ninguna historia llega a dev y todas parten de un dev vacío | v0.23.0 (base común primero) | Lo común se construye una vez y antes que lo demás | fábrica / flujo |
| 36 | 12-10 | El QE pedía escalar en vez de devolver el fallo; el Developer tenía 1 reintento por afirmación falsa | El QE podía parar la historia; las escaleras eran muy cortas | v0.23.0 | Los fallos vuelven al Developer, con los motivos, hasta 3 veces | regla |
| 37 | 12-10 | FACT-4 se paró en el arnés del QE: «declaró ['qa/phases/python/zap-rules.tsv'] distinto de git» | Se escalaba cuando la lista de ficheros que declara el agente no coincidía con git, aunque el trabajo estuviera bien | v0.24.0 | La contabilidad del agente no para una historia: manda git y la diferencia es un aviso. Igual que ya hacía el Developer (afirmaciones falsas con reintento) | regla |
| 38 | 12-10 | FACT-2 pasó la spec en 40 min con 0.23.0, pero las 7 pruebas de navegador fallaron con `ERR_SSL_PROTOCOL_ERROR`. El Developer lo diagnosticó bien y no cambió nada; el segundo verificador pidió escalar | La fábrica llamaba `app` a la app en la red de pruebas, y Chromium obliga a usar HTTPS en el dominio `.app` (lista de precarga de HTTPS) | v0.25.0 (alias `qe-app`) | Un fallo de entorno marcado como `environment` por el QE es de la fábrica, no del Developer: hay que leer esos motivos antes que nada. Nombres de red sin parecido con dominios reales | fábrica / arnés |
| 39 | 12-10 | FACT-2 se escaló con 0.24.0 y 0.25.0 por «Contenedor terminó con 1:», con el motivo vacío y tres reintentos seguidos | El runner solo guardaba stderr; Claude Code pone el error en el JSON de stdout | v0.25.1 (motivo completo; la causa de fondo queda pendiente de ver con el motivo) | Un error sin motivo no se puede arreglar: todo fallo guarda su texto completo | fábrica / diagnóstico |
| 40 | 12-10 | FACT-2 (0.25.1): dos repeticiones del Developer en el mismo minuto por «no coincide con git» y, al primer fallo de la verificación, «3 intentos agotados» sin que el Developer viera los fallos | La repetición se comparaba con la entrega rechazada (que ya estaba en la rama): reentregar lo mismo bien declarado salía vacío. Además cada repetición gastaba un intento del Developer | v0.26.0 | Una repetición por contabilidad se compara con el mismo punto de partida y no gasta intentos: los intentos son para arreglar lo que falla de verdad | fábrica / regla |
| 41 | 12-10 | FACT-2 (0.25.1): el QE pide que la web llame al MCP del INE al servir la portada; el Developer lo dejó para otra parte | Con servidor propio cada historia discute dónde vive la llamada a los datos. Pasa a ser estática en GitHub Pages (decisión del usuario): los datos se obtienen al construir o desde el navegador | v0.26.0 (regla de publicación del Arquitecto) | Decidir dónde se publica antes de elegir el stack evita discusiones de arquitectura en cada historia | flujo / stack |
| 42 | 12-10 | Tras limpiar el proyecto, `factory jira preparar` falló: el flujo ya no tenía «Tareas por hacer» y las historias nacían en Análisis | El preparador suponía que el flujo siempre trae un estado inicial de tipo «por hacer» | v0.26.1 | Lo que prepara la fábrica debe poder rehacerse desde cualquier punto: comprobar y recuperar, nunca suponer | plataforma |
| 43 | 12-10 | FACT-8 pasó el QE y la aceptación del PO, pero la CI lo paró y se bloqueó: «3 intentos del Developer agotados» sin que viera los fallos de la CI | La CI compartía cupo con el QE; lo que solo mide la CI (lint, cobertura, mutación, vulnerabilidades) llega cuando ya no quedan intentos | v0.27.0 | Cada verificador nuevo que aparece tarde necesita su propio cupo; y al Developer hay que darle el porqué (registro), no solo el nombre de la gate | flujo |
| 44 | 12-10 | La CI pedía OpenAPI, IDOR, ZAP de API y Bruno a una web estática: «sin evidencia» siempre | El suelo de gates no distinguía productos sin API; con la regla de solo GitHub Pages nunca hay API | v0.27.0 (excepción aprobada por la persona) | Al fijar una regla de stack (Pages), revisar qué gates dejan de tener sentido; una gate imposible de cumplir bloquea igual que un fallo | gates |
| 45 | 12-10 | (Mejora pedida por el usuario tras FACT-8) El Developer no conocía los umbrales de la CI: 117 avisos de lint, 34 % de cobertura, 23 % de mutación | Los mínimos solo vivían en la CI; el Developer se enteraba al final, a base de intentos (más tokens) | v0.28.0 | Lo que se exige al final se da al principio: el Developer recibe los umbrales y las herramientas para medirse antes de entregar | agente |

### Mejoras pendientes (pedidas por el usuario)
Se van metiendo en las versiones que salgan al arreglar errores, en este orden salvo que el usuario diga otra cosa. Al entrar en una versión se marca con ella.

| # | Fecha | Mejora | Estado |
|---|---|---|---|
| M1 | 12-10 | **Estados de Jira que muestren quién tiene cada historia:** Por hacer → Análisis (PO) → Revisión QE (otro agente y otro modelo) → Arquitectura → Desarrollo → Verificación (QE) → Release (solo GitHub Pages, decisión del usuario) → Entrega (métricas) → Finalizada; y Bloqueada. Al entrar en cada estado, un comentario corto: qué agente la recibe y cuándo | v0.26.0 |
| M2 | 12-10 | **Las conversaciones, fuera de Jira:** en Jira solo el estado, el responsable y el comentario corto. Las conversaciones entre agentes van a la terminal y a ficheros `.log` por historia que Claude pueda consultar | v0.26.0 |
| M3 | 12-10 | **Menos llamadas a Jira:** solo el orquestador habla con Jira (por su API, sin MCP), con las mínimas llamadas por cambio de estado | v0.26.0 |
| M4 | 12-10 | **Una historia por agente a la vez,** con contexto suficiente para terminarla. Se permiten subtareas y se premia trocear las historias en partes pequeñas para avanzar de poco en poco | v0.26.0 |
| M5 | 12-10 | **Cero interacción humana:** la persona solo habla con el orquestador cuando este la necesita (bloqueos o errores), y nunca a través de Jira. El orquestador comprueba cada regla | v0.26.0 |
| M6 | 12-10 | **Vigilante:** si una historia lleva más de 2 h en un estado, el orquestador comprueba si hay un problema y la desbloquea | v0.26.0 (2 h bloqueada → diagnóstico y desbloqueo, máx. 2 por versión; 2 h en un estado de trabajo → aviso) |

### Análisis al cerrar la generación
*(pendiente: se escribe cuando FACT-1 esté en producción)*
