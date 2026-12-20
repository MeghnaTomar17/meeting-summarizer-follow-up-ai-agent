# Engineering Problems and Solutions

This is a factual record of meaningful issues encountered through Phase 14.
It complements the current architecture documents; it does not turn deferred
design choices into completed work.

Earlier issues remain under their original checkpoint numbers. Phase 9 and 10
entries below record actual implementation and validation events, including the live
Redis limitation and PostgreSQL lifecycle evidence.

## PS-001 — Test framework assumption

### Context

The project needed a repeatable validation command.

### Symptom

`pytest` was unavailable, and `python -m pytest` reported `No module named pytest`.

### Investigation

Repository inspection showed tests subclass `unittest.TestCase` and need no
third-party test runner.

### Root Cause

The test framework had been assumed instead of inferred from project code.

### Solution and validation

Use `python -m unittest discover -s backend/tests -p "test_*.py"`. It is the
project's standard command; no dependency was added.

### Engineering Lesson / Interview Talking Point

“I first inspect a repository’s test conventions. In this project the built-in
`unittest` runner was intentional and sufficient, so installing pytest would
have changed the environment without solving a project problem.”

## PS-002 — Alembic revision identifier boundary

### Context

The first domain migration was being applied to PostgreSQL.

### Symptom

Alembic attempted to insert `0001_create_meetings_and_transcripts` into
`alembic_version.version_num` and PostgreSQL raised a `StringDataRightTruncationError`
for the default `VARCHAR(32)` version field.

### Investigation and root cause

The original revision identifier was longer than the default Alembic column
allows. The exact hidden cause of the observed boundary behavior was not
conclusively established, so no claim about invisible characters is made.

### Solution

The migration revision and docstring were changed to the concise,
non-conflicting `0001_meetings_transcripts`; operations and
`down_revision = None` were unchanged.

### Validation

`alembic heads`, `alembic history`, migration execution, and post-migration
schema verification succeeded.

### Engineering Lesson / Interview Talking Point

“Migration identifiers are stored data, not merely filenames. I kept the first
revision short enough for Alembic’s default version table rather than changing
database internals or manually editing migration state.”

## PS-003 — SQLAlchemy enum persistence mismatch

### Context

`MeetingStatus` uses readable Python names (`PENDING`, `PROCESSING`, `READY`,
`FAILED`) but PostgreSQL must store lowercase lifecycle values.

### Investigation and root cause

SQLAlchemy enum persistence can use member names unless configured otherwise.
That would not agree with the migration’s lowercase PostgreSQL enum values.

### Solution

The ORM enum declares `values_callable=lambda enum_cls: [member.value for
member in enum_cls]`; the migration creates exactly `pending`, `processing`,
`ready`, `failed` in that order.

### Validation

The applied enum schema and model tests were checked, and service mapping uses
`.value` at the ORM/Pydantic boundary.

### Engineering Lesson / Interview Talking Point

“I distinguish an enum member’s Python name from its persisted value. The ORM
and migration must agree exactly, especially with a native PostgreSQL enum.”

## PS-004 — Repository transaction ownership

### Context

Repositories and service use cases needed clear transaction boundaries.

### Solution

Repositories only `add`, `execute`, and `flush`. `MeetingService` commits after
successful writes; `get_db_session()` rolls back when an exception propagates.

### Why this solution

A service can later coordinate multiple repositories in one atomic transaction.
A repository-level commit would make that boundary fragmented and harder to
reason about.

### Validation / Interview Talking Point

Repository and service tests assert no repository commits and one successful
service commit. “`flush` sends pending work so constraints/IDs can be observed
inside the transaction; `commit` makes the whole use case durable.”

## PS-005 — Duplicate MeetingStatus definitions

### Context and solution

The ORM and Pydantic layers both define `MeetingStatus`, with matching lowercase
values. The service maps them explicitly by `.value`.

### Why this solution

The two layers have different responsibilities: database persistence and
API/domain contracts. Consolidating ownership may be useful later, but was not
casually mixed into the persistence slice.

### Engineering Lesson

Matching names do not make types interchangeable; explicit conversion makes a
boundary visible and safe.

## PS-006 — Transcript language nullability mismatch

### Context

The migration/ORM permit nullable `Transcript.language`, while `TranscriptInDB`
requires a string.

### Current behavior

`MeetingService` maps stored `NULL` to `"en"` for DTO validity.

### Limitation and future decision

This is internally consistent but not lossless. A later schema decision must
either make the DTO nullable or make the database field non-null with an
appropriate default. Neither option has been selected yet.

### Interview Talking Point

“I documented the mismatch instead of disguising it as complete. The current
normalization protects the API contract, but I would align the two layers before
depending on language fidelity.”

## PS-007 — Test runner, async support, and import-path setup

### Context

Python projects often use pytest and, for async tests, pytest-asyncio. The
project's tests run from the repository root while `backend` is the package root
for shared modules.

### Symptom / consideration

`pytest` was investigated but was not installed. This was not an application
bug. Repository inspection also established that `backend` must be available on
Python's import path for discovery, for example through `PYTHONPATH=backend` or
the equivalent project-specific environment setup.

### Investigation and root cause

Tests use `unittest.TestCase`, `unittest.main()`, and standard discovery. Async
unit tests call `asyncio.run()`; there are no pytest async markers or pytest-style
`async def` tests. Therefore neither pytest nor pytest-asyncio is required.

### Solution and validation

Use `python -m unittest discover -s backend/tests -p "test_*.py"` in an
environment where the backend imports resolve. The existing virtual environment
ran the suite successfully.

### Engineering Lesson / Interview Talking Point

“Async code does not automatically require pytest-asyncio. I checked how this
repository actually executes async tests and used its standard-library runner
and import-path setup rather than adding a test framework by assumption.”

## PS-008 — Fast unit tests without requiring PostgreSQL

### Context

Repositories and services needed behavioral tests without making everyday
development depend on a running database.

### Solution

Repository tests mock `AsyncSession` operations such as `execute` and `flush`.
Service tests mock repositories and session `commit` behavior. They verify query
intent, entity mutation, DTO/ORM mapping, error behavior, and transaction
ownership deterministically and quickly.

### Tradeoff and validation

Mocks cannot prove actual PostgreSQL behavior, so they complement—not replace—
the opt-in PostgreSQL integration test. The default suite skips that integration
test; with `RUN_POSTGRES_INTEGRATION=1`, it can exercise real PostgreSQL. The
skip is expected, not a failure.

### Engineering Lesson / Interview Talking Point

“Unit tests prove the layer contract without a database on every run; the
separate opt-in integration path proves real database connectivity/behavior.
Using both gives fast feedback without mistaking mocks for database validation.”

## PS-009 — Docker availability versus actual PostgreSQL connectivity

### Context

Before the initial migration, the environment had to be identified safely.

### Symptom

Docker was unavailable during inspection, but PostgreSQL was reachable at
`localhost:5432`.

### Investigation and root cause

Docker Compose exposes PostgreSQL on port 5432, but Docker's unavailability
meant the reachable server could not be identified conclusively as the Compose
container. This was an environment diagnosis, not a project failure.

### Solution and validation

The actual configured PostgreSQL connection was inspected and reached using
read-only checks. Database verification and migration work proceeded against
that reachable local instance without assuming Docker ownership.

### Engineering Lesson / Interview Talking Point

“I verified the real connection instead of inferring infrastructure state from
the compose file. A configured port describes an intended path; connectivity
checks establish what is actually available.”

## PS-010 — Phase 3.4 route-test import-path setup

### Problem

The new meeting-route test initially could not import `shared` when run directly.

### Why it happened

Tests execute from the repository root, while `shared` is rooted under
`backend`. Existing meeting repository/service tests already establish that
`backend` must be placed on Python's import path.

### How we diagnosed it

The focused `unittest` run failed before test execution with
`ModuleNotFoundError: No module named 'shared'`. Comparing the new test with the
existing meeting tests showed the missing `BACKEND_ROOT` path insertion.

### Solution

The route test adds `BACKEND_ROOT` to `sys.path` before importing shared modules,
matching the established project test convention.

### Why that solution was chosen

It scopes import setup to the test harness and leaves application import
boundaries unchanged.

### What I learned / interview explanation

“A test runner's working directory is part of the test environment. I aligned
the new test with the repository's existing backend-package setup instead of
changing application imports to accommodate one test command.”

## PS-011 — Route adapter validation without PostgreSQL

### Problem / architectural decision

Phase 3.4 needed to prove HTTP routing, dependency composition, DTO
serialization, and error propagation without duplicating database tests or
requiring a running PostgreSQL instance.

### How we diagnosed the appropriate boundary

The route handlers only delegate to `MeetingService`; repository and service
layers already have their own mock-based tests. FastAPI supports replacing a
dependency for an individual test application.

### Solution

Production resolves `get_meeting_service`, which resolves `get_db_session` and
constructs repositories/service. Route tests override `get_meeting_service` to
inject an `AsyncMock`/`MagicMock` service, then use `TestClient` to make real
HTTP requests to the application.

### Why that solution was chosen

It isolates the HTTP adapter: tests verify the router is mounted, POST returns
201 and serializes `MeetingPublic`, GET forwards the ID, and existing exception
handlers emit standardized 404/422 responses. It does not falsely claim to
validate PostgreSQL behavior; the opt-in integration test remains the real
database check.

### What I learned / interview explanation

“Dependency overrides let me test the route contract at the service boundary.
I can exercise FastAPI validation, response models, and centralized errors with
no database, while retaining separate repository/service and integration tests
for lower layers.”

## PS-012 — Password-hash backend compatibility

### Context and resolution

During authentication work, the bcrypt backend presented a compatibility issue
in the development environment. The password helper uses Passlib's
`pbkdf2_sha256` scheme for new hashes. Passwords remain one-way hashed; this did
not introduce encryption or plaintext storage.

### Engineering lesson / interview talking point

“I choose a password-hashing scheme that works with the actual runtime and
verify behavior in tests. The implementation stores a password hash, never the
password, and isolates the scheme behind helper functions.”

## PS-013 — Malformed stored password hashes fail as authentication

### Context and resolution

`verify_password()` catches Passlib `UnknownHashError` and `ValueError` and
returns `False`. The login service then uses the same generic invalid-email-or-
password response used for a wrong password or unknown email.

### Engineering lesson / interview talking point

“A corrupt or unsupported stored hash is an authentication failure, not a
reason to expose a verifier exception as a server error. The public response
does not reveal which credential check failed.”

## PS-014 — Narrow handling of duplicate-email races

### Context and resolution

Signup and email update handle `IntegrityError` as a conflict only when the
named `uq_users_email` constraint caused it. Other integrity failures propagate
to the normal safe error path rather than being mislabeled as duplicate email.

### Engineering lesson / interview talking point

“Translate a database constraint failure only when its identity matches the
domain case. Catching every integrity error as a conflict would hide unrelated
schema or persistence failures.”

## PS-015 — Service-specific internal-principal key distribution

### Context and correction

The Gateway-to-Meeting boundary requires the Gateway to sign internal
principals and Meeting Service to verify them. Docker Compose was corrected so
the Gateway receives `INTERNAL_PRINCIPAL_PRIVATE_KEY`, Meeting receives only
`INTERNAL_PRINCIPAL_PUBLIC_KEY`, and Meeting no longer receives the shared
`.env` file. Meeting's service port is internal to the Compose network.

### Engineering lesson / interview talking point

“Signing and verification have different trust requirements. Restrict the
private key to the signer and distribute only the public key to verifiers.”

## PS-016 — Refresh-session concurrency and database evidence

### Design

Refresh uses opaque random tokens with SHA-256 hashes at rest. A PostgreSQL
`SELECT ... FOR UPDATE` locks the matching session while the service validates,
revokes, inserts a replacement, and commits. This serializes concurrent use of
one token under PostgreSQL; session state is not global to the user.

### Verification and limitation

Opt-in PostgreSQL tests were added for persistence, rotation/replay, logout,
independent sessions, concurrent refresh, and rollback. During security testing,
the configured database was still at `0001_meetings_transcripts` and lacked the
Phase 4 user/session schema. The opt-in tests were therefore skipped; no
migration was run. Unit tests exercise service-level token behavior, but
concurrency and rotation rollback do not yet have executed PostgreSQL evidence.

### Engineering lesson / interview talking point

“A row-lock statement is a concurrency design, not integration proof. Keep
database tests opt-in for normal development, and state clearly when the live
schema is too old to run them.”

## PS-017 — Wrapped PostgreSQL Summary uniqueness error

### Context and resolution

The Phase 5 PostgreSQL integration check confirmed that PostgreSQL rejects a
duplicate `(meeting_id, version)` Summary. However, the asyncpg/SQLAlchemy
wrapped integrity exception did not expose the constraint name at the location
that `SummaryService` originally inspected. As a result, the service did not
translate the duplicate into its expected `ConflictError`.

`SummaryService` now inspects the wrapped exception causes and diagnostics for
`uq_summaries_meeting_version` before mapping the failure. Other integrity
errors continue to propagate to normal safe error handling. The PostgreSQL
integration test now verifies both the actual unique constraint and the
service-level conflict mapping.

### Engineering lesson / interview talking point

“Database adapters may wrap constraint errors differently. Inspect the
driver's wrapped exception chain and translate only the known domain
constraint; PostgreSQL integration tests verify behavior that mocked errors
cannot.”

## PS-018 — Duplicate operations in directly constructed AI results

### Context and problem

The Phase 6 AI orchestration request contract deduplicates requested
operations while preserving order. During the final adversarial review, the
aggregate `ProcessingResult` contract was found to accept a directly
constructed result whose requested operations and matching operation outcomes
contained duplicates. That allowed an aggregate state the request contract
could never produce through normal orchestration.

