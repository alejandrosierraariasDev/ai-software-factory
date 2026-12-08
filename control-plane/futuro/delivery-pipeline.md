# Delivery Pipeline (CD) — quién despliega

## El hueco que cubre
Ningún agente despliega ni hace rollback. **Lo hace el pipeline de CD de forma determinista**, disparado por el Workflow Engine cuando el Policy Engine lo permite. Ningún LLM tiene credenciales de despliegue.

## Identidad
| Campo | Valor |
|---|---|
| ID | `delivery-pipeline` |
| Plano | Control (ejecución determinista) |
| Tipo | Código: GitHub Actions o similar. Sin LLM |
| Autoridad | Ejecuta, no decide. Solo actúa ante una orden del Workflow Engine con un `allow` vigente |

## Responsabilidades
| Acción | Disparador | Requisitos |
|---|---|---|
| Merge a `main` | `READY_TO_MERGE` + allow | C10 PASS del SHA de la cabeza de la PR; C13 si es L3+ |
| Build y publicación del artefacto | Merge | Build reproducible, con el SHA y la versión etiquetados |
| Deploy a staging | Automático tras el build | — |
| Deploy a producción | `DEPLOYED` + allow | C14 PASS, C14 READY; C13 de release si es L3+; C13 de rollout si es L4 |
| Canary o staged rollout (L4) | Estrategia definida en C07 | Criterios de promoción de C14 |
| **Rollback** | (a) Automático si se violan umbrales técnicos predefinidos (tasa de error, health checks) **o** (b) C13 tras la recomendación de QE-A4c | El plan de rollback de C07 en L3+ |
| Migraciones de datos | Paso explícito del pipeline | Reversibles: automáticas. Irreversibles: siempre con C13 |

## Reglas
- **Los agentes no tienen credenciales de despliegue.** Los secretos de CD están solo en el pipeline.
- El rollback automático (a) es la **única** acción en producción sin humano, porque restaura un estado ya aprobado. Queda registrado y genera un C14 y un C15.
- Cada ejecución emite un evento: es la fuente de las métricas DORA (motor de métricas).
