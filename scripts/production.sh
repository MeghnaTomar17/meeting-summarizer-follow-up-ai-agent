#!/usr/bin/env bash
# Explicit operations only; no provisioning, automatic migrations or volume deletion.
set -euo pipefail
cd "$(dirname "$0")/.."
env_file="${CONVERRA_ENV_FILE:-.env.production.local}"
[[ -f "$env_file" ]] || { echo "Missing production environment file" >&2; exit 1; }
[[ "$(stat -c %a "$env_file")" == 600 ]] || { echo "Environment file must have mode 600" >&2; exit 1; }
# Reject placeholders; do not echo the environment or rendered Compose config.
if grep -q REPLACE_ME "$env_file"; then echo "Replace template placeholders" >&2; exit 1; fi
for key in POSTGRES_PASSWORD REDIS_PASSWORD JWT_SECRET INTERNAL_PRINCIPAL_PRIVATE_KEY INTERNAL_PRINCIPAL_PUBLIC_KEY BACKGROUND_JOB_SIGNING_PRIVATE_KEY BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY OUTBOX_PUBLICATION_AUTH_PUBLIC_KEY GOOGLE_CLIENT_ID GOOGLE_CLIENT_SECRET GMAIL_ENCRYPTION_KEY TLS_DIR; do
  if [[ -v "$key" ]]; then echo "Unset shell variable $key before using the production env file" >&2; exit 1; fi
done
dc() { docker compose --project-name converra-production --env-file "$env_file" -f docker-compose.production.yml "$@"; }
case "${1:-}" in
  validate) dc config --quiet ;;
  build) dc build gateway-service meeting-service ai-service search-service worker-service nginx ;;
  data) dc up -d --wait postgres redis qdrant ollama ;;
  models)
    if [[ -n "$(dc ps --status running -q ai-service celery-worker search-service)" ]]; then
      echo "Stop inference clients before pulling models." >&2; exit 1
    fi
    dc exec -T ollama ollama pull llama3.2:3b
    dc exec -T ollama ollama pull qwen3-embedding:0.6b
    ;;
  calibrate)
    # Operator must stop ingress/consumer before changing models or recalibrating.
    if [[ -n "$(dc ps --status running -q ai-service celery-worker search-service)" ]]; then
      echo "Stop inference clients before calibration." >&2; exit 1
    fi
    dc run --rm --no-deps model-check python /app/backend/scripts/verify-models.py --allow-generation
    ;;
  migrate)
    if [[ -n "$(dc ps --status running -q gateway-service meeting-service celery-worker outbox-dispatcher)" ]]; then
      echo "Stop application writers before migrating." >&2; exit 1
    fi
    dc --profile maintenance run --rm migrate
    ;;
  start)
    dc run --rm --no-deps schema-check
    dc run --rm --no-deps model-check
    dc up -d --wait --wait-timeout 300
    ;;
  stop)
    # Stop new submissions, then publication, drain the solo consumer, then APIs.
    dc stop nginx gateway-service outbox-dispatcher
    dc stop celery-worker
    dc stop worker-service ai-service search-service meeting-service
    ;;
  status) dc ps -a ;;
  logs) shift; dc logs --tail=100 "$@" ;;
  backup)
    umask 077
    [[ $# == 2 && ! -e "$2" ]] || { echo "Provide a new backup filename outside the repository" >&2; exit 1; }
    backup_path="$(realpath -m -- "$2")"
    case "$backup_path" in
      "$PWD"|"$PWD"/*) echo "Keep database backups outside the repository" >&2; exit 1 ;;
    esac
    # noclobber prevents accidental overwrite; validate separately with pg_restore --list.
    (set -o noclobber; dc exec -T postgres pg_dump -U converra -d converra -Fc > "$backup_path")
    ;;
  *) echo "Usage: $0 {validate|build|data|models|calibrate|migrate|start|stop|status|logs|backup}"; exit 2 ;;
esac
