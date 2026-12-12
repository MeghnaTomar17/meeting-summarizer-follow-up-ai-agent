# Phase 10 live integration target safety

Phase 10 remains **in progress** until guarded PostgreSQL and Qdrant checks are
run against operator-approved isolated resources. The checks do not provision
resources and do not infer that a target is disposable from its name alone.

## PostgreSQL configuration

Before setting an opt-in flag, supply all of the following in the test
process's environment:

- The module-specific URL listed below.
- `DATABASE_URL`, explicitly set to the configured application database URL;
  it is used only for a safety comparison and is never selected as the test
  target.
- `POSTGRES_TEST_EXPECTED_HOST`, `POSTGRES_TEST_EXPECTED_PORT`, and
  `POSTGRES_TEST_EXPECTED_DATABASE`, independently confirmed by the operator.

The guard parses both URLs without printing them, requires PostgreSQL, requires
the test database name to end in `_disposable_test`, requires the test URL's
host/port/database to match the expected identity, and rejects a test database
name matching the application database. Missing or malformed application URL
or identity values fail closed. A preflight then checks the connected database
name and that the migration-test schema has no application tables or active
Alembic revision. A host name and database name are an operator allowlist, not
a cryptographic server attestation; use the intended TLS/CA and network
controls for the environment.

| Tests | Opt-in | Explicit test URL |
| --- | --- | --- |
| Atomic submission, outbox, cleanup, reconciliation and migrations through head (0012–0016 included) | `RUN_ATOMIC_MEETING_SUBMISSION_INTEGRATION=1` | `ATOMIC_MEETING_SUBMISSION_TEST_DATABASE_URL` |
| Transcript revision migration downgrade/re-upgrade through head | `RUN_TRANSCRIPT_REVISION_MIGRATION_INTEGRATION=1` | `TRANSCRIPT_REVISION_MIGRATION_TEST_DATABASE_URL` |
| Processing-result persistence migration integration | `RUN_PROCESSING_RESULT_PERSISTENCE_INTEGRATION=1` | `PROCESSING_RESULT_PERSISTENCE_TEST_DATABASE_URL` |
| Organization membership migration integration | `RUN_ORGANIZATION_MIGRATION_INTEGRATION=1` | `ORGANIZATION_MIGRATION_TEST_DATABASE_URL` |
| Legacy non-migration PostgreSQL integration group | `RUN_POSTGRES_INTEGRATION=1` | `POSTGRES_INTEGRATION_TEST_DATABASE_URL` |

For the migration suites, start with an empty dedicated database/schema. The
atomic, transcript-revision, and processing-result suites apply migrations and
tear down with Alembic downgrade; this drops migration-managed tables and
fixture data. Downgrades are therefore destructive and are never suitable for
a development or production database. Migration 0013 deletes transcript-index
outbox rows on downgrade; 0014 drops tombstone data; 0015 deletes cleanup
outbox events and drops cleanup jobs; 0012 drops transcript-index jobs. The
transcript-revision suite preserves its intended downgrade-to-0007 and
re-upgrade assertions. It now accepts only an empty `alembic_version` table
left by a successful downgrade, while rejecting application tables or an
active Alembic revision. Setup failures attempt downgrade and report cleanup
failure separately; teardown failures are surfaced and require operator
inspection before another run.

Do not enable the generic `RUN_POSTGRES_INTEGRATION` group until the same
explicit test URL and expected-identity variables are supplied. Its fixture
operations use unique IDs and scoped deletes, but it assumes the required
schema already exists and does not perform a clean-schema migration preflight.

## Qdrant configuration

Both live Qdrant modules require an explicit `QDRANT_INTEGRATION_URL`,
`QDRANT_URL` (the application endpoint, for comparison),
`QDRANT_INTEGRATION_EXPECTED_HOST`, and
`QDRANT_INTEGRATION_EXPECTED_PORT`, and `QDRANT_COLLECTION_NAME` (the
application collection identity). `QDRANT_API_KEY` is optional when the
approved test service requires it. The URL must be HTTP(S), contain no embedded
credentials/query/fragment, match the expected host/port, and differ from the
application endpoint. The tests also reject a generated collection name equal
to `QDRANT_COLLECTION_NAME` (or the configured Qwen collection default).

The generated collections are `phase103_<uuid>_qwen3_v1` and
`phase104_<uuid>`. Tests verify absence before creation and record ownership
only after the create call succeeds; teardown deletes only that exact owned
collection. If create succeeds remotely but its response is lost, ownership
cannot be proven and a temporary collection may remain. Teardown/network
failure or process termination can also leave one behind. Inspect the approved
test endpoint and remove only a confirmed test-owned leftover through an
authorized operator procedure. Never point these tests at an application or
production Qdrant endpoint.

## Execution checkpoint — 2026-11-12

The controlled run used newly provisioned PostgreSQL 16 and Qdrant v1.12.5
containers on a dedicated network and named volumes. Endpoints were
`127.0.0.1:55432` and `127.0.0.1:16333`; the databases were
`phase10_atomic_disposable_test`,
`phase10_transcript_migration_disposable_test`, and
`phase10_processing_result_disposable_test`. No credentials are recorded.
The pre-existing application containers, volumes, and Qdrant collections were
not used. The disposable containers and volumes remain available for
inspection.

