# Manual Local Workflow: Setup Through Verification

This guide describes how to run the current MannerAI web application locally
and verify its processing path. It is written for Windows PowerShell first;
the shell helpers also have Bash equivalents. It does not authorize using a
shared or production database, broker, or vector store.

## What the workflow can currently prove

The web flow can submit a transcript through the authenticated Gateway and the
Meeting Service's atomic submission endpoint. The Meeting Service's outbox
dispatcher publishes eligible work to the AI Service; Redis/Celery delivers
jobs to a separate Celery consumer; the Worker fetches owner-authorized
transcript context and records job status/results in PostgreSQL. Search
indexing is separate and writes derived vectors to the configured Qdrant
collection using the local Qwen embedding provider.

**The chat-generation budget gate is currently fail-closed.** Until Phase 7.1
is approved and its exact runtime/tokenizer evidence is accepted, do not expect
live summaries, decisions, tasks, insights, or follow-up drafts from model
generation. Do not run the parity calibration script with `--allow-generation`
as part of this guide. A UI status such as “AI Queued” means queued work was
registered; it does not prove the broker accepted it or a worker consumed it.

## 1. Prerequisites

- Windows PowerShell, Git, Python 3.12+, Node.js 20.19+ or 22.12+, and npm.
- For local containers: Docker Desktop with the intended Docker context
  selected.
- Local PostgreSQL, Redis, and Qdrant endpoints that you have permission to
  use. The repository's default Compose services use named persistent volumes
  and development defaults; do not treat them as disposable test resources.
- For semantic indexing: an already installed/running local Ollama with the
  verified `qwen3-embedding:0.6b` model. Search uses `/api/embed`; it does not
  require chat generation. Do not download, start, or alter Ollama under this
  guide.
- Locally configured `.env` values and matching service keys. Keep private
  keys only in the service that signs with them; use the corresponding public
  keys in verifier services. Never paste keys, passwords, tokens, or full
  connection strings into a terminal transcript or support message.

Before starting anything, inspect the checkout and current local containers:

```powershell
Set-Location D:\projects-personal\meeting-summarizer-follow-up-ai-agent
git status -sb
git log -5 --oneline
docker context show
docker compose ps
```

If `docker compose ps` shows existing containers or the Docker context is not
the one intended, stop and confirm the target before using the infrastructure
scripts. Do not use `docker compose down`, volume removal, or cleanup commands
as part of routine startup.

## 2. Install project dependencies

Create the Python virtual environment if needed and install pinned packages:

```powershell
if (-not (Test-Path .venv\Scripts\python.exe)) {
    python -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m pip check
```

Install the frontend packages exactly from the lockfile:

```powershell
Push-Location frontend
npm ci
Pop-Location
```

If `.env` does not exist, create it without overwriting an existing file:

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
}
```

Edit `.env` locally and configure the intended local targets and service
credentials. Do not use production/shared values. Review the variable names
and ownership notes in `.env.example`; never print the file to verify it.
`frontend/.env.example` sets the browser API base to `/api/v1` and the Vite
proxy target to `http://localhost:8000`.

## 3. Prepare the local database and infrastructure

Use only a local database whose identity and data-retention expectations you
have confirmed. The current migration source head is
`0017_participant_identity_policy`. Existing local or persistent databases may
have older migration bookkeeping; their compatibility is not implied by test
results.

