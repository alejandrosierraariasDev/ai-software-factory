# Stack tecnológico

Decisiones del 2026-12-08, partiendo de la propuesta del usuario y ajustadas a [PRINCIPIOS.md](PRINCIPIOS.md): orquestador sin IA, no fiarse de los agentes, aislamiento de contexto y QE en cada paso.

> **Claude es la capa de inteligencia, no la arquitectura.** El orquestador (código) controla el flujo; Claude solo trabaja dentro de los pasos que necesitan juicio, y su resultado se comprueba antes de aceptarlo.

## Decisiones

| Capa | Elección | Primera versión (MVP) | Por qué |
|---|---|---|---|
| Lenguaje | **Python 3.12+** | Sí | Todo el ecosistema (Agent SDK, LangGraph, Pydantic, herramientas de test) |
| IA | **Claude** (Sonnet, Opus y Fable según agente y riesgo) | Sonnet + Opus | La variedad de modelos queda dentro de Claude; un segundo proveedor solo si se mide que aporta |
| Ejecución de agentes | **Claude Agent SDK para todos los agentes** | Sí | Permisos y bloqueos por código (hooks que impiden escribir fuera de los ficheros permitidos), sesión nueva por llamada. PO, Investigador y Architect solo con herramientas de lectura |
| Orquestación | **LangGraph, sin ningún paso con IA dentro** | Sí | Estado guardado, reintentos y pausas. Los agentes son llamadas externas cuyo resultado se comprueba |
| Reglas del orquestador | **OPA (Rego) desde el inicio** | Sí | Reglas en un lenguaje declarativo, separadas del código y testeadas con `opa test`. Se ejecuta como binario local (`opa eval`) o servidor en Docker |
| Contratos | **Pydantic + JSON Schema** | Sí | Contratos tipados y versionados; cada campo marcado como hecho, afirmación o argumento |
| Comprobación de afirmaciones | **Python + git** | Sí | Scripts que comparan lo que dice cada agente con `git diff`, la CI y las fuentes |
| Persistencia | **SQLite** → PostgreSQL más adelante | SQLite | Un fichero, sin instalación. Estado de LangGraph, contratos, eventos y métricas. Se migra cuando haya concurrencia real |
| Versionado | **Git** | Sí | Specs, diseños, reglas y tests del QE versionados |
| Integraciones | **GitHub API + Jira API**, expuestas a los agentes por **MCP** | GitHub sí, Jira después | Los permisos efectivos los pone la aplicación, no el MCP |
| Aislamiento | **Docker** por agente | Sí | El Developer no tiene montado el repositorio de tests del QE; token de GitHub limitado a su rama |
| Tests (QE) | **Pytest + Hypothesis**, luego Playwright, Pact, Schemathesis, mutmut, Allure | Pytest + Hypothesis | Se añaden por fases, no todas al principio |
| CI/CD | **GitHub Actions** | Sí | Ejecuta los tests y firma la evidencia |
| Métricas | **Python + SQL** (motor de métricas, sin IA) | Básicas | Las cifras nunca las calcula un LLM |
| Observabilidad | OpenTelemetry + Prometheus + Grafana + Loki | No | Cuando haya despliegues reales |
| Interfaz | **Línea de comandos** → Next.js más adelante | CLI | Lanzar items, ver el estado y responder escalados |

## Qué no se usa al principio
Kubernetes, Kafka, Redis, microservicios y Next.js. Primero hay que demostrar que el flujo funciona y que sus decisiones son fiables.

## Acceso a Claude
La aplicación necesita una **clave de API de Anthropic** con facturación. Una suscripción Pro o Max sirve para usar Claude Code, pero no para que tu propia aplicación llame a Claude.

## Correspondencia con la arquitectura

```
                 Tú (CLI)
                    │ escalados
                    ▼
ORQUESTADOR (Python, sin IA) ──────────────────────────────┐
  LangGraph (flujo, estado en SQLite)                       │
  OPA (reglas)          Pydantic (contratos)                │
  Comprobadores (git, CI, fuentes)   Motor de métricas (SQL)│
                    │ peticiones / contratos                 │
                    ▼                                        │
AGENTES (Claude Agent SDK, un contenedor Docker cada uno)   │
  PO · Investigador · Architect   → solo lectura             │
  Developer                       → escribe en su rama       │
  QE (5)                          → repositorio de tests propio, oculto al Developer
                    │                                        │
                    ▼                                        │
GitHub (+ Actions firma la evidencia) · Jira (MCP) ◀─────────┘
```
