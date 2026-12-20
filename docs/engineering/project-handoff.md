# Project Handoff — MannerAI Meetings Platform

> **Stabilization update (Gates A to H, December 2026).** Deadline grounding, participant
> management, task editing, follow-up recipient reliability, a shared answer evidence
> engine and meeting-scoped Ask AI were implemented and tested offline; migrations 0020 and
> 0021 were added. Read [stabilization-status.md](stabilization-status.md) first for the
> item-by-item status, behavior changes and open decisions, and
> [the live test guide](../operations/stabilization-live-test-guide.md) for everything that
> still needs the model machine. Model-quality claims are **unmeasured**. Older notes below
> describe prior milestones.

**Functional checkpoint through Task 11C.** The owner confirmed local manual
acceptance. Preserve this behavior during the next frontend phase. Older
status notes below describe prior milestones. See the [engineering record](problems-and-solutions.md)
and the [disposable recovery procedure](../operations/task11-acceptance.md).
Production persistence, backup restoration, capacity testing, CI/CD and
deployment are still open. Audio transcription remains deferred.

**Repository:** meeting-summarizer-follow-up-ai-agent
**Branch:** main
**Historical baseline recorded when this handoff was written:** the initial project roadmap and engineering handoff checkpoint.
**Authoritative roadmap:** roadmap.md (the repository currently defines Phases 0–24).

## Read before implementation

1. Read roadmap.md for authoritative scope/status.
2. Read docs/engineering/execution-plan.md for the audited, dependency-ordered implementation plan and acceptance criteria.
3. Independently inspect current code, tests, and Git state before each phase; the plan is not proof of completion.

## Project

MannerAI is a meeting intelligence workspace for authenticated users: meetings and transcript revisions, summaries/tasks/decisions/insights/follow-up drafts, semantic search and analytics. Backend services use Python 3.12+, FastAPI, SQLAlchemy/Alembic/PostgreSQL, Celery/Redis, Qdrant and local Ollama. Frontend is React 19, TypeScript, Vite and React Router. Gateway is the public API boundary.

Main services: Gateway 8000; Meeting 8001; AI 8002; Search 8003; Worker HTTP API 8004; frontend 5173. Worker HTTP health is not a Celery consumer. The actual Celery command and process split are in docs/architecture/project-foundation.md and docs/engineering/execution-plan.md.

## Update — execution-plan Phases 1–2 completed (2026-12-01)

The previous checkpoint reported commit IDs `fd8333d`, `f02c4d2`, `cc925de`, `b636590`; none resolves to a commit object in the available repository or verified bundle, so their contents remain unverified historical references. Details recorded at the time are in
docs/operations/run-and-unblock-processing.md and
docs/architecture/model-context-budgeting.md.

- Root causes of "Pending / AI Queued":
  1. The AI Service rejected every outbox publication with 422, because strict
     UUID contracts were validated in Pydantic Python mode.
  2. The worker crashed on every AI job by calling `.value` on operation
     strings.
  3. No Celery consumer process ran.
  4. The worker's indexing and cleanup runtimes imported Meeting repositories
     under the wrong `app` package.
  5. Unpinned kombu crashed the Redis worker at startup.
- The ai, search and worker images started a non-existent `main:app`, and
  settings crashed in images because they have no repository root.
- Generation: an exact counter (Ollama debug render plus the installed model's
  GGUF tokenizer) and explicit `num_ctx`/`num_predict`. It is gated on operator
  parity evidence from `backend/scripts/ollama_token_parity_calibrate.py
  --allow-generation`. This has not yet been run against a real Ollama.
- Owner action: possibly re-queue outbox events already stuck as
  `request_rejected` (SQL in the runbook; it mutates the database, so approval
  is required).
- Phase 3 (assignee and recipient policy) has not started.

## Update — execution-plan Phase 3 completed (2026-12-10)

- Rule: no automatic name→identity or name→address resolution. The meeting
  owner assigns tasks only to current members of the meeting's organization;
  AI names are stored as `suggested_assignee_name`. Model recipients are stored
  as `suggested_recipients`; only owner-supplied `recipients` count, stamped
  with `recipients_confirmed_at`. Follow-ups cannot leave `draft`.
- Migration `0017_participant_identity_policy` (additive). Verified only on a
  disposable PostgreSQL 16; persistent and deployed databases are not migrated.
  Owner action: apply 0017 to the local database with approval.
- Fixed `PATCH` task failing with `MissingGreenlet` on real PostgreSQL.
- Evidence and limits: roadmap Phase 7.3, docs/api/README.md and PS-057.
- Next per plan: Phase 4 (verify Phase 10 indexing/reconciliation safely),
  pending owner approval.

## Update - execution-plan Phase 4 verification (2026-12-12)

