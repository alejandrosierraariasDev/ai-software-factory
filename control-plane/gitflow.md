# Gitflow, identidad y trazabilidad

Código: `src/factory/control_plane/gitflow.py`, `identity.py`, `src/factory/integrations/` y `src/factory/workspace.py`.

## Repositorios: la fábrica es el padre, los productos son los hijos

- **Fábrica:** `ai-software-factory`. Contiene las reglas, los agentes, los contratos y la memoria. **La persona solo trabaja aquí.**
- **Productos:** un repositorio por producto. El primero es `ine-explorer`, una web con datos del INE. La persona no los abre: la fábrica los clona en su propia carpeta (`~/.factory/products/<nombre>`), los deja idénticos a GitHub antes de cada item y escribe en ellos a través de los agentes.

### Cómo se trabaja

| Qué | Orden |
|---|---|
| Dar de alta un producto que ya existe en GitHub | `factory product add ine-explorer --github <owner>/ine-explorer` |
| Crear un producto nuevo (repositorio público, esqueleto, ramas y protección) | `factory product add <nombre> --create` |
| Asociarle su proyecto de Jira | `factory product set-jira ine-explorer --jira <CLAVE>` |
| Pedir algo (texto, documento o transcripción) | `factory pedir "…"` o `factory pedir --archivo <fichero>`: la fábrica lo trocea y lo construye sola |
| Ver quién hizo qué | `factory audit --item <CLAVE-1>` |

### Qué pasa con cada entrega