The standard live Qdrant suite passed 2/2 tests. After correcting a misplaced
test helper assertion, the Qwen3 live suite passed 3/3 tests, including its
1024-dimensional Cosine collection checks and exact owner/meeting/revision
cleanup assertions. Both runs left the isolated Qdrant endpoint with no
collections.

The initial PostgreSQL run failed at migration 0013 because the original
revision ID exceeded Alembic's default 32-character `version_num` width.
Static inspection found all IDs 0013–0016 exceeded that limit. The source IDs
were shortened, then all guarded PostgreSQL suites passed: atomic
submission/outbox 15/15, transcript-revision migration 3/3, and processing
result persistence 8/8. Upgrade through revision 0016, downgrade cleanup, and
the transcript suite's downgrade/re-upgrade all completed. Each disposable
database was verified after teardown to contain only an empty
`alembic_version` table.

The first Qwen3 Qdrant run exposed a test helper scope error; after correction,
the Qwen3 module passed 3/3 and the standard Qdrant module passed 2/2 against
the isolated endpoint. No collections remained after either suite. These tests
used deterministic vectors; no Ollama embedding request was made. No broker,
Celery, Worker, deployed Gateway/Search request, or end-to-end job execution was
tested. Phase 10 remains in progress.

## Commands for controlled reruns

Run modules independently after the operator has provisioned and verified
each target and has loaded the corresponding URL and identity variables into
the current PowerShell session. Do not paste URLs or credentials into source
control or logs.

```powershell
$env:RUN_ATOMIC_MEETING_SUBMISSION_INTEGRATION = "1"
$env:PYTHONPATH = "backend;backend\ai-service;backend\meeting-service;backend\search-service;backend\worker-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_atomic_meeting_submission_integration -v
```

```powershell
$env:RUN_TRANSCRIPT_REVISION_MIGRATION_INTEGRATION = "1"
$env:PYTHONPATH = "backend;backend\ai-service;backend\meeting-service;backend\search-service;backend\worker-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_transcript_revision_migration_integration -v
```

```powershell
$env:RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION = "1"
$env:PYTHONPATH = "backend;backend\search-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_qdrant_qwen3_collection_integration -v
```

```powershell
$env:RUN_QDRANT_INTEGRATION = "1"
$env:PYTHONPATH = "backend;backend\search-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_qdrant_integration -v
```

These commands assume the required URL/identity variables are already set and
verified. They do not establish live verification merely by existing in this
document. Review unittest counts, confirm migration cleanup leaves only empty
Alembic bookkeeping, and confirm the generated Qdrant collection is absent
after each run.

## Execution-plan Phase 4 terminal recovery design

A failed index or cleanup job remains inspectable with its attempt count,
failure category and completion time. The automatic reconciler selects pending
or expired running work. Terminal recovery is a proposed operator operation.

1. A preview would load the job, typed outbox event and current source state.
   It would show the failure category, attempts, generation and intended
   owner/meeting/revision scope. A superseded or deleted index source, a current
   revision selected for cleanup, or an inconsistent envelope would be rejected.
2. Execution would require an authenticated operator, a reason and an idempotency
   key bound to the job and observed failure. Inside one database transaction,
   lock the job and its event, repeat the eligibility checks, and compare the
   observed state. A competing recovery or changed source invalidates the preview.
3. Record the previous terminal state and attempt history in an append-only audit
   row before granting a new bounded attempt budget. Reuse the deterministic
   job/event identity and typed scope. Require fresh signed publication and a new
   worker lease. Commit the audit and publication eligibility atomically.
4. Return the recorded outcome for repeated execution with the same key.
   Report whether the worker ultimately completed, failed again or found the
   source obsolete. Test rollback, concurrent requests and stale-token fencing
   before exposing an operator command.

### Real embedding round trip

The Qwen collection module includes an additional opt-in test. On the isolated
Qdrant endpoint described above, set `RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1`,
`RUN_OLLAMA_QDRANT_ROUNDTRIP=1` and `OLLAMA_INTEGRATION_URL` to the explicit
Ollama test origin serving `qwen3-embedding:0.6b`. Run the Qwen module using
the existing command. The fixture indexes a synthetic sentence through Search,
embeds a query, checks the meeting and revision returned to the owner, and
checks an unrelated owner sees zero hits. Its generated collection must be
acknowledged as newly created before indexing starts.

### Verification on 2026-12-12

| Check | Result |
| --- | --- |
| PostgreSQL 18, atomic submission/outbox | 15/15 passed |
| PostgreSQL 18, strengthened mixed-batch regression in a separate run | 1/1 passed |
| PostgreSQL 18, transcript revision migration | 3/3 passed |
| PostgreSQL 18, processing-result persistence | 8/8 passed |
| Target guards, reconciliation, cleanup execution, indexing lifecycle/outbox, composed Worker/Search | 70/72 passed. Two composed vector-path assertions failed with Search unavailable in an environment missing the Qdrant SDK. |
| Embedding provider, indexing pipeline/service and cleanup foundation | 47/47 passed |
| Live Qdrant and Ollama | Pending. Docker engine unavailable, Qdrant SDK absent, package download failed DNS resolution. |

PostgreSQL used fresh loopback clusters, random ports, SCRAM authentication,
and a dedicated database per module with the required disposable suffix.
The comparison application identity came from the checked-in example.
The migration head was `0017_participant_identity_policy`. Post-suite SQL
checks found only `alembic_version` with zero rows. The temporary servers
were stopped. Persistent schema state and deployed vector behavior remain
unverified.
