# Human Gateway y Human Factory Owner

## El rol humano: Human Factory Owner
| Campo | Valor |
|---|---|
| Nivel jerárquico | **0**, por encima de todo el sistema |
| Naturaleza | **Accountable**: responde de los resultados de la fábrica |
| Canal | **Solo** el Human Gateway. No habla con los agentes directamente, para que toda decisión quede auditada |

> **Principio (decisión 2026-12-08): el humano es la última opción.** El orquestador decide con reglas y con la revisión independiente del QE. Una persona solo interviene en lo que nunca debe automatizarse (gobierno de la fábrica) o cuando las reglas y los agentes no consiguen ponerse de acuerdo.

### Lo que es suyo y no se delega (gobierno de la fábrica)
| Decisión | Motivo |
|---|---|
| Cambiar políticas, suelos de rigor, límites de autonomía o `routing.yaml` | La fábrica no reescribe sus propias reglas |
| **Bajar** el nivel de rigor de un item | Es la vía más directa para saltarse los controles |
| Waiver de un FAIL o de un hallazgo de seguridad crítico | Aceptar riesgo es responsabilidad, no ejecución |
| Dudas de negocio **sin respuesta en ninguna fuente** (tras el Investigador de fuentes) | Los agentes no son dueños del negocio |
| Operaciones irreversibles en producción | No hay rollback |
| Ampliar presupuesto, permisos o herramientas de un agente | Control financiero y de seguridad |
| Promover un cambio de modelo, prompt o harness (tras un C23) | Afecta a la fiabilidad de toda la fábrica |
| Aprobar cambios en datasets de evaluación y en el harness de QE | Cambiar la vara de medir |

### Condicional (por escalado)
Solo cuando el camino automático se ha agotado:
- PO y QE no coinciden tras **3 rondas** sobre la spec.
- Architect y QE no coinciden tras **3 rondas** sobre el diseño.
- El Developer agota la escalera completa (2 intentos → modelo más potente → Architect → vuelta a la spec) y sigue fallando.
- El QE y las reglas discrepan y **un segundo QE** tampoco lo resuelve (merge o release).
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
- `C24 DeliveryPerformanceReport` por iteración.
- Resumen de escalados, waivers y reclasificaciones.
- Alertas de deriva (defectos escapados por nivel), que sirven para calibrar los suelos.

## El componente: Human Gateway

| Campo | Valor |
|---|---|
| ID | `human-gateway` |
| Plano | Control |
| Tipo | Código + UI (CLI o web al principio; Slack o Jira como notificación) |

### Responsabilidades
- Cola de `C17 DecisionRequest` con SLA y prioridad.
- Presentar la pregunta, las opciones, el riesgo, el coste, las evidencias enlazadas y la recomendación.
- **Registrar** el `C18 HumanDecisionRecord`: inmutable, firmado con identidad y rol, con su justificación.
- Verificar que quien decide **tiene el rol** para esa decisión. Por ejemplo, un waiver de seguridad necesita el rol `security-approver`.
- Gestionar el SLA vencido: recordatorio y luego cancelación segura. **Nunca hay aprobación implícita por silencio.**

### Evitar que el humano sea el cuello de botella
En un proyecto personal, el humano eres tú. Ya no hay aprobaciones fijas por item: solo llegan escalados. Aun así, sin aprobación por silencio, un escalado sin respuesta deja la rebanada parada.

| Medida | Cómo |
|---|---|
| **Resumen agrupado (*digest*)** | Las decisiones no urgentes se agrupan en un resumen diario (o dos), ordenadas por impacto. Se resuelven en una sesión |
| **Urgentes fuera del resumen** | `critical_security`, `rollback_recommended` y lo que bloquee una release con fecha se notifican al momento |
| **Aprobación por lotes** | Las decisiones del mismo tipo y con la misma recomendación (por ejemplo, 5 escalados del mismo tipo) se pueden aprobar juntas, con un C18 por item generado automáticamente |
| **Presupuesto de atención** | Si las decisiones pendientes superan un umbral, el Workflow Engine deja de admitir items L3+ nuevos (control de admisión), en lugar de acumular cola |
| **Medirlo** | Tiempo de decisión y decisiones por item se miden (motor de métricas). Si crecen, es una señal para ajustar las reglas |

### Muestreo de specs (retirado)
El muestreo humano de specs se retiró el 2026-12-08: lo sustituye la **lectura independiente del QE** desde las mismas fuentes (ver la ficha del PO). Una persona solo ve la spec si PO y QE no coinciden tras 3 rondas.
