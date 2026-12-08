# Stack tecnológico

Tecnologías elegidas, ajustadas a [PRINCIPIOS.md](PRINCIPIOS.md): orquestador sin IA, no fiarse de los agentes, aislamiento de contexto y QE en cada paso.

> **Claude es la capa de inteligencia, no la arquitectura.** El orquestador (código) controla el flujo; Claude solo trabaja dentro de los pasos que necesitan juicio, y su resultado se comprueba antes de aceptarlo.

## Decisiones

| Capa | Elección | Primera versión (MVP) | Por qué |
|---|---|---|---|
| Lenguaje | **Python 3.12+** | Sí | Todo el ecosistema (Agent SDK, LangGraph, Pydantic, herramientas de test) |
| IA | **Claude** (Sonnet, Opus y Fable según agente y riesgo) | Sonnet + Opus | La variedad de modelos queda dentro de Claude; un segundo proveedor solo si se mide que aporta |
| Ejecución de agentes | **Claude Code en modo no interactivo (`claude -p`) con tu suscripción**, un proceso por llamada | Sí | Mismas capacidades que el Agent SDK: herramientas permitidas por agente, hooks que impiden escribir fuera de los ficheros permitidos, salida en JSON y sesión nueva en cada llamada. PO, Investigador y Architect solo con herramientas de lectura. Se envuelve en una interfaz propia para poder pasar al Agent SDK con clave de API sin tocar el resto |
| Orquestación | **LangGraph, sin ningún paso con IA dentro** | Sí | Estado guardado, reintentos y pausas. Los agentes son llamadas externas cuyo resultado se comprueba |
| Reglas del orquestador | **Python primero** (funciones puras con tests) → OPA cuando haya muchas reglas estables | Python | Un solo lenguaje al empezar. Las reglas son funciones puras `(datos) → decisión`, sin acceso a red ni a LLM, para que pasarlas a OPA sea traducirlas una a una |
| Contratos | **Pydantic + JSON Schema** | Sí | Contratos tipados y versionados; cada campo marcado como hecho, afirmación o argumento |
| Comprobación de afirmaciones | **Python + git** | Sí | Scripts que comparan lo que dice cada agente con `git diff`, la CI y las fuentes |
| Persistencia | **SQLite** → PostgreSQL más adelante | SQLite | Un fichero, sin instalación. Estado de LangGraph, contratos, eventos y métricas. Se migra cuando haya concurrencia real |
| Versionado | **Git** | Sí | Specs, diseños, reglas y tests del QE versionados |
| Integraciones | **GitHub (CLI `gh`) + Jira (API REST)**, usadas solo por el orquestador en nombre de un rol con permiso | Sí | Los agentes no tienen acceso directo: piden acciones en su contrato y el orquestador las ejecuta tras comprobar el permiso. Solo el PO escribe en Jira. Ver [gitflow](control-plane/gitflow.md) |
| Aislamiento | **Docker para todos los agentes** (contenedor desechable) | Sí | Sin capacidades de Linux, raíz de solo lectura, límites de memoria/CPU/procesos; solo se monta el repo del producto (escritura solo si el rol escribe); los tests ocultos del QE y la base de datos nunca se montan. Imagen: `make agent-image` |
| Tests de la fábrica | **Pytest + Hypothesis** | Sí | La propia fábrica |
| Tests de los productos (QE) | **Presets de calidad por tecnología** (Python, TypeScript, .NET, Java, Kotlin, Android, iOS) | Sí | Estándar greenfield obligatorio en cada paso; ver [quality gates](control-plane/quality-gates.md) |
| Configuración | **`.env`** (nunca versionado) a partir de `.env.example` | Sí | Rutas, runner, GitHub y Jira; `factory doctor` comprueba que todo está listo |
| CI/CD | **GitHub Actions** | Sí | Ejecuta los tests y firma la evidencia |
| Métricas | **Python + SQL** (motor de métricas, sin IA) | Básicas | Las cifras nunca las calcula un LLM |
| Observabilidad | OpenTelemetry + Prometheus + Grafana + Loki | No | Cuando haya despliegues reales |
| Interfaz | **Línea de comandos** → Next.js más adelante | CLI | Lanzar items, ver el estado y responder escalados |

## Qué no se usa al principio
Kubernetes, Kafka, Redis, microservicios y Next.js. Primero hay que demostrar que el flujo funciona y que sus decisiones son fiables.

## Acceso a Claude
**Decisión: usar la suscripción (Pro/Max) a través de Claude Code en modo no interactivo**, para desarrollar y probar en local sin facturación por uso.

Riesgos que hay que vigilar:
| Riesgo | Mitigación |
|---|---|
| **Términos de uso:** la suscripción está pensada para uso personal de Claude Code; automatizar una fábrica puede quedar fuera de lo permitido | Revisar los términos vigentes antes de construir encima; mantener el uso personal y local |
| **Límites de uso** de la suscripción (por ventana de tiempo) | El orquestador cuenta las llamadas y pausa al acercarse al límite; benchmark pequeño |
| **Elegir modelo y esfuerzo** por agente | Se pasa en cada llamada (`--model`); comprobar qué modelos incluye tu plan |
| Cambiar a clave de API más adelante | Todos los agentes se llaman a través de una sola interfaz (`AgentRunner`); cambiar de Claude Code a Agent SDK es cambiar esa pieza |

## Correspondencia con la arquitectura

```
                 Tú (CLI)
                    │ escalados
                    ▼
ORQUESTADOR (Python, sin IA) ──────────────────────────────┐
  LangGraph (flujo, estado en SQLite)                       │
  Reglas (Python)       Pydantic (contratos)                │
  Comprobadores (git, CI, fuentes)   Motor de métricas (SQL)│
                    │ peticiones / contratos                 │
                    ▼                                        │
AGENTES (Claude Code `claude -p` con tu suscripción, un contenedor Docker cada uno)   │
  PO · Investigador · Architect   → solo lectura             │
  Developer                       → escribe en su rama       │
  QE (5)                          → repositorio de tests propio, oculto al Developer
                    │                                        │
                    ▼                                        │
GitHub (+ Actions firma la evidencia) · Jira (MCP) ◀─────────┘
```
