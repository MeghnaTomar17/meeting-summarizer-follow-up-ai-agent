# Project Handoff — MannerAI Meetings Platform

**Repository:** `D:\projects-personal\meeting-summarizer-follow-up-ai-agent`
**Branch:** `main`
**Implementation checkpoint before this handoff:** `274e68d`
**Roadmap source of truth:** [`roadmap.md`](roadmap.md)

This handoff records the repository state for continuation. Resolve the final
branch head, including the commit that adds this document, with
`git rev-parse HEAD` after synchronization.

## Product and architecture

MannerAI is a meeting intelligence workspace for authenticated users to manage
meetings and transcript revisions, review AI-produced summaries/tasks/decisions
and follow-up drafts, search transcript evidence, and inspect analytics. Follow-
up content is review-only; there is no automatic email sending. The system is
local-model-first. Do not add a paid OpenAI inference dependency to the normal
application path.

The backend is Python 3.12+, FastAPI, Pydantic settings, SQLAlchemy async,
Alembic, PostgreSQL, Celery/Redis, Qdrant, and local Ollama. The frontend is
React 19, TypeScript 5.8, Vite 6, and React Router 6. The frontend calls the
Gateway, not internal services directly.

| Process | Port | Role |
| --- | ---: | --- |
| Gateway Service | 8000 | Public API, authentication boundary, request routing |
| Meeting Service | 8001 | Owner-scoped meeting/transcript/domain data, jobs and outbox |
| AI Service | 8002 | AI contracts, processing and signed publication boundaries |
| Search Service | 8003 | Embeddings, Qdrant indexing/retrieval, owner filters |
| Worker Service HTTP API | 8004 | Health/readiness API; **not** a Celery consumer |
| Frontend | 5173 | Vite development server |
| PostgreSQL / Redis / Qdrant | 5432 / 6379 / 6333 | Persistence, broker and vector store |

Repository map:

```text
backend/
  ai-service/          AI API and processing contracts
  gateway-service/     Public API boundary
  meeting-service/     Meeting domain, outbox, dispatcher, repositories
  search-service/      Embedding, indexing, Qdrant and retrieval
  shared/              Shared schemas, ORM, security and lifecycle code
  worker-service/      Worker HTTP API and Celery task/runtime modules
  migrations/          Alembic revisions (current source head 0016)
  tests/               Unit, mock, and explicitly guarded integration tests
frontend/src/          React routes, pages, API clients, components and styles
database/               PostgreSQL and Qdrant documentation
docs/                   Architecture, API, operations, engineering and UI docs
scripts/                Windows setup and service launch scripts
infrastructure/         Docker build and proxy configuration
roadmap.md              Authoritative implementation status and requirements
```

## Roadmap checkpoint

The checked-in roadmap currently defines Phases **0–24**, not 0–25 as one
handoff request described. `roadmap.md` remains authoritative; do not add or
renumber a phase without project-owner direction.

- Phases 0–6: recorded complete.
- Phase 7: in progress. Transcript mapping, persisted result pipeline, and
  output validation work exist. Phase 7.1 Ollama generation/token accounting
  remains parked and fail-closed. Assignee identity resolution remains a
  product/data dependency; follow-up recipient selection requires owner review.
- Phases 8–9: in progress. Atomic submission/outbox, bounded retry and separate
  ambiguity recovery, polling dispatcher, signed job envelopes, worker task
  lifecycle, lease fencing, result persistence, and transactional
  `Meeting.status` projection are implemented. Live deployed broker/consumer
  behavior is still unverified.
- Phase 10: in progress. Qwen3 embedding adapter, versioned Qdrant collection,
  source validation, revision-bound indexing and cleanup jobs, tombstones,
  and bounded reconciliation are implemented. Live provider/service execution
  and persistent-database migration compatibility remain separate checks.
- Phases 11–14: in progress. Search, evidence exploration, analytics, and
  authenticated frontend experiences exist; deployed integration and rendered
  browser review remain incomplete.
- Phase 15: partially complete. Gateway contracts and mocked boundaries exist;
  deployed Gateway-to-service verification is pending.
- Phase 16: not started (Gmail requires product approval, OAuth design and
  credentials).
- Phase 17: partially complete; production observability, key lifecycle,
  adversarial, performance and deployed reliability work remains.
