# Motor de métricas (código, sin LLM)

> Absorbe la parte de cálculo del antiguo agente **Delivery & Reliability (A5)**, eliminado el 2026-12-08. La parte de juicio (informe de release, interpretación de tendencias) pasa al **QE de release y producción** ([A4c](../agents/04-quality-engineer/c-release-production-quality.md)).

## Identidad
| Campo | Valor |
|---|---|
| ID | `metrics-engine` |
| Plano | Control |
| Tipo | **Código** (SQL/Python sobre el registro de eventos). Sin LLM |

## Por qué es código y no parte del QE
El QE no puede calcular las cifras con las que se le evalúa (P0, no fiarse de los agentes). Las cifras salen de aquí; el QE solo las **lee** e interpreta.

## Qué calcula
| Familia | Métricas |
|---|---|
| Entrega (DORA) | Frecuencia de despliegue, tiempo desde el cambio hasta producción, tiempo de recuperación, tasa de cambios fallidos, retrabajo |
| Flujo | Throughput, cycle time, tiempo bloqueado, WIP, tiempo por fase y por agente |
| Calidad | Cobertura de requisitos, criterios aprobados, mutation score, **fallos escapados por nivel**, tests inestables |
| Fiabilidad | SLI/SLO, margen de errores (error budget), incidentes |
| Agentes | Éxito por tarea, intentos, escalados, afirmaciones falsas, fallos trampa no detectados, coste por historia |
| Humano | Escalados por item y tiempo de decisión (para comprobar que el humano sigue siendo la última opción) |

## Reglas
- Las **definiciones** de métricas (denominadores, ventanas, fuentes) están versionadas y testeadas; las cambia solo una persona.
- Si el margen de errores de un servicio se agota, emite un evento que sube el nivel de los items de ese servicio (por regla).
- Si una métrica indica que hay que **cambiar las reglas de la fábrica** (por ejemplo, subir el nivel de un tipo de cambio), se genera una **propuesta**; **siempre la aprueba una persona**. Es la única decisión que nunca es automática: si no, los agentes podrían relajar sus propios controles.

## Contratos
| Consume | Produce |
|---|---|
| Eventos de todos los contratos | Cifras de `C24 DeliveryPerformanceReport` (la interpretación la añade QE-A4c) |
| | Datos operativos para `C20 ReleaseReadinessReport` |
