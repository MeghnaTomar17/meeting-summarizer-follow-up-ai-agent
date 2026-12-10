# Database Documentation

## PostgreSQL (primary datastore)

- [`database/postgresql/tables.md`](../../database/postgresql/tables.md)
- [`database/postgresql/indexes.md`](../../database/postgresql/indexes.md)
- [`database/postgresql/migrations.md`](../../database/postgresql/migrations.md)

## Qdrant (vector search)

- [`database/qdrant/collections.md`](../../database/qdrant/collections.md)

## Stack

| Store      | Role                                      |
|------------|-------------------------------------------|
| PostgreSQL | Authoritative users, Meeting domain data, and durable `processing_jobs` |
| Redis      | Configured Celery broker; Redis cache/session clients remain deferred |
| Qdrant     | Phase 10.4 persistence and Phase 10.5–10.6 owner-filtered retrieval; live local repository retrieval verified |

## PostgreSQL foundation and current domain schema

- Async engine/session in `backend/shared/database/`
- Alembic at repository root (`alembic.ini`, `backend/migrations/`)
- gateway-service owns user and refresh-session persistence; meeting-service owns meetings, transcripts, summaries, tasks, decisions, follow-ups, and the MeetingInsight persistence boundary
- Repository migration chain currently extends through Alembic revision `0017_participant_identity_policy`. It adds `tasks.suggested_assignee_name` (nullable text, max 200), `followups.suggested_recipients` (JSONB, default `[]`) and `followups.recipients_confirmed_at` (nullable timestamptz); it does not rewrite existing rows. Guarded disposable-PostgreSQL suites verified migrations through 0016, and 0017 was verified on a disposable PostgreSQL 16 database (upgrade from empty, downgrade/re-upgrade, a pre-0017 follow-up kept its recipients with `recipients_confirmed_at` NULL, length check enforced). Shared or deployed database migration state is not established by those tests.
- Persisted tables include `users`, `refresh_sessions`, `organizations`, `organization_memberships`, `meetings`, `transcripts`, `summaries`, `tasks`, `decisions`, `followups`, `meeting_insights`, `processing_jobs`, `transcript_index_jobs`, and `transcript_index_cleanup_jobs`
- Status/category enums include `organization_membership_role`, `meeting_status`, `task_status`, `followup_status`, and `meeting_insight_category`
- Signup provisions a `Personal workspace` organization and `owner` membership with the user in one transaction; supported membership roles are `owner`, `admin`, and `member`
- Meeting Service checks membership for meeting creation. Existing meeting organization UUIDs are preserved without inferred memberships or a foreign key; existing meeting access remains creator-scoped
- Migration downgrade removes organization and membership records only; it leaves user and meeting records intact
- PostgreSQL Phase 9 integration validated durable processing-job persistence, concurrent claims, lease reclaim/fencing, and terminal state at head 0006
- MeetingInsight rows are immutable candidate snapshots; replacement, semantic deduplication, run/version state, and automatic persistence after AI processing are deferred
- `AIProcessingService` returns domain-ready inputs without database/session/repository side effects; an application caller must explicitly decide whether to invoke persistence
- Historical Phase 5 verification was at `0004_meeting_domain_results`; Phase 9 validation subsequently applied and verified `0006_processing_jobs` at head
- PostgreSQL integration tests validated refresh sessions, Phase 5 persistence, summary versions, status filters, `ON DELETE SET NULL`, Meeting-child cascades, and Phase 9 job lifecycle
- Repositories and service/use-case layers use the shared `AsyncSession`
- `meetings.deleted_at` is a nullable tombstone. Meeting deletion registers a separate meeting-scoped cleanup job/outbox event, while transcript revision replacement registers revision-scoped cleanup. The Meeting-owned dispatcher publishes these typed events through a dedicated authenticated AI boundary; Worker claims the separate cleanup lease and asks Search to delete only the signed owner/meeting or owner/meeting/revision scope. This path is covered by deterministic tests but remains unverified against live PostgreSQL, Celery, Worker, Search, and Qdrant services.
- See [`docs/architecture/database.md`](../architecture/database.md)

## Qdrant design, persistence, and retrieval boundary (through Phase 10.6)

`database/qdrant/collections.md` specifies the preserved legacy
`meeting_chunks` collection and the versioned `meeting_chunks_qwen3_v1`
generation, including typed payload, deterministic point identity, vector
configuration, and ownership metadata. The Search Service repository can explicitly initialize the configured collection,
persist prepared batches, remove stale transcript points, and delete by
transcript or meeting filter. Phase 10.5 adds authenticated retrieval with a
mandatory Qdrant payload filter on `owner_id`, derived from a verified
Gateway-signed Search principal. Search authorization continues to use
creator/owner scope; organization membership does not broaden retrieval access.
PostgreSQL remains authoritative. The opt-in live repository test has verified collection
initialization, deterministic similarity retrieval, owner isolation, and
empty-scope behavior against local Qdrant. It uses a unique temporary test
collection and does not verify embedding-provider connectivity or deployed
Gateway/Search integration.

## TODO

- Backup and restore runbooks (pg_dump / point-in-time recovery)
- Data retention and soft-delete policies
