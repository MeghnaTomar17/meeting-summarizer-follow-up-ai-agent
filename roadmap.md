# MannerAI Meetings Platform — Project Roadmap

> **December 22 release amendment** — Audio upload, speech-to-text, Whisper,
> diarization and transcription infrastructure are post-release enhancements.
> The release accepts pasted text and existing transcript files. Google-only
> sign-in, Gmail approval and delivery, and functional stabilization remain
> release requirements. The owner confirmed functional acceptance through
> Task 11C. Earlier phase notes are historical. Individual recovery was
> exercised successfully. Initial extraction can still fail occasionally.
> See the [local recovery procedure](docs/operations/task11-acceptance.md).
>
> The next phase is frontend refinement. Production work remains open,
> including durable storage, backups, capacity verification, packaging,
> CI/CD, deployment and production acceptance. Local RAM measurements
> do not establish production capacity.

> **Source of Truth**
>
> This document is the canonical roadmap for the entire Meeting Summarizer & Follow-Up AI Agent project.
>
> The project is being built incrementally as a production-oriented meeting intelligence platform rather than as a collection of disconnected features.
>
> Completed phases must not be rebuilt unless a deliberate architectural change is required.
>
> Future implementation must follow this roadmap and update the completion status as work progresses.
>
> **Important:** This roadmap describes both the target architecture and the actual implementation state. A target capability must not be described as implemented merely because it exists in the target architecture.

---

# 1. Project Vision

Build a scalable AI-powered Meeting Intelligence Platform that allows users to:

- authenticate securely
- create and manage meetings
- upload meeting transcripts
- generate AI summaries
- extract action items
- extract decisions
- generate follow-up emails
- generate meeting insights
- search across meetings semantically
- analyze meeting and task trends
- ask questions across historical meetings
- integrate with external services such as Gmail
- process expensive AI workloads asynchronously
- maintain observability, reliability, security, and clean API contracts

The project should demonstrate strong software engineering fundamentals alongside AI/LLM capabilities.

The goal is not simply:

> "Call an LLM and summarize a transcript."

The goal is:

> "Design and implement a maintainable, scalable meeting intelligence platform with AI as one component of the system."

---

# 2. Target System Architecture

The intended final architecture is:

