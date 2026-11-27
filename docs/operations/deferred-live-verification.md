# Deferred live-verification register

This register separates offline implementation/test evidence from checks that
require a persistent target, credentials, or running infrastructure. Nothing
in this document authorizes connecting to an external or persistent system.
Obtain approval for the exact target first; never substitute `.env` defaults.

## 1. Persistent PostgreSQL migration compatibility

**Status:** Unknown for every persistent target. Disposable Phase 10 tests do
not establish deployed `alembic_version` state. The former 0013–0016 IDs may
be present in an environment that ran the pre-shortening revisions.

**Prerequisites:** Name the environment and approved host, port, database, and
read-only account. Independently confirm server identity and TLS requirements.
Do not inspect unrelated data. Follow the read-only SQL and explicit-target
procedure in `database/postgresql/migrations.md`. If an old or unknown revision
is found, stop for a target-specific compatibility review; never stamp to head
blindly.

**Disposable migration suites:** These mutate schema/data and are not suitable
for persistent targets. Use the exact safety variables and one-module-at-a-
time commands in `docs/operations/phase10-live-integration-safety.md` only
after the existing guard positively validates a freshly provisioned dedicated
database.

## 2. Deployed Redis/Celery and Worker execution

**Status:** Not verified. Unit tests use fakes; `test_phase9_3_redis_celery`
contains an opt-in real Redis/Celery worker test.

**Prerequisites:** A separately provisioned disposable Redis endpoint and
operator-confirmed host, port, and logical database are required. The test
now requires an explicit integration URL and validates it against those
values, validates the application broker URL independently, and rejects
malformed or matching application targets before opening Redis or starting a
worker. This identity check is an operator allowlist, not server
attestation.

After independently confirming the isolated endpoint, set these values in
the current PowerShell process (do not place them in source control):

```powershell
$env:RUN_REDIS_CELERY_INTEGRATION = "1"
$env:REDIS_CELERY_INTEGRATION_URL = "rediss://<approved-user>:<secret>@<approved-host>:<approved-port>/<test-db-index>"
$env:REDIS_CELERY_INTEGRATION_EXPECTED_HOST = "<approved-host>"
$env:REDIS_CELERY_INTEGRATION_EXPECTED_PORT = "<approved-port>"
$env:REDIS_CELERY_INTEGRATION_EXPECTED_DATABASE = "<test-db-index>"
$env:PYTHONPATH = "$PWD\backend;$PWD\backend\ai-service;$PWD\backend\meeting-service;$PWD\backend\worker-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_phase9_3_redis_celery.LiveRedisCeleryExecutionTests -v
```

This command was not run in the offline-first checkpoint. It connects to the
approved Redis endpoint, starts a temporary Celery worker subprocess, and
publishes a signed synthetic test job. Never set the test URL to a local,
development, or shared broker. Use TLS and an isolated test account where the
broker supports them.

## 3. Live Worker → Search indexing and cleanup

**Status:** Not verified end to end. The composed test
`backend.tests.test_transcript_indexing_worker_search_composed` uses a fake
Meeting Service boundary, deterministic embeddings, and an in-memory Qdrant
stand-in. It is not a live service test.

**Prerequisites:** Add a guarded integration harness that validates disposable
PostgreSQL, Redis/Celery, and Qdrant endpoint identities; provisions only
unique test data/collections; and guarantees scoped cleanup. Then run it only
against those approved resources. No live command exists in the repository
today.

## 4. Deployed Gateway/Search integration

**Status:** Not verified. Gateway and Search route/client tests are mocked.

**Prerequisites:** An isolated deployment configuration with non-shared
database, broker, Qdrant collection, service-auth keys, Gateway principal
keys, and AI job-signing keys provisioned according to service ownership.
The repository's default Compose stack uses persistent named volumes and
development defaults, so `docker compose up` is not a safe verification
command for an unspecified target. First add/approve an isolated deployment
profile and then a guarded authenticated smoke test. Do not start the default
stack for this check.

The Phase 14 transcript-import UI parses `.txt`, `.vtt`, `.srt`, and `.json`
locally, then submits normalized data through the existing atomic Gateway
endpoint; it does not upload/store source files. Mocked frontend and service
tests do not verify deployed authenticated submission or processing-status
responses. Include submission, idempotent retry, and current-revision AI plus
indexing status in the isolated Gateway/Meeting Service smoke test above.

