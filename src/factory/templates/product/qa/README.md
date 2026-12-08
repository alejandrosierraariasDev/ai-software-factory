# qa/ — propiedad del QE

- `gates.json`: plan de quality gates (suelo + lo que añadan el QE y el Architect). Lo genera la fábrica.
- `baseline.json`: referencia de los trinquetes (mejor medida aceptada en `dev`). La actualiza el orquestador tras cada merge.
- `stack.json`: stacks declarados por el Architect, p. ej. `{"stacks": ["python"]}`.
- `phases/<stack>/F1.sh … F8.sh`: scripts de cada fase del preset; cada uno escribe `metrics/<fase>.json`.
- `evaluate_gates.py`: evaluador sin dependencias (mismas reglas que la fábrica).

El Developer no puede modificar nada de esta carpeta: la fábrica lo rechaza como ruta prohibida.
