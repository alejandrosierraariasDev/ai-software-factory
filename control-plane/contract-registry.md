# Contract Registry

## Identidad
| Campo | Valor |
|---|---|
| ID | `contract-registry` |
| Plano | Control |
| Tipo | Código: servicio + base de datos (SQLite en el MVP, PostgreSQL después) + Git o almacenamiento de objetos |
| Autoridad | Custodia de los artefactos y control de acceso a ellos |

## Responsabilidades
- **Validar** cada contrato contra su esquema y el [sobre común](../contracts/envelope.md).
- **Aplicar los permisos de lectura y las vistas por consumidor** (tabla abajo).
- **Garantizar la inmutabilidad:** `APPROVED` no se modifica; solo se sustituye (`supersedes`).
- **Calcular el diff semántico por IDs** entre versiones e **invalidar solo** lo que depende de los IDs cambiados ([invalidación por ID](../contracts/README.md#invalidación-por-id)).
- **Comprobar la procedencia de los campos** (`provenance`): los campos marcados como `harness` solo los puede escribir el harness o la CI, con firma. Un LLM no puede escribirlos.
- **Verificar `source_ref`** en C04: cada cita literal debe existir en la fuente referenciada (POL-016).
- **Gestionar la caducidad:** `expires_at`, y la invalidación de C10 ante un nuevo SHA.
- **Emitir un evento** en cada escritura o cambio de estado.

## Lo que NO hace
- No decide transiciones.
- No interpreta el contenido (solo esquema, referencias, procedencia y permisos).
- No deja que un agente marque como `APPROVED` sus propios contratos.

## Vistas por consumidor

| Contrato | Vista | Consumidor | Contiene |
|---|---|---|---|
| C08 QualityStrategy | `full` | QE-A4b | Todo, **incluidos los tests reservados** |
| C08 QualityStrategy | `developer_view` | Developer | Niveles de test que escribe él, gates, evidencia requerida y objetivos de RNF. **Ningún test del QE**. **Sin** `holdout_tests` |
| C09 ImplementationSubmission | `structured` | QE-A4b | Sin notas libres del Developer |
| C10 QualityEvidenceReport | `full` | Policy Engine, Exception Handler, Motor de métricas, A4c | Todo |
| C10 QualityEvidenceReport | `findings_view` | Developer, vía C11 | Hallazgos con evidencia reproducible. Un fallo en un test reservado se describe por **comportamiento** (requisito, entrada y salida observada), **sin revelar el test** |
