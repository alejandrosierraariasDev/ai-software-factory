# Datos de cada producto que guarda la fábrica

`productos/<producto>/dependencies/<nombre>.json`: contrato real grabado de una dependencia externa
(`factory dependencia …`). El orquestador lo copia a `qa/dependencies/` de la rama de cada historia; el
producto solo acepta cambios por la fábrica.
