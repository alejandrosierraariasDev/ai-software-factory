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

## Memoria (engram)
- Base de datos global en `~/.engram/`; la copia versionada del proyecto está en `.engram/` (se genera con `engram sync`).
- Guarda solo decisiones duraderas (qué se decidió y por qué), nunca datos personales.
- Tras clonar en otra máquina: `engram sync --import` para recuperar las memorias.

## Fuente de verdad
`PRINCIPIOS.md` manda sobre todo lo demás; después `control-plane/`, `agents/` y `contracts/`.
