# Kit del QE para los tests ocultos de CAJA NEGRA: el mismo para cualquier stack del producto.
# Se ejecuta en la red de la app (APP_URL=http://app:8080); nunca ve el código del producto.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
RUN pip install pytest pytest-playwright httpx hypothesis jsonschema \
 && playwright install --with-deps chromium \
 && useradd --create-home --uid 1000 qe
USER qe
WORKDIR /qe
