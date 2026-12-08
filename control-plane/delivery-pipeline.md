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
| Merge a `main` | `READY_TO_MERGE` + allow | C13/C15 PASS del SHA de la cabeza de la PR; C18 si es L3+ |
| Build y publicación del artefacto | Merge | Build reproducible, con el SHA y la versión etiquetados |
| Deploy a staging | Automático tras el build | — |
| Deploy a producción | `DEPLOYED` + allow | C19 PASS, C20 READY; C18 de release si es L3+; C18 de rollout si es L4 |
| Canary o staged rollout (L4) | Estrategia definida en C09 | Criterios de promoción de C21 |
| **Rollback** | (a) Automático si se violan umbrales técnicos predefinidos (tasa de error, health checks) **o** (b) C18 tras la recomendación de QE-A4c | El plan de rollback de C09 en L3+ |
| Migraciones de datos | Paso explícito del pipeline | Reversibles: automáticas. Irreversibles: siempre con C18 |

## Reglas
- **Los agentes no tienen credenciales de despliegue.** Los secretos de CD están solo en el pipeline.
- El rollback automático (a) es la **única** acción en producción sin humano, porque restaura un estado ya aprobado. Queda registrado y genera un C21 y un C22.
- Cada ejecución emite un evento: es la fuente de las métricas DORA (motor de métricas).
