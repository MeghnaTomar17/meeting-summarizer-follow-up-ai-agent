# Outbox publication recovery

Automatic publication runs in the Meeting Service-owned Compose process
`outbox-dispatcher` (`python -m app.outbox_dispatcher`). It polls immediately,
then waits for `OUTBOX_DISPATCH_POLL_INTERVAL_SECONDS` (default 5 seconds),
processing at most `OUTBOX_DISPATCH_BATCH_SIZE` events per poll (default 10,
bounded from 1 to 100). Each event is handled by the existing one-shot runtime,
which commits and closes its claim session before calling the relay. The
process handles SIGINT/SIGTERM after the current bounded operation and closes
its database engine. The manual one-shot command remains available:
`docker compose exec meeting-service python -m app.outbox_dispatch_once`.

Ordinary publication is limited to three claims. If the
publication outcome is unknown, the service records the safe
`publication_outcome_unknown` marker before calling the AI Service and may make
one additional claim using `ambiguity_recovery_count`, independently of the
ordinary `attempt_count`.

An unknown outcome includes a lost response, an unexpected failure after the
publisher boundary begins, or a process crash while a marked claim is leased.
After the ambiguity recovery claim also ends with an unknown outcome, or its
lease expires, the event is retained as `pending` with
`ambiguous_recovery_exhausted`. The ordinary claim path will not select it.
Known permanent failures and ordinary exhausted failures also require operator
attention.

Temporary database or publication errors are logged without exception text and
do not terminate the dispatcher process; the current poll stops and the next
configured interval begins another bounded attempt. Publication retry timing,
ambiguity recovery, and exhaustion remain controlled by the existing outbox
policy. Multiple dispatcher instances rely on PostgreSQL `FOR UPDATE SKIP
LOCKED` and the persisted lease so one valid claim is owned by one dispatcher.
This concurrency property still requires disposable-PostgreSQL verification in
the deployment environment.

## Operator handling

The repository does not currently provide an application-level requeue
command or authenticated operator endpoint. Stopped events therefore require
an authorized, audited operator procedure established by operations. Direct
SQL requeue is unsupported: the event’s historical claim count, lease state,
failure category, payload identity, and job identity must not be changed
without a reviewed recovery procedure and an audit record.

The stable outbox event ID and job ID are retained across recovery claims and
broker redelivery. Consumers should deduplicate by those stable identities;
delivery is at-least-once and duplicates remain possible. This mechanism does
not provide exactly-once execution.

The outbox now carries two checked event types: AI processing and
`transcript.indexing.requested.v1`. Migration
`0013_transcript_index_outbox` preserves existing AI references and adds
a typed transcript-index job reference; it has not been applied or verified
against PostgreSQL in this implementation task. Each index event contains
stable event/job/source IDs, schema version, and embedding generation, but no
transcript body or owner claim. Meeting Service's existing dispatcher
publishes it through an authenticated AI Service endpoint. AI Service signs
the separate indexing queue message with its own job-signing key and publishes
the existing JSON Celery transport to `mannerai.index_transcript_job`.

The Worker validates that signature against the persisted index job, outbox
event, owner, exact transcript revision, and generation. It then retrieves the
immutable source through Meeting Service's owner-checked application service
and calls Search's indexing-only signed endpoint. Search owns embeddings and
Qdrant. Index job state has its own lease token, three database-backed claims,
and bounded exponential retry scheduling; Celery retry scheduling does not
grant additional persisted claims. A current revision is required at claim
and completion. Qdrant writes are outside PostgreSQL transactions and use the
existing deterministic point IDs, so retries can repeat writes; late work for
a superseded revision cannot mark that job completed, and Gateway continues
to filter stale transcript revisions. Delivery remains at-least-once.

Index-job permanent failures and exhausted claims have no authenticated
application requeue command yet. They require an authorized, audited operator
procedure to be defined before recovery. Direct SQL requeue is unsupported.
No live PostgreSQL, Redis/Celery, Worker, Search, Ollama, or Qdrant operation
was performed for this implementation checkpoint, and no migration was
applied. Do not treat the code path as operationally verified until the
migrations and deployed trigger-to-Qdrant path pass their guarded checks.

## Transcript-index deletion status

