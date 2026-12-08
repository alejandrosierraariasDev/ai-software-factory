# Imagen base de los agentes: Claude Code + Python 3.12 + git + la fábrica (para el vigilante de escrituras).
# Las herramientas del stack del producto (JDK, Node, .NET…) se añaden en imágenes derivadas por preset.
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates curl nodejs npm \
 && rm -rf /var/lib/apt/lists/* \
 && npm install -g @anthropic-ai/claude-code \
 && npm cache clean --force

WORKDIR /opt/factory
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . pytest hypothesis

ENV HOME=/home/agent PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT []
