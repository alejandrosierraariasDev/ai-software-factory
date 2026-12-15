# Instrucciones para Claude en este repositorio

## Cómo hablar con el usuario
- Lenguaje llano, sin siglas internas (POL-xxx, L0–L4, C04…) en el chat; si hace falta un código, acompáñalo de su nombre.
- La persona es la **última opción** en el diseño de la fábrica: el orquestador decide con reglas.

## Versionado de la metodología (obligatorio)
**Todo cambio en la metodología cambia la versión.** Al terminar un cambio:
1. Sube la versión en `VERSION` según la regla de [CHANGELOG.md](CHANGELOG.md) (MAJOR = premisas; MINOR = agentes, contratos, reglas, flujo o stack; PATCH = redacción).
2. Añade la entrada en `CHANGELOG.md` y actualiza la línea de versión del `README.md`.
3. Actualiza la memoria de engram del proyecto (topic `architecture/software-factory-structure`) con las decisiones nuevas.
4. Haz el commit y la etiqueta `vX.Y.Z`. El hook `pre-commit` ejecuta `engram sync` y añade `.engram/` al commit.

## Aprender de cada fallo (obligatorio)
Todo fallo de la fábrica durante una generación se **arregla** y se **apunta** en [APRENDIZAJE.md](APRENDIZAJE.md): qué se vio, causa raíz, versión que lo arregla, aprendizaje y tipo. Al terminar una generación se escribe su análisis (patrones, arreglos pendientes, mejoras, cifras) y las mejoras aprobadas pasan a versiones nuevas. Antes de arreglar algo, revisa si un aprendizaje anterior ya lo cubría y no se aplicó en todas partes.

**Un aprendizaje que se repite se vuelve automático (obligatorio, 0.77.0).** Si el fallo es un caso más de un aprendizaje ya apuntado, no arregles solo este caso. Convierte el aprendizaje en una comprobación general, normalmente una prueba que recorra todos los casos y no solo el que falló, para que no dependa de que nadie lo recuerde. En APRENDIZAJE.md, el apunte nuevo enlaza el anterior y nombra esa prueba. Lo mismo vale al aplicar cualquier aprendizaje: cada vez que se aplica, se comprueba si puede quedar automatizado.

## Autoaprendizaje de la herramienta (obligatorio, 0.70.0)
Lo que se aprende al construir un producto (ine-explorer u otro) mejora **la fábrica**, no el producto a mano. En cada generación vigila los bloqueos, el tiempo y los tokens por agente: `delivery_figures` da `tokens_por_agente`, `minutos_por_agente` y `coste_usd`. Optimiza sin bajar la calidad, la estabilidad ni la escalabilidad. Cada mejora amplía el alcance de forma acumulativa, con versión, prueba y apunte en APRENDIZAJE.md (ver la sección «Autoaprendizaje» del README).

## Memoria (engram)
- Base de datos global en `~/.engram/`; la copia versionada del proyecto está en `.engram/` (se genera con `engram sync`).
- Guarda solo decisiones duraderas (qué se decidió y por qué), nunca datos personales.
- Tras clonar en otra máquina: `engram sync --import` para recuperar las memorias.

## Fuente de verdad
`PRINCIPIOS.md` manda sobre todo lo demás; después `control-plane/`, `agents/` y `contracts/`.