Read-only revision inspection (uses the `DATABASE_URL` loaded by the
repository's Alembic settings):

```powershell
& .\.venv\Scripts\python.exe -m alembic -c alembic.ini current
& .\.venv\Scripts\python.exe -m alembic -c alembic.ini history
```

Only for a **new, explicitly identified local development database** after
confirming the configured target and accepting that schema changes will be
made, apply the current source migrations:

```powershell
& .\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
```

Do not run `upgrade head` against an unknown, shared, or persistent database.
If the target contains data or reports an unknown/old revision (including
affected historical migration identifiers), stop and follow
[`deferred-live-verification.md`](deferred-live-verification.md) for a
target-specific review. Do not stamp, downgrade, or repair migration state by
guessing.

The optional local data-store startup command is:

```powershell
.\scripts\start-infra.ps1
```

It starts Compose PostgreSQL, Redis, and Qdrant. Those services use persistent
named volumes; this command is appropriate only when that local Compose
project and its data are the intended target. Do not start the full default
Compose application as an end-to-end test substitute: deployment keys,
isolated target identities, model networking, and live-generation approval
must be resolved separately.

## 4. Start backend processes

Open a separate PowerShell terminal for each long-running process. From the
repository root, start the API services:

```powershell
.\scripts\run-service.ps1 gateway   # public API and authentication, :8000
.\scripts\run-service.ps1 meeting   # meeting/transcript API, :8001
.\scripts\run-service.ps1 ai        # AI job publication/execution API, :8002
.\scripts\run-service.ps1 search    # indexing and retrieval API, :8003
```

The complete background path also needs both of these separate processes:

```powershell
.\scripts\run-service.ps1 dispatcher
.\scripts\run-service.ps1 celery
```

`dispatcher` polls the Meeting Service outbox. `celery` is the actual job
consumer and executes AI, indexing, and cleanup tasks. The `worker` command
starts only the Worker HTTP health API on port 8004; it does **not** consume
Celery work. Start it only if you want that health endpoint:

```powershell
.\scripts\run-service.ps1 worker
```

On Windows, the script uses Celery's `solo` pool with concurrency 1. Leave the
dispatcher and Celery terminals open while testing. To stop a process you
started, press `Ctrl+C` in its own terminal; do not stop processes you did not
start.

## 5. Start the frontend

In another terminal:

```powershell
Set-Location D:\projects-personal\meeting-summarizer-follow-up-ai-agent\frontend
npm run dev
```

Open the local URL Vite prints (normally `http://localhost:5173`). The frontend
calls `/api/v1` through the Vite proxy to Gateway port 8000. Keep the Gateway
available in its terminal.

## 6. Verify startup before submitting data

From a separate terminal, check the HTTP health endpoints:

```powershell
8000,8001,8002,8003 | ForEach-Object {
    Invoke-RestMethod "http://localhost:$_/health"
}
```

If the Worker health API was started, check port 8004 separately:

```powershell
Invoke-RestMethod http://localhost:8004/health
```

From the Celery consumer terminal, confirm startup shows the registered
`mannerai.process_ai_job`, `mannerai.index_transcript_job`, and
`mannerai.cleanup_transcript_index_job` tasks. To inspect workers and their
active queues read-only, use the repository's configured broker from the
Worker Service environment:

```powershell
Push-Location backend\worker-service
$env:PYTHONPATH = "$PWD;$PWD\.."
& ..\..\.venv\Scripts\python.exe -m celery -A worker_queue.celery_app:celery_app inspect ping
& ..\..\.venv\Scripts\python.exe -m celery -A worker_queue.celery_app:celery_app inspect registered
& ..\..\.venv\Scripts\python.exe -m celery -A worker_queue.celery_app:celery_app inspect active_queues
Pop-Location
```

These inspections contact the configured broker but do not publish or consume
a task. Confirm the effective broker target before running them. Do not assume
Redis DB 0: the repository's Compose Celery broker default is Redis DB 1. Do
not infer queue names from Redis key names; use Celery's `active_queues`.

If a health check or Celery inspection fails, stop here and resolve
configuration/connectivity before submitting a transcript. Do not requeue or
republish existing user jobs as a diagnostic.

## 7. Exercise the user workflow with synthetic data

1. Open the frontend and create an account through **Sign up**, then sign in.
   Signup creates an account; it does not sign the user in automatically.
2. Open **Add transcript**. The frontend retrieves the authenticated user's
   personal workspace; do not enter or guess an organization ID.
3. Use a short synthetic transcript you wrote for testing. Do not paste a
   real meeting transcript or personal data into an unverified environment.
   The import screen supports TXT, VTT, SRT, and JSON inputs and submits
   normalized transcript data through the atomic submission API.
4. Select the processing operations supported by the screen, confirm the
   submission once, and record the returned meeting link/ID from the UI. Avoid
   repeated clicks; idempotency protects request retries but is not a reason to
   submit duplicate test content.
5. Open the meeting workspace. Verify the transcript revision and persisted
   processing/index status shown by the API. Check the Meeting Service,
   dispatcher, AI, Celery, Worker, and Search terminal logs for the same job
   flow; never copy tokens, transcript bodies, or signed envelopes into a bug
   report.
6. Treat statuses honestly: `AI Queued` is not proof of consumption. With the
   Phase 7.1 generation gate closed, a model-dependent job should fail closed
   rather than produce a real summary. Do not weaken the gate or run
   `ollama_token_parity_calibrate.py --allow-generation` without the separate
   approved Phase 7.1 procedure.
7. Search/indexing is a separate path. It requires Search, Qdrant, and the
   configured local Qwen embedding endpoint. Use only synthetic text. A
   successful embedding/index status does not prove AI chat generation works.
8. Search the synthetic material and open the cited meeting/source. Verify the
   result is owner-scoped and tied to the current transcript revision. The
   Intelligence experience exposes retrieved evidence; generated answers
   remain blocked until their prerequisites are accepted.
9. Review analytics for the test account. Empty or unavailable values are
   valid; do not infer missing history or AI output from sample UI states.

Follow-up items are drafts requiring owner review. This workflow does not
authorize Gmail linking or sending.

## 8. Troubleshooting checklist

- **Health endpoint unavailable:** check the service terminal, port, and
  service URL settings; start one service per terminal and resolve the earliest
  startup failure first.
- **Meeting remains Pending / AI Queued:** verify the dispatcher is running,
  Celery `inspect ping` responds, the worker registered the task names, and
  `active_queues` reports the consumer's queues. Check the outbox/job through
  read-only, owner-authorized tools. Do not use guessed Redis queue names or
  mutate existing rows.
- **AI result not produced:** check for the safe budget-gate rejection. Real
  generation remains blocked until exact tokenizer/request parity and runtime
  budget evidence is approved.
- **Indexing unavailable:** verify Search configuration, configured collection
  `meeting_chunks_qwen3_v1`, vector size 1024/cosine, and the already-running
  Qdrant and local embedding runtime. Do not delete or recreate a collection
  to troubleshoot.
- **Authentication or service-auth errors:** confirm the intended key pairs
  match across signer/verifier services without printing or copying key
  material. Never substitute development secrets into a shared deployment.
- **Migration error or unexpected revision:** stop. Do not stamp or downgrade;
  inspect the explicit target and consult the migration safety runbook.

## 9. Stop services and preserve local data

Press `Ctrl+C` only in the terminals for processes you started. This guide does
not stop Docker containers or remove volumes. Leave data stores running if you
intend to preserve their data; before any container shutdown, inspect the
Compose project and volume policy. Never use `docker compose down -v` as routine
cleanup.

## 10. What this manual run does not establish

- Persistent database migration compatibility or transaction/concurrency
  guarantees.
- Deployed or shared Redis/Celery reliability, or live Worker → Search
  integration.
- Approved Phase 7.1 generation/token-budget verification.
- Gmail OAuth, recipient resolution, or email sending.
- Production security, deployment resilience, performance, or formal
  accessibility conformance.

Record the date, branch/commit, service versions, exact synthetic test steps,
observed statuses, and failures. Keep manual observations separate from unit,
mock, disposable-database, and deployed-integration evidence.
