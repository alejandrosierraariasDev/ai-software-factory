# Gitflow, identidad y trazabilidad

Código: `src/factory/control_plane/gitflow.py`, `identity.py`, `src/factory/integrations/` y `src/factory/workspace.py`.

## Repositorios

- **Fábrica:** `ai-software-factory` (privado). Contiene las reglas, los agentes y los contratos. Los agentes nunca trabajan aquí.
- **Producto:** un repositorio por producto (privado). El primero es `ine-explorer`, una web con datos del INE. Su stack lo decide el Architect.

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
