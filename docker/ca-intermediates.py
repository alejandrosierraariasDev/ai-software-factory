"""Añade al almacén de certificados del kit los intermedios públicos de Mozilla (CCADB), como hace Firefox.

Algunas webs públicas (p. ej. www.ine.es) no envían su certificado intermedio; los navegadores lo
completan, pero Python no, y la prueba fallaba por el entorno y no por el producto (0.45.1).
Uso: python ca-intermediates.py CSV  → añade los PEM al bundle de certifi y al del sistema.
"""

import csv
import ssl
import sys

import certifi

MIN_CERTS = 1000  # menos: descarga rota; mejor fallar la construcción que fallar las pruebas

csv.field_size_limit(10**8)
with open(sys.argv[1], encoding="utf-8") as fh:
    rows = list(csv.DictReader(fh))
pems = [r["PEM Info"].strip().strip("'") for r in rows if "BEGIN CERTIFICATE" in r.get("PEM Info", "")]
if len(pems) < MIN_CERTS:
    sys.exit(f"solo {len(pems)} intermedios: descarga incompleta")
for bundle in (certifi.where(), "/etc/ssl/certs/ca-certificates.crt"):
    with open(bundle, "a", encoding="utf-8") as fh:
        fh.write("\n" + "\n".join(pems) + "\n")
ssl.create_default_context(cafile=certifi.where())  # el bundle sigue siendo válido
print(f"{len(pems)} intermedios añadidos")
