# {{PRODUCT}}

Producto construido por la fábrica de software con agentes (`ai-software-factory`).

## Ramas

| Rama | Entorno | Quién escribe |
|---|---|---|
| `feature/<item>` | local / CI efímera | los agentes, solo en la rama de su item |
| `dev` | preproducción | solo el orquestador, por merge (QE y reglas de acuerdo + CI verde) |
| `main` | producción | solo el orquestador, por release (item completo + gates de `main`) |

Los `hotfix/*` entran por `dev`. Prohibido en `dev` y `main`: push directo, force-push, borrado y merge sin CI verde.

## Calidad

- `qa/` es del **QE**: plan de gates (`gates.json`), referencia de los trinquetes (`baseline.json`) y evaluador. Ningún otro rol puede cambiarlo; relajar cualquier gate requiere a una persona.
- El **stack** lo declara el Architect en `qa/stack.json`. Desde ese momento el pipeline exige todas las fases del preset de calidad de ese stack.
- Entrar en `dev`: unitarias, mutación, lint, seguridad, integración, API (contrato, seguridad, IDOR, comportamiento), carga corta, UI exhaustiva y criterios de negocio.
- Pasar a `main`: además rendimiento exhaustivo y de regresión, ZAP activo, IDOR completo, humo de UI y aceptación a ciegas del PO. Si falla, vuelve a `dev`.
