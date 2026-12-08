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
| Construir un item | `factory run --product ine-explorer --item <CLAVE-1>` (lee el ticket en nombre del PO) o con `--sources <carpeta>` |
| Subir a producción a mano (normalmente es automático) | `factory release --product ine-explorer --item <CLAVE-1>` |
| Ver quién hizo qué | `factory audit --item <CLAVE-1>` |

### Qué pasa en `factory run`

1. La fábrica sincroniza su copia del producto con GitHub y crea `feature/<item>` desde `dev`.
2. **Primer item del producto:** el **Architect** elige el stack y qué ficheros podrá tocar el Developer (nunca `qa/`, `.github/` ni `.env`); el orquestador comprueba que el preset de calidad cubre todo el estándar. El **QE y el Architect** proponen el plan de gates (solo endurecen el suelo) y el **QE** escribe los scripts de cada fase de pruebas en `qa/phases/` (solo puede escribir ahí; se comprueba con git). Nadie pide permiso a una persona.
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
| STACK-1..2 / HARNESS-1..2 | Stack aceptado o rechazado; harness del QE aceptado o escalado (escribió fuera de `qa/phases/`, faltan fases o declaró algo distinto de git) |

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