Meeting Service has an owner-checked internal soft-delete use case. It records
`meetings.deleted_at`, fences pending/running transcript-index jobs, and
transactionally registers a separate cleanup job plus typed outbox event.
Revision supersession also registers exact-revision cleanup. The existing
Meeting Service dispatcher now polls these events and sends them through the
dedicated authenticated AI cleanup publication endpoint. AI signs a
cleanup-only authorization and publishes a stable Celery task ID. Worker claims
the persisted cleanup lease, calls Search with the signed authorization, and
completes only after Search returns a matching deletion receipt. Search deletes
only the exact configured Qwen collection scope, with the owner derived from
the signed persisted authorization. Timeouts after possible deletion are
retryable because repeating the exact Qdrant filter is idempotent. Delivery is
at-least-once, not exactly-once.

Migrations 0012-0016 have not been applied or verified in this task;
PostgreSQL, Redis/Celery, Worker, Search, and live Qdrant behavior remain
unverified. The tombstone blocks retrieval even if cleanup has not run.

## One-shot transcript-work reconciliation

The Meeting Service provides a bounded one-shot recovery pass. It never
publishes directly: it repairs a missing stable typed outbox event or returns
a previously published event to `pending`, then the existing Meeting-owned
dispatcher publishes through the signed AI boundary. Each invocation mutates
at most the requested batch size (1-100); it selects at most that many rows
from each lifecycle table with `FOR UPDATE SKIP LOCKED`, merges candidates by
creation age, and commits only the first batch. Row locks prevent concurrent
reconcilers from mutating the same job. Sessions are short-lived.

Run inside the Meeting Service runtime after migrations through 0016 have
been applied:

```powershell
python -m app.reconcile_transcript_work_once --batch-size 10
```

The batch defaults to `OUTBOX_DISPATCH_BATCH_SIZE` and is validated at 1-100.
Due retryable jobs and expired leases need no age override. To recover a
published delivery that has never been claimed by a Worker, an operator must
explicitly choose a timezone-aware ISO-8601 cutoff:

```powershell
python -m app.reconcile_transcript_work_once --batch-size 10 --published-before 2026-11-12T10:00:00Z
```

No default queue-age threshold is invented. The pass recovers database-tracked
pending/retryable work and expired leases; it does not inspect Qdrant for
points missing from a job marked completed, nor does it scan or delete vectors.
Current-source validation continues to prevent deleted meetings and
superseded revisions from becoming authoritative.

The command prints and logs its examined/requeued/repaired/terminalized counts
and elapsed milliseconds. Failure logs use the fixed `reconciliation_failed`
category plus exception type; exception messages and database URLs are not
logged. Actual publication attempts occur later in the existing outbox
dispatcher and are reported by its structured poll/relay logs, not by the
reconciliation command. Stale or terminal jobs are excluded from candidate
queries; read-only SQL below is the operator view for their persisted failure
reasons. No audited terminal requeue command exists.

Read-only inspection examples:

```sql
SELECT job_id, meeting_id, transcript_id, status, attempt_count, max_attempts,
       failure_category, next_attempt_at, lease_expires_at, completed_at
FROM transcript_index_jobs
WHERE status IN ('pending', 'running', 'failed')
ORDER BY created_at, job_id
LIMIT 100;

SELECT job_id, meeting_id, transcript_id, reason, status, attempt_count,
       max_attempts, failure_category, next_attempt_at, lease_expires_at,
       completed_at
FROM transcript_index_cleanup_jobs
WHERE status IN ('pending', 'running', 'failed')
ORDER BY created_at, job_id
LIMIT 100;

SELECT job.job_id, job.status, job.reason, job.failure_category,
       event.id AS event_id, event.status AS outbox_status,
       event.published_at, event.last_error_category
FROM transcript_index_cleanup_jobs AS job
LEFT JOIN job_outbox_events AS event ON event.cleanup_job_id = job.job_id
WHERE job.job_id = :job_id;
```

Terminal `failed` jobs are excluded. No application-level terminal requeue
command exists; direct SQL requeue is unsupported. Terminal recovery must wait
for an authenticated, audited operator mechanism. Repeated cleanup is safe
because it reuses the same stable job identity and exact persisted scope, but
delivery remains at-least-once.

Migration 0012 downgrade drops transcript-index job records. Migration 0013 has
a data-losing downgrade: it deletes
`transcript.indexing.requested.v1` outbox rows before restoring the older
AI-only constraint. Migration 0014 downgrade drops tombstone intent; 0015
downgrade deletes cleanup events/jobs. Migration 0016 only adds reconciliation
indexes. Do not downgrade these revisions as routine recovery.
