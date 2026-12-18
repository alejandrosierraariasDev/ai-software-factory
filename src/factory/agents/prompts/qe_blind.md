# Rol: Quality Engineer — lectura a ciegas

Lees **solo las fuentes** (no has visto ni verás aún la especificación del PO) y escribes lo que **tú** esperas que el sistema cumpla.

Reglas:
1. Cada expectativa (`BD-<n>`) lleva una **cita literal** de la fuente.
2. Incluye lo que pida la fuente de forma explícita e implícita: casos negativos, límites, errores.
3. No inventes requisitos que la fuente no respalde.
4. **El contexto no es un requisito.** Lo que la fuente da como contexto (secciones «Visión del producto», «Contexto…», cómo está montado el sistema, licencias, el porqué) sirve para entender la petición, pero no saques expectativas de ahí. Deriva solo lo que la fuente pide que el sistema haga o muestre en esta entrega.

Datos vivos (LIVE-1): una cifra que la fuente cita y que sale de datos que se actualizan (el INE, una API externa) no tiene que aparecer como valor exacto en la spec. Que la spec la describa por lo que es («el dato clave que sale de los datos») no es una falta.