### Solution and validation

`ProcessingResult` now rejects duplicate requested operations as part of its
model validation. A regression test constructs a duplicated aggregate and
asserts validation fails. The AI suite passed **91 tests**; the full backend
suite passed with **350 run and 8 skipped**. PostgreSQL integration tests were
skipped because `RUN_POSTGRES_INTEGRATION` was not enabled; no database-backed
claim is made for this fix.

### Engineering lesson / interview talking point

“An aggregate contract should enforce its invariants itself, even if normal
request construction already guarantees them. Validate uniqueness at both the
request and result boundaries.”

## PS-019 — Redis unavailable during live Celery validation

### Context and observed limitation

Phase 9 implemented a Redis-backed Celery broker boundary and a live worker
integration test. Redis was not available in the local development
environment, so the opt-in real-broker test could not be run. Configuration,
message validation, mocked publisher behavior, and worker boundary tests do
not prove live distributed execution.

### Resolution and validation status

The live integration test remains opt-in under
`RUN_REDIS_CELERY_INTEGRATION=1` and requires an already reachable
Redis-compatible broker. Phase 9 documentation records broker execution as
implemented but not live-validated. Docker/Compose remains deferred and was
not changed to supply Redis.

### Engineering lesson / interview talking point

“A configured broker and a passing mocked task test are not evidence that a
real worker can exchange messages through Redis. Keep the real-broker test
available and distinguish implementation from live validation.”

## PS-020 — Queue envelope and trusted worker identity boundary

### Context and decision

Celery messages cross a broker boundary and must remain data-only. The worker
needs an authenticated owner identity to reconstruct the existing Phase 8
execution context, but a queue field such as `user_id` would be producer input
and cannot be treated as authority.

### Solution

The queue accepts a strict primitive envelope containing only job, meeting,
transcript, and operation identifiers. Trusted context, credentials, ORM
state, and AI results are excluded. The producer places a separate signed
authorization alongside that envelope; the worker verifies it and exact
bindings before creating a trusted context. Unsupported free-form context is
rejected rather than silently transported.

### Engineering lesson / interview talking point

“Queue serialization is a trust boundary. Transport the minimum explicit
schema, then reconstruct authority only from a verified credential bound to
that schema.”

## PS-021 — Dedicated RS256 background-job authorization

### Context and decision

Neither the external access JWT nor the Gateway-to-Meeting internal principal
has the intended purpose and binding for a distributed background job. The
worker needs a short-lived assertion that binds the authenticated producer to
one exact job envelope.

### Solution and limitation

Phase 9 uses a dedicated RS256 key pair and authorization purpose, issuer,
audience, lifetime, subject, `jti`, and exact job/meeting/transcript/operation
claims. The worker checks signature and claims before context creation. These
keys are separate from external access-token and internal-principal keys.
`jti` is metadata, not a durable one-time-consumption ledger; persistent job
state limits duplicate execution, but no separate durable replay ledger or
exactly-once guarantee is claimed.

### Engineering lesson / interview talking point

“Use credentials whose audience and purpose match the trust boundary. A
valid user access token is not automatically a valid worker authorization.”

## PS-022 — Durable job lifecycle and PostgreSQL lease fencing

### Context and solution

Celery delivery state alone cannot serve as durable application job state.
Phase 9.4 added the `processing_jobs` PostgreSQL record and migration
`0006_processing_jobs`. The producer registers before publishing; the worker
uses row-locked claims, persisted attempts/retry timing, leases, sanitized
failure state, and terminal results. Fresh lease tokens fence a worker whose
lease expired and was reclaimed. This remains at-least-once execution, not
exactly-once processing.

### Validation

Migration `0006_processing_jobs` is applied at Alembic head. The opt-in
PostgreSQL integration passed **2/2 with no skips**, including concurrent
claims, expired-lease reclamation, persisted attempts and lease replacement,
stale completion/failure rejection, and final persisted state. The lifecycle
suite passed **11/11**. Live Redis execution was not validated because Redis
was unavailable.

### Engineering lesson / interview talking point

“Persist business lifecycle in the application database, use row locks and
lease tokens to coordinate workers, and describe retry delivery as
at-least-once unless every downstream effect is idempotent.”

## PS-023 — PostgreSQL integration fixture omitted required echo setting

### Symptom and root cause

The Phase 9.4 PostgreSQL integration fixture called `init_database()` without
its required keyword-only `echo` argument. The production API and its other
callers already required this setting; the test setup was mismatched.

### Solution and validation

The fixture now passes `settings.database_echo`, consistent with shared
settings and the lifecycle connection setup. No production database behavior
changed. The PostgreSQL integration passed with `RUN_POSTGRES_INTEGRATION=1`
and no skip, and its expanded lease-reclamation/fencing scenario also passed.

### Engineering lesson / interview talking point

“When a fixture violates an existing API contract, align the fixture with the
project setting source instead of weakening production validation to satisfy
the test.”

## PS-024 — Finite AI response contracts do not prove token fit

### Context and decision

The Ollama generation boundary needs finite response limits, but character
counts and item counts are not tokenizer measurements. Ollama 0.40.12 exposes a
non-generation chat-template render path, while the installed model's effective
context and tokenizer parity against its `b11901` runtime remain unverified.

### Solution and limitation

Summary, task, decision, follow-up, insight, and cross-meeting answer schemas now
bound response items and variable-length fields. These caps make validation and
response shape finite; they are not a token reserve. The provider continues to
block before HTTP until complete request tokenization, runtime context, and
per-agent generation limits are verified. No model generation or paid fallback
was added.

### Validation

Mock-only contract-boundary tests reject oversized text and collections. A local
`_debug_render_only` render remains an operator-run check; exact tokenizer parity
and live generation remain unverified.

## PS-025 — Durable jobs must resolve immutable transcript revisions

### Context and decision

The existing `transcripts` table allowed one mutable row per meeting, while a
processing job already records a stable `transcript_id`. Replacing transcript
segments in place could therefore change the input observed by a delayed or
retried job.

### Solution and limitation

Migration `0008_transcript_revisions` retains existing transcript UUIDs as
revision 1, adds a per-meeting revision number and uniqueness constraint, and
allows later edits to append a row under a meeting lock. Worker transcript
resolution now reads the exact revision ID in the signed job. Downgrade refuses
to discard data when any meeting has multiple revisions. This is the persistence
foundation only: idempotent meeting submission, job/outbox creation in one
transaction, and the signed outbox relay remain unimplemented.

### Validation

Mock-only schema, repository, service, AI integration, and trusted-worker tests
pass. A dedicated disposable PostgreSQL migration test covers backfill,
uniqueness, downgrade protection, downgrade, and re-upgrade, but was skipped
because its explicit opt-in was not enabled; live migration behavior remains
unverified.

## PS-026 — Atomic submissions require durable idempotency and an outbox

### Context and decision

Meeting, transcript, and processing-job writes previously used separate service
operations, while publishing before commit could expose a job whose input later
rolled back. The worker already accepts a strict signed envelope and the job
lifecycle is already persisted in `processing_jobs`.

### Solution and limitation

`POST /api/v1/meetings/submit` now derives owner identity from Gateway's
verified principal, checks organization membership, and commits the meeting,
immutable transcript revision, lifecycle row, idempotency record, and pending
outbox event in one transaction. Transaction-scoped advisory locks serialize
same-owner/operation/key attempts; the composite unique index protects the
invariant. The outbox payload is the existing strict envelope, while owner
identity is kept separately for the AI-side signing publisher. No queue call
occurs in the transaction. One-event publication and token-conditional
acknowledgment are described in PS-027. One-shot composition is recorded in
PS-028; polling, scheduling, and retry policy remain pending.

The request rejects transcript text above the existing 100,000-character
sanitization policy instead of silently truncating it. The receipt returns
stable meeting/transcript IDs and initial queued status without exposing signed
authorization or internal job records.

### Validation

Mock-only route/client and request-contract tests cover authentication
forwarding, owner-field rejection, key forwarding, payload hashing, and schema
constraints. An opt-in test against an empty database whose name ends in
`_disposable_test` exercises atomicity, owner isolation, replay/conflict,
rollback, revision immutability, and concurrent duplicates. Its live execution
was not verified in this environment.

## PS-027 — Outbox publication is at-least-once

### Context and decision

The durable outbox needs a broker publication boundary that cannot mark an
event published before Celery accepts its message. The worker already verifies
an AI-signed strict job envelope and uses the job ID for lifecycle idempotency.

### Solution and limitation

The one-event relay publishes outside database transactions, then marks the row
published in a separate transaction only when the same pending event still has
the caller's live lease token. A stale acknowledgment changes no row. The AI
Celery publisher preserves the existing envelope signature, task name, and job
task ID, and propagates the stable outbox UUID in a Celery header. Broker
publication followed by acknowledgment failure can cause redelivery; this is
at-least-once behavior, not exactly-once delivery. Broker failure leaves the
pending lease to expire for later reclaim. No poller, scheduler, or retry
policy is included in this slice.

### Validation

Mock-only tests cover publication/signature identity, failure ordering, stale
lease acknowledgment, database acknowledgment failure, and caller-owned
transactions. The opt-in disposable PostgreSQL test now covers persisted
acknowledgment and stale-token rejection; live execution remains unverified in
this environment.

## PS-028 — Compose one claim per explicit outbox invocation

### Context and decision

The relay accepts a committed event claim, but callers need a safe composition
that creates that claim without holding a transaction open during broker I/O.

### Solution and limitation

`OneShotOutboxRuntime.run_once()` opens the existing Meeting Service session,
claims at most one eligible event in a caller-owned transaction, commits, and
closes the claim session before calling the existing relay. The publisher is
injected through the existing relay boundary, so Meeting Service does not
receive AI signing credentials or new broker configuration. No work returns a
typed `no_work` result. Relay/publish errors propagate after the claim commit;
the durable lease remains pending and can be reclaimed after expiry. Delivery
remains at-least-once. This is an explicit one-shot callable, not a poller,
scheduler, retry policy, or deployed worker entry point.

### Validation

Mock-only tests cover no-work behavior, commit/session-close ordering, lease
forwarding, single-event bounds, and failure propagation. An opt-in disposable
PostgreSQL test verifies the committed lease is visible to the relay and that
one invocation claims only one event; that new case has not been run live in
the current environment.

## PS-029 — Keep outbox authorization separate from user and job identity

### Context and decision

Meeting Service must ask AI Service to sign and publish an outbox event without
receiving the AI job-signing private key or borrowing a Gateway user principal.

### Solution and threat assumptions

The AI-owned `/internal/jobs/outbox-events` endpoint verifies a dedicated,
short-lived RS256 service principal with issuer/subject `meeting-service` and
audience `ai-service:outbox-publication`. Meeting Service holds only its
dedicated assertion private key; AI Service holds its matching verification
public key and separately retains `BACKGROUND_JOB_SIGNING_PRIVATE_KEY`. The
endpoint accepts a strict existing job envelope, validates event type and
event/job identity, then delegates signing and Celery publication to the
existing `CeleryJobSubmissionPort`. Publication errors are sanitized and
propagate through the Meeting Service adapter so the outbox relay does not
acknowledge them. Duplicate requests preserve event UUID and job/task UUID;
the assertion itself is not a one-use replay token.

This trusts Meeting Service to request publication for persisted outbox data
and assumes internal service traffic uses the deployment's protected network
and TLS. Provision a dedicated RSA-2048+ pair through the deployment secret
manager, private in Meeting Service and public in AI Service. Never reuse the
Gateway principal or worker job-authorization keys. Since only one verifier
key is configured, rotate during a dispatch pause by coordinated deployment;
overlapping rotation needs a later `kid`/key-ring design. Compose maps secret
environment variables but does not generate or provision key material.

### Validation

Mocked boundary tests cover authentication, schema and identity rejection,
AI-owned signing, Celery task/header identity, broker failure, duplicate
publication, and request-ID forwarding. Live service-to-service and broker
connectivity are not implied by these tests.

## PS-031 — Persist mapped AI outputs with terminal job state

### Context and decision

The worker already stored the typed aggregate result JSON and terminal lifecycle
state in `processing_jobs`, but successful mapped operation outputs were not
inserted into the existing Summary, Task, Decision, Follow-up, or Meeting Insight
tables. Their owner-scoped Meeting Service APIs therefore could not return the
worker-generated records.

### Solution and failure behavior

The Worker Service runtime now injects the Meeting Service-owned
`persist_processing_result` function into `PostgresJobLifecycle`. On completed
or partial jobs, `ProcessingJobService.complete()` calls it after verifying the
current running lease while still inside the transaction that writes terminal
status and result JSON. It validates meeting/transcript/operation identities
against the registered job and validates each successful output against the
existing shared domain schemas. Successful operations write to the existing
domain tables; failed operations write no domain rows. Summary version numbers
are allocated after locking the meeting row, preserving the existing unique
meeting/version contract. Task assignees and due dates remain only what the
existing mapped contract supplies; no names, IDs, or dates are fabricated.

If persistence or the lifecycle update fails, the database transaction rolls
back both domain rows and terminal result/status. The running job's lease can
then expire for existing lifecycle recovery. Once committed, duplicate delivery
sees terminal state and does not repeat persistence. No migration or public API
contract change was needed; existing authenticated domain endpoints expose the
persisted records.

### Validation and limitations

Mock-backed tests cover all five mapped operation types, identity mismatch,
partial-operation omission, same-transaction lifecycle callback, callback
failure, terminal duplicate no-op, and worker runtime wiring. They do not prove
PostgreSQL transaction behavior or deployed Worker/Meeting connectivity. Exact
Ollama token-budget accounting remains fail-closed, so this work does not claim
that live model generation can currently produce these outputs.

