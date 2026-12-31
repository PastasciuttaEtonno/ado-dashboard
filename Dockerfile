FROM python:3.15-alpine AS base
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Correzioni di sicurezza uscite dopo l'immagine base; tzdata serve alla variabile TZ.
RUN apk upgrade --no-cache && apk add --no-cache tzdata
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY app app

FROM base AS test
RUN pip install --no-cache-dir pytest
COPY tests tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]

FROM base AS app
# pip serve solo per costruire l'immagine
RUN pip uninstall -y --root-user-action=ignore pip && rm -rf /usr/local/lib/python3.13/ensurepip
USER nobody
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]

# Cerca vulnerabilità note nell'immagine finale: sistema e dipendenze Python.
# Le elenca tutte; fallisce solo per quelle gravi che hanno già una correzione.
FROM aquasec/trivy:0.77.0 AS check
COPY --from=app / /image
ENTRYPOINT ["sh", "-c", "trivy rootfs -q --scanners vuln /image && trivy rootfs -q --scanners vuln --skip-db-update --ignore-unfixed --severity HIGH,CRITICAL --exit-code 1 /image >/dev/null"]

FROM app