- Phase 18: ongoing; offline test layers exist, while broad/live end-to-end
  coverage remains pending.
- Phase 19: deferred. Phase 20: not started. Phase 21: not started.
- Phases 22–23: ongoing documentation/engineering records. Phase 24: not
  started.

Do not mark a phase complete based on mocks. See the roadmap and
[`docs/operations/deferred-live-verification.md`](docs/operations/deferred-live-verification.md)
for evidence and prerequisites.

## Implemented foundations and important constraints

- Meetings and immutable transcript revisions are owner-scoped. Submission
  stores the transcript revision, job/idempotency receipt, and typed outbox
  event atomically.
- The Meeting Service outbox dispatcher publishes signed AI/index/cleanup jobs
  and acknowledges only after confirmed publication. Ordinary publication
  retries are capped at three; there is one separate ambiguity-recovery claim.
  Delivery is at-least-once, not exactly-once. Stable IDs support deduplication.
- The outbox dispatcher is a separate Meeting Service process. One-shot
  commands remain available. Terminal requeue/recovery still requires an
  authorized, audited operator design; direct SQL requeue is unsupported.
- `ProcessingJobRecord` is authoritative; `Meeting.status` is a transactional
  projection. Lease token and expiry fence worker completion/failure.
- Worker tasks currently register as `mannerai.process_ai_job`,
  `mannerai.index_transcript_job`, and
  `mannerai.cleanup_transcript_index_job`. `worker_queue/celery_app.py`
  includes these modules. Producers do not specify an explicit queue or task
  route; absent external configuration Celery's library default queue applies.
- `scripts/run-service.ps1 worker` launches Uvicorn on port 8004 only. It does
  **not** launch a Celery consumer. Compose's `worker-service` is likewise the
  HTTP process; Compose has an `outbox-dispatcher`, but no separate Celery
  worker service. The documented consumer command is below.
- Search defaults to the locally verified `qwen3-embedding:0.6b`, 1024
  dimensions, digest
  `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`,
  and `meeting_chunks_qwen3_v1` with Cosine distance. The legacy 1536-dimensional
  `meeting_chunks` collection must not be recreated or reused for Qwen vectors.
- The configured chat model is not sufficient evidence for exact token
  accounting. Generation remains fail-closed until runtime/model identity,
  complete request counting, context and output-budget evidence is accepted.
- Do not infer a user's identity from transcript names, turn model-provided IDs
  into authorization, or automatically send generated email.
- Migrations 0011–0016 are in the source chain; current head is
  `0016_transcript_work_indexes`. Disposable integration tests have previously
  exercised that chain. Persistent/deployed `alembic_version` state is unknown;
  never stamp or migrate a persistent database without exact target approval.
- Default Compose includes persistent named volumes and development defaults.
  It is not a safe unspecified live-test target. Use the existing target safety
  guards and isolated-resource procedures.

## Local setup and commands

On Windows PowerShell, first inspect `.env.example`, create the local `.env`
using the setup script if appropriate, and supply locally provisioned secrets
without committing them. `scripts/setup.ps1` creates `.venv`, installs
`requirements.txt`, and copies `.env.example` only when `.env` is absent; it
can install dependencies and should be run only when needed.

```powershell
Set-Location D:\projects-personal\meeting-summarizer-follow-up-ai-agent
.\scripts\setup.ps1
npm --prefix frontend ci
```

Run each API in its own PowerShell window:

```powershell
.\scripts\run-service.ps1 gateway   # 8000
.\scripts\run-service.ps1 meeting   # 8001
.\scripts\run-service.ps1 ai        # 8002
.\scripts\run-service.ps1 search    # 8003
.\scripts\run-service.ps1 worker    # 8004 HTTP API only
npm --prefix frontend run dev        # 5173
```

The Meeting Service dispatcher runs separately (`python -m app.outbox_dispatcher`;
Compose defines `outbox-dispatcher`). The one-shot operator command is
`python -m app.outbox_dispatch_once`. Do not start default Compose or contact
infrastructure solely to validate this handoff.

To run an actual Celery consumer from the repository root in a separate
PowerShell process, after the required isolated Redis, keys and configuration
are explicitly provisioned:

