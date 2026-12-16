# Habilidades de diseño de los agentes (0.91.0, DESIGN-1)

Copias fijas de habilidades públicas (formato SKILL.md de Claude Code), elegidas del catálogo
https://open-design.ai/es/skills/. Solo las que tienen licencia libre (MIT o Apache-2.0) y no ejecutan nada
descargado de internet. Se montan, de solo lectura, en `~/.claude/skills` del contenedor del Developer y del
Arquitecto cuando programa (`runner.SKILLED_ROLES`).

| Habilidad | Origen (commit fijo) | Licencia |
|---|---|---|
| frontend-design | google-gemini/demolab@482f4ef `skills/gemini-frontend-design` | Apache-2.0 |
| design-tokens | julianoczkowski/designer-skills@c259656 `design-tokens` | Apache-2.0 |
| color-system | Owl-Listener/designer-skills@9a6930c `ui-design/skills/color-system` | MIT |
| dark-mode-design | Owl-Listener/designer-skills@9a6930c `ui-design/skills/dark-mode-design` | MIT |
| data-visualization | Owl-Listener/designer-skills@9a6930c `ui-design/skills/data-visualization` | MIT |
| critique-typography | Owl-Listener/designer-skills@9a6930c `visual-critique/skills/critique-typography` | MIT |
| critique-composition | Owl-Listener/designer-skills@9a6930c `visual-critique/skills/critique-composition` | MIT |
| animation-principles | Owl-Listener/designer-skills@9a6930c `interaction-design/skills/animation-principles` | MIT |

Los textos de las licencias están en `LICENCIAS/`.

Descartadas: `modern-web-guidance` (ejecuta `npx …@latest`, código de internet sin fijar), `a11y-audit` (sus
scripts no vienen con la habilidad), `break-ui` (pide no arreglar hasta que se lo digan), `ui-animation` (pide
instalar ffmpeg y paquetes), y las de licencia no confirmada o restringida.

Para añadir una: cópiala con su commit fijo, léela entera (es texto que el agente seguirá), apunta su origen
y licencia aquí y sube la versión de la metodología.