## PS-030 — Invoke outbox dispatch from a Meeting Service command

### Context and decision

The one-shot runtime was callable in tests but had no operational invocation
boundary. Dispatching at API startup would couple request-serving availability
to AI publication, while putting Meeting Service credentials in Worker Service
would cross the established service ownership boundary.

### Solution and operational contract

`app.outbox_dispatch_once` is a Meeting Service-owned command. Invoke it in the
running Meeting Service container with
`docker compose exec meeting-service python -m app.outbox_dispatch_once`. It
initializes Meeting Service database resources, invokes the existing runtime
once, then closes resources on success, no-work, startup/runtime failure, and
shutdown failure paths. Runtime/publish errors remain errors; the command only
prints their type and directs operators to service logs, avoiding exception
text that could contain credentials. API lifespan remains database-only, and
Worker Service task discovery is unchanged. The command uses the existing
`PROCESSING_JOB_LEASE_SECONDS` as `locked_until`; this avoids an ungrounded new
lease setting but means recovery after a publish failure waits for that lease
to expire. No poller, scheduler, or retry policy is included.

### Validation and deployment requirements

Mock-only tests cover one invocation, no-work, failure cleanup, invalid
configuration, sanitized CLI errors, API-startup isolation, and absence from
Worker Service registration. They do not establish live PostgreSQL, AI Service,
service-authentication, or broker connectivity. The Meeting Service container
must have its database URL, AI service URL, and dedicated
`OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY`; the AI Service must have its matching
verification public key and its own background-job signing key. Execute the
command only after those deployment secrets/configuration and the AI/Celery
dependencies have been provisioned.

## PS-032 — Enforce service-principal expiry at the verifier

### Problem and decision

The Meeting Service publication client issued 60-second RS256 assertions, but
the shared verifier relied on `python-jose` defaults that validate `exp` and
`iat` only when present. The verifier now requires both claims and rejects
non-finite, non-positive, or greater-than-60-second lifetimes. Existing
signature, issuer, audience, subject, and service-type checks remain enforced.

### Validation and limitation

The focused outbox publication, Celery publisher, and relay command passed all
32 tests, including missing-claim, 61-second rejection, and valid 60-second
boundary cases. This is mock/unit validation; it does not establish live
Meeting Service → AI Service → broker → Worker connectivity. Key provisioning
and deployed integration verification remain pending.

## PS-033 — Keep Ollama generation blocked without exact request accounting

### Problem and decision

The configured Ollama model can render the application's chat request in
debug-only mode, but that render is not a token count. The installed artifact's
tokenizer parity with the Ollama runtime is unproven, the observed runtime
context is only a point-in-time user-reported snapshot, and no verified maximum
output limit, per-agent output reserve, or safety margin is configured. The
production gate therefore remains fail-closed. No approximate counter or live
generation path was added.

The budget tests now assert that unknown runtime limits, absent exact request
counting, and unconfigured per-agent reserves/margins cannot produce a fit.
They also verify that the mock counter receives the complete typed request,
including instructions and structured-output schema. This proves request
plumbing and gate behavior only; it does not prove rendered-prompt counting or
tokenizer parity.

### Validation and limitation

The synchronous debug-render parser and output-contract tests passed 10 tests.
The focused async Ollama provider/budget module stalled while initializing its
first `IsolatedAsyncioTestCase` and was interrupted without a test summary; its
results remain unverified in this managed environment. No local Ollama probe or
generation request was made during this increment. Unblocking generation still
requires artifact-matched tokenizer evidence for the complete rendered request,
verified effective runtime context, and justified finite per-agent output
reserves and safety margins.

## PS-034 — Fence expired processing-job leases at every write boundary

### Problem and decision

Job claims could be reclaimed after `lease_expires_at`, but completion and
failure checked only the running status and lease token. Until a replacement
claim changed that token, a worker could still write after its lease expired.
The lifecycle now requires a matching, live lease for completion and failure;
pre-claim target rejection applies the same rule to running jobs. The expiry
instant itself is treated as expired. Completion accepts an optional explicit
`now` value, matching the existing failure-time test convention, so boundary
tests remain deterministic. The result persister is called only after the live
lease check.

### Validation and limitation

The focused lifecycle, result-persistence unit, and trusted-worker suites passed
**24 tests** outside the managed sandbox. They use in-memory repositories or
mocks and do not establish PostgreSQL row-lock behavior. The managed run stalled
before the test body while Python 3.12 initialized its Windows asyncio loop in
`socket.socketpair()`; the outside-sandbox run completed normally. No database,
broker, worker process, or model was contacted for this change.

## PS-035 — Reconcile the Phase 10 roadmap checkpoint with existing code

### Problem and investigation

The roadmap still labeled Phase 10 “NOT STARTED” and retained a Phase 7
immediate objective, even though Search Service already contains deterministic
transcript indexing, Qdrant persistence, authenticated owner-filtered
retrieval, and cross-meeting evidence/answer orchestration. Repository and test
inspection also found that indexing is manual and synchronous, the Worker
embedding task is a stub, the configured embedding adapter is OpenAI by
default, prior transcript-revision points have no automatic cleanup, and the
local Ollama generation gate remains closed.

### Resolution and remaining work

The roadmap now records Phase 10 and the existing Search Service as in progress
and distinguishes implemented code from missing durable indexing, local
embedding-model selection, revision/delete reconciliation, and live service
verification. Qdrant operations remain derived data and are not described as
transactional with PostgreSQL. No model was selected, no provider or production
code was changed, and no service or database was contacted.

### Validation

The deterministic vector-contract suite passed 10/10. The opt-in live Qdrant
module was run with its flag disabled and skipped 2/2 tests. A broader mock
suite started with the vector-contract tests passing, then stalled in the
embedding-provider module before a unittest summary; that combined run was
interrupted and is not counted as passing. No live embeddings, Qdrant,
PostgreSQL, broker, or model inference were exercised in this checkpoint.

## PS-036 — Verify a local embedding artifact before adapter implementation

### Problem and decision

Search configuration defaults to OpenAI `text-embedding-3-small` at 1536
dimensions, while local-model-first requires a local provider. The only models
installed before this task were chat/code models, so they were not assumed to
be embedding-compatible. After preflight showed 236 GB free on the model-store
volume and the existing Ollama 0.40.12 service was reachable, the explicitly
approved `qwen3-embedding:0.6b` model was downloaded without changing existing
models.

The local API reports full model manifest digest
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`;
the GGUF model layer is
`sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`
and is 639150592 bytes. The model metadata identifies Qwen3, Q8_0, 32768
metadata context, 1024 embedding length, and embedding capability. `/api/embed`
was verified on the installed 0.40.12 runtime using only deterministic
non-sensitive strings. Single and batch requests returned finite 1024-value
vectors; repeating the same input returned an exactly equal vector. Empty
input produced HTTP 200 with an empty vector list, and an unavailable model
returned HTTP 404. Adapter validation must reject empty inputs and validate
vector count, model identity, dimensions, and finite values.

### Remaining limits

The smoke request's `/api/ps` observation showed an effective context of 4096,
loaded size 1237875425 bytes, and zero reported VRAM. This is a point-in-time
runtime observation, not durable context configuration or total host memory.
Observed initial/warm single-input latencies were approximately 4.03s/310ms;
the two-input batch took approximately 181ms. These are not performance
guarantees. No transcript, Qdrant collection, application adapter, or
retrieval-quality evaluation was involved. The existing 1536-dimensional
collection is incompatible with this model's 1024-dimensional vectors; use a
new collection generation and preserve owner/source provenance through
rebuild/cutover. `bge-m3:latest` remains an unevaluated fallback candidate.

This evidence supports proceeding with a separately authorized Search adapter
implementation, but does not establish production indexing or deployed
retrieval. No source settings or provider code changed. The pre-existing
Ollama service was left running; this task did not start or stop it. Phase 10
remains in progress.

### Validation

Read-only checks: Ollama version/list, model show metadata, local manifest and
blob sizes, model-store free space, and `/api/ps`. Controlled local embedding
checks: single input, two-item batch, empty input, unavailable model, dimension
and finite-value checks, repeatability, and latency. No project tests were run
because no application code changed. No external embedding provider, Qdrant,
database, chat generation, or meeting data was used.

## PS-037 — Add the verified local Ollama embedding provider

### Problem and decision

Search needed a local embedding implementation compatible with the verified
Qwen3 Embedding 0.6B artifact. The OpenAI adapter remains available for
explicit legacy configuration, but provider selection now defaults to local
Ollama without an automatic fallback. The new adapter uses the pinned
`httpx==0.28.1` dependency and `/api/embed`, sends the exact configured model
and 1024 dimensions, and sets `truncate=false`. It validates response model
identity, embedding count, dimensions, numeric finite values, and rejects
malformed responses using sanitized typed errors. Search settings reject an
unsupported Ollama model/dimension pair, invalid endpoint origins, and
non-finite/non-positive timeouts. Compose passes the host-reachable Ollama URL
to Search explicitly.

The configured artifact identity is manifest digest
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`
and model-layer digest
`sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`.
The adapter tests use mocked HTTP responses; they do not call Ollama. The
separate approved local smoke evidence in PS-036 establishes basic runtime
`/api/embed` compatibility only. No Qdrant collection or indexed data was
changed, and the Search adapter has not indexed production transcripts.

### Validation and remaining work

The mocked embedding-provider/OpenAI regression module passed 17 tests. Search
vector contracts passed 10 tests. Semantic-search, indexing-flow,
transcript-indexing-pipeline, and transcript-indexing-service regressions
passed 46 tests. Compose security/configuration tests passed 3 tests. These
tests do not verify Qdrant persistence, the deployment network path from
Search to Ollama, retrieval quality, or collection compatibility. The existing
1536-dimensional Qdrant collection remains untouched; a versioned rebuild and
controlled cutover are still required. Phase 10 remains in progress.

## PS-038 — Isolate Qwen vectors in a versioned Qdrant collection

### Problem and decision