```powershell
$env:PYTHONPATH = "$PWD\backend\worker-service;$PWD\backend"
.\.venv\Scripts\python.exe -m celery -A worker_queue.celery_app:celery_app worker --pool=solo --concurrency=1 --prefetch-multiplier=1 --loglevel=INFO
```

This command is documented in `docs/architecture/project-foundation.md`; it
was not run as part of this synchronization. Do not mistake an HTTP health
response or a Redis `LLEN celery` snapshot for proof of worker consumption.

## Testing and verification evidence

Commands documented by the project:

```powershell
$env:PYTHONPATH = "$PWD\backend;$PWD\backend\gateway-service;$PWD\backend\meeting-service;$PWD\backend\ai-service;$PWD\backend\search-service;$PWD\backend\worker-service"
& .\.venv\Scripts\python.exe -m unittest discover -s backend/tests -p "test_*.py" -v
npm --prefix frontend test -- --run
npm --prefix frontend run typecheck
npm --prefix frontend run build
git diff --check
```

Evidence available for this handoff:

- Frontend: 82 tests passed across 15 files; typecheck and production build
  passed. No screenshots were captured; browser rendering is still pending.
- Focused offline backend group: 44 tests passed (Worker settings, integration
  target safety, transcript-index migration structure, timezone, search-vector
  contracts, Compose security, and outbox retry policy).
- Phase 14 in-process/local Windows PowerShell tests: meeting-detail 4,
  meeting-service 35, transcript-routes 14, combined 53, and the targeted
  Gateway atomic-submission contract test 1 all passed. The three-module
  combined duration was 5.033s; the targeted Gateway test took 1.251s. See the
  deferred-verification register for exact commands and other durations.
- The broad backend discovery attempt in the managed runner stalled before its
  first assertion in Python 3.12 Windows Proactor `socket.socketpair()` setup.
  It is inconclusive, not a failure or pass. Local PowerShell runs above resolved
  that specific blocker for their modules; they do not establish a full-suite
  pass.
- Historical disposable PostgreSQL and isolated Qdrant runs are recorded in
  `roadmap.md`; they are not evidence about persistent databases or deployed
  services.
- No database migration, live service, Redis/Celery consumer, Qdrant request,
  or Ollama generation was run for this handoff.

## Unresolved work and next priorities

1. **Processing consumer investigation (immediate):** the operator observed a
   new meeting as `Pending / AI Queued`, Redis `PING` as `PONG`, and
   `LLEN celery` as zero, while the Worker terminal showed only Uvicorn. Runtime
   consumer presence and whether the event reached Redis were not independently
   confirmed in this environment. Check read-only `celery inspect active`,
   `registered`, and `active_queues` against the intended broker; inspect the
   persisted outbox/job status through the already-approved local tooling. Do
   not enqueue, consume, retry, or alter tasks until the owner authorizes it.
2. Verify the separately launched Celery consumer and outbox dispatcher
   together using an approved isolated Redis/PostgreSQL environment, without
   treating HTTP Worker health as consumer health.
3. Complete the persistent Alembic revision-state audit before any deployment
   migration. Old shortened revision IDs may exist; read-only inspection only
   until an exact persistent target is approved.
4. Continue approved isolated integration verification for PostgreSQL,
   Redis/Celery, Qdrant and Gateway/Search as listed in the deferred register.
5. Keep Phase 7.1 generation blocked until complete rendered-request token
   counting, tokenizer/runtime parity, effective context, output reserves and
   margin are proven. Do not generate meeting summaries during verification.
6. Continue Phase 14 browser-based responsive/accessibility review only when a
   browser is available; no rendered screenshot evidence is currently claimed.
7. Keep Gmail unimplemented until OAuth/product requirements and credentials
   are approved.

## Rules for the next assistant

- Read `roadmap.md` and inspect the actual working tree before editing.
- Preserve user changes; never reset, clean, stash, overwrite, or stage broad
  wildcard paths. Make small changes and review diffs.
- Preserve service boundaries, owner scoping, signed envelopes, lease fencing,
  transaction semantics, and fail-closed AI generation.
- Never run destructive database operations, apply migrations to persistent
  targets, or start shared services without exact target approval.
- Do not introduce paid OpenAI inference dependencies into the local-model-first
  application path; explicit legacy adapter support is not an automatic
  fallback.
- Separate implementation, tests, and documentation commits where practical.
- Never push unless the user explicitly asks.
