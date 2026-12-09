# Seguimiento en vivo: qué paso y qué contrato se está haciendo

> Pendiente para una versión futura (decidido el 2026-12-08). Hoy no está implementado.

## El hueco que cubre
Mientras la fábrica trabaja en una historia, la persona no sabe en qué paso está. Hoy solo hay:
- **Jira:** «Empiezo a construir» al empezar y «Terminada» o «Necesita a una persona» al acabar.
- **GitHub Actions:** una línea por historia («FACT-23: construyendo»), sin detalle, porque los registros son públicos.
- **`factory audit --item <CLAVE>`:** el registro completo (paso, agente, contrato y regla), pero solo después de que la vuelta guarde el estado (`factory nube bajar`).

## Propuesta
En cada cambio de paso, la fábrica escribe una línea en lenguaje llano en el ticket de Jira y en el registro de Actions (sin datos sensibles):

- «Paso 2 de 7 — Arquitecto eligiendo la tecnología»
- «Paso 4 de 7 — QE escribiendo las pruebas ocultas»
- «Paso 5 de 7 — Desarrollador programando (intento 1 de 2)»
- «Paso 6 de 7 — Comprobaciones de calidad: rechazadas, 3 fallos; vuelve al desarrollador»

Cada línea dice también qué contrato se ha entregado y qué regla ha decidido, con su nombre y no solo el código.

## Decisión pendiente
- **Un comentario por paso** (historial completo en Jira, pero 10-20 comentarios por historia), o
- **Un solo comentario «Estado actual»** que se va editando (Jira limpio, sin historial en el ticket; el historial sigue en el registro).