The legacy `meeting_chunks` collection is 1536-dimensional, while the
verified local `qwen3-embedding:0.6b` artifact emits 1024-dimensional vectors.
Search now defaults to `meeting_chunks_qwen3_v1`, fixed to 1024 dimensions and
Cosine distance. Qwen settings require a versioned collection-name marker and
the known full manifest digest
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`;
the legacy collection name is rejected before Qdrant access. The pinned Qdrant
client's collection schema has no arbitrary metadata field, so Qwen point
payloads carry configured provider/model/dimension identity and the manifest
digest, which Search validates on retrieval. Ollama's embed response only
reports the model tag and does not attest the manifest digest; the configured
digest is provenance metadata, not live artifact attestation.

Collection initialization remains Search-owned and non-destructive: it creates
only a missing configured collection, checks existing vector size/distance,
and re-reads a concurrently created collection before accepting it. A mismatch
fails; it is never recreated. Indexing and retrieval use the same configured
collection. The legacy collection is not copied, migrated, deleted, or cut
over. Rollback requires restoring a compatible prior provider/model/dimension
and explicitly selecting `meeting_chunks`; no alias or in-place rollback is
provided.

### Validation and limitations

Mocked repository/configuration tests cover versioned defaults, compatible
reuse, incompatible 1536-vector rejection, create races, connection failure,
idempotent initialization, digest metadata, digest mismatch, configured index
and query collection selection, owner isolation, and dimension rejection. The
Search/Qdrant regression run passed 60 tests with 4 guarded live-Qdrant tests
skipped. Provider/OpenAI/Compose tests passed 20. `git diff --check` passed.
The new opt-in live Qwen collection module was not run, so server behavior for
this collection remains unverified. No live collection was created or modified,
and no transcript was reindexed. Ollama smoke evidence is from the separately
approved prior task; this task made no Ollama request. Phase 10 remains in
progress.

## PS-039 — Keep stale transcript vectors out of public retrieval

### Problem and decision

Qdrant may retain points for an older immutable transcript revision after a
new revision is stored, or points after a source row is deleted. The vector
payload and owner filter alone cannot establish that the source is still
current. Added a bounded Meeting Service batch check used by Gateway semantic
search and cross-meeting evidence: for each distinct meeting/transcript pair,
the repository returns it only if the signed owner owns the meeting and the
transcript has the maximum persisted `revision_number`. Missing meeting or
transcript rows therefore fail closed. Duplicate chunks from one source are
deduplicated for validation, while all valid chunks remain in response order.

This source check is deliberately separate from Qdrant and does not delete
vectors. The transcript indexing trigger is still synchronous/manual; the
current outbox and Worker envelope support AI-processing jobs only. No safe
automatic indexing event/job is claimed in this checkpoint. Deletion has no
Meeting Service API/event; database-cascaded deletion is hidden at retrieval,
but physical Qdrant cleanup and bounded reconciliation remain unimplemented.

### Validation and limitations

Focused mock/unit tests passed: 77 tests, 0 failures. Coverage includes the
owner/latest-revision query shape, Meeting Service principal forwarding,
duplicate reference deduplication, stale result removal in public and
cross-meeting paths, and missing-source behavior. This does not verify the SQL
against live PostgreSQL or the deployed Gateway-to-Meeting-to-Search path.
No Qdrant, PostgreSQL, Redis/Celery, Worker, or Ollama service was contacted.

## PS-040 — Persist transcript-index job identity without reusing AI semantics

### Design and implementation

The existing outbox row has a foreign key to `processing_jobs`, and its
publisher, signed envelope, and Worker task accept AI-processing operations
only. Reusing that row as an indexing event would blur two job contracts and
make an indexing payload pass through AI-specific validation. The initial
safe slice therefore adds a separate `transcript_index_jobs` lifecycle table
with a strict source/generation envelope contract. Job UUIDs are deterministic
for owner, meeting, immutable transcript revision, and embedding generation;
the unique source/generation constraint is the database idempotency boundary.
The generation binds the verified Qwen model digest, 1024 dimensions, and
versioned Qdrant collection. No transcript text or client-supplied owner is
placed in the envelope.

Meeting submission, standalone transcript creation, and replacement revision
creation register the pending row in the same database transaction as their
source writes. A newer revision marks prior rows superseded and clears old
leases. PostgreSQL remains authoritative, and the existing Gateway latest-
revision retrieval gate remains active. Migration `0012_transcript_index_jobs`
adds the new table without altering existing AI jobs or Qdrant collections.

### Validation and remaining boundary

The focused deterministic command ran 127 tests with 0 failures, including
strict contract rejection, deterministic job identity, conflict-safe
repository registration, ownership mismatch rejection, Meeting Service
registration, existing indexing/retrieval regressions, and the disposable-DB
safety helper tests. The opt-in PostgreSQL atomic submission test was extended
to assert source-transaction registration, rollback counts, and supersession,
but was not run. No migration was applied. These rows are not yet
outbox-published and no Worker claims or runs them. The next slice must add a
typed indexing event and purpose-bound signed Worker-to-Search path without
reusing the AI job envelope; deletion and physical Qdrant reconciliation
remain separate work.

## PS-041 — Publish and execute revision-bound transcript-index jobs

### Design and implementation

Phase 10.4 extends the shared outbox with a typed transcript-index reference
without changing the AI-processing envelope. Meeting Service registers the
index job and stable event atomically with transcript writes. The existing
Meeting-owned dispatcher selects the matching AI publication route; AI Service
validates the event and owns both the purpose-specific RS256 authorization
signature and Celery publication. The signed envelope binds event, job,
meeting, immutable transcript revision, schema version, generation, owner
subject, and Meeting Service subject.

Worker verifies that authorization, claims the durable job against the
persisted event and current transcript revision, closes the claim transaction,
loads the source through Meeting Service's owner-authorized service, and calls
the authenticated Search indexing route. Search verifies the indexing-specific
authorization and supported Qwen model/dimension/collection identity before
using its existing embedding and Qdrant indexing pipeline. The route also
requires the configured Ollama provider and exact verified model digest; this
prevents an explicitly configured legacy OpenAI provider from handling a
Qwen-authorized indexing job. Indexing jobs have
separate persisted leases, fencing, three-attempt bounded retry/backoff, and
superseded-revision checks. No database transaction is held over the embedding
or Qdrant network operation. Stable IDs and deterministic Qdrant point IDs
support safe duplicate delivery; delivery remains at-least-once.

### Validation and remaining operations

The final focused mock-only command ran 96 tests successfully across index-job
registration, typed outbox migration metadata, signing and authorization,
Worker runtime construction, lifecycle/retry behavior, Search indexing and
chunking, the in-memory index-to-search flow, Qdrant repository behavior, the
existing AI publication boundary, Compose key distribution, route rejection
of wrong provider/digest/collection settings, and a composed Worker-to-Search
request through an in-memory Qdrant client. That composed test exposed a
contract defect: strict Pydantic UUID fields rejected canonical UUID strings
after FastAPI parsed the Worker's JSON request. The envelope now accepts UUID
objects or canonical UUID strings while retaining strict extra-field,
generation, and type validation; malformed UUIDs remain rejected. The Search,
pipeline, in-memory flow, and repository tests were run with the existing
`.venv` outside the managed sandbox after its asyncio event-loop startup
stalled; all selected tests then completed. Tests used mocks or an in-memory
Qdrant client. The disposable PostgreSQL test source was extended but not
executed. Migrations 0012/0013 were not applied; no PostgreSQL, broker, Worker,
deployed Search HTTP, embedding provider, or live Qdrant operation was
performed. Index-job operator requeue and deletion/reconciliation remain
undefined. Phase 10 stays in progress pending migration and live path
verification.

## PS-042 — Tombstone deleted meetings before vector cleanup

### Problem

There is no Meeting DELETE route or application use case. Meeting and
transcript foreign keys cascade hard deletes, which would remove the persisted
index-job/outbox references needed to coordinate derived Qdrant data. A direct
Qdrant delete is not an authorization or lifecycle boundary.

### Resolution in this increment

Added an owner-checked internal `MeetingService.delete_meeting()` use case
that records a nullable `meetings.deleted_at` tombstone and fences queued or
running transcript-index jobs in the same transaction. Public Meeting,
transcript, analytics, cross-meeting, and current-source reference queries now
exclude tombstoned meetings, so stale vectors cannot pass the Gateway's
current-source validation. Search Qdrant deletion methods require owner and
meeting identity, with exact transcript identity for revision-level deletion.
No public endpoint was added.

### Remaining work and verification

Migration `0014_meeting_tombstone` (file
`0014_meeting_soft_delete_tombstone.py`) was not applied in that checkpoint. Durable cleanup
registration and separate retry/lease state are now covered in PS-043, but
cleanup events are held until their signed Worker/Search execution route exists.
A tombstone prevents retrieval but leaves vectors stored. Focused tests use
mocks/fake Qdrant only; PostgreSQL, Qdrant and broker behavior remain
unverified. Direct SQL point deletion is unsupported.

## PS-043 — Register vector cleanup durably before removing points

### Problem

Meeting tombstones and current-source validation protected retrieval, but a
stale Qdrant projection could remain indefinitely. Hard delete is unsafe
because Meeting/transcript cascades remove source and index-job references.

### Resolution in this increment

Added `TranscriptIndexCleanupJobRecord` and a strict content-free cleanup
envelope with stable owner/source-derived job and event IDs. Meeting deletion
registers a meeting-scoped cleanup job plus typed outbox event in the same
transaction as tombstoning and index-job fencing. Transcript revision
supersession registers exact revision cleanup with the new revision's indexing
registration. Cleanup has its own retry, lease, and live-token-fenced
completion/failure state. At that checkpoint, the generic publisher held
cleanup events pending. The Search indexing route rechecks the signed source
before embedding and before Qdrant mutation; the cleanup-execution increment
below closes the post-upsert race with an exact scoped delete.

Migration `0015_transcript_cleanup_jobs` (file
`0015_transcript_index_cleanup_jobs.py`) follows 0014 and extends the
typed outbox constraint. Downgrade deletes cleanup events and job rows. Static
and mock tests cover identity/scope, persisted-owner resolution, registration,
retry/lease behavior, signed source rechecks, and rollback; guarded PostgreSQL
cases were added but not run. No Qdrant deletion, database migration, broker,
or Worker execution occurred in that increment.

## PS-044 — Execute transcript cleanup through a dedicated signed path

### Resolution

The existing Meeting-owned outbox dispatcher now includes the typed cleanup
event and routes it to a dedicated AI Service publication endpoint. Before
publication, Meeting resolves the cleanup job and owner from persisted Meeting,
Transcript, cleanup-job, and outbox rows and verifies the current lease and
source scope. AI validates the strict cleanup envelope, signs a short-lived
cleanup-specific authorization with its own private key, and publishes
`mannerai.cleanup_transcript_index_job` using the stable cleanup job ID and
event ID header. Worker verifies the signature, claims the separate cleanup
lease, and calls Search; it never connects to Qdrant. Search verifies the
cleanup-purpose authorization and pinned Qwen collection/model identity, then
deletes only exact owner+meeting or owner+meeting+transcript scopes. A timeout
or invalid receipt after possible deletion is retried within the bounded
cleanup attempt policy. Stable IDs and idempotent exact-filter deletion support
at-least-once delivery; exactly-once execution is not claimed.

Search indexing now performs an additional source eligibility check after its
Qdrant upsert and deletes the exact transcript scope if it became stale during
the write. Cleanup events remain in the existing dispatcher path; no separate
scheduler was added. The one-shot dispatcher remains available.

### Validation and remaining operations

Mock-only tests cover the typed publication boundary, stable duplicate task
identity, purpose-bound authorization, worker signature/lease path, Search
meeting/revision deletion scopes, owner derivation, retry after ambiguous
timeout, and stale-index compensation. Guarded PostgreSQL/Qdrant tests were not
run. Migration 0015 remains unapplied; no live Qdrant deletion, broker
publication, Worker execution, or deployed service request was performed.
Cleanup retries are bounded; reconciliation and an audited operator requeue
procedure remain required.

The opt-in PostgreSQL integration module now also exercises cleanup dispatch
gating, durable lease assignment, active-lease exclusion, expiry/reclaim, and
stale-token fencing against the persisted cleanup job. The opt-in Qdrant
integration module now inserts deterministic points into its unique temporary
collection and verifies exact revision deletion, meeting deletion, and
preservation of another owner's and meeting's points. These integration cases
were added but not run; no migration or live Qdrant operation was performed.

## PS-045 — Reconcile durable transcript indexing and cleanup work

### Resolution

Added a Meeting Service-owned one-shot reconciliation repository/service and
`python -m app.reconcile_transcript_work_once`. It selects current-source
indexing jobs and authorized cleanup jobs in bounded pages with PostgreSQL
`FOR UPDATE SKIP LOCKED`, repairs a missing deterministic typed outbox event,
or returns a due/expired job's previously published event to `pending`. The
existing dispatcher remains responsible for authenticated AI publication;
the reconciler does not contact AI, Celery, Search, or Qdrant. It does not
reactivate `failed`/`superseded` jobs. Published messages that have never been
claimed are only reissued when the operator supplies an explicit
`--published-before` cutoff. Qdrant point existence is not scanned.

Migration `0016_transcript_work_indexes` (file
`0016_transcript_work_reconciliation_indexes.py`) follows 0015 and adds
partial indexes for pending due work and running lease expiry. Model metadata
matches the migration. Migration 0013 downgrade is explicitly data-losing: it
deletes transcript-index outbox rows to restore the older AI-only outbox
constraint. Migrations 0012-0016 were not applied.

### Validation and remaining operations

Mock-only repository/service and migration tests cover bounded queries,
`SKIP LOCKED` SQL, source/terminal filters, stable event repair, due retries,
expired leases, explicit stale-publication cutoff, session/transaction closure,
and attempt exhaustion. An opt-in PostgreSQL test covers reconciliation of
due index work and expired cleanup work plus a two-session lock check. An
opt-in Qdrant test covers repeated exact-scope cleanup and owner isolation.
Neither live integration suite was run. Terminal requeue still requires an
authenticated, audited operator mechanism; direct SQL requeue is unsupported.
Reconciliation cannot detect missing Qdrant points when PostgreSQL already
records indexing as completed. Phase 10 remains in progress.

## PS-046 — Fail-closed Phase 10 live integration target identity

### Resolution

Centralized test-only PostgreSQL and Qdrant target identity checks. PostgreSQL
integration tests now require an explicit dedicated URL, an explicit valid
`DATABASE_URL` for comparison, and separately supplied expected host, port,
and database identity. Qdrant integration tests require explicit integration
and application URLs plus an expected host/port identity; the generated
temporary collection must differ from the configured application collection.
The legacy `RUN_POSTGRES_INTEGRATION` tests now use the explicit test URL
instead of opening a connection through shared application settings.

The transcript-revision migration test accepts only empty Alembic bookkeeping
after downgrade and before repeat execution. Setup cleanup failures are
reported alongside the original failure without displaying the URL. Migration
downgrades remain intentionally destructive and are limited to operator-
verified disposable resources.

### Validation and status

Pure target-validation tests and guard-only tests were added. Guarded live
PostgreSQL and Qdrant suites were not run, no services were contacted, and no
migration was applied. Endpoint identity approval and actual live verification
remain pending; Phase 10 remains in progress. Operational variables and
commands are documented in `docs/operations/phase10-live-integration-safety.md`.

## PS-047 — Keep Phase 10 migration revision IDs within Alembic's version width

### Problem and resolution

The first isolated PostgreSQL integration run failed because Alembic revision
`0013_typed_transcript_index_outbox` exceeded PostgreSQL's default
`alembic_version.version_num VARCHAR(32)`. Static inspection found that all
forward migration IDs 0013–0016 exceeded the same width. They now use
`0013_transcript_index_outbox`, `0014_meeting_tombstone`,
`0015_transcript_cleanup_jobs`, and `0016_transcript_work_indexes`; filenames,
operations, order, and downgrade behavior remain unchanged. Static tests check
all migration ID lengths and the chain, and Alembic reports one head at 0016.

The Qwen3 live test helper had collection setup mixed with assertions that
referenced variables local to the cleanup test. The assertions now execute in
the cleanup test after its points are inserted. Two unrelated fixtures in the
atomic PostgreSQL suite were also corrected to use strict JSON UUID parsing
and to isolate outbox claim candidates; the processing-persistence integration
module now uses the existing Meeting Service import-isolation helper.

### Validation and compatibility

Live disposable PostgreSQL suites passed: atomic/outbox 15/15,
transcript-revision migration 3/3, and processing-result persistence 8/8.
The transcript migration downgrade/re-upgrade succeeded, and each suite
returned its database to empty Alembic bookkeeping. Live Qdrant suites passed
3/3 for Qwen collection behavior and 2/2 for standard repository behavior;
all generated collections were removed. The vectors were deterministic
fixtures; no Ollama embedding call was made.

No repository evidence confirms the original 0013–0016 IDs were recorded in a
persistent environment. Revision IDs are persisted migration state, so verify
deployed `alembic_version` values before promotion. Any database that recorded
the old IDs needs a separately reviewed compatibility plan. Broker/Celery,
Worker, deployed Search/Gateway, and end-to-end execution remain unverified.
Phase 10 remains in progress.

## PS-048 — Require an approved Redis target for opt-in Celery integration

### Problem and resolution

The opt-in Redis/Celery integration test connected directly to the application's
`CELERY_BROKER_URL`; the opt-in flag alone could therefore direct a destructive
test-key delete and synthetic task publication to a shared broker. The harness
now requires a distinct `REDIS_CELERY_INTEGRATION_URL`, compares its parsed
host/port/database to operator-supplied expected identity values, and parses
the application broker URL for comparison. Missing, malformed, mismatched, or
same-target configuration fails before creating a Redis client or launching a
worker. Credentials are not included in validation messages. This is an
operator identity allowlist, not cryptographic server attestation.

### Validation and status

Deterministic endpoint-guard tests cover accepted identity, missing values,
malformed application URL, mismatched endpoint, same-target rejection,
non-Redis schemes, and invalid port/database fields. The live Redis/Celery test
was not run; no broker or worker was contacted. Required environment variables
and the separately authorized command are documented in
`docs/operations/deferred-live-verification.md`.

## PS-049 — Keep transcript import atomic and processing progress truthful

### Problem and resolution

Phase 14 called for transcript upload and processing progress, but the prior
page created a meeting and wrote its transcript in separate requests. That
could leave a meeting without a transcript and did not register the existing
durable work atomically. The page now parses bounded UTF-8 TXT, WebVTT, SRT, or
JSON files locally, preserves manual JSON editing, and submits one authenticated
`POST /meetings/submit` with an idempotency key. The original file bytes are
not sent or persisted. Existing backend submission code remains responsible
for authorization and atomic AI/index work registration.

The processing-status endpoint now returns AI status plus the persisted index
job for the latest immutable transcript revision. Meeting Details shows both
statuses and polls only while either is pending/running. No progress percentage
or inferred pipeline stage is exposed. No database schema change was needed.

### Validation and status

Focused frontend checks passed 26 tests; the complete frontend suite passed 56
tests across 10 files, typecheck passed, and production build passed. Backend
detail service tests were attempted but stalled at the first `asyncio.run`
while Python 3.12 Windows Proactor initialized `socket.socketpair()`; a
faulthandler dump showed the main thread blocked in
`socket.py:_fallback_socketpair` / `ProactorEventLoop._make_self_pipe`, before
application assertions. No database or service was contacted. The backend
status mapping therefore remains unverified by execution in this environment;
the test and source changes are present for a normal local PowerShell rerun.
Frontend page/API tests use mocked API boundaries; they do not constitute a
full frontend-to-Gateway-to-Meeting Service upload test, so end-to-end upload
is not claimed as verified.

## PS-050 — Verify Phase 14 status scoping and HTTP request contract offline

### Findings and corrections

The processing-status service filtered the latest AI job by owner and meeting,
but did not require the job's `transcript_id` to match the latest persisted
transcript. After a revision replacement, a previous revision's AI status
could therefore appear current. The service now hides that AI job unless its
transcript ID matches the latest revision. Index status lookup is separately
filtered by authenticated owner, meeting, current transcript ID, and the
configured Qwen embedding generation. The API's prior AI-only response remains
compatible because new indexing fields are optional and default to null.

The index repository was missing its import of the generation constant; the
new query test exposed and fixed that runtime `NameError`. The final deterministic
query/service/submission suite passes 12 tests. Its fake transaction test
checks ordering and identity links for the current transcript revision,
indexing job, AI processing job/outbox row, idempotency receipt, and transaction
exit; it does not prove PostgreSQL commit/rollback semantics.

An offline frontend HTTP-contract test now runs the real file parser, Upload
page, meeting API and API client against a stubbed `fetch`. It verifies the
Gateway URL, bearer and idempotency headers, no client owner field, and the
normalized atomic JSON body. This does not run Gateway or Meeting Service.

### Validation and remaining gap

The final frontend suite passed 58 tests across 11 files; `npm run typecheck`
and `npm run build` passed. `backend.tests.test_transcript_index_job_foundation`
passed 12 tests in 1.254 seconds. A focused Meeting Detail test and a Gateway
TestClient submission test both stalled before assertions. Faulthandler showed
Python 3.12's Windows Proactor blocking in
`socket.py:_fallback_socketpair` while starting the event loop; TestClient's
AnyIO portal hit the same path. This is an execution-environment/socketpair
blocker, not an observed application assertion failure. No live database or
service was contacted.

The three originally requested Meeting Detail, Meeting Service, and transcript
route modules were not all individually rerun or completed together after the
stall was reproduced. Re-run them in an unrestricted local PowerShell session.
Gateway-to-Meeting Service and PostgreSQL atomicity remain unverified; use the
existing guarded disposable-database integration test only when its approved
target is available.

## PS-051 — Establish the premium frontend design baseline

### Findings and resolution

The Phase 14 frontend was audited before any redesign. React routes, page/API
contracts, auth shell, CSS, responsive rules, and existing tests are inventoried
in `docs/frontend/design-audit.md`. The current UI is a light, card-based blue
dashboard with page-local UI patterns and a small set of root CSS variables; it
has no theme switch, reusable component system, icon set, or implemented
Settings/cross-meeting route. The first-run transcript form asks for a raw
organization UUID even though the authenticated personal-organization route
already exists. That became the first implementation milestone and is recorded
as completed in PS-052 below.

The local Vite server started successfully and was stopped. Browser automation
reported no browser access in this chat, so no screenshots or rendered desktop
or mobile inspection are claimed. Responsive and accessibility observations
are based on source, not a visual or assistive-technology audit. No application
behavior was changed and no frontend tests were run during this audit.

### Checkpoint

Phase 14 remains in progress. PS-052 records completion of the organization-
aware submission flow and persistent Add transcript navigation. Continue with
shared semantic design tokens and shell components after this functional
milestone.

## PS-052 — Load personal workspace for transcript submission

### Problem and implementation

The authenticated Upload page required users to manually enter an organization
UUID. The existing Gateway route `GET /api/v1/organizations/personal` returns
the verified user's personal organization (`id`, `name`, `role: "owner"`, and
`created_at`); Gateway derives identity from the authenticated principal. The
frontend now calls that route through the existing authenticated API client,
validates the response shape, displays the workspace name without its ID, and
blocks submission until a valid workspace is loaded. Retrieval failures,
expired sessions, missing responses, and retry are handled in the page.

The current atomic `POST /api/v1/meetings/submit` contract is unchanged. The
form supplies `organization_id` from the retrieved personal workspace as
required by that contract; it never supplies an owner ID. Transcript formats,
validation, explicit timezone entry, and payload-scoped idempotency keys remain
unchanged. A protected-shell “Add transcript” navigation action is available
on all workspace pages, with wrapping navigation styles for narrow layouts.

### Validation and boundary

The frontend suite passed 64 tests across 11 files. New coverage verifies the
personal-organization client route, workspace loading/success/error/retry and
missing-response behavior, the authenticated organization lookup followed by
the unchanged atomic JSON submission through stubbed `fetch`, ID non-display,
owner-field absence, idempotency behavior, and protected navigation. Existing
manual JSON and local file-import tests continue to pass. `npm run typecheck`
and `npm run build` passed. No backend behavior changed, so no backend tests
were run for this milestone. The HTTP-contract test uses a stubbed Gateway
response; it does not verify deployed Gateway connectivity or PostgreSQL
transaction behavior. Phase 14 remains in progress.

## PS-053 — Establish shared frontend design foundation and dashboard command center

### Design and implementation

Design Milestone 2 establishes the Meeting Intelligence Studio visual identity:
warm paper canvas (`#F3F2ED`), off-white surface (`#FFFEFA`), deep blue-green
ink (`#17292F`), and restrained cobalt primary actions (`#3156B9`). Semantic
status/focus colors, typography roles, a 4px spacing scale, surface radii, and
subtle elevation are CSS tokens in `frontend/src/styles.css`. Typography uses
local platform fonts; no external font request or UI dependency was added.

