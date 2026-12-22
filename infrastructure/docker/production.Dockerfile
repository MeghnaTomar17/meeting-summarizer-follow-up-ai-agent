# One shared dependency layer; each target copies only its service code.
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS base
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 appuser && useradd -u 10001 -g 10001 -M appuser
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/shared ./backend/shared
COPY infrastructure/production/check-process.py /app/check-process.py
RUN mkdir /app/runtime /app/parity && chown 10001:10001 /app/runtime /app/parity
ENV PYTHONPATH=/app/backend APP_ENV=production PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FASTAPI_OTEL_AUTO_CONFIGURE=false OTEL_SDK_DISABLED=true HF_HUB_DISABLE_TELEMETRY=1
USER 10001:10001

FROM base AS gateway
COPY backend/gateway-service /app/backend/gateway-service
WORKDIR /app/backend/gateway-service
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]

FROM base AS meeting
COPY backend/meeting-service /app/backend/meeting-service
COPY backend/migrations /app/backend/migrations
COPY alembic.ini /app/alembic.ini
COPY infrastructure/production/check-schema.py /app/check-schema.py
WORKDIR /app/backend/meeting-service
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8001"]

FROM base AS ai
COPY backend/ai-service /app/backend/ai-service
COPY backend/scripts/ollama_token_parity_calibrate.py /app/backend/scripts/
COPY infrastructure/production/verify-models.py /app/backend/scripts/
COPY docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.25.json /app/reviewed-parity.json
WORKDIR /app/backend/ai-service
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8002"]

FROM base AS search
COPY backend/search-service /app/backend/search-service
WORKDIR /app/backend/search-service
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8003"]

FROM base AS worker
COPY backend/worker-service /app/backend/worker-service
COPY backend/ai-service /app/backend/ai-service
COPY backend/meeting-service /app/backend/meeting-service
ENV PYTHONPATH=/app/backend/worker-service:/app/backend
WORKDIR /app/backend/worker-service
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8004"]