```text
                         ┌──────────────────┐
                         │    React Web     │
                         │    Frontend      │
                         └────────┬─────────┘
                                  │
                                  ▼
                         ┌──────────────────┐
                         │  API Gateway     │
                         │                  │
                         │ Auth / Routing   │
                         │ API Contract     │
                         └────────┬─────────┘
                                  │
                ┌─────────────────┼─────────────────┐
                │                 │                 │
                ▼                 ▼                 ▼
        ┌────────────────┐ ┌────────────────┐ ┌────────────────┐
        │ Meeting        │ │ AI             │ │ Search         │
        │ Service        │ │ Service        │ │ Service        │
        │                │ │                │ │                │
        │ Meetings       │ │ AI Agents      │ │ Embeddings     │
        │ Transcripts    │ │ Orchestration  │ │ Semantic Search│
        │ Domain Data    │ │ Model Provider │ │ RAG            │
        └───────┬────────┘ └───────┬────────┘ └───────┬────────┘
                │                  │                  │
                └──────────────────┼──────────────────┘
                                   │
                                   ▼
                         ┌──────────────────┐
                         │ Worker Service   │
                         │                  │
                         │ Celery Jobs      │
                         │ AI Processing    │
                         │ Embeddings       │
                         └────────┬─────────┘
                                  │
                    ┌─────────────┼─────────────┐
                    ▼             ▼             ▼
              PostgreSQL        Redis         Qdrant
              Persistent DB   Queue/Cache    Vector DB
````

Supporting infrastructure:

* FastAPI
* PostgreSQL
* SQLAlchemy 2.x
* Alembic
* Redis
* Celery
* Qdrant
* React
* TypeScript
* Docker
* Nginx
* LLM / embedding provider
* structured logging
* centralized exception handling
* automated tests

### Important implementation distinction

The architecture above is the **target architecture**.

As of the current project state:

* Meeting Service, Gateway authentication, organization authorization,
  authenticated service boundaries, and the React frontend are implemented.
* AI Service has five typed agents, transcript mapping, output validation,
  domain mapping, and transactional result persistence. The owner-provided
  Ollama 0.40.24 calibration matches the production tokenizer counter on 16
  synthetic structured requests for the recorded `llama3.2:3b` digest. The
  earlier 0.40.21 calibration is retained as historical evidence. Task 05
  is closed for all six live synthetic paths across separate runs. Application
  repeatability, effective context and resource suitability remain open.
  Neither candidate is installed at the normal gate path.
* Durable Meeting submission, outbox retries/recovery, the Meeting-owned
  dispatcher, Celery publication, Worker job lifecycle, and transcript
  indexing/cleanup paths are implemented. Guarded disposable PostgreSQL and
  isolated Qdrant suites have passed; deployed Redis/Celery/Worker/service
  integration remains unverified.
* Search uses the local Qwen3 Embedding 0.6B provider and a versioned
  1024-dimensional Qdrant collection. Qdrant collection and scoped cleanup
  integration tests passed using deterministic vectors; application-level
  live embedding/indexing has not been verified.
* Analytics and cross-meeting APIs/UI are implemented. Historical completion
  timestamps and identity resolution have explicit limitations; cross-meeting
  LLM answers remain blocked by the Phase 7.1 gate.
* Gmail sending and production deployment are not implemented. Docker Compose
  describes the local stack but is not evidence of a deployed or live-verified
  platform.

---

# 3. Product Scope

## Core Inputs

The platform should eventually support:

* meeting transcript
* meeting notes
* meeting audio

Transcript processing is the first implementation target.

Audio transcription can be added later.

---

## Core Outputs

For every processed meeting, the platform should eventually support:

* Executive summary
* Action items
* Decisions
* Follow-up email
* Meeting insights
* Searchable transcript
* Embeddings
* Analytics

---

# 4. Phase 0 — Product Definition

## Status: COMPLETE

Define the product problem, scope, architecture goals, and major capabilities.

### Core MVP

* Authentication
* Meetings
* Transcripts
* AI summarization
* Action-item extraction
* Decision extraction
* Follow-up email generation
* Semantic search
* Meeting analytics

### Engineering Goals

The platform must demonstrate:

* modular architecture
* service boundaries
* clean database design
* API contracts
* background processing
* observability
* security
* testing
* documentation
* production-oriented engineering practices

---

# 5. Phase 1 — Architecture Design

## Status: COMPLETE

Architecture was designed before implementing business features.

Completed architectural areas:

* service decomposition
* gateway boundary
* shared infrastructure
* PostgreSQL persistence strategy
* API versioning strategy
* logging architecture
* exception architecture
* health/readiness strategy
* migration strategy
* testing strategy
* documentation structure

---

# 6. Phase 2 — Backend Foundation

## Status: COMPLETE

Phase 2 established the backend foundation and was completed through Phase 2.8.

---

## Phase 2.1 — Configuration Foundation

### Status: COMPLETE

Implemented:

* centralized settings
* environment-based configuration
* service-specific settings
* shared configuration
* environment validation
* database configuration
* Redis configuration scaffolding
* Qdrant configuration scaffolding
* Celery configuration scaffolding
* secret handling
* configuration tests

---

## Phase 2.2 — Centralized Logging

### Status: COMPLETE

Implemented:

* centralized logger
* development formatter
* production JSON formatter
* structured logging
* `contextvars` request context
* request IDs
* `X-Request-ID`
* request logging middleware
* service logging bootstrap
* Uvicorn integration
* sensitive-field protection
* health endpoint noise reduction

---

## Phase 2.3 — Standardized Exception & Error Handling

### Status: COMPLETE

Implemented:

* `AppError`
* common application exceptions
* centralized exception handlers
* validation error handling
* HTTP exception handling
* unexpected exception handling
* standardized error response schema
* request ID in error responses
* safe 500 responses
* traceback logging only on server side
* security-conscious error messages
* standardized 404 handling

---

## Phase 2.4 — API Design & Contract Standardization

### Status: COMPLETE

Implemented:

* `/api/v1` public API strategy
* API constants
* pagination schemas
* pagination helpers
* OpenAPI customization
* common error responses
* gateway API router
* gateway API versioning
* public response schemas
* standardized 404 envelope
* route organization
* API documentation

Public architecture:

```text
/api/v1/*
```

Infrastructure endpoints remain separate.

---

## Phase 2.5 — PostgreSQL Database Foundation

### Status: COMPLETE

Implemented:

* SQLAlchemy 2.x async architecture
* PostgreSQL
* asyncpg
* `DeclarativeBase`
* shared database package
* async engine
* connection pooling
* request-scoped `AsyncSession`
* database health check
* database lifecycle management
* Alembic
* migration environment
* UUID primary-key mixin
* timestamp mixin
* database readiness endpoint
* PostgreSQL integration testing

### Current database ownership

| Service         | PostgreSQL                                  |
| --------------- | ------------------------------------------- |
| Meeting Service | Connected                                   |
| Gateway         | Authentication/user persistence implemented |
| AI Service      | No direct persistence ownership             |
| Search Service  | Deferred                                    |
| Worker          | Deferred                                    |

Database:

```text
mannerai_meetings
```

Current development migration head:

```text
0004_meeting_domain_results
```

Migration chain:

```text
0001_meetings_transcripts
        ↓
0002_users
        ↓
0003_refresh_sessions
        ↓
0004_meeting_domain_results
```

---

## Phase 2.6 — Domain ORM Models

### Status: COMPLETE FOR CURRENT DOMAIN SCOPE

Implemented persistent models:

### User

Implemented:

* UUID identity
* normalized unique email
* password hash
* timestamps
* secure credential storage

### Meeting

Implemented:

* UUID identity
* meeting metadata
* ownership fields
* timestamps
* relationships

### Transcript

Implemented:

* UUID identity
* Meeting relationship
* transcript content
* transcript metadata
* timestamps

### Summary

Implemented:

* Meeting relationship
* summary content
* key topics
* optional provider/model metadata
* versioning
* timestamps
* unique `(meeting_id, version)`

### Task

Implemented:

* Meeting relationship
* title
* description
* nullable assignee
* due date/time
* task status
* timestamps

### Decision

Implemented:

* Meeting relationship
* statement
* optional context
* participant metadata
* timestamps

### Follow-up

Implemented:

* Meeting relationship
* subject
* HTML body
* recipient metadata
* status
* scheduling/sent timestamps
* timestamps

### MeetingInsight

Not yet persisted.

A MeetingInsight persistence model has deliberately been deferred because the project does not yet have a sufficiently clear persistence shape, cardinality, or lifecycle for insights.

Additional models should only be introduced when required by actual features.

---

# 7. Phase 2.7 — Repository Layer

## Status: COMPLETE FOR CURRENT DOMAIN SCOPE

Implemented repositories include:

* `MeetingRepository`
* `TranscriptRepository`
* `UserRepository`
* `SummaryRepository`
* `TaskRepository`
* `DecisionRepository`
* `FollowUpRepository`
* `RefreshSessionRepository`

Repository responsibility:

```text
Repository
    ↓
Database queries
```

Repositories must:

* execute database operations
* not own business logic
* not commit transactions
* not rollback transactions
* perform explicit persistence/query operations
* avoid implicit async relationship loading

Transaction ownership remains above the repository layer.

---

# 8. Phase 2.8 — Meeting Service Layer

## Status: COMPLETE FOR CURRENT MEETING + TRANSCRIPT + DOMAIN RESULT SCOPE

Implemented service architecture:

```text
Route
  ↓
Service
  ↓
Repository
  ↓
AsyncSession
  ↓
PostgreSQL
```

Implemented Meeting Service capabilities:

### Meetings

* create meeting
* get meeting
* list meetings
* update meeting
* update status

### Transcripts

* create transcript
* get transcript
* replace transcript

### Domain results

* Summary operations
* Task operations
* Decision operations
* Follow-up operations

### Service rules

* successful writes commit exactly once
* reads never commit
* failures rollback
* DTO ↔ ORM mapping is explicit
* repositories never commit
* ownership is checked before protected meeting/result operations

---

# 9. Phase 3 — Meeting API

## Status: COMPLETE

The Meeting API was implemented and is no longer the next feature.

Implemented Meeting Service and public Gateway API capabilities include:

### Meetings

```text
POST /api/v1/meetings
GET /api/v1/meetings/{meeting_id}
PATCH /api/v1/meetings/{meeting_id}
PATCH /api/v1/meetings/{meeting_id}/status
```

### Transcripts

```text
POST /api/v1/meetings/{meeting_id}/transcript
GET /api/v1/meetings/{meeting_id}/transcript
PUT /api/v1/meetings/{meeting_id}/transcript
```

### AI/domain result APIs

```text
POST /api/v1/meetings/{meeting_id}/summaries
GET  /api/v1/meetings/{meeting_id}/summaries
GET  /api/v1/meetings/{meeting_id}/summaries/latest
GET  /api/v1/meetings/{meeting_id}/summaries/{summary_id}

POST /api/v1/meetings/{meeting_id}/tasks
GET  /api/v1/meetings/{meeting_id}/tasks
GET  /api/v1/meetings/{meeting_id}/tasks/{task_id}
PATCH /api/v1/meetings/{meeting_id}/tasks/{task_id}

POST /api/v1/meetings/{meeting_id}/decisions
GET  /api/v1/meetings/{meeting_id}/decisions
GET  /api/v1/meetings/{meeting_id}/decisions/{decision_id}

POST /api/v1/meetings/{meeting_id}/followups
GET  /api/v1/meetings/{meeting_id}/followups
GET  /api/v1/meetings/{meeting_id}/followups/{followup_id}
PATCH /api/v1/meetings/{meeting_id}/followups/{followup_id}
```

Routes remain thin and delegate to services.

### Deferred Meeting list work

A fully public organization-wide Meeting list contract remains intentionally deferred.

Reason:

* organization membership model is not yet implemented
* client-supplied `organization_id` alone is insufficient for safe authorization
* no safe public membership-aware list contract exists yet

Search and client-selected sorting for meetings are also deferred until the domain/repository contract defines the required behavior.

---

# 10. Phase 4 — Authentication & Authorization

## Status: COMPLETE

Authentication and authorization are implemented.

### User authentication

Implemented:

* signup
* login
* password hashing
* JWT access tokens
* current-user dependency
* protected routes
* authenticated user self-service

### Access JWT

Implemented with:

* UUID subject
* access-token type
* issued-at claim
* expiration
* configured issuer/audience where applicable
* secure signing configuration

Passwords and password hashes are never exposed through public response schemas.

### Refresh sessions

Implemented:

* opaque refresh tokens
* cryptographically secure random generation
* SHA-256 hash persistence
* independent refresh sessions
* refresh-token rotation
* old-token revocation
* logout revocation
* concurrent refresh protection using database row locking
* generic invalid-token handling

### User self-service

Implemented:

```text
GET   /api/v1/auth/me
GET   /api/v1/users/me
PATCH /api/v1/users/me
```

The update contract intentionally does not expose password/password_hash modification through this endpoint.

### Gateway → Meeting Service security boundary

Implemented:

```text
External Client
      ↓
Gateway
      ↓
Authenticated external JWT
      ↓
Short-lived internal principal JWT
      ↓
Meeting Service
```

Internal service identity uses asymmetric signing:

```text
Gateway
  └── internal principal private key

Meeting Service
  └── internal principal public key
```

Meeting Service does not trust a client-supplied identity header and does not directly accept the external access JWT as its internal identity mechanism.

### Ownership authorization

Protected Meeting/result operations verify authenticated ownership before access or modification.

---

# 11. Phase 5 — Complete Meeting Domain / Meeting Service MVP

## Status: COMPLETE

Phase 5 completed the current Meeting Domain MVP.

Implemented:

* User persistence
* Summary model
* Task model
* Decision model
* Follow-up model
* repositories
* services
* migrations
* API schemas
* validation
* relationships
* public Gateway result routes
* ownership enforcement
* PostgreSQL persistence verification

### Migration

Current head:

```text
0004_meeting_domain_results
```

Validation confirmed:

* Meeting persistence
* Transcript persistence
* Summary persistence
* Task persistence
* Decision persistence
* Follow-up persistence
* Summary version uniqueness
* Summary latest-version ordering
* Task status filtering
* Follow-up status filtering
* Task assignee `ON DELETE SET NULL`
* Meeting child `ON DELETE CASCADE`

### Important Phase 5 decisions

MeetingInsight persistence remains deferred.

Public organization-wide Meeting listing remains deferred until organization membership/authorization is defined.

Meeting search/client-selected sorting remains deferred until a clear domain/repository contract exists.

---

# 12. Phase 6 — AI Service Foundation

## Status: COMPLETE

Phase 6 established the independent AI Service foundation.

Create/maintain:

```text
backend/ai-service/
```

### Core AI Service components

```text
app/
agents/
llm/
```

### Processing contracts

Implemented:

* `ProcessingRequest`
* `ProcessingResult`
* requested operations
* meeting/transcript identity validation
* optional processing context
* typed operation results
* operation-level success/failure
* aggregate processing status

### Provider abstraction

Implemented:

* `ModelProvider` protocol
* provider-neutral `ModelRequest`
* provider-neutral `ModelResponse`
* sanitized provider error categories
* injected model providers
* structured-output validation
* timeout/unexpected provider failure handling
* malformed model output handling

A real provider client is intentionally deferred.

### Common Agent architecture

Implemented:

* common Agent abstraction
* `AgentKind`
* typed `AgentInput`
* transcript content/segment contracts
* injected `ModelProvider`
* shared structured-output validation

Agents:

* receive transcript content from their caller
* do not access SQLAlchemy directly
* do not access PostgreSQL directly
* do not own persistence
* do not resolve database users
* do not send external communications

### Implemented AI agents

#### SummaryAgent

Produces:

* summary content
* key topics

Does not expose persistence IDs, version metadata, timestamps, or database relationships.

#### TaskAgent

Produces zero or more task candidates:

* title
* optional description
* optional transcript-level assignee name
* optional explicit/unambiguous calendar due date

Does not resolve names into User IDs.

Task lifecycle status remains application/persistence logic.

#### DecisionAgent

Produces zero or more decision candidates:

* statement
* optional context
* participant names

Distinguishes decisions from proposals, questions, unresolved options, and general discussion.

#### FollowUpAgent

Produces zero or more follow-up drafts:

* subject
* HTML body
* transcript-supported recipient references

Does not:

* send email
* manage delivery status
* schedule sending
* resolve recipients to database user IDs

#### InsightAgent

Produces zero or more typed insights.

Supported categories:

* risk
* blocker
* concern
* opportunity
* dependency
* unresolved
* disagreement
* observation

Insights are transcript-grounded and conservative.

### Source-data / prompt boundary

Transcript content is treated as untrusted source material rather than instructions.

Agents are designed to:

* remain grounded in transcript content
* avoid invented facts
* preserve uncertainty
* avoid unsupported assignees
* avoid unsupported deadlines
* avoid unsupported recipients
* distinguish tasks from decisions
* distinguish decisions from proposals/questions
* distinguish follow-ups from tasks
* allow empty results where appropriate

Typed schemas and prompts provide structural and behavioral guardrails but do not guarantee perfect semantic grounding.

### Orchestration

Implemented orchestrator behavior:

* explicit operation → explicit agent routing
* deterministic sequential processing
* request deduplication
* order preservation
* meeting/transcript identity validation
* typed per-operation results
* partial-failure preservation
* distinction between partial and total failure
* sanitized operation-level errors

Persistence is intentionally not part of the Phase 6 orchestrator.

### Phase 6 hardening

One concrete contract issue was found during adversarial review:

`ProcessingRequest` deduplicated requested operations, but `ProcessingResult` could still be directly constructed with duplicate operations/outcomes.

The result contract was hardened with a uniqueness invariant and regression coverage.

This issue is documented in the engineering/problem-solving log.

### Phase 6 deferred work

* real `ModelProvider` implementation
* provider-specific client integration
* real LLM execution
* AI output → Meeting Service domain mapping
* MeetingInsight persistence design
* background processing
* Redis/Celery integration
* production AI pipeline
* Docker/infrastructure integration
* later roadmap phases

---

# 13. Phase 7 — AI Meeting Intelligence Integration

## Status: IN PROGRESS

### Historical implementation checkpoint — Block 2C

This checkpoint records the state before the later owner-run parity calibration.

The local Ollama provider/model boundary and mock-only adapter tests are
implemented for `ollama` / `llama3.2:3b`. Structured agent outputs have finite
application-level item and text limits; these limits are not token reserves.
User-provided local evidence reports Ollama 0.40.12, the installed model blob
digest, a point-in-time `ollama ps` context of 4096, and successful
`_debug_render_only` renders for all six request shapes. These observations
validate template rendering and a runtime snapshot only. They do not pin the
application's effective `num_ctx`, establish tokenizer parity, or count the
complete structured request.

Generation remains fail-closed. At that historical checkpoint no exact counter
was registered for the exact installed artifact and Ollama `b11901`
tokenizer/runtime; the considered
`llama-cpp-python==0.3.36` candidate bundles a different llama.cpp revision.
There is no verified maximum output limit, per-agent `num_predict` reserve, or
justified safety margin. The mock budget tests exercise arithmetic and ensure
unknown/inexact accounting cannot report a fit; they do not validate the local
tokenizer. No paid fallback or live generation is enabled.

### Historical calibration checkpoint — Ollama 0.40.21 (2026-12-19)

The owner completed the existing calibration on Ollama 0.40.21 for
`llama3.2:3b`, manifest digest
`a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72`, and
tokenizer fingerprint
`sha256:80fdaa56f068d7a6021e6aadb06479e53979ce0d5edc0c2a1b7cebfb4d528ed0`.
All 16 synthetic request shapes (five agents at three transcript sizes and a
cross-meeting answer, each with its structured schema) matched Ollama's
`prompt_eval_count`. The 2,297-byte candidate artifact's SHA-256 is
`248f2659b093127c8348d8eb13e658a2b7d3c2c1217a36414c1c5a2b5f7b6ef5`; the
production evidence loader and identity matcher accepted it. A durable copy is
kept at `docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.21.json`,
separate from `.mannerai/ollama-token-parity.json`.

The owner-reported large 160-segment profiles require 8,161 tokens for
summary, 8,757 for tasks, 8,769 for decisions, 9,907 for follow-ups, and 8,877
for insights, each including its configured output reserve and 256-token
margin. At context 8,192, only the summary profile fits (31 tokens to spare);
the other four fail closed. 10,240 is the smallest of the proposed candidate
contexts that fits all five profiles, with 333 tokens beyond the follow-up
profile. It is a probe candidate, not an approved setting. The owner reported
15.43 GB usable RAM with about 5.25 GB free at calibration startup; context
allocation and memory under the application workload still require live
measurement. 12,288 has not been runtime-tested.

The new operator harness uses the production provider, agents, structured
schemas, exact runtime renderer/tokenizer, and cross-meeting citation service.
It is restricted to loopback Ollama, requires explicit `--allow-generation`,
an exact candidate checksum, and a separate report path. It checks budget fit
for the calibrated large request shapes at candidate contexts, observes
`/api/ps` context while a large summary is generated at 8,192 and six synthetic
operation paths plus a large follow-up are generated at the selected candidate
context, and records prompt/completion counts, latency, schemas and provenance.
Generated probe outputs contain synthetic data only. The harness has not been
run against Ollama. It does not force truncation; deterministic provider tests
cover `done_reason=length` rejection. The real run and output review are still
pending. Phase 7.1 remains partial, Phase 7 remains in progress, and the normal
generation gate remains fail-closed.

### Updated calibration checkpoint — Ollama 0.40.24

The owner subsequently recalibrated against Ollama 0.40.24. The updated
2,297-byte artifact has SHA-256
`afd91a9831e5207dc716c0656cf0919780d95dbb04fc07b656ee87b80e221b5d`, with
16/16 exact token-count matches and zero mismatches. The model digest,
tokenizer fingerprint, and architecture context remain unchanged from the
0.40.21 evidence. The durable 0.40.24 artifact is stored at
`docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.24.json`;
the earlier artifact remains unchanged and historical. The operator harness
now pins its reviewed evidence identity to 0.40.24 and the new checksum.

**Task 05 closed at synthetic scope.** All six paths have live evidence,
including a passing targeted Insights run. See the [review and application
acceptance risks](docs/engineering/problems-and-solutions.md#task-05--closed-for-synthetic-verification-only-2026-12-19)
and [archived reports](docs/engineering/evidence/task05/). The application
gate remains fail-closed.

Phase 7 builds the **actual meeting intelligence pipeline on top of the completed Phase 6 AI foundation**.

Important:

The five agents already exist.

Phase 7 must **not rebuild the agents**.

Instead, Phase 7 integrates the existing agents with real model execution, transcript processing, validation, and Meeting Service persistence boundaries.

### Primary goal

Move from:

```text
Transcript
    ↓
Typed Agent Architecture
    ↓
Typed AI Output
```

to:

```text
Transcript
    ↓
Real Model Provider
    ↓
AI Orchestrator
    ↓
Summary / Tasks / Decisions / Follow-ups / Insights
    ↓
Validated Domain Candidates
    ↓
Meeting Service Persistence
```

### Phase 7.1 — Real Model Provider

Implement the first real `ModelProvider`.

Requirements:

* provider-specific implementation behind the existing provider abstraction
* no provider-specific logic inside agents
* configuration through service settings
* timeout handling
* controlled error handling
* model configuration
* secure credential handling
* provider response normalization
* structured-output validation

The provider implementation must preserve the existing provider-neutral contracts.

Do not couple the agents directly to an SDK.

**Verification checkpoint:** 0.40.24 tokenizer parity evidence is accepted and
the opt-in synthetic verification harness performs strict runtime identity
checks. Its response hook now records actual generation usage separately from
debug-render counts. Over-budget context candidates are recorded as expected
preflight rejections without sending them, while 8192, 10240, and 12288 are
evaluated independently when safe. The harness preserves partial results and
marks unsuccessful runs as failed. The targeted decision run passed after an
earlier schema failure whose rejected field remains unknown. The synthetic
verification checkpoint is complete. Phase 7.1 remains in progress for
application integration and workload testing.

---

### Phase 7.2 — Transcript Processing Integration

Define and implement the real mapping from stored transcript data to `AgentInput`.

Flow:

```text
Meeting / Transcript
        ↓
Transcript Retrieval
        ↓
AgentInput
        ↓
AI Orchestrator
        ↓
Agent Outputs
```

Requirements:

* deterministic transcript serialization
* preserve speaker information
* preserve timestamps where available
* preserve language/segment metadata where applicable
* reject missing/invalid transcript content
* avoid giving agents direct database access

---

### Phase 7.3 — AI Output Validation & Domain Mapping

Build the boundary between AI output contracts and Meeting Service domain models.

```text
AI Output
   ↓
Validation / Normalization
   ↓
Domain DTO
   ↓
Meeting Service
   ↓
Repository
   ↓
PostgreSQL
```

Implement mapping for:

* Summary
* Task
* Decision
* Follow-up

Important boundaries:

* AI candidates are not ORM objects
* agents do not create database records
* user-name resolution happens outside agents
* task status is assigned by application logic
* persistence metadata is assigned by the domain/application layer
* AI-generated content must not bypass domain validation

### Task mapping

The AI `due_date` field must be mapped deliberately into the domain Task due-time representation.

**Implementation checkpoint:** Date-only task deadlines are mapped to
`23:59:59.999999` in the explicitly configured meeting IANA timezone and then
converted to UTC. The timezone is optional and persisted on Meeting; existing
meetings remain `NULL`. Owner-authorized transcript resolution supplies this
persisted value to the Worker/AI processing path. Missing or invalid timezone
and unrepresentable dates produce the existing sanitized domain-mapping
failure. Due-date mapping is complete. The assignee and follow-up recipient
identity boundaries are implemented (see below), so Phase 7.3 is complete for
the current scope. Phase 7 remains in progress while Phase 7.1 application context,
output budgets and repeatability under service load remain unverified.

### Assignee mapping

Transcript-level `assignee_name` must not be treated as a User UUID.

Resolution should occur through an explicit application/domain boundary.

**Implementation checkpoint — participant identity policy (2026-12-10):**
`User` still has no display name or alias, and transcript speakers and meeting
participants remain unverified strings, so no automatic name→user resolution
exists or is attempted. The adopted rule is the explicit owner-confirmed
assignment option:

* The AI `assignee_name` is persisted as `tasks.suggested_assignee_name`
  (migration `0017_participant_identity_policy`, max 200 characters). It is a
  display-only suggestion and never an identity. AI results never set
  `assignee_id`; the persistence path ignores any `assignee_id` in a result.
* Only the authenticated meeting owner can set `assignee_id` (task create or
  `PATCH`), and only to a user holding a current `owner`, `admin` or `member`
  membership in the meeting's organization
  (`meeting-service/app/services/participant_identity.py`). Unknown users,
  non-members and users of other organizations receive the same generic
  validation error, so the API does not reveal which accounts exist. Without an
  eligibility checker every assignment is rejected (fail closed). Clearing an
  assignee is always allowed.
* Because nothing is resolved automatically, there is no ambiguous-match
  case: two members with the same spoken name can only be told apart by the
  owner choosing a user ID. A membership removed later does not unassign
  existing tasks.

### Follow-up recipient mapping

Recipient names/emails must be resolved/validated outside the agent.

**Implementation checkpoint — recipient policy (2026-12-10):** Model-suggested
recipients are never authorized recipients.

* AI follow-up drafts store the model's `{name, email}` pairs in
  `followups.suggested_recipients` (JSONB, default `[]`). Names are never
  converted into addresses. Name-only suggestions no longer fail the whole
  follow-up operation; the draft is kept for review (partial success).
* `followups.recipients` holds owner-confirmed addresses only. AI drafts start
  with an empty list; addresses found in an AI result (including results mapped
  before this policy) are moved into the suggestions.
* `followups.recipients_confirmed_at` is set when the meeting owner supplies a
  non-empty recipient list (create or `PATCH`), and cleared when the owner
  empties it. Rows created before migration 0017 keep their recipients but stay
  unconfirmed (`NULL`), because their provenance is unknown.
* External addresses may be confirmed, since nothing is sent. Drafts stay
  review-only: `PATCH` rejects `scheduled`, `sent` and `failed` until a
  delivery workflow with explicit owner confirmation exists (Phase 16). A
  future sender must require `recipients_confirmed_at`.

---

### Phase 7.4 — MeetingInsight Persistence Design

Before creating a MeetingInsight ORM model, determine:

* persistence shape
* cardinality
* lifecycle
* categories
* versioning requirements
* relationship to Meeting
* whether insights are snapshots, regenerated results, or independently managed records
* API requirements
* replacement/versioning behavior

Only after the design is clear should a migration/model/repository/service be introduced.

Do not create a speculative MeetingInsight table simply to match the agent output.

---

### Phase 7.5 — AI Processing Service Contract

Define the service-level processing contract between Meeting Service and AI Service.

Determine:

* synchronous vs internal invocation semantics
* request contract
* response contract
* operation selection
* validation
* error semantics
* request correlation
* authentication between services
* timeout behavior

This phase should prepare the AI pipeline for later asynchronous Worker/Celery integration without prematurely implementing background processing.

---

### Phase 7.6 — AI Integration Testing

Add tests covering:

* real provider adapter behavior through controlled mocks/fakes
* provider timeout/error handling
* structured model output validation
* transcript → AgentInput mapping
* agent → domain output mapping
* task due-date mapping
* assignee resolution boundaries
* follow-up recipient validation
* MeetingInsight design/behavior once persistence exists
* partial AI failures
* invalid model output
* request/response identity consistency
* security boundaries

PostgreSQL integration tests should cover persistence once the mapping layer is implemented.

Do not require external provider credentials for the normal test suite.

---

# 14. Phase 8 — Background Processing

## Status: IN PROGRESS

### Current checkpoint — atomic Meeting Service submission

Transcript storage now supports immutable, ordered revisions while preserving
existing transcript UUIDs for durable job references. Transcript replacement
appends a revision, and background execution resolves the exact revision bound
to its job. `POST /api/v1/meetings/submit` now persists a meeting, transcript
revision, processing job, owner-scoped idempotency receipt, and pending outbox
event in one PostgreSQL transaction. Matching owner/key/payload requests replay
the original receipt; payload mismatches conflict. A one-event relay now accepts
a committed claim, publishes the existing signed AI job envelope through Celery,
and marks the event published only after successful publication and a
lease-token-conditional database acknowledgment. Delivery remains at-least-once;
the stable outbox event ID is carried in a Celery header and the job ID remains
the task/lifecycle identity. A one-shot runtime commits one claim, closes the
claim session, then invokes the injected relay. Bounded publication retry is
implemented: at most three ordinary claims with a two-second base and 60-second
cap, plus one separate ambiguity-recovery claim. Automatic polling now runs as
a separate Meeting Service-owned `outbox-dispatcher` process using the same
one-shot runtime; each polling cycle is capped by its configured batch size and
poll interval. The database session for each one-shot claim is closed before
publication, and multiple dispatcher instances continue to rely on the existing
PostgreSQL `SKIP LOCKED` lease claim. Dedicated disposable PostgreSQL tests
later passed the atomic submission/outbox suite, including concurrency cases;
deployed broker verification remains pending. The one-shot operator command
remains available:
`docker compose exec meeting-service python -m app.outbox_dispatch_once`.
Neither dispatcher starts in API startup nor runs in Worker Service. The
dispatcher has its own `python -m app.outbox_dispatcher` entry point and exits
the polling loop on SIGINT/SIGTERM after the current bounded operation. Live
command-to-AI/broker verification remains pending.
Meeting-to-AI publication now uses a dedicated audience-bound service
principal; only AI Service holds the job-signing private key. Provisioning the
separate service-auth key pair and validating live service/broker connectivity
remain deployment tasks.

AI processing must not block normal HTTP requests.

Target flow:

```text
Upload Transcript
       ↓
Create/Update Meeting
       ↓
Queue Processing Job
       ↓
Redis
       ↓
Celery Worker
       ↓
AI Service
       ↓
Validate / Map Results
       ↓
Persist Results
```

Implement jobs such as:

```text
summary_job.py
task_job.py
decision_job.py
followup_job.py
embedding_job.py
```

Handle:

* retries
* failures
* idempotency
* job status
* duplicate processing prevention
* task timeouts
* safe failure recovery

Phase 8 should consume the synchronous AI intelligence pipeline established in Phase 7 rather than duplicating AI logic.

---

# 15. Phase 9 — Redis & Celery Production Integration

## Status: IN PROGRESS

### Current checkpoint — durable processing and domain result persistence

Phase 9 already has environment-driven Celery/Redis configuration, a signed
AI-owned publisher, Worker Service envelope verification, a PostgreSQL job
lifecycle with bounded retry/lease behavior, and owner/transcript target
authorization before execution. Worker processing resolves the immutable
transcript revision and delegates to the existing AI processing contracts.
Terminal job status and result JSON are persisted by the lifecycle.

Successful and partially successful mapped operations now also persist to the
existing meeting domain tables (summary versions, tasks, decisions, follow-up
drafts, and insights) within the same PostgreSQL transaction that records the
terminal job result. Existing Meeting Service read endpoints expose those
records under their authenticated owner scope. Replayed terminal jobs remain
no-ops, so completed outputs are not inserted again. Failed operations do not
create domain records, while successful outputs of a partial job are retained.

Mock-backed coverage proves result identity checks, domain mappings,
transaction-coupled persistence, duplicate terminal no-op, and failure
behavior. The Phase 10 disposable PostgreSQL result-persistence suite later
passed 8/8, including rollback, duplicate completion, partial output, and
atomic persistence cases. No deployed end-to-end Meeting → AI → broker → Worker
→ Meeting verification is claimed. Local Ollama generation also remains
fail-closed pending exact token-budget verification.

Worker lifecycle completion, failure, and pre-claim target rejection now
require the matching running lease to remain unexpired at the write boundary.
An expired lease is rejected even before another worker reclaims it; a
replacement worker may reclaim it with a new token. Deterministic lifecycle,
result-persistence, and trusted-worker unit tests passed for this change.
These in-memory tests do not establish PostgreSQL row-lock behavior.

`ProcessingJobRecord.status` is authoritative whenever a durable job exists.
`Meeting.status` is a coarse, transactionally maintained projection of the
latest owner-scoped job: `queued` → `pending`, `running` → `processing`,
`completed` and `partial` → `ready`, and `failed` → `failed`. The processing
status API continues to expose the exact job outcome, including `partial`.
The legacy manual Meeting status update remains available only before a job is
registered; once a job exists, it returns a conflict instead of introducing a
second source of truth. Unit and mock tests cover the projection and API
contract. PostgreSQL locking and deployed worker behavior remain unverified.

Remaining Phase 9 work includes live deployment verification and any remaining
operational hardening from the responsibilities below; no additional poller or
scheduler is introduced by this checkpoint.

The opt-in Redis/Celery worker test now requires a separately supplied
`REDIS_CELERY_INTEGRATION_URL` and operator-approved host, port, and database
identity, distinct from `CELERY_BROKER_URL`. Its unit-tested guard fails closed
before Redis access or worker startup on missing/malformed/mismatched targets.
The live test remains unrun in the offline-first checkpoint; see
`docs/operations/deferred-live-verification.md` for prerequisites and command.

Implement:

* Redis connection
* Celery application
* task queue
* worker configuration
* retry policies
* task timeouts
* failure handling
* task status tracking
* worker health/readiness
* job lifecycle persistence where appropriate

The Worker Service should become a real background-processing service rather than infrastructure scaffolding.

---

# 16. Phase 10 — Vector Search & RAG

## Status: IN PROGRESS

### Latest validation checkpoint — 2026-11-12

The guarded atomic submission/outbox PostgreSQL suite passed 15/15, the
transcript-revision migration suite passed 3/3 including downgrade/re-upgrade,
and the processing-result persistence suite passed 8/8 against separately
identified disposable databases. They upgraded through revision
`0016_transcript_work_indexes`; teardown left only empty Alembic bookkeeping.
The standard Qdrant integration suite passed 2/2 and the Qwen3 collection
suite passed 3/3 against an isolated endpoint. These tests used deterministic
vectors and did not call the embedding provider. No persistent application
database was inspected, so compatibility with a database that may have stored
the former 0013–0016 revision IDs remains unknown. Redis/Celery, deployed
Worker-to-Search, Gateway/Search, and full end-to-end execution remain
unverified. Phase 7.1 generation remains fail-closed; terminal cleanup/index
job recovery still needs an authenticated, audited operator design.

### Current implementation checkpoint — vector retrieval and RAG foundations

The repository already contains the Phase 10.1–10.6 vector-search foundation;
the former `NOT STARTED` status was stale. Search Service defines deterministic
transcript chunk and embedding contracts, all-or-nothing indexing preparation,
a Qdrant repository, authenticated owner-scoped retrieval, and Gateway
search/indexing routes. Search configuration now defaults to local Ollama
`qwen3-embedding:0.6b` at 1024 dimensions with Cosine distance and the separate
`meeting_chunks_qwen3_v1` collection. The legacy `meeting_chunks` collection
remains untouched. The selected model/API was smoke-tested independently, but
no application indexing or Qdrant request was made for that verification.

Indexing currently runs synchronously only when the authenticated Gateway
`POST /api/v1/search/meetings/{meeting_id}/index` route is called. Meeting
Service supplies the persisted latest transcript after checking creator
ownership; Search derives the owner from its verified internal principal.
Before a public search or cross-meeting evidence response is returned, Gateway
now batch-validates distinct `(meeting_id, transcript_id)` references through
Meeting Service. Meeting Service checks creator ownership and whether each
transcript is the meeting's latest persisted revision. Missing source rows and
superseded revisions are omitted even while their Qdrant points remain stored.
This source-of-truth gate is not an indexing trigger or point-cleanup mechanism.
Transcript submission and revision writes now register a PostgreSQL-backed
`transcript_index_jobs` row in the same Meeting Service transaction. The row
has a deterministic identity scoped to owner, immutable transcript revision,
and the verified Qwen collection/model generation. Registering a newer
revision marks older generation rows `superseded`, clearing any old lease so
future completion code can fence late work. The new migration is
`0012_transcript_index_jobs`; it was not applied at this historical
implementation checkpoint. A typed indexing event is now registered
atomically with each index job. Alembic revision
`0013_transcript_index_outbox` follows 0012,
backfills existing AI events into an explicit processing-job reference, and
adds a checked typed reference for either AI-processing or transcript-index
jobs. It was not applied at that historical checkpoint; disposable database
validation later applied the chain through 0016 as recorded above. The existing
outbox dispatcher can publish either event type. AI Service retains its
signing key and publishes indexing messages to a separate Celery task with a
purpose-specific short-lived authorization; the AI-processing envelope and
task remain unchanged. Worker verifies the signed owner/job/event/source/
generation against persisted Meeting Service rows and the current transcript
revision, loads the exact immutable source through the Meeting Service
application boundary, then calls an authenticated Search indexing route.
Search verifies the indexing-purpose signature and supported Qwen generation
before invoking its existing indexing pipeline. Index-job claims, retries,
leases, and completion remain separate from AI-processing lifecycle state.
Qdrant work occurs outside the job-state transactions. `embedding_job.py`
remains a legacy stub. Meeting deletion had no public route; the current
deletion increment adds an owner-checked internal soft-delete use case and a
nullable `deleted_at` tombstone, but deliberately adds no public DELETE route.
Tombstoning hides the meeting and its transcripts from owner-facing reads
immediately and fences pending/running index jobs. Search deletion primitives
require owner plus exact meeting identity, and optionally an exact transcript
revision. Alembic revision `0015_transcript_cleanup_jobs` adds a distinct
cleanup-job lifecycle and typed cleanup outbox reference. Meeting deletion
registers meeting-scoped cleanup in the tombstone transaction; transcript
revision replacement registers exact old-revision cleanup in the revision
transaction. A cleanup-specific typed publisher, AI-signed authorization,
Worker task, and Search deletion endpoint now extend the existing Meeting-owned
outbox dispatcher. Cleanup remains separate from AI-processing and transcript-
index jobs. A bounded one-shot reconciler repairs missing/due publication
events and republishes eligible work after retry or lease expiry; audited
terminal recovery remains incomplete.

The authenticated Search path performs transcript-chunk top-k similarity
retrieval with a mandatory owner filter and returns meeting, transcript
revision, chunk, source-segment, timing, language, and raw score provenance.
Cross-meeting evidence composition and citation-validated answer orchestration
also exist through the Gateway and AI Service. Actual Ollama answer generation
remains blocked by the Phase 7.1 fail-closed token-budget gate. The opt-in live
Qdrant tests use deterministic manually supplied vectors; they do not establish
live embedding generation or deployed Gateway-to-Search-to-AI behavior. The
Qdrant tests were subsequently run against the isolated endpoint as recorded
in the latest validation checkpoint above.

Phase 10 remains in progress. Typed transactional indexing events, the
publication boundary, purpose-specific AI signing, Worker task registration,
owner/source/generation validation, lease/retry lifecycle, and authenticated
Search execution are implemented with deterministic mock tests. Tombstones,
typed cleanup job/outbox registration, fenced cleanup lifecycle primitives,
and current-source rechecks around internal indexing are implemented with
deterministic tests. Signed cleanup publication, Worker lease execution, and
owner/scope-filtered Search deletion are implemented with deterministic mock
tests. Guarded PostgreSQL coverage checks cleanup dispatch gating, lease
persistence, expiry/reclaim, and stale-token fencing. An opt-in Qdrant
integration test checks exact revision/meeting deletion and owner isolation in
a uniquely named temporary collection. Earlier statements that live suites
had not run applied to that prior implementation checkpoint; the latest
disposable runs are recorded above. They do not verify deployed Redis/Celery or
the complete Meeting-to-AI-to-Worker-to-Search path. Reconciliation is
implemented as a one-shot operation; audited cleanup/index-job terminal
requeue remains open. Do not claim deployed automatic indexing until the
trigger-to-Worker-to-Qdrant path is verified against approved infrastructure.

### Task 10.1 — Local embedding model selection and runtime smoke verification

Before the approved model pull, the local inventory contained
`llama3.2:3b` and `qwen2.5-coder:7b`; neither was accepted as an embedding
model. At that audit point Search defaulted to OpenAI `text-embedding-3-small`
at 1536 dimensions and its factory supported only OpenAI. The pinned
requirements already included `httpx==0.28.1` and `qdrant-client==1.12.1`, but
no embedding-specific Python inference library.

With explicit approval, Ollama 0.40.12 pulled `qwen3-embedding:0.6b`. The
local `/api/tags` identity is full manifest digest
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`.
Its manifest's model layer is
`sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`
(`639150592` bytes); the manifest config layer is
`sha256:9202febed9e2dadac14bca089be90864571336fa9f4375b690a26ed548957fde`
(`266` bytes). Ollama reports total tag size `639150858` bytes, Qwen3
architecture, about 595.78M parameters, Q8_0, 32768 model context, 1024
embedding length, and `embedding` capability. The artifact metadata identifies
Qwen3 0.6B Embedding and Apache-2.0. This confirms local artifact identity and
capability metadata, not retrieval quality.

The explicit smoke requests to `POST /api/embed` succeeded on Ollama 0.40.12:
one text returned one finite 1024-value vector, and a two-text batch returned
two finite 1024-value vectors. Requests explicitly set `dimensions=1024` and
`truncate=false`. Repeating the same deterministic input yielded an exactly
equal vector (maximum absolute difference `0`). Empty text returned HTTP 200
with an empty `embeddings` list; the application contract must continue
rejecting blank inputs and must validate response count/dimensions. An
unavailable model returned HTTP 404 with a model-not-found error. The first
single-text call took about 4.03 seconds including model load; a subsequent
single-text call took about 310 ms and the batch call about 181 ms on this
machine. These are observations from one local run, not performance guarantees.

During the smoke test `/api/ps` reported context length `4096`, loaded size
`1237875425` bytes, and `size_vram=0`; this is the observed request runtime,
not durable configuration or a total host RAM measurement. Disk preflight
found about 236 GB free on the model-store volume. The Ollama server was
reachable before the pull and was not started or stopped by this task; the
smoke test loaded the model into that existing runtime.

The catalog fallback candidate `bge-m3:latest` has not been downloaded or
tested; published Ollama metadata lists 1024 dimensions, 8192 context, a
422 MB Q4_0 artifact, and the upstream BAAI card lists MIT licensing. Keep it
as an unevaluated fallback candidate only. Equal dimensions do not make BGE-M3
vectors compatible with Qwen3 Embedding. The current 1536-dimensional Qdrant
collection cannot accept the 1024-dimensional vectors; use a separate
versioned collection and preserve owner filters and transcript/revision
provenance during a complete rebuild and controlled cutover.

This verifies basic local Ollama embedding API compatibility for the selected
tag. It did not itself change Search configuration, index transcripts, touch
Qdrant, or evaluate retrieval quality. The separately implemented adapter is
documented below. Full host-memory headroom and deployed integration remain
unverified. Phase 10 remains in progress.

### Task 10.2 — Local Ollama embedding provider

Search now defaults to provider `ollama`, model
`qwen3-embedding:0.6b`, dimensions `1024`, and `OLLAMA_BASE_URL` (default
`http://localhost:11434`). The verified model manifest digest is
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`;
the GGUF model layer digest is
`sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`.
`OllamaEmbeddingProvider` uses pinned `httpx==0.28.1` and `/api/embed`,
requests `dimensions=1024` and `truncate=false`, validates the returned model,
count, exact vector dimensions, numeric finite values, and rejects empty or
malformed responses. Timeouts, connection/provider errors, HTTP rejection, and
malformed output map to existing sanitized typed Search errors. OpenAI remains
available only through explicit `EMBEDDING_PROVIDER=openai` configuration
with its model, dimensions, and credentials configured; no automatic fallback
is present. Docker Compose points Search at the configured host-reachable
Ollama URL without adding another model service.

The mocked embedding-provider/OpenAI regression module passed 17 tests, Search
vector contracts passed 10, semantic-search and indexing regressions passed
46, and Compose configuration checks passed 3. These tests did not contact
Ollama or Qdrant. The separate local smoke test verified `/api/embed` on
Ollama 0.40.12. No Qdrant collection was created, modified, or reindexed.
Search defaults now expect 1024 dimensions, so a pre-existing collection of
another size is rejected by the repository; the versioned collection lifecycle
and controlled rebuild/cutover remain separate work. Phase 10 remains in
progress.

### Task 10.3 — Versioned Qdrant collection lifecycle

Search now defaults Qwen3 embeddings to `meeting_chunks_qwen3_v1`, 1024
dimensions, and Cosine distance. Ollama configuration requires this generation
marker and the verified manifest digest
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`;
the unchanged legacy `meeting_chunks` name is rejected for the Qwen provider.
The repository creates a missing configured collection, validates existing
vector size/distance, and handles a concurrent create by re-reading and
validating the collection. It never recreates an incompatible collection.
Index and search operations use the same configured collection, and Qwen point
payloads include configured provider/model/dimensions plus manifest digest.
Search rejects results carrying a different artifact identity. The pinned
Qdrant collection model exposes no arbitrary collection metadata field, so the
digest is application payload metadata rather than a collection property.

Mocked tests cover versioned defaults, rejection of the legacy name and wrong
digest, collection creation/reuse/mismatch/create race/connection failure,
index and retrieval collection selection, owner filtering, and digest mismatch.
The focused Search/Qdrant regression command ran 60 tests successfully with 4
live-Qdrant cases skipped; provider/OpenAI/Compose regressions ran 20 tests
successfully. The Qwen collection lifecycle integration tests are opt-in with
`RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1`; they create only a unique
test-owned collection and remove it in teardown. They were not run in this
checkpoint. No live Qdrant collection was created, changed, or queried.
The existing 1536-dimensional `meeting_chunks` data remains untouched. No
automatic indexing, copy, alias cutover, or reindex occurs. Phase 10 remains in
progress.

### Task 10.4 — Indexing outbox publication and authorized execution

Each transaction that registers a transcript-index job also registers a
distinct `transcript.indexing.requested.v1` outbox event. The envelope binds a
stable event UUID, stable index-job UUID, meeting ID, immutable transcript
revision ID, schema version 1, and the pinned Qwen generation. It contains no
transcript body or owner assertion. Migration
`0013_transcript_index_outbox` follows `0012_transcript_index_jobs`,
backfills existing AI outbox rows into a typed processing-job reference, and
constrains each event to exactly one matching AI-processing or transcript-
index job reference. Neither migration was applied in this task.

The existing Meeting-owned outbox dispatcher publishes this event to a
separate authenticated AI Service endpoint. AI Service signs a
`transcript_indexing_job_authorization` with issuer `ai-service`, purpose-
specific audience `mannerai-worker:transcript-indexing`, owner subject, and
explicit `service_sub=meeting-service`; the signature binds event/job/meeting/
transcript IDs, schema version, and exact embedding generation. It publishes
the existing JSON Celery transport as `mannerai.index_transcript_job`, with
the stable job as task ID and event ID header. AI-processing event/task
behavior and private-key ownership are unchanged.

Worker verifies the signed envelope and claims the persisted index job only
when the owner, outbox event, source revision, generation, and current revision
match. It loads the immutable transcript through Meeting Service's existing
owner-authorized application service, then calls Search's purpose-signed
internal indexing endpoint. Search verifies the AI signature, owner subject,
source IDs, supported Qwen generation, configured Ollama provider, verified
model digest, dimensions, and collection, then invokes the existing Search
indexing pipeline. A provider, digest, or collection mismatch is rejected
before embedding. Worker does not
connect to Qdrant. Index-job leases and three persisted claims are separate
from AI job lifecycle state; transient failures use bounded exponential
backoff and Celery retry only schedules another delivery. Expired leases are
fenced, and completion rechecks that the transcript revision is still current.
Qdrant operation is outside database transactions and remains at-least-once;
stable identities and deterministic Qdrant point IDs allow idempotent
redelivery but do not promise exactly-once behavior.

Mock-only coverage was run for typed envelope and publication, AI signing,
Worker signature verification and invocation, trusted source/request
construction, Search authorization, lifecycle identity/lease/retry behavior,
and migration metadata. The disposable PostgreSQL integration source was
extended for atomic event registration, replay stability, and revision
supersession, but was not run. No migration, PostgreSQL, Redis/Celery, Worker,
Search, Ollama, or Qdrant operation was performed. Phase 10 remains in
progress; operational indexing, deletion/reconciliation, and audited operator
requeue remain open.

Focused mock-only Phase 10.4 validation ran 96 tests successfully, covering
typed registration, migration metadata, publication authentication/signing,
Worker authorization, persisted identity and lease/retry behavior, Search
indexing and chunking, the in-memory index-to-search flow, Qdrant repository
operations, the composed Worker-to-Search-to-in-memory-Qdrant request,
unsupported Search provider/digest/collection rejection, and existing AI
outbox publication regressions. The composed test exposed and fixed a strict
UUID JSON parsing mismatch at the Search request boundary. Because the
managed Windows environment stalled during asyncio event-loop startup, the
Search indexing/pipeline and in-memory Qdrant test modules were run with the
existing `.venv` outside that managed sandbox; all included tests completed.
These tests use mocks or an in-memory Qdrant client. PostgreSQL, Redis/Celery,
Worker, deployed Search HTTP, and live Qdrant execution remain unverified. No
migration was applied.

### Deletion lifecycle increment — tombstone and durable cleanup registration

Inspection found no Meeting deletion route or application use case. Existing
meeting/transcript foreign keys use hard-delete cascades, which would erase
index jobs and outbox references before Qdrant cleanup could be scheduled.
This increment adds nullable `meetings.deleted_at` in migration
`0014_meeting_tombstone` (migration file `0014_meeting_soft_delete_tombstone.py`) and an owner-checked internal
`MeetingService.delete_meeting()` use case. It keeps source rows as a
tombstone, marks pending/running transcript-index jobs `superseded`, clears
their leases, and registers a stable meeting-scoped cleanup job plus typed
cleanup outbox event in the same database transaction. Transcript revision
replacement registers cleanup work for each superseded revision in the same
transaction that registers the new index generation. No public deletion route
was invented.

Meeting lists, owner reads, transcript reads, analytics, cross-meeting queries,
and current-transcript source validation exclude tombstoned meetings. Cleanup
contracts omit owner assertions and derive stable job/event IDs from trusted
owner/source identity; the repository resolves owner from persisted Meeting
state and persists job plus outbox without committing. Cleanup claim, retry,
lease and stale-token-fenced completion/failure state is separate from indexing
jobs. The existing one-shot/periodic outbox dispatcher includes cleanup events
and routes them through the dedicated AI publication endpoint. AI signs a
purpose/audience-bound authorization over the persisted owner and exact source
scope, then publishes a separate stable Celery task. Worker claims the
persisted cleanup lease and calls Search; Search accepts only cleanup
authorization and the configured Qwen collection/model identity, then deletes
by exact owner+meeting or owner+meeting+revision filters. Search indexing also
rechecks eligibility after Qdrant upsert and removes the exact stale source if
it became superseded during the write. Cleanup retries are idempotent and
at-least-once; they do not provide exactly-once delivery.

Focused mock/unit tests cover contract scope and identity, persisted-owner
resolution, signed publication, stable duplicate task identity, worker claims,
Search authorization and exact deletion scope, retry after ambiguous timeout,
lease fencing, late indexing cleanup, and registration atomicity contracts.
Guarded PostgreSQL tests for atomic tombstone/cleanup registration, rollback,
reconciliation and lease fencing were added but not run. Migration
`0015_transcript_cleanup_jobs` (migration file `0015_transcript_index_cleanup_jobs.py`) follows 0014; its downgrade deletes cleanup
events/jobs. Migration 0013 downgrade also deletes transcript-index outbox
events and is data-losing. Migration 0016 adds partial indexes for bounded due
and expired-lease queries; none of migrations 0012-0016 have been applied in
this task. Live PostgreSQL/Qdrant/broker behavior remains unverified. An
audited terminal operator requeue remains open. Phase 10 stays in progress.

Introduce Qdrant.

Pipeline:

```text
Transcript
   ↓
Chunking
   ↓
Embedding Model
   ↓
Vector
   ↓
Qdrant
```

Search:

```text
User Query
   ↓
Query Embedding
   ↓
Qdrant
   ↓
Top-K Relevant Chunks
   ↓
Meeting Context
   ↓
AI / RAG
   ↓
Answer
```

Support:

* semantic meeting search
* similar meetings
* transcript retrieval
* cross-meeting question answering

Example:

> "What did we decide about the project budget?"

The system should retrieve the relevant historical meeting context.

---

# 17. Phase 11 — Search Service

## Status: IN PROGRESS

### Current implementation checkpoint

The independent Search Service, local Ollama Qwen embedding adapter,
versioned Qdrant collection lifecycle, durable revision-bound indexing and
cleanup jobs, and owner-scoped semantic retrieval are implemented. The Gateway
exposes authenticated search and manual indexing routes; source references are
validated against Meeting Service before results are returned. Search results
are transcript-chunk results with provenance; there is no separate
meeting-level similarity aggregation contract. Mock and in-memory tests cover
service boundaries; isolated live Qdrant tests cover collection configuration
and scoped deletion using deterministic vectors. They do not verify live
embedding-provider inference or deployed Worker/Gateway/Search execution.
Search logic and database access remain outside Meeting Service and Gateway.

Implement the independent Search Service.

Responsibilities:

* indexing
* embedding lookup
* semantic search
* similarity search
* RAG retrieval
* cross-meeting retrieval

Do not duplicate search logic inside Meeting Service.

---

# 18. Phase 12 — Cross-Meeting Intelligence

## Status: IN PROGRESS

### Current implementation checkpoint

Owner-scoped structured cross-meeting queries, semantic evidence retrieval,
source validation, citation validation, and question-specific safeguards are
implemented with deterministic tests. The four example-question paths have
fixture-backed coverage. Actual answer generation remains blocked by the
Phase 7.1 fail-closed Ollama budget gate; no live LLM answer or deployed
cross-service request is claimed.

Support questions such as:

> What recurring issues appeared this month?

> Which projects repeatedly missed deadlines?

> What decisions were made about Project X?

> Which action items are still unresolved?

Use:

```text
PostgreSQL
+
Qdrant
+
LLM
+
RAG
```

This is one of the major differentiating capabilities of the project.

---

# 19. Phase 13 — Analytics

## Status: IN PROGRESS

### Current implementation checkpoint

The overview, trends, recurring-blockers, task-completion-trends, and
speaker-participation APIs and the frontend analytics charts are implemented
with unit/mock coverage. Historical task completion dates are unavailable
because completion history is not persisted; the API/UI represent that
limitation rather than inferring dates. Speaker participation is segment-count
based and topic trends use persisted topic strings. The relevant analytics
repository queries have not been established as live PostgreSQL-verified by
the Phase 10 migration tests.

Implement analytics APIs.

Dashboard metrics:

* total meetings
* meetings per week
* open tasks
* completed tasks
* overdue tasks
* decisions
* follow-ups
* processing status

Advanced analytics:

* topic trends
* recurring blockers
* decision trends
* task completion trends
* meeting frequency
* speaker participation

---

# 20. Phase 14 — Frontend

## Status: IN PROGRESS

### Current implementation checkpoint

Authenticated React/TypeScript login and signup, dashboard, meetings list,
meeting details, transcript import, semantic search, and analytics pages are
implemented. Meeting details displays persisted follow-up draft content as
escaped plain text and shows model-suggested recipients separately from
owner-confirmed recipients (legacy unconfirmed lists are labelled for review);
AI assignee names are labelled as unverified suggestions. No email is sent. The latest frontend validation passed 69 tests across
11 files, typecheck, and production build. Twelve deterministic backend tests
cover transcript-index query scope, current-revision status projection,
backward-compatible status fields, and atomic submission registration using a
fake transaction context. Additional normal local Windows PowerShell
validation passed `backend.tests.test_meeting_detail_service` (4 tests, 1.603s),
`backend.tests.test_meeting_service` (35 tests, 2.428s), and
`backend.tests.test_transcript_routes` (14 tests, 3.999s). Their combined run
passed 53 tests in 5.033s. The Gateway test
`backend.tests.test_gateway_meeting_routes.GatewayMeetingRoutesTestCase.test_atomic_submission_forwards_idempotency_key_and_authenticated_owner`
passed (1 test, 1.251s). The prior Windows Proactor `socket.socketpair()` stall
is resolved for these tests in the normal local PowerShell environment; it
remains a limitation of the managed runner only. These are local unit/in-process
tests and do not verify deployed service connectivity or PostgreSQL transaction
behavior. Transcript import supports bounded UTF-8 `.txt`, `.vtt`, `.srt`, or
`.json` files in the browser and submits normalized JSON through the existing
authenticated atomic submission endpoint. Original file bytes are not sent or
stored; this is not multipart upload. Manual JSON entry remains available.
Meeting details shows AI job status only when it belongs to the current
immutable transcript revision, separately from that revision's indexing job;
it polls persisted pending/running
states and never fabricates percentages or stages. Deployed Gateway/backend
connectivity remains unverified.

The transcript-import UI and actual API client were exercised together with a
stubbed HTTP `fetch`, including the route, bearer/idempotency headers, timezone,
and JSON request body. Gateway and Meeting Service were not part of that test;
no full frontend-to-backend upload integration is claimed.

The browser import limit is 1 MiB, strict UTF-8 with optional BOM, 5,000
segments, 100,000 transcript text characters, and cue offsets no greater than
24 hours. JSON imports contain only `language` and `segments`; WebVTT NOTE,
STYLE, and REGION blocks are unsupported. The backend continues to enforce its
100,000-character atomic submission bound. An optional IANA meeting timezone
can be entered explicitly; the browser timezone is never inferred.

### Premium frontend design audit — 2026-11-12

The source-level UI/UX audit is recorded in
`docs/frontend/design-audit.md`. Current routes and data flows are implemented
as listed above, but this is a functional baseline rather than a completed
premium design system. The highest-priority gap is first-run meeting submission
requiring a manually entered organization UUID despite the existing authenticated
personal-organization API. The audit also records missing Settings and
cross-meeting UI routes, absent active-nav/skip-link and full keyboard tab
behavior, hard-coded visual tokens, and source-only responsive evidence. Vite
started successfully and was stopped; browser access was unavailable, so no
rendered visual inspection or screenshots are claimed. Phase 14 remains in
progress. Design Milestone 1 is implemented: the Upload page retrieves the
authenticated user's personal organization, no longer asks for a UUID, and is
available through the protected workspace navigation. The existing atomic
submission payload and server-derived owner identity are preserved. The full
frontend suite passed 64 tests across 11 files, with typecheck and production
build passing. These are local tests; deployed Gateway connectivity and actual
PostgreSQL transaction behavior remain pending. The next design milestone is
shared semantic tokens and components.

### Frontend design milestone 2 — 2026-11-12

Established the light-first Meeting Intelligence Studio foundation in
`frontend/src/styles.css` and reusable primitives under
`frontend/src/components/ui/`: semantic color/type/spacing/radius/elevation
tokens, Button, PageHeader, Panel, StatusBadge, Icon, and StatePanel. The
protected shell now has active navigation, a skip link, visible keyboard focus,
responsive navigation, and one Add transcript action. The dashboard now
combines real overview metrics, five recent meetings, and scheduled follow-ups
from existing APIs, with explicit loading, error, retry, and empty states. No
fake data or API changes were added.

Focused dashboard and auth-shell checks passed 10 tests. Full frontend suite,
typecheck, and production build results are recorded in the engineering log.
Browser automation was unavailable; responsive behavior is source-level only
and no desktop/tablet/mobile screenshots or visual runtime verification are
claimed. Phase 14 remains in progress. Remaining work includes formal contrast
and assistive-technology review, applying shared primitives to remaining
feature pages, and actual visual review.

### Frontend design milestone 3 — Meeting Library and Meeting Workspace

Implemented a responsive Meeting Library from the existing paginated list
contract: API-backed total count, searchable titles and processing-state
filtering explicitly scoped to the current page, meeting and AI status badges,
real available dates, pagination, details links, and loading/error/empty
states. The page request lifecycle ignores stale responses and the Details
back link restores the selected library page, title query, and processing
filter. No unsupported global search, duration, or indexing metadata was
invented.

Meeting Details is now a summary-first workspace using the existing meeting,
processing-status, and section APIs. It presents available meeting metadata,
AI and current transcript-indexing status, tasks, decisions, transcript,
insights, and review-only follow-up drafts. Accessible section tabs support
Left/Right Arrow and Home/End with roving focus. Transcript text is rendered
unchanged, with speaker/timestamps and a bounded scrolling reading region. No
inferred assignee identity, transcript search, send action, or unsupported
content was added.

Focused Meeting Library and Details tests passed 20 tests. Full frontend test,
typecheck, and production build results are recorded in the engineering log.
Browser automation was unavailable, so rendered desktop/tablet/mobile review
and screenshots remain pending. Phase 14 is still in progress.

### Frontend design milestone 4 — AI intelligence workspaces

Search and Analytics now use the shared Meeting Intelligence Studio page and
panel foundations. Semantic search shows the API's transcript excerpt, source
segment/speaker, raw similarity score and time range, with navigation to the
authorized meeting details route. Search responses do not include meeting
title or date, so the UI does not invent either; meeting/transcript/chunk IDs
are available in a disclosure for provenance.

The protected Intelligence route uses the existing authenticated
`POST /api/v1/intelligence/evidence` contract to retrieve bounded transcript,
meeting, task, decision and insight evidence with source-meeting navigation.
It explicitly labels itself evidence exploration, not an AI answer. The
`/questions` generation endpoint is not exposed while Phase 7.1's model-budget
gate remains fail-closed.

Analytics consumes the existing owner-scoped recurring-blocker and
speaker-participation endpoints as well as overview/trends. It displays real
totals, blocker evidence and meeting-local transcript segment counts. It
states that speaker labels are not identity-linked across meetings and task
completion history is unavailable. Deterministic mocked frontend tests cover
Search, evidence, analytics and protected navigation. Focused validation
passed 16 tests across 4 files; `npm test` passed 75 tests across 13 files;
`npm run typecheck`, `npm run build`, and `git diff --check` passed. These are
mock/in-process checks only. Live service connectivity remains unverified.
Browser access was unavailable, so screenshots and rendered responsive review
remain pending. Phase 14 and Phases 11–13 remain in progress.

### Frontend design milestone 5 — Account settings and accessibility pass

Login and Signup now share the workspace wordmark and include keyboard
operable password visibility controls, field-associated validation feedback,
and explicit busy state. The previously unmounted Settings page is now a
protected route. It uses the existing authenticated profile update contract
to edit account email, displays the personal workspace name/owner role without
showing its ID, and offers the existing local logout behavior. Preference
controls and remote session management are explicitly unavailable because no
backend contracts support them.

The shared `muted-soft` token was darkened after contrast calculations found
its prior value below 4.5:1 on the workspace surfaces. The replacement token
measures at least 4.8:1 on the light surface/canvas. This targeted token check
is not a full WCAG audit. The full frontend suite passed 82 tests across 15
files; the focused protected-route module passed 3 tests. `npm run typecheck`,
`npm run build`, and `git diff --check` passed. These tests are deterministic
frontend checks and do not verify deployed API connectivity. No backend,
authentication contract, or AI safety behavior changed. Browser rendering at
desktop/tablet/mobile remains unverified because local browser access is
unavailable. Phase 14 remains in progress.

Build React + TypeScript frontend.

Build in this order.

### Authentication

Pages:

* Login
* Signup

### Dashboard

Cards:

* Total Meetings
* Open Tasks
* Completed Tasks
* Decisions
* Upcoming Follow-ups

### Meetings

Table:

* Title
* Date
* Status
* Processing Status

### Meeting Details

Tabs:

```text
Transcript
Summary
Tasks
Decisions
Insights
Follow-up
```

### Upload

Support:

* transcript upload
* meeting metadata
* processing status
* processing progress

### Search

Semantic search interface:

```text
"What did we decide about hiring?"
```

Show:

* relevant meetings
* transcript snippets
* similarity/relevance
* source meeting

### Analytics

Charts:

* meetings/week
* tasks completed
* open vs completed tasks
* decisions over time
* recurring topics

---

# 21. Phase 15 — Gateway Integration

## Status: PARTIALLY COMPLETE

The Gateway is already the public API boundary for implemented authentication and Meeting/domain APIs.

Already implemented:

* authentication boundary
* public API versioning
* request routing for implemented APIs
* standardized errors
* request correlation
* authenticated identity propagation
* Gateway → Meeting Service internal principal boundary
* authenticated meeting, transcript, domain-result, analytics, search, and
  cross-meeting evidence routes for the contracts implemented to date
* Gateway → Search owner-principal forwarding and source-reference validation

Remaining work:

* define any additional public processing/job read APIs if product flows
  require them; current meeting processing status is exposed
* verify the deployed Gateway → Meeting/Search/AI paths against an approved
  isolated environment
* continue reviewing internal authentication as new service contracts are
  added

Target:

```text
Frontend
   ↓
Gateway
   ↓
Internal Services
```

Internal service APIs remain separate from public API contracts.

---

# 22. Phase 16 — Gmail Integration

## Status: NOT STARTED

Implement:

```text
Generate Email
      ↓
User Reviews
      ↓
User Confirms
      ↓
Gmail API
      ↓
Send Email
```

Never automatically send generated emails without explicit user confirmation.

Prerequisite already in place (Phase 7.3 recipient policy): only
owner-confirmed `recipients` with a non-null `recipients_confirmed_at` may be
used; `suggested_recipients` must never be sent to. Delivery states are
currently rejected by the follow-up API.

Track:

* draft
* approved
* sent
* failed

---

# 23. Phase 17 — Production Quality

## Status: PARTIALLY COMPLETE

### Already implemented

* centralized logging
* structured logging
* request IDs
* exception handling
* validation
* API versioning
* health checks
* readiness checks
* OpenAPI
* PostgreSQL pooling
* Alembic
* test infrastructure
* authentication
* authorization/ownership checks for implemented protected resources
* security-conscious error handling
* internal service identity boundary

### Remaining

#### Reliability

* continue operational verification of retry, idempotency, dependency failure,
  and worker recovery across deployed boundaries
* define and implement authenticated, audited operator recovery for terminal
  transcript-index and cleanup work
* verify behavior under service shutdown and prolonged dependency outages

#### Observability

* processing metrics
* job metrics
* AI latency
* database latency
* request latency
* error rates
* provider metrics

#### Security

* rate limiting
* secret management hardening
* safe logging review
* secure CORS configuration
* deployed key provisioning/rotation and service-to-service verification
* continued AI input/output security review and adversarial evaluation
* prompt-injection resilience
* production secret-store and provider-credential review

#### Performance

* database indexes
* query optimization
* pagination
* async I/O
* caching where appropriate
* efficient vector retrieval
* AI request optimization

Retry/idempotency foundations, owner-scoped authorization, safe error handling,
and bounded database/vector operations are implemented and covered by unit or
guarded integration tests. This does not complete the broader production
quality phase; observability, adversarial evaluation, load/performance evidence,
secret lifecycle, and deployed failure testing remain open.

---

# 24. Phase 18 — Testing

## Status: ONGOING

### Offline-first validation checkpoint — 2026-11-12

Current offline checks passed: 20 target-safety plus migration-structure tests,
3 Celery configuration tests, and 38 frontend tests across 8 files; frontend
typecheck and production build also passed. The cross-meeting/analytics backend
unit suites initially stalled in the managed environment during Windows
Proactor event-loop startup (`socket._fallback_socketpair()`); faulthandler
confirmed the block occurred before the test coroutine ran. In the approved
normal local Windows execution environment, all ten modules passed
individually, and their combined run passed 77 tests with 0 failures, errors,
or skips. These are unit/mock results only and do not establish live service
integration. No database or live service was contacted during this checkpoint.

Maintain multiple test layers.

### Unit Tests

Test:

* configuration
* schemas
* services
* repositories
* AI components
* utilities
* provider adapters
* mapping logic

### Integration Tests

Test:

* PostgreSQL
* Redis
* Qdrant
* service interactions
* persistence mappings
* Worker/AI integration

### API Tests

Test:

* authentication
* CRUD
* validation
* error contracts
* authorization
* AI processing APIs
* job APIs
* search APIs

### End-to-End Tests

Eventually test:

```text
Signup
 ↓
Login
 ↓
Create Meeting
 ↓
Upload Transcript
 ↓
Queue Processing
 ↓
AI Processing
 ↓
Summary / Tasks / Decisions
 ↓
Search
 ↓
Generate Follow-up
 ↓
Review
 ↓
Send Email
```

Testing should continue throughout implementation rather than being postponed to the end.

---

# 25. Phase 19 — Docker & Local Platform

## Status: DEFERRED

Docker/platform integration is intentionally deferred until the infrastructure stage.

Eventually Docker Compose should run:

```text
frontend
gateway
meeting-service
ai-service
search-service
worker-service
postgresql
redis
qdrant
nginx
```

The entire platform should eventually be startable with a single command.

Important:

Do not modify Docker/Compose during earlier feature phases unless a deliberate architectural decision changes this roadmap.

---

# 26. Phase 20 — Infrastructure & Deployment

## Status: NOT STARTED

Prepare deployment architecture.

Consider:

* Docker images
* environment configuration
* reverse proxy
* HTTPS
* database migrations
* service health checks
* secrets
* logging
* monitoring
* CI/CD

Deployment should be reproducible.

---

# 27. Phase 21 — Resume-Level AI Enhancements

## Status: NOT STARTED

Add advanced intelligence only after the core platform is stable.

### Speaker Analytics

Determine:

* who spoke most
* speaking distribution
* participation balance

### Sentiment

Analyze:

* positive
* neutral
* negative
* changes during meeting

### Risk Extraction

Identify:

* blockers
* risks
* unresolved concerns
* dependencies

### Deadline Intelligence

Identify:

* upcoming deadlines
* overdue tasks
* task urgency

### Recurring Issue Detection

Across multiple meetings:

* recurring blockers
* repeated topics
* unresolved decisions
* recurring risks

---

# 28. Phase 22 — Documentation

## Status: ONGOING

Maintain:

```text
README.md

docs/
├── architecture/
├── api/
├── database/
├── engineering/
├── study/
└── ...
```

Documentation must cover:

* project overview
* architecture
* service responsibilities
* API contracts
* database design
* migrations
* logging
* exceptions
* authentication
* authorization
* AI pipeline
* RAG pipeline
* background processing
* deployment
* local setup
* testing
* important engineering decisions
* known limitations
* deferred work

Important architectural decisions should be documented with the reasoning behind them.

Documentation checkpoints should occur after meaningful implementation blocks rather than only at the end of the project.

---

# 29. Phase 23 — Engineering / Problem-Solving Log

## Status: ONGOING

Maintain a dedicated engineering log documenting significant implementation problems.

For each major issue record:

```text
Problem
Symptoms
Investigation
Root Cause
Solution
Validation
Engineering Lesson
```

This is important because the project should demonstrate:

> engineering decisions and debugging ability

rather than appearing to have been generated entirely by an AI coding tool.

Update this log at meaningful project checkpoints.

Only document real issues encountered during implementation.

---

# 30. Phase 24 — Portfolio Preparation

## Status: NOT STARTED

Before declaring the project complete:

### README

Include:

* problem
* solution
* architecture
* features
* screenshots
* API documentation
* setup
* tech stack
* engineering decisions
* known limitations

### Architecture Diagram

Create a professional system architecture diagram.

### Demo

Create a 3–5 minute demonstration showing:

1. Signup/login
2. Create meeting
3. Upload transcript
4. Processing begins
5. AI summary
6. Tasks
7. Decisions
8. Follow-up email
9. Semantic search
10. Cross-meeting intelligence
11. Analytics

---

# 31. Final Target User Flow

The completed product should eventually support:

```text
User
 ↓
Signup / Login
 ↓
Dashboard
 ↓
Create Meeting
 ↓
Upload Transcript
 ↓
Meeting Stored
 ↓
Processing Job Queued
 ↓
Celery Worker
 ↓
AI Orchestrator
 ├── Summary Agent
 ├── Task Agent
 ├── Decision Agent
 ├── Follow-up Agent
 └── Insight Agent
 ↓
Validated AI Outputs
 ↓
Domain Mapping
 ↓
Results Stored
 ↓
Embeddings Generated
 ↓
Qdrant
 ↓
Meeting Available for Search
 ↓
User Searches Historical Meetings
 ↓
RAG Retrieval
 ↓
AI Answer
 ↓
User Reviews Follow-up Email
 ↓
Gmail
 ↓
Email Sent
```

The above is the **final target flow**, not the current implementation state.

---

# 32. Architectural Principles

Throughout the project:

### 1. Build architecture before features

Do not introduce feature code that violates established boundaries.

### 2. Keep services focused

Each service should have a clear responsibility.

### 3. Keep domain logic out of routes

Preferred:

```text
Route
 ↓
Service
 ↓
Repository
 ↓
Database
```

### 4. Keep ORM models separate from API schemas

Never expose database models directly as public API contracts.

### 5. Repositories do not own transactions

Transaction boundaries belong to the service layer.

### 6. Do not block HTTP requests with expensive AI work

Use background jobs once the background-processing phase is implemented.

### 7. Do not make AI the architecture

AI is a subsystem within the platform.

### 8. Keep AI agents independent from persistence

Agents should operate on typed inputs and produce typed outputs.

Agents must not directly access SQLAlchemy sessions or database repositories.

### 9. Keep provider-specific code behind an abstraction

Agents must not depend directly on a provider SDK.

### 10. Treat external/transcript content as untrusted source data

AI prompts must not treat transcript content as trusted instructions.

### 11. Prefer real implementations over fake endpoints

Do not create placeholder business APIs merely to make the project appear complete.

### 12. Test every major architectural layer

New features should include appropriate tests.

### 13. Document important engineering decisions

The repository should explain not only what was built, but why.

### 14. Do not rebuild completed phases

Existing implementations should be reused unless a deliberate architectural change is required.

### 15. Defer infrastructure until the architecture requires it

Do not prematurely introduce Docker, Redis, Celery, Qdrant, or deployment complexity before their corresponding feature phase.

---

# 33. Current Project Status

## Completed

* Product definition
* Architecture design
* Configuration foundation
* Centralized logging
* Request correlation
* Exception handling
* API contract foundation
* API versioning
* Pagination foundation
* PostgreSQL foundation
* Async SQLAlchemy
* Database health/readiness
* Alembic foundation
* Meeting ORM model
* Transcript ORM model
* User ORM model
* Summary ORM model
* Task ORM model
* Decision ORM model
* Follow-up ORM model
* Meeting migration
* Transcript migration
* User migration
* Refresh session migration
* Meeting domain result migration
* Meeting repository
* Transcript repository
* User repository
* Summary repository
* Task repository
* Decision repository
* Follow-up repository
* Refresh session repository
* Meeting service
* Transcript service operations
* Meeting domain result services
* Authentication
* JWT access tokens
* Refresh-token lifecycle
* Logout
* Current-user self-service
* Gateway authentication boundary
* Internal service principal authentication
* Meeting ownership authorization
* Meeting API
* Transcript API
* Summary API
* Task API
* Decision API
* Follow-up API
* PostgreSQL integration verification
* Meeting Domain MVP
* AI Service foundation
* Model provider abstraction
* Common AI agent architecture
* Summary Agent
* Task Agent
* Decision Agent
* Follow-up Agent
* Insight Agent
* AI orchestration
* Typed AI processing results
* AI partial-failure semantics
* AI source-data/prompt boundary
* AI foundation security/hardening
* Phase 6 documentation

## Current Phase

```text
Phase 10 — Vector Search & RAG (in progress)
```

## Current immediate objective

The local Qwen embedding provider, versioned collection, and revision-bound
outbox/Worker-to-Search indexing path are implemented with deterministic
tests. Durable tombstone and cleanup job/outbox registration, signed cleanup
publication and Worker-to-Search deletion, and bounded one-shot indexing/cleanup
reconciliation are implemented. Disposable PostgreSQL migration/concurrency
and isolated Qdrant checks have passed. The next work is the persistent
migration-state audit followed by deployed broker/Worker/Search verification
against explicitly approved isolated resources.
Terminal requeue remains blocked on an authenticated, audited operator design;
no public DELETE route exists. Keep Phase 7.1 model generation fail-closed
until its separate token-budget evidence is complete.

Phase 10 live integration tests require explicit operator-approved target
identity for PostgreSQL and Qdrant; no default localhost or application
database fallback is accepted. On 2026-11-12, all three guarded PostgreSQL
suites passed against separate disposable databases: atomic submission/outbox
15/15, transcript-revision migration 3/3 (including downgrade/re-upgrade), and
result persistence 8/8. They upgraded through revision 0016 and teardown left
only empty Alembic bookkeeping. The standard Qdrant suite passed 2/2 and the
Qwen collection suite passed 3/3, including 1024-dimensional Cosine
configuration, idempotent initialization, incompatible-collection rejection,
owner/meeting/revision cleanup, and preservation of unrelated points. The
initial PostgreSQL run exposed overlong revision IDs 0013–0016; those IDs were
shortened and the corrected chain passed live migration tests. Migration
downgrade tests remain destructive to migration-managed data and require clean
disposable databases. Broker/Celery/Worker and deployed Gateway/Search flows
were not exercised; no live embedding inference was requested.
Phase 10 remains in progress. See
`docs/operations/phase10-live-integration-safety.md` for required environment
identity variables and separately-run commands. Persistent migration-state,
deployed broker/Worker/Search, full end-to-end, and credential-dependent work
is tracked in `docs/operations/deferred-live-verification.md`.

```text
Persisted transcript revision → durable indexing → local embedding model → Qdrant
Authenticated query → owner-filtered retrieval → grounded evidence → AI answer
```

---

# 34. Roadmap Progression

The current progression is:

```text
Phase 0
Product Definition
        ↓
Phase 1
Architecture Design
        ↓
Phase 2
Backend Foundation
        ↓
Phase 3
Meeting API
        ↓
Phase 4
Authentication & Authorization
        ↓
Phase 5
Complete Meeting Domain
        ↓
Phase 6
AI Service Foundation
        ↓
CURRENT
Phase 7
AI Meeting Intelligence Integration
        ↓
Phase 8
Background Processing
        ↓
Phase 9
Redis & Celery
        ↓
Phase 10
Vector Search & RAG
        ↓
Phase 11
Search Service
        ↓
Phase 12
Cross-Meeting Intelligence
        ↓
Phase 13
Analytics
        ↓
Phase 14
Frontend
        ↓
Phase 15
Gateway Integration Expansion
        ↓
Phase 16
Gmail Integration
        ↓
Phase 17
Production Quality
        ↓
Phase 18
Testing / E2E Expansion
        ↓
Phase 19
Docker & Local Platform
        ↓
Phase 20
Infrastructure & Deployment
        ↓
Phase 21
Advanced AI Enhancements
        ↓
Phase 22
Documentation
        ↓
Phase 23
Engineering / Problem-Solving Log
        ↓
Phase 24
Portfolio Preparation
```

---

# 35. Definition of Done

The project should not be considered complete merely because the AI produces summaries.

The project is complete when:

* users can authenticate
* users can securely manage meetings
* transcripts can be uploaded and retrieved
* AI processing is asynchronous
* summaries are generated
* tasks are extracted
* decisions are extracted
* follow-up emails are generated
* insights are generated
* users can review/send emails
* meetings can be searched semantically
* historical meetings can be queried through RAG
* analytics are available
* services communicate through defined boundaries
* PostgreSQL persists core domain data
* Redis/Celery handle background processing
* Qdrant handles vector retrieval
* APIs are versioned and documented
* errors are standardized
* requests are traceable
* tests cover critical functionality
* Docker can reproduce the platform
* documentation explains the architecture
* the repository demonstrates meaningful engineering decisions
* production-oriented security and reliability requirements have been addressed

---

# 36. Roadmap Rule

When starting a new implementation session:

1. Read this roadmap.
2. Identify the current phase.
3. Inspect the existing implementation.
4. Do not rebuild completed work.
5. Implement only the next logical increment.
6. Test the implementation continuously.
7. Perform manual verification where appropriate.
8. Update documentation at meaningful checkpoints.
9. Update the engineering/problem-solving log when a meaningful issue was encountered.
10. Update this roadmap's status when a phase/checkpoint changes state.
11. Do not mark deferred work as complete.
12. Do not claim target architecture components are implemented until they actually exist and are validated.
13. Commit completed implementation checkpoints only after review.
14. Keep `roadmap.md` synchronized with the actual project state.

This roadmap is the project's source of truth.

---

# 37. Current Implementation Boundary

At the Phase 10 checkpoint, the implemented vector and answer paths are:

```text
User → Gateway (user authentication)
  ├─→ Meeting Service → PostgreSQL (authorized persisted transcript source)
  ├─→ Search Service → configured embedding provider → Qdrant
  │      (revision-bound background indexing; owner-scoped retrieval)
  └─→ cross-meeting evidence orchestration → AI Service (answer generation
         remains blocked by the Phase 7.1 fail-closed budget gate)

Meeting Service → durable outbox dispatcher → authenticated AI publication
  → Redis/Celery → Worker Service → AI processing and Meeting result persistence
```

The vector index is derived data; PostgreSQL remains authoritative. The Qwen
model/provider and automatic revision-bound indexing path exist in code and
pass mock/in-memory tests, but live migrations and deployed execution are
unverified. Deletion and stale-vector reconciliation, an audited operator
requeue path, and live integration remain open. Preserve the existing Meeting,
authentication, AI, outbox, and worker boundaries when completing this work.


---

# 38. Stabilization checkpoint (December 2026)

A stabilization pass (docs/engineering/stabilization-status.md) added: meeting-date-grounded
deadline resolution, owner-managed meeting participants (migration 0020), versioned task
editing with assignee verification (migration 0021), grounded follow-up recipients, an
evidence-ranking and budgeting engine with exact-data answers for task facts and typed list
filters, meeting-scoped Ask AI with server-enforced scope, summary-request gating on
durable status, and a bounded embedding window for indexing authorization. Implemented and
tested offline (unit, real PostgreSQL 16 integration, frontend); live model, Docker and
browser verification is pending and described in docs/operations/stabilization-live-test-guide.md.
Open: owner decision on the indexing authorization fix, production topology (no CI, CORS,
limits, TLS), and enabling answer generation outside dev builds.