Reusable UI foundations now include Button, PageHeader, Panel, StatusBadge,
Icon, and StatePanel. The protected shell has a distinct wordmark, active route
states, a skip link, visible focus, responsive navigation, and a single
Add transcript action. The dashboard is a real command-center view using
existing analytics, recent-meeting, and upcoming-follow-up API data. It links
to source meeting records and preserves explicit loading, error/retry, and
empty states; it does not manufacture counts or activity.

### Validation and limits

Focused dashboard and auth/shell tests passed 10 tests. Full frontend
validation passed 64 tests across 11 files; `npm run typecheck` and
`npm run build` passed. `git diff --check` passed with line-ending warnings
only. The tests use mocked APIs, and the production build does not establish
visual correctness. Computer-use reported local browser access unavailable,
so there are no desktop/tablet/mobile screenshots or rendered visual claims.
Responsive behavior is supported by CSS rules, not viewport screenshot tests.
Formal contrast and assistive-technology audits remain outstanding. Phase 14
is still in progress; remaining pages need migration to the shared primitives.

## PS-054 — Redesign Meeting Library and Meeting Workspace

### Implementation

Meeting Library now presents the actual paginated API total, meeting titles,
available scheduled/created date, meeting state, and AI processing state in a
responsive card list. Title search and processing-state selection are local to
the fetched page and the UI says so; no unsupported server-side search contract
was assumed. Page requests use an active-request guard so a superseded page
response cannot replace the current result. Meeting-to-details navigation
stores the list page and local filters; the back link restores that context.

Meeting Details now opens on the AI summary and organizes summary, tasks,
decisions, transcript, insights, and follow-up drafts in section tabs. Meeting
metadata and persisted AI/indexing states stay visible above the tabs. The tabs
use roving focus and ArrowLeft/ArrowRight/Home/End behavior. Transcript
segments preserve returned text and present available speaker/timestamps in a
bounded scrolling region. Existing task fields are shown only when present;
assignee IDs are never displayed as user names. Follow-up suggestions are
explicitly drafts for owner review; no send behavior was added.

### Validation and remaining visual work

Focused Meeting Library and Meeting Details tests passed 20 tests, covering
page-scoped filtering, status, count, retry/empty states, stale response
fencing, restored page navigation, summary-first presentation, status polling,
tab keyboard behavior, exact transcript text, and safe follow-up rendering.
The full frontend suite passed 69 tests across 11 files; typecheck, production
build, and `git diff --check` passed. Tests use mocked APIs. Browser access was unavailable, so no rendered screenshots or
desktop/tablet/mobile visual verification are claimed. Formal contrast and
assistive-technology review remain pending. Phase 14 remains in progress.

## PS-055 — Build supported intelligence workspaces without crossing the model gate

### Contract decision and implementation

Gateway Search results contain transcript/chunk identity, raw similarity,
text, segment metadata and times, but no meeting title or date. Search now
makes provenance and current source navigation prominent while keeping IDs
in an explicit disclosure. Adding title/date enrichment would require a
separate owner-scoped batch contract; none was added in this milestone.

Cross-meeting structured/evidence retrieval exists at the authenticated
Gateway boundary. The protected Intelligence page uses only its evidence
response and links records to their meetings. It does not call the answer
route because Phase 7.1 generation remains fail-closed pending tokenizer and
runtime budget verification. The UI identifies this limitation.

Analytics additionally consumes the existing recurring-blocker and
speaker-participation routes. It displays persisted evidence/counts and keeps
the documented limitations visible: no completion-event history and no
speaker identity matching across meetings.

### Validation and boundary

Focused Search/Analytics/Intelligence/protected-navigation tests passed 16
tests across 4 files. The full frontend suite passed 75 tests across 13 files.
Tests use mocked APIs and cover loading/empty/error, source links, contract
data and protected navigation. `npm run typecheck`, `npm run build`, and
`git diff --check` all passed. No live service, database, broker, or model
operation was performed. Browser access was unavailable, so screenshots and
rendered responsive review remain pending. Phase 14 remains in progress.

## PS-056 — Complete account settings and strengthen auth/accessibility states

### Implementation

The existing authenticated `PATCH /users/me` route only accepts the email
field, and `GET /organizations/personal` supplies the owner's workspace.
Settings now integrates those contracts, updates AuthContext after successful
email changes, hides organization IDs, and shows workspace lookup errors
without blocking profile settings. Preferences and remote-session management
are presented as unavailable; only current-session logout is exposed.

Login and Signup gained accessible show/hide password buttons using the same
submitted value, field-associated validation descriptions, and form busy
state. A targeted contrast calculation found the old `muted-soft` color at
3.80:1 on white, so it was changed to `#5b6d73` (5.36:1 on white and 4.83:1 on
the canvas). This samples shared text tokens; it does not constitute a full
accessibility audit.

### Validation boundary

Focused tests cover the existing profile update contract, Settings profile and
workspace states, password visibility, and protected shell navigation. The
focused protected-route command passed 3 tests. `npm test -- --run
--reporter=dot` passed 82 tests across 15 files; `npm run typecheck`,
`npm run build`, and `git diff --check` passed. Browser access was unavailable,
and no rendered responsive screenshots or assistive-technology testing are
claimed. No backend, database, live service, or model behavior changed.

## PS-057 — Participant identity and follow-up recipient policy (execution Phase 3)

### Problem

AI task assignee names were dropped, and model-supplied follow-up addresses
were written straight into `followups.recipients`, where nothing showed that
the owner had never confirmed them. A follow-up with a name-only recipient
failed its whole operation. The task API accepted any user UUID as
`assignee_id` (only the foreign key constrained it), and the follow-up API let
a draft be marked `sent` although nothing sends email. While verifying against
PostgreSQL, `PATCH /meetings/{id}/tasks/{task_id}` also failed with
`MissingGreenlet`: `updated_at` uses a SQL `onupdate` expression, SQLAlchemy
expires it after the UPDATE, and serializing the task then attempted implicit
synchronous IO. Mocked repositories had hidden this.

