# Kit del QE para los tests ocultos de CAJA NEGRA: el mismo para cualquier stack del producto.
# Se ejecuta en la red de la app (APP_URL=http://app:8080); nunca ve el código del producto.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install pytest pytest-playwright httpx hypothesis jsonschema \
 && playwright install --with-deps chromium \
 && chmod -R a+rX /ms-playwright \
 && python -c "import httpx, playwright, pytest" \
 && useradd --create-home --uid 1000 qe
USER qe
WORKDIR /qe
