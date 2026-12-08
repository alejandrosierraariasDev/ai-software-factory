# Concurrencia entre work items

## El problema
El diseño describe el ciclo de **un** item. En la práctica habrá varios en paralelo, y aparecen tres conflictos:
1. **Código:** dos items modifican los mismos ficheros, con merge conflicts o regresiones cruzadas.
2. **Especificación:** dos specs aprobadas se contradicen (por ejemplo, REQ-A pide que el saldo pueda ser negativo y el invariante de REQ-B lo prohíbe).
3. **Evidencia obsoleta:** el item A se verifica sobre un `main` que cambia al mergear el B, así que su C13 ya no representa lo que se va a integrar.

## Mecanismos (los gestiona el Workflow Engine, de forma determinista)

### 1. Reserva de ámbito (*scope lease*)
- Al pasar a `IMPLEMENTING`, el item reserva los **componentes** que estima el sondeo de impacto (C02) o el diseño (C09).
- Si otro item pide un componente ya reservado:
  - si las dos reservas son de **lectura**, no hay conflicto;
  - si alguna es de **escritura**, el segundo item **espera** (queda en cola) o, si es de nivel ≥ L3, se crea un C17 para decidir el orden.
- La reserva se libera al hacer merge o al cancelar el item. Caduca con un TTL para evitar bloqueos permanentes.

### 2. Cola de merge (*merge queue*)
- Los merges se serializan en una cola.
- Antes de mergear, el pipeline hace **rebase sobre `main`** y vuelve a ejecutar la regresión seleccionada por impacto.
- Si cambia el SHA, C13 queda invalidado (POL-006) y pasa a re-verificación **por impacto**, sin repetir todo.

### 3. Detección de conflictos de especificación
- Al aprobar un C04, se cruzan sus invariantes y reglas de negocio con las de las specs **aprobadas y vigentes** del mismo dominio. El QE-A4a lo hace como parte de su checklist de consistencia.
- Una contradicción da FAIL en C07 con la categoría `contradictory` y la referencia a la otra spec. Si las dos ya están aprobadas, se escala (C17).

### 4. Anti-*gaming* de nivel
- Los items relacionados (misma épica, o componentes que se solapan en una ventana de 24 h) se **agregan** para calcular el suelo de rigor. Así no se puede trocear un cambio L3 en varios L0.

## Política (extracto)
- `POL-018 Scope isolation`: no se puede pasar a `IMPLEMENTING` si hay una reserva de escritura incompatible.
- `POL-006` (version integrity) ya cubre la evidencia obsoleta después de un rebase.