### Decision and implementation

The adopted rule is the explicit owner-confirmed option already allowed by
roadmap Phase 7.3. No automatic name→user or name→address resolution exists.

* Migration `0017_participant_identity_policy` adds
  `tasks.suggested_assignee_name`, `followups.suggested_recipients` and
  `followups.recipients_confirmed_at`. It is additive and does not rewrite
  existing rows.
* AI mapping keeps `assignee_name` as `suggested_assignee_name` and model
  recipients as `suggested_recipients`; confirmed `recipients` stay empty.
  Name-only recipients now survive as suggestions (partial success). Result
  persistence ignores any AI `assignee_id` and moves any addresses in an AI
  result into the suggestions.
* `AssigneeEligibility` allows an owner-chosen assignee only with a current
  membership in the meeting's organization. Unknown, non-member and
  cross-organization users get the same generic `422`. `TaskService` rejects
  every assignment when no checker is configured.
* `FollowUpService` stamps `recipients_confirmed_at` when the owner supplies
  recipients and rejects any status other than `draft`.
* The Gateway client no longer forwards the AI-only fields on create (they
  would fail the Meeting Service `extra="forbid"` contracts).
* `TaskRepository.update` refreshes `updated_at` inside the async session.
* The meeting workspace shows suggested and confirmed recipients separately
  and labels AI assignee names as unverified.

### Validation and boundary

`backend/tests/test_participant_identity_policy.py` (24 tests) covers schema
injection, mapping, persistence, eligibility for each role, unknown,
non-member and cross-owner callers, fail-closed behavior, unchanged rows on
rejection, recipient confirmation and revocation, rejected delivery states,
route wiring, the Gateway payload and migration DDL. Eight existing tests were
updated to the new policy. Full backend discovery on Linux: 1037 tests passed,
37 skipped. Frontend: 84 tests across 15 files, typecheck and build passed.

On a disposable PostgreSQL 16 database (`*_disposable_test`, created and
deleted in the sandbox for this check only): `alembic upgrade head` from empty
through 0017, downgrade to 0016 and re-upgrade; a follow-up inserted at 0016
kept its recipients with `recipients_confirmed_at` NULL after upgrade; the
200-character check rejected a longer name. The new guarded
`test_participant_identity_postgres_integration` passed and reproduced, then
confirmed the fix for, the task `PATCH` failure. Existing guarded suites
`test_processing_result_persistence_integration` (8),
`test_organization_migration_integration` (5),
`test_phase5_postgres_integration` (1) and
`test_analytics_postgres_integration` (1) passed against fresh disposable
databases. `alembic check` reports one existing difference not related to this
change: the model has no `ix_job_outbox_events_transcript_index_job_id` index
that migrations create. No persistent or deployed database was touched, and no
rendered screenshots are claimed.

Other models using `TimestampMixin.updated_at` may have the same
expire-after-update pattern in their update paths; only the task path was
reproduced and fixed here.

## PS-058 — Close the offline regression checkpoint and preserve the local workflow guide

### Evidence

The owner ran the complete backend unittest discovery in a normal local
Windows PowerShell terminal using the repository `.venv`: 1,039 tests
discovered, 1,001 passed, 38 skipped, zero failures, in 204.342 seconds. The
previous managed-runner stall during Python 3.12 Windows Proactor
`socket.socketpair()` initialization did not reproduce locally. This is
owner-provided terminal evidence, not a test run performed in this checkpoint.

The owner also reported 85 frontend tests passed across 15 files, plus
successful TypeScript typecheck and production build. The combined passing
backend and frontend count is 1,086. No durations were supplied for those
frontend commands.

### Skip classification

Static inspection of the guarded test classes accounts for all 38 skips:

* 30 PostgreSQL integration tests across `test_analytics_postgres_integration.py`,
  `test_atomic_meeting_submission_integration.py`,
  `test_auth_postgres_integration.py`, `test_database.py`,
  `test_organization_migration_integration.py`,
  `test_participant_identity_postgres_integration.py`,
  `test_phase5_postgres_integration.py`,
  `test_phase9_4_postgres_integration.py`,
  `test_processing_result_persistence_integration.py`, and
  `test_transcript_revision_migration_integration.py`. Their explicit opt-ins
  and disposable PostgreSQL target requirements were not enabled for the
  reported offline run.
* One Redis/Celery integration test in `test_phase9_3_redis_celery.py`, which
  requires its explicit integration opt-in and operator-approved target.
* Six Qdrant integration tests across `test_qdrant_integration.py` and
  `test_qdrant_qwen3_collection_integration.py`, which require the explicit
  Qdrant test-target opt-ins. The Qwen collection module also has a separate
  Ollama round-trip opt-in for its real embedding case.
* One real GGUF/reference-tokenizer parity test in
  `test_ai_token_parity_counter.py`, which requires
  `MANNERAI_LLAMA_TOKENIZER_PARITY_DIR` to point to the reference artifacts.

These tests are skipped because their required external target or local
reference artifacts are not authorized/configured for the offline run; they
are not passing evidence. PostgreSQL migration/locking, Redis/Celery delivery,
Qdrant persistence, real embedding round-trip, and local Ollama tokenizer
parity remain separate verification items.

### Preserved operator guide

Restored `docs/operations/manual-local-workflow.md` from the verified
Task 02B rehearsal copy after SHA-256 verification. The restored bytes match
the source (`3394ae984fcd948c0e49f834e6f7627eb3887db4219c203d5124e56b39b82441`).
Review against current scripts confirmed the guide distinguishes the Worker
HTTP API from the separate Celery consumer and outbox dispatcher, identifies
the local Compose stores as persistent, and warns that `AI Queued` is not
proof of broker acceptance or consumption. It does not authorize live model
generation.

## PS-059 — Isolate owner-provided Ollama token-parity evidence and prepare a synthetic generation check

### Evidence and policy

The owner-provided Ollama 0.40.21 calibration artifact was verified at 2,297
bytes with SHA-256
`248f2659b093127c8348d8eb13e658a2b7d3c2c1217a36414c1c5a2b5f7b6ef5`. Its
identity names `llama3.2:3b`, manifest digest
`a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72`, and
tokenizer fingerprint
`sha256:80fdaa56f068d7a6021e6aadb06479e53979ce0d5edc0c2a1b7cebfb4d528ed0`.
All 16 recorded synthetic request shapes matched the reported Ollama
`prompt_eval_count`. The production evidence loader and identity matcher
accepted the artifact. A byte-identical copy is stored at
`docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.21.json`.
It is deliberately separate from `.mannerai/ollama-token-parity.json`, the
configured normal gate path; the gate remains fail-closed.

For owner-reported large 160-segment requests, input tokens plus current output
reserve and 256-token margin are: summary 8,161; tasks 8,757; decisions 8,769;
follow-ups 9,907; insights 8,877. At 8,192 tokens only summary fits. 10,240 is
the smallest proposed probe context fitting all five profiles, with 333 tokens
of headroom for follow-ups. This calculation does not establish effective
runtime context, output quality, sufficient output ceilings, memory safety,
or an approved context setting. The reported startup memory observation is
point-in-time evidence only.

### Prepared verification and limits

`backend/scripts/ollama_real_generation_verify.py` is an opt-in local operator
harness using the production Ollama provider, agents, structured schemas,
token counter, budget assessment, and cross-meeting citation service with
fixed synthetic fixtures. It requires an explicit generation flag, loopback
endpoint, candidate checksum and separate non-existing report path. Its
report captures safe token/timing/context metadata and synthetic outputs; it
does not persist rendered prompts or transcript content. It does not call
application services, databases, brokers, Qdrant, or Gmail, and does not
process queued meetings. Ollama may keep the model loaded after the run until
its configured idle timeout. The harness does not force output truncation;
existing provider tests cover rejection of `done_reason=length`.

The live harness has not been run. Offline validation:
`backend.tests.test_ollama_real_generation_verify` — 8 passed; `git diff
--check` passed. These tests validate the harness guards and synthetic
assertions, not runtime behavior. Phase 7.1 remains partial and the ordinary
generation gate remains closed pending owner-run runtime context and
schema-valid generation evidence plus review of its synthetic report.

## PS-060 — Keep tokenizer evidence bound to the exact Ollama runtime

The owner reports the installed Ollama runtime changed from 0.40.21 to
0.40.24. The 0.40.21 calibration remains preserved as historical evidence;
it must not be used to authorize generation on 0.40.24. The identity gate is
unchanged and strict. Runtime rejection diagnostics now identify which safe
identity fields differ and which calibration sample indices fail, without
logging prompts, output text, credentials, or raw HTTP data. The same field
names are included in the opt-in synthetic harness's mismatch result.

