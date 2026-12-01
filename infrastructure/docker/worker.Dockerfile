# worker-service image — used by two Compose services:
#   worker-service  : HTTP health API (uvicorn, port 8004)
#   celery-worker   : the Celery consumer that actually executes jobs
#
# The Celery runtime composes AI Service and Meeting Service code in-process
# (isolated per-service imports; see backend/worker-service/jobs/runtime.py),
# so those service packages are copied alongside the worker.

FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system appuser \
    && useradd --system --gid appuser --home-dir /app appuser

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/worker-service ./backend/worker-service
COPY backend/ai-service ./backend/ai-service
COPY backend/meeting-service ./backend/meeting-service
COPY backend/shared ./backend/shared

RUN chown -R appuser:appuser /app

ENV PYTHONPATH=/app/backend/worker-service:/app/backend
ENV APP_ENV=production

WORKDIR /app/backend/worker-service

USER appuser

EXPOSE 8004

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -f http://localhost:8004/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8004"]