**Phase 14 offline backend verification:** The earlier managed-runner stall in
Python 3.12 Proactor `socket.socketpair()` initialization is resolved for these
tests in the user's normal local Windows PowerShell environment. Exact local
results:

| Command/module | Result |
| --- | --- |
| `backend.tests.test_meeting_detail_service` | 4 passed, 1.603s |
| `backend.tests.test_meeting_service` | 35 passed, 2.428s |
| `backend.tests.test_transcript_routes` | 14 passed, 3.999s |
| Combined three-module run | 53 passed, 5.033s |
| `backend.tests.test_gateway_meeting_routes.GatewayMeetingRoutesTestCase.test_atomic_submission_forwards_idempotency_key_and_authenticated_owner` | 1 passed, 1.251s |

Each unittest summary ended in `OK` with no skips. These local unit/in-process
tests resolve the execution blocker for the tested commands; they do not
establish actual PostgreSQL transaction behavior or deployed Gateway-to-Meeting
Service connectivity. The frontend HTTP-contract test also reaches only a
stubbed `fetch`, so it is not a deployed integration test.

The commands used (no live services or database connections):

```powershell
Set-Location D:\projects-personal\meeting-summarizer-follow-up-ai-agent
$env:PYTHONPATH = "$PWD\backend;$PWD\backend\meeting-service;$PWD\backend\gateway-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_meeting_detail_service -v
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_meeting_service -v
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_transcript_routes -v
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_meeting_detail_service backend.tests.test_meeting_service backend.tests.test_transcript_routes -v
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_gateway_meeting_routes.GatewayMeetingRoutesTestCase.test_atomic_submission_forwards_idempotency_key_and_authenticated_owner -v
```

No guarded database integration test was run in this checkpoint. Actual
PostgreSQL commit/rollback and deployed end-to-end verification remain pending;
see Sections 1 and 5.

## 5. Full end-to-end workflow

**Status:** Not verified and currently blocked for real AI output by the
Phase 7.1 fail-closed token-budget gate. No complete live command should be run
until exact preflight accounting is verified and an isolated deployment/test
profile covers Gateway → Meeting Service → outbox → AI publication → Redis /
Celery → Worker → result persistence and Search.

**Prerequisites:** Complete Phase 7.1 evidence, isolated service resources and
keys, a safe end-to-end harness, and explicit approval of the exact target.
Do not bypass the gate or use mock output as end-to-end evidence.

## 6. Live embedding-provider adapter verification

**Status:** Qwen3 Embedding 0.6B artifact and Ollama `/api/embed` behavior were
previously verified by the operator. The application adapter has deterministic
mock tests; a live request through the app adapter is not recorded.

**Prerequisites:** Ollama must already be running with the verified
`qwen3-embedding:0.6b` artifact; do not download, start, or alter it for a
smoke check. Use only synthetic strings. With explicit operator approval, the
direct API smoke command is:

```powershell
$payload = @{
    model = "qwen3-embedding:0.6b"
    input = @("phase10 deterministic embedding smoke test")
    dimensions = 1024
    truncate = $false
} | ConvertTo-Json -Depth 4
Invoke-RestMethod -Method Post -Uri "http://localhost:11434/api/embed" `
    -ContentType "application/json" -Body $payload
```

This verifies Ollama's API directly, not that the Search adapter is composed in
a deployed service. Do not submit transcripts or personal data.

## 7. Gmail credential-dependent integration

**Status:** Not implemented. No Gmail OAuth flow, credential contract, or
provider integration is established by the current code.

**Prerequisites:** Product approval for OAuth scopes, account-linking and
revocation behavior, explicit user review/confirmation before sending, and
provisioned OAuth client credentials in the owning service's secret store.
Only after those decisions and implementation exist should a test account and
isolated OAuth test procedure be added. No Gmail integration command exists
yet.

## Offline evidence commands

These do not start services or contact live infrastructure:

```powershell
$env:PYTHONPATH = "$PWD\backend;$PWD\backend\ai-service;$PWD\backend\meeting-service;$PWD\backend\gateway-service;$PWD\backend\search-service;$PWD\backend\worker-service"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_transcript_index_outbox_migration -v
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_transcript_indexing_worker_search_composed -v
```

The second command is composed mock/in-memory coverage only. Do not interpret
it as live Worker, broker, Search, or Qdrant verification.