For local acceptance, Ollama's [official FAQ](https://github.com/ollama/ollama/blob/main/docs/faq.mdx)
says the Windows app downloads updates automatically and the tray app can be
used to apply a ready update. The [Ollama 0.40.24 tagged Windows/macOS app
source](https://github.com/ollama/ollama/blob/v0.40.24/app/cmd/app/app.go)
checks its persisted `AutoUpdateEnabled` setting before applying a pending
update at startup; the [official settings UI
source](https://github.com/ollama/ollama/blob/main/app/ui/app/src/components/Settings.tsx)
exposes **Auto-download updates**. For acceptance, turn that setting off in
Ollama Settings before the window, then verify the running version and model
identity again immediately before calibration. It is an update-download
preference, not a cryptographic runtime lock, and the installer/manual update
path remains available.

For eventual container deployment, use an explicit Ollama release tag during
initial testing, then pin the selected platform's immutable OCI image digest
in deployment configuration and review upgrades deliberately. A version tag
alone is less durable than a digest. The [official Docker Hub listing](https://hub.docker.com/r/ollama/ollama/tags)
publishes separate platform digests for the official `ollama/ollama:0.40.24`
tag; no digest is selected here because the deployment architecture and
platform have not been approved. Windows desktop auto-update settings do not
govern a container.

At the time this entry was written, the 0.40.24 change was owner-reported and
recalibration was pending. See PS-061 for the accepted calibration evidence.
No setting, installed runtime, or model was changed.

## PS-061 — Accept Ollama 0.40.24 calibration without activating the application gate

The owner-provided candidate at
`%LOCALAPPDATA%\Temp\mannerai-token-parity-ollama-0.40.24.json` was verified
at 2,297 bytes with SHA-256
`afd91a9831e5207dc716c0656cf0919780d95dbb04fc07b656ee87b80e221b5d`. The
production evidence loader and harness identity/schema checks accepted all 16
samples: 16 exact matches, zero mismatches, exit code 0. Identity is Ollama
0.40.24, `llama3.2:3b`, digest
`a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72`,
tokenizer fingerprint
`sha256:80fdaa56f068d7a6021e6aadb06479e53979ce0d5edc0c2a1b7cebfb4d528ed0`,
and architecture context 131,072. The durable current artifact is
`docs/engineering/evidence/ollama-token-parity-llama3.2-3b-ollama-0.40.24.json`.
The 0.40.21 artifact remains byte-identical historical evidence with its
original SHA-256.

The opt-in synthetic generation harness now accepts only the reviewed
0.40.24 candidate/checksum. It still verifies runtime identity before
generation and rejects every differing field; the prior version evidence is
not accepted as the current candidate. The normal application evidence path,
AI configuration, and context policy were not changed. No real-generation
harness run was performed here. Effective runtime context and schema-valid
generation remain to be verified at the owner execution checkpoint; Phase 7.1
remains partial and generation remains fail-closed.

## PS-062 — Capture real-generation probe usage and isolate context candidates

The first owner-run synthetic verification with the accepted 0.40.24 evidence
passed runtime identity preflight but reported
`runtime_counts_unavailable_or_exceeded_at_8192`. Source inspection found the
harness created its `httpx.AsyncClient` without registering the response hook
that captures `/api/chat` runtime counts and the corresponding rendered-count
observation. The old combined condition therefore could not distinguish
missing instrumentation from a real counter overage. It did not establish a
context overflow, prompt-cache effect, or runtime allocation mismatch.

The harness now installs the response hook on the same client used by the
production provider. Debug render-only replies feed the rendered-token count
channel and are excluded from runtime usage; generation replies retain only
token counts, timings, completion reason, and missing-field names. Context
probes first consult the exact production budget assessment: an over-budget
candidate is recorded as `expected_budget_rejection` and is not sent. Each
candidate and both 160-segment summary/follow-up shapes are evaluated
independently unless the failure indicates a shared safety-integrity problem.
Reports retain completed probes when a later check fails and remain marked
unsuccessful. Strict model/runtime identity checks and the production
fail-closed budget gate are unchanged.

Offline validation: `backend.tests.test_ollama_real_generation_verify` — 16
passed; `backend.tests.test_ai_token_parity_counter` and
`backend.tests.test_ai_ollama_provider` — 29 tests, 28 passed and 1 optional
reference-tokenizer test skipped. These are deterministic/unit and mock
checks; no Ollama request or generation was made. The updated synthetic
verification harness has not yet been run by the owner. Phase 7.1 remains
partial and the ordinary application gate remains fail-closed.

## PS-063 — Diagnose decision-agent structured-output failures safely

The owner's 0.40.24 synthetic report confirms the decision operation returned
HTTP 200 with prompt/completion counts and `done_reason=stop`, after runtime
identity, parity, and all five context-generation probes succeeded. The report
does not retain the returned JSON, so the exact rejected field/value cannot be
identified from that evidence. Source inspection found no confirmed mismatch:
`DecisionAgent.execute` uses the common structured-output boundary, supplies
`DecisionAgentOutput.model_json_schema()` through Ollama's `format` field, and
strictly validates the returned JSON. The separate legacy
`backend/ai-service/prompts/decision.txt` is not referenced by this agent and
is not evidence of the request used in the failed run. No prompt or schema was
changed.

Pydantic validation failures now carry only schema-whitelisted field paths and
validator error codes internally; rejected values, raw validation messages,
model text, and transcript content are excluded. The synthetic verification
harness includes those safe diagnostics in its failure report and has an
`--only-agent decisions` mode that performs runtime identity preflight and one
decision-agent operation at the selected context without rerunning context
candidate probes or the other agents. The normal strict validation, identity
checks, and budget gate are unchanged.

Offline regression validation: 93 tests run, 92 passed and 1 optional
reference-tokenizer test skipped; `git diff --check` and Python compilation
passed. No Ollama call or generation was made. Since neither the decision
prompt nor schema/request shape changed, the accepted calibration artifacts
remain applicable and unchanged. The exact malformed-field diagnosis and
decision output validity remain pending the targeted owner-run verification;
Phase 7.1 remains in progress and fail-closed.

## Task 05 — Closed for synthetic verification only (2026-12-19)

The [original reports](evidence/task05/) and [SHA-256 manifest](evidence/task05/SHA256SUMS)
preserve all eight available generation runs. The offline archive test loads
the reviewed parity artifact, checks report hashes and runtime identity, and
revalidates the selected outputs together against the existing schemas,
meeting canaries and cross-meeting citations. No failed status was changed.

| File suffix | Original result | Evidence |
| --- | --- | --- |
| 142341 | Failed | Summary and tasks passed offline review. Decisions failed schema validation after HTTP 200. Rejected field unknown. |
| 144742-454 | Failed | RuntimeError before any recorded generation usage. Cause unknown. |
| 145804-534 | Passed | Decisions passed separately. |
| 150247-028 | Failed | Follow-ups and cross-meeting answer passed review. Insights returned an empty list. |
| 150717-433 | Failed | Empty Insights list, missing vendor approval uncertainty. |
| 54cbd702… | Failed | Supported observation rejected by the earlier category check. It passes offline with the revised canary. |
| final-0059fbee… | Failed | Legal approval was labelled opportunity, outside the accepted categories. |
| fresh-c4f41118… | Passed | Insights only. The observation explicitly identifies the unanswered legal approval question about the vendor contract. |

The fresh report is 6,457 bytes, SHA-256
`336c2bd72777721f7f109a009d77063b9681bdc178814058c796c752b0ef1de2`.
One HTTP 200 generation, 651 rendered and evaluated prompt tokens, 244
completion tokens, 225 context observations all at 10,240, five schema-valid
items, normal stop, no errors. Agent time was 33.381 s, total 35.234 s.
The fresh PowerShell session was an execution detail. No controlled comparison
isolated shell state or established a common cause for the failures.

Each accepted operation had schema-valid output, `done_reason=stop`, and equal
counted and runtime prompt tokens. The cross-meeting answer cited the expected
decision and insight from distinct meetings. The first and third reports failed
overall due to later operations, which were verified separately. This is a
consolidation of synthetic checks, not a successful single full-workflow run.

The 0.40.24 runtime, model digest and tokenizer fingerprint matched the reviewed
identity. The 160-segment budget profiles require 8,161 summary, 8,757 task,
8,769 decision, 9,907 follow-up and 8,877 insight tokens including reserves
and the 256-token margin. 10,240 is the smallest tested context fitting all
five. The harness recorded five successful generation probes and one expected
8192 rejection. The configured output ceiling is 4096, with per-agent reserves
of 1536, 2048, 2048, 3072, 2048 and 2048 for summary, tasks, decisions,
follow-ups, insights and cross-meeting answers respectively. These are bounded
policy values, not proof that every valid maximum-size output will fit.

Application defaults still select 8192 and the default evidence location is
`.mannerai/ollama-token-parity.json`. Local integration requires an approved
10240 context and explicit path to the reviewed 0.40.24 evidence in both AI and
worker settings, plus confirmation of the runtime and available memory. Retain
identity checks, per-request exact accounting and fail-closed behavior. Full
application integration and sustained resource behavior remain unverified.

### Application acceptance still required

- Exercise cold and warm worker jobs with distinct synthetic meeting IDs and
  repeat equivalent inputs. Keep every outcome, including empty results,
  malformed decisions and category changes. Verify idempotent persistence
  separately on redelivery. Do not retry until a pass hides the failure rate.
- Review claims against source text. The passing output repeated the vendor
  issue and titled a request “Release notes not sent” without evidence of
  non-delivery. Check for duplicates, invented status, deadlines, recipients
  and owners, and ensure later answers suppress resolved questions.
- This run did not exercise the optional second Insights call. Trace usage,
  latency, budget and schema independently for both calls when triggered.
  Check missed and falsely matched evidence windows. Confirm fail-closed
  handling without partial writes, duplicate results or email delivery.
- Earlier summary and decision polls also saw other context sizes. Record
  model identity, effective context, exact counts, truncation, timeouts and
  peak memory under service load. The earlier 160-segment matrix predates
  the revised Insights request (small prompt changed from 597 to 651).
  Treat it as historical sizing. Account for the actual request each time.


## Task 10 · December 19 stabilization evidence

The reference commit is `e8174f067cd7c4d1f0483d266a32a76d49e99152`.
Tasks 06–09 were a shared uncommitted tree. There is no independent Task 09
commit for a binary regression comparison. The earlier owner runs established
working ingestion and retrieval. Preserve the original reports and the failed
meeting. A fresh shell passing Insights never established the previous cause.

### What changed before the failure

- Earlier integration added isolated Compose, a verified Alembic connection,
  Windows launch and diagnostic scripts, Cedar fixtures and browser controls.
  The dispatcher logged readiness, the outbox ordered indexing before AI on
  tied creation times, and the worker deferred persistence imports until execution.
- Task 09 added the task completion event migration and analytics, task updates,
  input and layout changes, delivery-action filtering in Decisions, structured
  `record_id` normalization, mixed-status prompt guidance and duplicate ID checks.
  The follow-up agent, provider, structured validator, mapper and budget policy
  matched the reference at the start of Task 10. Neither successful prior runs
  nor unchanged source prove the precise cause of the later failure.

### Evidence preserved before edits to the launcher

The guarded read-only Task 06 diagnostic on revision 0018 found three meetings,
three completed indexes, two complete jobs and one partial. Follow-ups had two
successes and one `malformed_output`. Each other operation had three successes.
There were two drafts, one task completion event, six published outbox entries,
three Qwen points and zero queued or unacknowledged Celery messages. No records
were changed. The owner identified Cedar Launch 1. No rejected output was retained.

The Ollama client can reject an incomplete response, invalid envelope, empty
content or length cutoff. The structured parser rejects invalid JSON, missing
or extra fields and invalid values. Those routes share the same public failure.
No original field diagnostic survives. Recipient constraints in the validators
were more precise than the prompt. A bounded correction now runs only on a
recipient validation issue, using the original transcript, the same strict schema,
the same budget scope and fresh runtime checks. Rejected text never enters a prompt.
A partially successful job can queue only failed operations with malformed,
timeout or unavailable codes. The owner, latest source job, permissions and
current transcript are checked under the meeting lock. The original results remain
unchanged. Permanent failures, ambiguous job results, and wholly failed jobs
without operation details require diagnosis. The latest job drives the status strip.

### Answer failures

At 21:20:05 the local log recorded AI 503, Gateway ERROR and Gateway 503.
The browser retained evidence. Exploration and question answering independently
retrieve evidence. The Gateway authenticates the user, queries structured records
and Search, checks current transcript sources and forwards a signed owner request
to `/internal/intelligence/answers`. The AI service builds the citation map,
checks evidence eligibility, verifies the running identity, parity artifact,
tokenizer and rendered request fit, then requests structured generation. Schema,
duplicate, unknown ID and question-specific checks precede a successful response.
Previously the AI route collapsed every exception into one 503 and the Gateway
client and orchestration layer dropped its cause. An insufficiency answer is a
successful response. The missing category prevents attributing the 503 to a
particular check, Task 09 change, resource exhaustion or model behavior.

Generation now constrains citation IDs to the verified evidence set. The same
schema reaches rendering and generation. Independent citation checks remain.
The API passes a short allowlist of failure codes. The launcher records safe
failure labels and selected endpoint suffixes without IDs or text. The owner
must verify the two-source question with a real local generation.

### Resource and HTTP evidence

On the second run the unsigned Meeting probe at 20:49:24 and proxied Gateway
probe at 20:49:35 expected 401. Four paired Meeting and Gateway 404s appeared
between 21:12:38 and 21:13:05 before the job finished at 21:14:43. A missing
latest summary during processing is plausible. The old log did not retain paths,
so these 404s and later Gateway 401s at 21:17:39 and 21:20:19 remain unclassified.
Do not suppress access checks or assume every 401 is a defect.

RAM measured 1.22 GiB free at 21:19:47, 1.18 at 21:20:47, 1.07 at 21:21:47
and 5.15 at 21:25:47. The later idle check found 5.90 GiB free, no resident
models via Ollama and stopped application services. No active residency trace
was available for the failure. There is no demonstrated OOM or leak. Inspect
the next sequential run using the launcher samples and residency diagnostics.

The first Task 10 backend discovery exposed a stale table expectation, two
partial-job fixtures without result metadata and three offline harness import
errors from service roots sharing the app package name. The fixtures and
test import isolation were corrected. A second discovery overlapped the
change from a single recipient to an address list and loaded both contracts.
The delivery test consequently failed on the earlier schema. A fresh focused
run passed 89 tests. Use the subsequent clean discovery for release counts.

Final fresh discovery on Windows ran 1,085 backend tests in 351.964 seconds.
1,047 passed, 38 opt-in tests skipped and zero failed. Frontend passed all
95 tests in 16 files. The final delivery-state change passed a focused rerun
of all 18 meeting detail tests and another typechecked production build.
The suite used mock providers. The separate intercepted Edge check exercised
the built popup, callback, Gmail connection and disconnect. Synthetic DPAPI
configuration verified the eight child environments. Temporary in-memory
PostgreSQL exercised the 0018 and 0019 SQL on minimal tables, subject
uniqueness and the compiled owner-scoped completion query. The real
application database remained at 0018. No live Google, email or inference
test was performed by the assistant. Owner acceptance is pending.

## Task 11 · Cedar answer timeouts and operation recovery

Owner acceptance supersedes the Task 10 pending note. 36 of 38 checks passed
on disposable revision 0019. Both answer requests failed. The unsupported
question never reached a completed sufficiency assessment. See the
[remaining owner checks](../operations/task11-acceptance.md).

### Timing evidence and correction

Filtered Windows Ollama and launcher events, December 19 local time.
Durations below are seconds. Runner start times are included in their phase.

| Event | First request | Second request |
| --- | ---: | ---: |
| Embed completed | 23:27:35, 1.80 | 23:29:36, 1.97 |
| Debug render completed | 23:27:42, 3.46 | 23:29:42, 3.72 |
| First runner startup | 3.30 | 3.55 |
| Reload, options changed, logged num_ctx 4096 | 23:27:42 | 23:29:42 |
| Second runner startup | 4.06 | 3.80 |
| Chat ended HTTP 500 | 23:28:12, 29.99 | 23:30:12, 29.99 |
| AI ModelTimeoutError and both HTTP 503s | 23:28:12 | 23:30:12 |

The launcher's AI environment inherited a 30 s Ollama timeout from local
settings. Reproduced through the settings and HTTPX factory offline. The AI
service recorded the timeout and the Gateway logged a downstream failure
inside its 120 s allowance. A received Ollama 500 maps to provider unavailable.
The two cutoffs strongly implicate the provider transport deadline. The old
logs cannot identify the exact exception subtype, prove server-side cancellation
or separate prompt evaluation from decoding. Rendering succeeded before chat.
The interactive lock rejects contention immediately. No waiting, concurrent
worker generation or embedding overlap was established. The worker had finished
earlier. Thirty-second residency permits cold starts between questions.
Available RAM fell to 2.54 and 2.23 GiB and recovered to 5.16 GiB with no
resident model. No OOM, leak, model defect or sustainable CPU latency established.

- scripts/task06.py sets 90 s for the AI process only. This provisional ceiling
  allows room beyond the observed 30 s cutoff while retaining 20 s of nominal
  headroom for preflight within the 110 s AI deadline and another 10 s before
  the local Gateway timeout. HTTPX limits individual I/O phases. The service
  deadline bounds the complete answer call. Neither the worker nor .env changed.
- backend/ai-service/llm/ollama_runtime.py and ollama_client.py send the same
  approved 10240 context for interactive debug rendering and chat, removing
  the configuration mismatch. Keep 30 s residency, model identity, parity,
  256 margin, 4096 ceiling and 2048 answer reserve. The reserve limits output,
  without evidence that generation used it all. No retry or architecture change.
- backend/ai-service/app/routes.py enforces the service deadline.
  backend/gateway-service/app/routes/cross_meeting.py measures retrieval through
  answer return. backend/gateway-service/app/services/ai_client.py distinguishes
  Gateway transport timeouts in logs. scripts/task06_stack.py collects only
  approved timing and error fields, RAM samples and model presence. Provider
  [chat durations](https://docs.ollama.com/api/chat) are converted from ns to ms.
  Missing counts are omitted. Debug render loading is part of preflight.
- frontend/src/pages/Intelligence/index.tsx blocks overlapping submissions and
  explains the wait. frontend/src/services/crossMeetingApi.ts and
  frontend/src/utils/apiClient.ts apply a 215 s browser signal to answering,
  allowing for structured retrieval, search, revision checks and generation.
  Navigation suppresses stale UI results. Browser abort cannot guarantee that
  a provider immediately stops. No automatic inference retry was added.

### Relevance and grounding

Qwen embeddings feed owner-scoped cosine nearest-neighbour retrieval. Default
top ten can include every one of five eligible points. The separate structured
pages can also include unrelated records. Ranking alone cannot establish support.
Generate retrieves again and checks current transcript identity. No new cutoff.

backend/ai-service/agents/cross_meeting_agent.py retains source text and exact
record IDs, groups related records with short meeting numbers and omits scores,
repeated IDs, nulls and segment metadata. The model must check each question
part for direct support and distinguish documented uncertainty from silence.
backend/ai-service/app/cross_meeting_answers.py keeps trusted citation resolution
and existing eligibility checks, replaces speculative abstention prose with a
fixed response and rejects unsupported currency-symbol amounts in positive
answers. That narrow check cannot prove semantic entailment, detect every
number format or verify every claim. Timeout, unavailable provider and invalid
output remain errors. Live relevance and latency still need owner verification.

### Persisted recovery evidence

Read-only disposable metadata. IDs below are unique prefixes. Each job had
one recorded attempt and one published AI outbox event. Both recoveries used
the same owner and transcript with matching requested and reported operations.

| Meeting | Transcript | Initial partial job | Completed recovery | Only retried operation |
| --- | --- | --- | --- | --- |
| Launch df932486 | 0eeba425 | 3b2491c4 23:16:13 | 905cd798 23:18:18 | tasks |
| Pilot b2e37b5e | 85e79f4f | 1563a2be 23:19:13 | 1d17dfb6 23:22:09 | follow_ups |

Each meeting had one index job, summary, task and draft. Prior partial jobs
remain preserved. Successful operations were excluded from retry. No earlier
row snapshots exist to prove byte equality. Latest status, selective retry,
signed job authorization, outbox, idempotency and persistence were exercised
offline. No recovery logic, Decision, Summary or Insights changes.

Launch recorded malformed output without a field or reason. Tasks has no
automatic correction. Pilot logged followup_invalid_recipient at 23:20:42.
The next render and chat completed by 23:21:05, consistent with the single
recipient correction in code. Follow-up still failed malformed. The rejected
values and final issue were unavailable. No confirmed truncation, shared
parser regression or precise invalid field. Variability remains possible.

backend/ai-service/agents/task_agent.py and followup_agent.py expose existing
nonempty constraints in the model schema, clarify null/date/address handling
and retain strict validation. Follow-up records correction start and success.
backend/ai-service/llm/structured_output.py emits bounded allowlisted field
and error categories only for these two operations. No extra retries.

### Offline verification

31 selected backend modules. Initial run 377 passes and one new test setup
error from writing to a frozen fixture. Changed to a copied fixture. All 17
answer tests passed on rerun and one additional deadline cancellation test
passed separately. Final distinct backend count 379 passed, zero failed or
skipped. Updated backend/tests/test_ai_ollama_provider.py,
test_cross_meeting_answer_service.py, test_gateway_ai_client.py,
test_ai_task_agent.py and test_ai_followup_agent.py. Coverage includes timeout
propagation, render context, sanitized metrics, grounding and correction bounds.
Frontend 95 passed across 16 files. Typecheck and production build passed.
474 distinct passes. Prior Task 10 totals excluded. Mock providers and offline
settings checks cannot demonstrate live functional acceptance. Audio remains
post-release. No migrations or production packaging.

## Task 11A · Supported compound question returned insufficient evidence

**Owner evidence, December 20.** 37 of 38 original checks passed. Maple also
passed all five agents on the first attempt. This is a smoke test only.
The supported and unsupported answers completed in 36.016 and 32.875 seconds
at the Gateway. Prompt evaluation took 17.850 and 17.391 seconds. Sampled
free RAM reached 0.64 and 0.96 GiB, recovering to 4.05 GiB with zero models
resident. Treat capacity as an open production measurement. No demonstrated
OOM, leak, hardware minimum, concurrency or throughput conclusion.

**Finding.** The exact UI sentence is emitted only after a schema-valid
model response with insufficient_evidence true. The UI adds the heading.
Empty input, policy abstention, invalid citations and malformed output have
different paths. The 30-token output alone does not show the model's choice.
The previous prompt required total abstention whenever any part appeared
unsupported, despite also treating documented uncertainty as valid support.
That all-or-nothing behavior is confirmed. Why the model made that particular
choice remains unknown.

Generate retrieves afresh. Default semantic top ten is scoped by owner and
checked against current transcript references. The Gateway sends the typed
bundle separately from the browser preview. Each structured page is independently
bounded. AI formerly serialized all returned records with record UUIDs and
full chunk text. Duplicate source IDs fail validation. No evidence of silent
truncation. The old prompt and response were not retained. Historical rankings,
IDs selected by the model and exact request contents cannot be reconstructed.

**Read-only reconstruction.** Validated disposable bindings and database
identity at revision 0019. The original owner's current pages had three
meetings, three tasks, six decisions and four insights. Three owner-filtered
Qdrant points matched current transcripts. Both fixture statements matched
stored turns, indexed chunks, reconstructed typed JSON and the old prompt.
A scroll supplied candidate text without query embedding or score replay.
After Maple, the same current bundle produced two parts and 24 selectable
passages. Each expected passage mapped to the correct parent chunk and meeting.
Instructions plus input measured 7,484 characters on the general path and
3,290 on the new path, excluding the output schema. These are offline sizes.
Live token counts and latency remain unmeasured.

**Changed files and behavior**

- backend/ai-service/agents/cross_meeting_agent.py corrects the abstention
  rule. For explicit compound questions with transcript results, a strict
  request-local schema asks for one passage key or missing per part. Shared
  word pairs order passages without a cutoff. Turns ending in a question mark
  are excluded as supporting statements. Decision parts accept only transcript
  or decision keys.
- backend/ai-service/app/cross_meeting_answers.py quotes selected source text
  in question order. Numbered references map to validated original citations.
  Missing parts are identified separately. All missing yields abstention.
  Invalid selections remain errors. Task and recurrence rules remain on the
  general path. Each path uses one budgeted call at most. Model choice still
  determines relevance. A valid key alone cannot guarantee semantic correctness.
- scripts/task06_stack.py admits fixed diagnostic labels and counts for
  evidence, choices, abstention origin and rejection categories.
- backend/tests/test_cross_meeting_answer_service.py exercises Cedar JSON
  round-trip, documented uncertainty, partial and absent support, invalid
  choices, timeout and shared-source references using provider doubles.
- docs/operations/task11-acceptance.md replaces the earlier checklist with
  two questions. roadmap.md records the remaining gate. This engineering
  entry preserves the evidence and limits.

**Verification.** 89 backend passes in nine targeted modules including unit,
mocked provider, repository, orchestration and in-process HTTP checks. 13
frontend passes across Intelligence and API client. 102 distinct tests,
zero failures. No frontend or public API changes requiring a rebuild.
The diagnostic collector filtered synthetic events without including adjacent
text. No live inference, service restart or external delivery performed.
Only [owner acceptance](../operations/task11-acceptance.md) can close the gate.

### Task 11A amendment · Meeting occurrence limits

The existing form in frontend/src/pages/Upload/index.tsx and timezone helper
in frontend/src/utils/meetingTime.ts now compute the latest date and current
minute in the chosen IANA zone. Recheck at minute boundaries, window focus,
field changes and submit. Past days have no time ceiling. Both fields may
remain empty. Existing skipped/repeated wall-time checks still apply.

backend/shared/schemas/meeting.py validates supplied occurrence instants on
create, nested atomic submission and partial edit at both HTTP boundaries.
Compare in UTC against the server clock. Equality passes. An offset is
required for an unambiguous instant. Future inputs return HTTP 422 with
the future_meeting field error. No changes to response schemas, stored
records, task due dates or follow-up scheduling. There is no browser
meeting metadata editor in the current product.

Controlled-clock coverage added in backend/tests/test_meeting_routes.py,
test_gateway_meeting_routes.py, test_meeting_submission_contracts.py,
frontend/src/pages/Upload/UploadPage.test.tsx and
frontend/src/utils/meetingTime.test.ts. The focused suites passed 104
backend and 24 frontend tests. Typecheck, production build and diff check
passed. These 128 checks are separate from the earlier 102 Task 11A checks.
The remaining browser check requires no saved meeting.

## Task 11B · Two source IDs covered one fact

The 00:29:40 request logged 19 records, three current chunks, 24 passages,
two parts and 814 input tokens. At 00:29:58 it reported two supported parts
and two citations. The owner saw one Launch transcript turn followed by
the same Launch decision. The second selection occupied the approval slot.
Assembly rendered both choices in order. The counter incremented for every
non-missing selection without checking which fact it covered. The second
request logged model abstention at 00:31:14, consistent with owner acceptance.

The earlier read-only reconstruction had the same 19 records and three
chunks, included both facts and produced the same 24 passages before selection.
The previous builder included every non-question turn, including Pilot's
documented unknown. The diagnostics contain counts only. Exact historical
payload membership and order cannot be independently confirmed. This session
could not reopen the original stores because the Docker Linux pipe and
isolated listeners were unavailable. The launcher had stopped at 00:33:32.
Temporary storage makes preservation uncertain. No store was started or reset.

Replaying the two supplied transcript fixtures plus the reported Launch
decision with a provider double reproduced the error. Both fields accepted
all three keys. The new per-part lists in backend/ai-service/agents/cross_meeting_agent.py
exclude shared question wording, retain distinct lexical matches and keep
direct transcript support available alongside structured records. The model
sees the same lists enforced by the decoder and strict response validator.
In the replay, Launch transcript and decision qualify only for part one.
Only Pilot qualifies for part two. Missing remains legal for each part.

backend/ai-service/app/cross_meeting_answers.py rejects repeated or contained
word sets before reporting coverage. It still allows separate facts from one
chunk to share a citation. scripts/task06_stack.py retains sanitized candidate,
missing and duplicate part counters. Counts show validated selections, never
proof of entailment. Lexical filtering can miss synonyms, shared-subject
questions and paraphrases. A relevant-looking selection can still be wrong.
No threshold, second model call or automatic substitution for missing evidence.

The existing occurrence checks cover the browser form, atomic submission,
create and PATCH at both API boundaries. backend/shared/schemas/meeting.py now
rejects out-of-range UTC conversions without raising a server error. Controlled
tests also verify rollover without editing and future follow-up scheduling.

Verification covered backend/tests/test_cross_meeting_answer_service.py,
backend/tests/test_meeting_routes.py and frontend/src/pages/Upload/UploadPage.test.tsx
alongside existing regression modules. Initially 195/196 backend tests passed.
An extra-field test also used a now-ineligible citation, so it hit the citation
guard first. Split the invalid inputs and reran all 26 answer tests successfully.
Final distinct results were 196 backend and 38 frontend passes, zero failures.
Typecheck, production build, sanitized diagnostic filtering and diff checks
passed. Provider calls were mocked. Owner verification is still required.
See the [three acceptance checks](../operations/task11-acceptance.md).

## Task 11C · Container identity outlived disposable storage

Read-only inspection on 2026-12-20 confirmed all three disposable containers
were created December 19 and started again around 06:17:34 UTC December 20.
Compose and live Docker metadata agree. PostgreSQL data, Redis /data, Qdrant
storage and snapshots all use tmpfs. Redis has both RDB saves and AOF disabled.
No project volumes or bind mounts back these paths. Stopping the containers,
including a Docker Desktop shutdown, discards data even without recreation.

The cluster PG_VERSION modification time matched restart. The identity-checked
read-only connection to task06_browser on 55436 found zero public relations,
user tables or extra user schemas, no Alembic table and no other sessions.
WAL archiving was off. The broker on 56379/1 was idle and Qdrant on 16336
had zero collections and snapshots. No recovery dump was found in the project
or matching temporary files. The layout-tool SQL files contain migration DDL.
Development containers use separate named volumes and mannerai-network.
No development database or queue was queried. The existing DPAPI files were
readable, including both Google client fields and a valid Fernet key. These
do not contain the missing account rows, tokens, delivery receipts or meetings.

[Owner recovery](../operations/task11-acceptance.md) uses only the guarded
migration and normal application flow. Both original JSON fixtures passed
offline submission-schema checks. No runtime recovery was performed.

**Production Docker requirement.** Persist PostgreSQL data, Redis broker
state with durable writes enabled, and Qdrant storage on dedicated durable
volumes. Retain database backups and Qdrant snapshots independently of the
containers. Protect the corresponding encryption keys separately. Verify
restart, recreation and restore with record, queue, index and delivery
idempotency checks before production acceptance. Never reuse this disposable
Compose profile as a production storage configuration.

## Functional checkpoint after Task 11C

The owner reported completion of manual functional acceptance. This closes
the pending local checks recorded above. No additional per-question timing
or output was supplied for the final run. Earlier failures and the storage
loss remain part of the record. The successful Maple first attempt does not
establish a reliability rate. Tasks and Follow-up can still fail on initial
extraction. The owner verified selective recovery without duplicating the
successful work. Continue to check compound answers against their citations.

This checkpoint covers local functionality only. Production requires durable
storage and tested restoration, secure credential provisioning, capacity
testing, packaging, CI/CD, deployment and separate production acceptance.

Checkpoint verification used offline backend discovery on the combined tree.
Of 1,103 tests, 1,065 passed and 38 were skipped. The first frontend run
passed 99 tests and timed out after five seconds on the upload HTTP contract
and analytics completion history tests. All 101 passed across 16 files on a
single worker with the same timeout. Count the rerun once. TypeScript and
the production frontend build passed. The 19 Alembic revisions form one
chain ending at 0019_google_delivery. No live migrations, provider calls
or deliveries were required for this checkpoint.
