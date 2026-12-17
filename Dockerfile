# Servidor de OfiAgente (API + chat web + panel de administración).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    OFIAGENTE_DATA_DIR=/data \
    OFIAGENTE_RELEASES_DIR=/releases \
    OFIAGENTE_DATABASE_URL=sqlite:////data/ofiagente.db

WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install -r server/requirements.txt

COPY core/ofiagente_core core/ofiagente_core
COPY server/app server/app

RUN useradd --system --uid 10001 --home /app ofiagente \
    && mkdir -p /data /releases && chown ofiagente /data /releases
USER ofiagente
WORKDIR /app/server
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# Detrás de Nginx Proxy Manager: se confía en sus cabeceras X-Forwarded-*.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-keep-alive", "75"]
