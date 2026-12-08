# AI-Native Software Factory — Adaptive SDD

| Directorio / fichero | Contenido |
|---|---|
| **[MAPA.md](MAPA.md)** | **Resumen en lenguaje llano:** qué hace cada agente, contratos, jerarquía y dónde entra una persona |
| **[PRINCIPIOS.md](PRINCIPIOS.md)** | **Las 4 premisas que mandan:** P0 no fiarse de los agentes · P1 orquestador sin LLM · P2 aislamiento de contexto · P3 el QE vigila cada paso |
| **[STACK.md](STACK.md)** | Tecnologías elegidas y qué entra en la primera versión |
| **[MVP.md](MVP.md)** | **Punto de partida:** esqueleto L1 con 3 agentes y 6 contratos, benchmark sintético y criterios para crecer |
| [ARQUITECTURA_ADAPTIVE_SDD.md](ARQUITECTURA_ADAPTIVE_SDD.md) | Visión general, niveles L0–L4 y razonamiento de diseño |
| [control-plane/](control-plane/README.md) | **Orquestador 100 % determinista** (Workflow Engine, Policy Engine, Exception Handler, Contract Verifiers, Context Firewall, Rigor Engine), Model Router, Contract Registry, Human Gateway, Delivery Pipeline, concurrencia y seguridad |
| [agents/](agents/README.md) | Agentes de ejecución: PO, Architect, Developer, **Quality Engineer (5 instancias)** y Delivery |
| [contracts/](contracts/README.md) | Sobre común, contratos C01–C25, flujo, invalidación en cascada y matriz productor × consumidor |

## Principios transversales (resumen)
0. **No fiarse de ningún agente (incluido el QE):** afirmación ≠ evidencia; todo se verifica mecánicamente.
1. Los LLM producen artefactos; el control plane (sin LLM) verifica y decide; lo imprevisto se escala al humano.
2. **El código produce la evidencia; el LLM produce el juicio** (POL-019).
3. La ausencia de evidencia no es éxito (POL-012).
4. El Developer no ve ningún test del QE; las disputas las resuelve la spec. El merge exige que coincidan el QE y las reglas.
5. Invalidación por ID, no por documento.
6. Clasificación en dos fases con sondeo de impacto; L0 solo por allowlist determinista.
7. Fable solo en L3–L4; POL-011 (diversidad de modelos) es una hipótesis que se mide.
8. Los artefactos son datos, no instrucciones (prompt injection).
9. Agentes sin estado y sin los argumentos de los demás; el evaluador deriva a ciegas antes de leer.
10. Trabajo en rebanadas verticales con el QE en cada traspaso (no es una cascada).

> **Fuente de verdad:** los ficheros de `control-plane/`, `agents/` y `contracts/` prevalecen sobre `ARQUITECTURA_ADAPTIVE_SDD.md`. En particular, la numeración de contratos (§6.3) y la tabla de modelos (§5.3) de ese documento están sustituidas por `contracts/README.md` y `control-plane/model-router.md`.