The Phase 3 project checkpoint immediately preceding the Phase 4 verification record is the baseline. Phase 4 remains open for
live vector verification. A fresh PostgreSQL 18 cluster on loopback passed
all 15 atomic submission/outbox tests with a schema migrated through
`0017_participant_identity_policy`. A separate run of the strengthened
mixed index/cleanup reconciliation test passed with batch size one and zero
eligible jobs on replay. The transcript revision migration suite passed 3/3 and processing-result
persistence passed 8/8. Each database returned to an empty Alembic bookkeeping
table. The temporary clusters were shut down.

The live Qwen fixture now exercises Search indexing and owner-scoped retrieval
through the Ollama embedding adapter when explicitly enabled. The Phase 4 run
could not execute the Qdrant suites or the real embedding round trip. Docker
Desktop's engine was unavailable and the Python environment lacked
`qdrant-client`. Two composed Worker/Search tests returned HTTP 503 on the
vector path. The operations runbook records the target requirements and the
proposed audited recovery procedure for terminal jobs.

## Update - execution-plan Phase 5 (2026-12-12)

| Boundary | Verified behavior | Evidence |
| --- | --- | --- |
| Gateway to Search | Signed owner, bounded result count, requested meeting filter, empty results and sanitized errors | Gateway search HTTP/client tests |
| Gateway to Meeting | Current owner-authorized revisions survive validation; stale or deleted source references drop out | Gateway search and cross-meeting evidence tests |
| Cross-meeting evidence | Structured pages retain entity and meeting IDs; semantic chunks retain revision, segment index and score | Repository, route and service fixture tests |
| Cross-meeting answers | Fabricated citation IDs and model-supplied provenance are rejected; unverified Ollama budget blocks provider HTTP | Answer service and Ollama provider tests |
| Analytics | Latest revision supplies speaker counts; owner-scoped summaries, tasks and follow-ups match fixture expectations | Disposable PostgreSQL 18 fixture, analytics service and route tests |

Phase 5 contract and database checks passed. See the [fixture results](../operations/analytics-postgres-fixture.md).
Live embedding quality and deployed Qdrant integration still require the Phase 4 vector run.

## Current checkpoint

Phases 0–6 are recorded complete. Phases 7–14 remain in progress; Phase 15 is partially complete; Phase 16 Gmail is not implemented; Phase 17 is partial; Phase 18 ongoing; Phase 19 deferred; Phase 20–21 not started; Phases 22–23 ongoing; Phase 24 not started. Do not invent Phase 25.

Atomic transcript submission, durable outbox and bounded retries, signed worker jobs, job lifecycle/result persistence, Qwen3 embedding adapter, versioned Qdrant collection, revision-bound indexing/cleanup and reconciliation, owner-scoped APIs, and the main frontend routes exist. Details and limitations are in roadmap.md and the execution plan.

Generation for the configured chat path remains fail-closed: exact request/tokenizer parity, runtime context and bounded output evidence are not complete. Assignee resolution remains a trusted-data/product dependency; recipient selection needs owner review. Gmail sending is absent and must never be automatic.

Persistent database migration state and deployed service integration are unverified. Migrations 0011–0016 exist in the source chain; do not infer a persistent database is at head.

## Immediate unresolved investigation

The operator reported a new meeting showing Pending / AI Queued, Redis PING=PONG, and LLEN celery=0, while the Worker terminal showed Uvicorn only. These observations were not independently verified during this audit. scripts/run-service.ps1 worker starts only the HTTP API; a separate Celery process is required. Compose's broker URL uses Redis DB 1, whereas bare redis-cli uses DB 0. The repository does not explicitly configure task queues/routes; inspect effective Celery active_queues and registered tasks rather than assuming a queue name. Do not start a consumer or mutate/retry a user job until the exact target and authorization are established.

## Verification evidence

Latest recorded offline results: frontend 82 tests across 15 files, typecheck and build passed; focused backend group 44 passed; local Phase 14 services/routes combined 53 passed and the focused Gateway submission test passed. Managed-runner full backend discovery stalled before assertions during Windows Proactor socketpair setup; it is inconclusive, not a pass. Historical disposable PostgreSQL/Qdrant results do not establish persistent DB or deployed service behavior. No rendered screenshots are claimed.

See docs/operations/deferred-live-verification.md for prerequisites and guarded procedures.

## Working rules

- Preserve user changes; never reset, clean, stash, discard, or overwrite them.
- Preserve service boundaries, owner scoping, signed envelopes, lease fencing, transaction semantics and fail-closed generation.
- Never run destructive DB operations or apply migrations to persistent targets without exact approval.
- Do not add paid OpenAI inference dependencies; explicit legacy adapter support is not fallback.
- Separate implementation, tests and documentation commits where practical; review explicit staged paths.
- Never push unless the user explicitly authorizes it.
- Resume from Phase 1 of docs/engineering/execution-plan.md with a read-only evidence review before runtime changes.
