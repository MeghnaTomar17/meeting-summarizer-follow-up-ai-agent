# Running background processing and unblocking AI generation

Covers execution-plan Phases 1 and 2. Follow it on the machine that runs
Ollama.

## 1. Processes a meeting needs

A submitted meeting is only processed when **all** of these run:

| Process | Local (venv) | Compose service |
| --- | --- | --- |
| Gateway, Meeting, AI, Search APIs | `run-service <gateway\|meeting\|ai\|search>` | `*-service` |
| Outbox dispatcher (publishes queued jobs to the AI Service) | `run-service dispatcher` | `outbox-dispatcher` |
| **Celery consumer** (executes AI, indexing, cleanup jobs) | `run-service celery` | `celery-worker` |
| Worker HTTP health API (does *not* consume jobs) | `run-service worker` | `worker-service` |
| PostgreSQL, Redis, Ollama (+ Qdrant for search) | `start-infra` / Ollama app | `postgres`, `redis`, `qdrant` |

`run-service` is `scripts/run-service.ps1` on Windows (Celery runs with
`--pool=solo`) and `scripts/run-service.sh` elsewhere. The broker is
`CELERY_BROKER_URL` (default `redis://localhost:6379/1`). Check the right Redis DB
with `redis-cli -n 1 LLEN celery`; bare `redis-cli` uses DB 0.

Check the consumer:

```powershell
cd backend\worker-service
$env:PYTHONPATH = "$PWD;$PWD\.."
..\..\.venv\Scripts\python.exe -m celery -A worker_queue.celery_app:celery_app inspect ping
```

## 2. Meetings already stuck before this fix

Before this fix, the AI Service rejected every outbox publication with HTTP 422
(strict UUID contracts). Those events now stay `pending` with
`last_error_category = 'request_rejected'`. Rejected events count as permanent
failures, so the fixed dispatcher does **not** retry them on its own.

After you deploy the fix, check the events first:

```sql
SELECT id, event_type, status, attempt_count, last_error_category, created_at
FROM job_outbox_events
WHERE status = 'pending' AND last_error_category = 'request_rejected';
```

If you want those meetings processed, re-queue exactly those rows. This
mutates your database, so review the rows and back up first:

```sql
UPDATE job_outbox_events
SET last_error_category = NULL, last_error_message = NULL,
    attempt_count = 0, lock_token = NULL, locked_until = NULL,
    available_at = now()
WHERE status = 'pending' AND last_error_category = 'request_rejected';
```

Alternatively, just submit the meeting again.

## 3. Unblock AI generation (one time per machine)

1. Install the updated dependencies: `pip install -r requirements.txt` (adds
   `tokenizers`, pins the Celery transport stack).
2. Make sure Ollama is running and `ollama pull llama3.2:3b` is done.
3. Optional: change the defaults in `.env`. These are `AI_CONTEXT_TOKENS=8192`,
   `AI_MAX_OUTPUT_TOKENS=4096` and `AI_BUDGET_SAFETY_MARGIN_TOKENS=256`. Set
   `OLLAMA_TIMEOUT_SECONDS=300`, because the old value of 30 is too short for
   CPU generation.
4. Record token-parity evidence:

   ```powershell
   & .\.venv\Scripts\python.exe backend\scripts\ollama_token_parity_calibrate.py --allow-generation
   ```

   It prints one line per probe and writes `.mannerai/ollama-token-parity.json`
   only if every count matches Ollama exactly. For Docker, the same folder is
   mounted read-only into `ai-service` and `celery-worker`.
5. Restart the AI Service and the Celery consumer.

If the script reports `MISMATCH`, no evidence is written and generation stays
blocked. Keep the printed counts: they show where the tokenizer or template
differs from your Ollama build. Upgrading Ollama or re-pulling the model changes
the identity, so run step 4 again afterwards.

## Verified in development

* Fresh PostgreSQL 16: all migrations 0001 to 0016 apply. All opt-in
  PostgreSQL and live Redis/Celery integration suites pass.
* Full local stack: Gateway signup, then meeting submission, then outbox,
  dispatcher, AI publication, Redis, the Celery consumer, a claimed job, and
  finally a terminal job state.
* Every image's start command boots its service. The `celery-worker` command
  and its `inspect ping` health check work.
* Not done here: generation against a real Ollama runtime. That is the operator
  step 3.4 above.