1. La fábrica sincroniza su copia del producto con GitHub y crea `feature/<item>` desde `dev`.
2. **Primer item del producto:** el **Architect** elige el stack y qué ficheros podrá tocar el Developer (nunca `qa/` ni `.github/`; `.env` sí, pero solo en local: la fábrica rechaza cualquier entrega que lo suba, y solo se sube la plantilla `.env.example`); el orquestador comprueba que el preset de calidad cubre todo el estándar. El **QE y el Architect** proponen el plan de gates (solo endurecen el suelo) y el **QE** escribe los scripts de cada fase de pruebas en `qa/phases/` (solo puede escribir ahí; se comprueba con git). Nadie pide permiso a una persona.
3. PO, QE y Developer hacen su trabajo como en cualquier item; el QE verifica con sus tests ocultos.
4. Si el QE y las reglas coinciden, el orquestador añade la **evidencia de la fábrica** (`qa/evidence/<item>.json`), sube la rama, abre la PR con el historial y **espera a la CI del producto**.
5. **CI en verde:** mergea en `dev` (solo si el commit es el mismo que se verificó). **CI en rojo:** las gates que fallaron vuelven al Developer como hallazgos, con la misma escalera de intentos; si falla algo que no es del Developer (plan de gates, gitflow, tiempo de espera), se escala.
6. Antes de entregar, **el PO acepta a ciegas** con la evidencia de la app (sin ver el código).
7. Ya en `dev`, la fábrica **pasa a producción** sola: PR `dev → main`, pruebas exhaustivas, QE de release y merge. Si algo falla, vuelve a pre como item de arreglo (ver [quality-gates](quality-gates.md#paso-a-producción-dev--main)).
8. Con Jira configurado, el orquestador comenta en el ticket, firmado como PO, al entregar, al subir a producción o al escalar.

## Ramas

| Rama | Entorno | Cómo entra el código |
|---|---|---|
| `feature/<item>` | local / CI efímera | Los agentes trabajan solo en la rama de **su** item |
| `dev` | preproducción | Solo el orquestador: el QE y las reglas coinciden, la CI está en verde y pasan las gates de pre |
| `main` | producción | Solo el orquestador, al **completar cada item**: todas sus rebanadas en dev, CI verde, sin incidentes, gates de pro en verde y QE de release a favor |
| `hotfix/<item>` | — | Entra por `dev`, **nunca directo a main** |

## Reglas (el orquestador las aplica antes de cada operación)

| Regla | Qué impide |
|---|---|
| GIT-1 | Rutas de merge distintas de `feature/*`→`dev`, `hotfix/*`→`dev` y `dev`→`main` |
| GIT-2 | Que mergee alguien que no sea el orquestador (una persona solo mediante escalado) |
| GIT-3 / GIT-4 | Mergear con la CI en rojo o sin pasar las gates |
| GIT-12 | Entrar en una rama congelada (parada de línea), salvo el arreglo encargado |
| GIT-6 / GIT-7 / GIT-8 | Push directo a `dev` o `main`, force-push de un agente, push de un agente fuera de la rama de su item |
| GIT-10 | Borrar `dev` o `main` |
| RELEASE-1..8 | Las condiciones de `dev` → `main` |
| ACCEPT-1..3 | Aceptación a ciegas del PO: aceptada, rechazada (vuelve al Developer) o incoherente con la evidencia |
| STACK-1..2 / HARNESS-1..2 | Stack aceptado o rechazado; harness del QE aceptado o escalado (escribió fuera de `qa/phases/`, o faltan fases; si declara algo distinto de git se avisa y manda git) |

En GitHub se refuerzan con protección de rama en `dev` y `main`: PR obligatoria, checks obligatorios, sin force-push y sin borrado (`scripts/protect_branches.sh <owner/repo> "<check>"...`).

> **Repositorios públicos:** GitHub solo protege ramas de repositorios privados con el plan Pro, así que la fábrica y los productos son **públicos**. Por eso nunca se versionan secretos (`.env` está ignorado y Betterleaks revisa todo el historial) y las personas firman con la dirección anónima de GitHub, no con su correo.
>
> **La protección también obliga a las personas:** nadie, ni el administrador, puede hacer push directo a `dev` o `main`; todo cambio entra por PR con la CI en verde, también los de la propia fábrica.

## Identidad: quién hizo qué, cuándo

- **Una cuenta bot** opera en GitHub. Cada commit lleva como **autor el rol** (p. ej. `Factory Developer <developer@factory.local>`) y como committer al orquestador, más estas líneas al final: `Factory-Role`, `Factory-Item`, `Factory-Session`, `Factory-Model`, `Factory-Contract`.
- **Si el QE escribe código** (tests, scripts de fases), firma igual que el Developer, con su propio rol.
- **Cada PR** lleva la tabla del historial del item: fecha, rol, actor, acción (con contrato o modelo) y regla aplicada.
- **Las personas** aparecen siempre con su propia cuenta y nombre, nunca con la identidad de un agente.
- El registro de la fábrica guarda cada evento con su fecha, rol, actor y regla: `factory audit --item <clave>`.

## Jira: solo el PO

- Solo el **PO** escribe en Jira: comentar, mover de estado y **crear tickets**. Los demás roles no pueden ni leerlo.
- El PO no tiene acceso directo a Jira: devuelve las acciones en su contrato y el **orquestador las ejecuta** tras comprobar el permiso, firmando cada comentario con el rol y el item y etiquetando los tickets con `factory-role-po`.
- Configuración en `.env` (`JIRA_SITE`, `JIRA_PROJECT`, `JIRA_EMAIL`, `JIRA_API_TOKEN`).

## Entrada de peticiones y cola de trabajo

Jira es la **única entrada**. Todo lo que se pide acaba como ticket en el proyecto del producto:

- `factory pedir "texto"` y `factory pedir --archivo …` crean el ticket con la petición **literal**: si es corta, va en la descripción; si es larga, va como adjunto de texto. Word y PDF se convierten a texto al subirlos.
- Un ticket escrito a mano en Jira entra igual.

**Cola** (`factory cola`, en la nube cada 15 minutos). Trabaja de uno en uno, primero por prioridad y después por antigüedad. Salta los tickets con `pausa` o bloqueados (`fabrica-necesita-persona`, estado Bloqueada) y los que dependen de otro que aún no está en producción (línea `Depende de: CLAVE` en la descripción).

1. **Triaje, una vez por ticket.** Un PO nuevo decide si el ticket es ya una entrega pequeña o hay que trocearlo. Las reglas lo comprueban:

| Regla | Qué exige |
|---|---|
| SLICE-1 | Si el PO necesita respuestas, pregunta en el ticket y espera a una persona |
| SLICE-2 | Entre 1 y 12 entregas |
| SLICE-3 | Si es una sola entrega, exactamente una |
| SLICE-4 | Títulos no vacíos ni repetidos |
| SLICE-5 | Entre 1 y 8 criterios de aceptación por entrega |
| SLICE-6 | Solo se depende de entregas anteriores (sin ciclos) |

   Si el troceado no cumple, se le devuelven los motivos al PO para un segundo intento; si tampoco cumple, pasa a una persona. Si se trocea, cada parte se crea como ticket con todo su contexto (quien la construya no verá el resto). El ticket original queda como `fabrica-troceada` y se cierra solo cuando todas sus partes están en producción.

2. **Construcción.** El ticket recorre el tablero: Análisis (PO) → Revisión QE → Arquitectura → Desarrollo → Verificación; después Release (GitHub Pages desde `dev`), Entrega (cifras del registro) y Finalizada. Cada agente que lo recibe lo mueve con una sola línea y el campo «Agente». Si escala, pasa a Bloqueada con una línea de motivo (el completo, en el registro de conversaciones) y la cola sigue con los demás. Vigilante: lo bloqueado más de 30 min con la misma versión (antes 2 h) se desbloquea solo, hasta dos veces por versión.

Las **respuestas de las personas** en los comentarios son fuente para el PO; lo que escribe la fábrica (firmado) no cuenta como fuente.

## La fábrica en la nube

El flujo `.github/workflows/fabrica.yml` del repositorio de la fábrica se ejecuta en GitHub Actions al hacer `factory pedir`, al acabar una vuelta que deja trabajo pendiente (la propia vuelta lanza la siguiente si no hay pausa por cupo) y con un cron cada 15 minutos como red de seguridad (GitHub se salta muchas de esas ejecuciones), con un solo trabajo a la vez:
- Si no hay nada en la cola, termina en menos de un minuto.
- Si hay trabajo, construye las imágenes (con caché) y trabaja la cola.
- No empieza tickets nuevos pasadas 2 horas y nunca supera las 6 horas que permite GitHub. Si se corta a mitad, el ticket se retoma desde el principio en la siguiente vuelta.

**Secretos** (los guarda `factory nube configurar`; los valores nunca aparecen en las órdenes ni en los registros):

| Secreto | Qué es |
|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | Token de tu suscripción de Claude (`claude setup-token`) |
| `FACTORY_GH_TOKEN` | Token de GitHub *fine-grained* con acceso a los repositorios de la fábrica y de los productos. Permisos: Contents, Pull requests y Workflows de escritura; Actions, Commit statuses y Metadata de lectura |
| `JIRA_EMAIL`, `JIRA_API_TOKEN` | Acceso a Jira (los mismos del `.env`) |
| `FACTORY_STATE_KEY` | Clave del estado cifrado. Se genera sola y se guarda también en tu `.env`: **no la pierdas** |

**Cupo de Claude agotado.** Claude Code avisa con la hora a la que se renueva el cupo. La fábrica:
- se para sin escalar: el ticket queda en su estado y sin etiquetas, y el registro de conversaciones dice a qué hora sigue;
- guarda el avance de la entrega paso a paso, la rama del item en GitHub y los tests ocultos (cifrados);
- no vuelve a intentarlo hasta esa hora, más 2 minutos de margen. Si Claude no dice la hora, prueba cada 30 minutos;
- al volver, retoma en el paso exacto que se cortó. Lo que ya estaba en pre no se repite y no se abren arreglos de más.

**Estado.** Los repositorios son públicos, y por eso los registros de Actions solo muestran el resumen (qué paso, quién y resultado). La memoria de la fábrica (productos, auditoría completa, trinquetes, paradas de línea, avance de las entregas a medias, sus tests ocultos y la pausa por cupo) se guarda **cifrada** en la rama `fabrica-estado`. Para verla en tu equipo: `factory nube bajar` y después `factory audit --item …`.
