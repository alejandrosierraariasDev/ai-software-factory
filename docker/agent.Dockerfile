# Imagen base de los agentes: Claude Code + Python 3.12 + git + la fábrica (para el vigilante de escrituras).
# Las herramientas del stack del producto (JDK, Node, .NET…) se añaden en imágenes derivadas por preset.
# Claude Code necesita Node 22 o superior: se toma de la imagen oficial de Node (Debian trae una versión antigua).
FROM node:22-bookworm-slim AS node

FROM python:3.12-slim
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g @anthropic-ai/claude-code \
 && npm cache clean --force \
 && node --version && claude --version

WORKDIR /opt/factory
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . pytest hypothesis

ENV HOME=/home/agent PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT []
