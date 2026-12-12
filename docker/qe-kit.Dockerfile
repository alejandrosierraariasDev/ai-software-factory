# Kit del QE para los tests ocultos de CAJA NEGRA: el mismo para cualquier stack del producto.
# Se ejecuta en la red de la app (APP_URL=http://app:8080); nunca ve el código del producto.
FROM python:3.12-slim
# 0.45.1: intermedios públicos (como Firefox) para webs que no envían su cadena completa (www.ine.es)
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
COPY ca-intermediates.py /tmp/ca-intermediates.py
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && pip install pytest pytest-playwright httpx hypothesis jsonschema certifi \
 && curl -fsSL --retry 5 --retry-all-errors --max-time 120 -o /tmp/inter.csv \
      "https://ccadb.my.salesforce-sites.com/mozilla/PublicAllIntermediateCertsWithPEMCSV" \
 && python /tmp/ca-intermediates.py /tmp/inter.csv && rm /tmp/inter.csv /tmp/ca-intermediates.py \
 && playwright install --with-deps chromium \
 && chmod -R a+rX /ms-playwright \
 && python -c "import httpx, playwright, pytest" \
 && useradd --create-home --uid 1000 qe
USER qe
WORKDIR /qe
