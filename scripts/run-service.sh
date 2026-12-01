#!/usr/bin/env bash
# MannerAI — run a backend service or background process locally in venv
#
# Usage: ./scripts/run-service.sh <target>
#
#   HTTP services (uvicorn, auto-reload):
#     gateway | meeting | ai | search | worker
#   Background processes (each needs its own terminal):
#     celery      Celery consumer that executes AI/indexing/cleanup jobs
#     dispatcher  Meeting Service outbox dispatcher (publishes queued jobs)
#
# A meeting stays "Pending / AI Queued" unless BOTH celery and dispatcher run.
# 'worker' is only the Worker HTTP health API; it never consumes jobs.

set -euo pipefail

SERVICE="${1:-}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="$ROOT/.venv/bin/python"

if [[ ! -f "$PYTHON" ]]; then
  echo "Virtual env not found. Run ./scripts/setup.sh first." >&2
  exit 1
fi

usage() {
  echo "Usage: $0 gateway|meeting|ai|search|worker|celery|dispatcher" >&2
  exit 1
}

case "$SERVICE" in
  gateway) DIR="backend/gateway-service"; MODULE="app.main:app"; PORT=8000 ;;
  meeting) DIR="backend/meeting-service"; MODULE="app.main:app"; PORT=8001 ;;
  ai)      DIR="backend/ai-service";      MODULE="app.main:app"; PORT=8002 ;;
  search)  DIR="backend/search-service";  MODULE="app.main:app"; PORT=8003 ;;
  worker)  DIR="backend/worker-service";  MODULE="app.main:app"; PORT=8004 ;;
  celery)
    export PYTHONPATH="$ROOT/backend/worker-service:$ROOT/backend"
    cd "$ROOT/backend/worker-service"
    echo "Starting Celery consumer (broker from CELERY_BROKER_URL, default redis://localhost:6379/1)..."
    exec "$PYTHON" -m celery -A worker_queue.celery_app:celery_app worker \
      --pool=solo --concurrency=1 --prefetch-multiplier=1 --loglevel=INFO
    ;;
  dispatcher)
    export PYTHONPATH="$ROOT/backend"
    cd "$ROOT/backend/meeting-service"
    echo "Starting Meeting Service outbox dispatcher..."
    exec "$PYTHON" -m app.outbox_dispatcher
    ;;
  *) usage ;;
esac

export PYTHONPATH="$ROOT/backend"
cd "$ROOT/$DIR"

echo "Starting ${SERVICE}-service on port ${PORT}..."
exec "$PYTHON" -m uvicorn "$MODULE" --host 0.0.0.0 --port "$PORT" --reload
