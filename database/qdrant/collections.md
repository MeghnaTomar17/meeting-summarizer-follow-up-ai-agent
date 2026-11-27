# Qdrant Collection, Persistence & Retrieval — current implementation checkpoint

This document defines the retrieval-index contract and the Search-owned
persistence boundary. It does not imply that a Qdrant server is currently
available or that semantic search works. PostgreSQL remains authoritative for
all domain records.

## Legacy collection: `meeting_chunks` (preserved)

| Setting | Contract |
|---------|----------|
| Collection identity | Existing legacy name `meeting_chunks`; do not use for the Qwen provider |
| Vector size | Existing collection has 1536 dimensions |
| Distance | Existing collection uses `Cosine` |
| Point identity | UUIDv5 of the fixed Phase 10.1 namespace and `v1:{meeting_id}:{transcript_id}:{chunk_index}` |
| Source | Canonically normalized transcript segments from PostgreSQL, grouped in order into complete-segment chunks |

This collection is not migrated, recreated, deleted, or reindexed by the
Qwen3 provider change. Explicit legacy OpenAI configuration may target it only
when its provider/model/dimensions match the stored 1536-dimensional vectors.

## Versioned Qwen3 collection: `meeting_chunks_qwen3_v1`

| Setting | Contract |
|---------|----------|
| Collection identity | `QDRANT_COLLECTION_NAME`, default `meeting_chunks_qwen3_v1`; Ollama settings require the `_qwen3_v1` generation marker |
| Vector size | `EMBEDDING_DIMENSIONS=1024` |
| Distance | `QDRANT_DISTANCE_METRIC=Cosine` by default; existing configuration options remain validated |
| Provider/model | `ollama/qwen3-embedding:0.6b` |
| Manifest identity | `EMBEDDING_MODEL_DIGEST=sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d` |
| GGUF model layer | `sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439` |

The pinned Qdrant client/server collection schema has vector size and distance
but no arbitrary collection metadata field. Search therefore records both the
typed provider/model/dimension identity and configured manifest digest in
each point's application payload, and rejects results whose identity differs
from the active configuration. The collection name identifies the generation
at collection scope. This digest is configuration provenance from the
verified local manifest; the embedding response itself does not attest its
artifact digest.

The character target defaults to `TRANSCRIPT_CHUNK_MAX_CHARACTERS=2000`. It is
a grouping target, not a token budget; a segment longer than the target is
kept intact. Text is the source segment text joined with newlines. Speaker
labels are metadata, not a rewritten transcript. No segment overlap is
introduced in 10.1.

## Payload schema

`TranscriptChunk` is the typed payload contract:

| Field | Purpose |
|-------|---------|
| `schema_version` | Payload evolution; starts at `1` |
| `chunk_id` | Same deterministic UUID as the Qdrant point ID |
| `meeting_id`, `transcript_id` | Bind the indexed projection to its PostgreSQL source |
| `owner_id` | Persisted `Meeting.created_by`; primary user-scope filter |
| `organization_id` | Persisted meeting organization metadata; not by itself authorization |
| `chunk_index` | Zero-based deterministic position in normalized transcript order |
| `source_segments` | Ordered per-segment metadata: source index, optional speaker, and optional start/end timestamps |
| `start_ms`, `end_ms` | Minimum/maximum source timestamps when provided; otherwise null |
| `language` | Transcript language when provided |
| `text` | Only the chunk’s transcript text, not a copied Meeting/Transcript entity |

Qdrant point payloads also carry the configured `embedding_model` identity and
`embedding_model_digest` as separate application metadata. These fields are
validated on retrieval but are not exposed to API callers.

No meeting title, description, participants, full transcript, user profile,
password, authorization token, AI result, or ORM state belongs in this payload.
In particular, this collection currently indexes transcript chunks only;
`MeetingInsight` rows are not embedded and the insight schema does not retain a
transcript-revision reference for vector provenance. Structured insight records
remain available through the separate owner-scoped Meeting Service path.

## Ownership and retrieval filters

Index scope is resolved by a trusted server-side workflow from the persisted
Meeting and Transcript, after the existing Meeting Service ownership check.
`owner_id` maps to `Meeting.created_by`. Retrieval must derive allowed owner
and meeting scope from the authenticated principal and server-side
authorization; arbitrary client `meeting_id` or `user_id` values cannot grant
access. Current Meeting authorization is creator-based. Organization
membership is not modeled, so `organization_id` is useful tenant metadata but
is not a sufficient access-control filter by itself.

## Point identity and lifecycle semantics

Point identity depends on source identities and chunk position, not text or
embedding provider. Re-indexing the same source position upserts the same
point; changed content at that position replaces the projection. Re-indexing
also removes stale chunk positions within that transcript revision when its
chunk count/order changes. The authenticated manual indexing route obtains the
latest transcript revision from Meeting Service. Transcript writes also
register a durable index job and outbox event; the Worker path re-reads that
immutable source and invokes Search. A newer revision supersedes old index
jobs, but old-revision Qdrant points are not physically removed. Meeting
Service now has an owner-checked internal soft-delete use case: nullable
`meetings.deleted_at` is committed with fencing of pending/running index jobs,
and owner-facing reads exclude tombstoned sources. The same transaction also
registers a stable meeting-scoped cleanup job and typed outbox event. Transcript
revision supersession registers exact-revision cleanup with the new index job.
No public DELETE route is exposed. Cleanup has independent retry and lease
state and is sent through a dedicated signed AI publication task. Worker claims
that persisted cleanup job and calls Search's internal cleanup route. Search
verifies the cleanup-specific AI signature and exact Qwen collection/model
identity, then deletes only with owner+meeting or owner+meeting+transcript
filters in `meeting_chunks_qwen3_v1`. Qdrant failure never rolls back
PostgreSQL. The Meeting-owned one-shot reconciler reopens eligible durable
cleanup events after retry due times or lease expiry; repeated exact-filter
deletion handles a lost acknowledgment. It does not scan Qdrant or detect
points missing for jobs already marked completed. Audited terminal recovery
remains incomplete. Mock coverage is supplemented by an opt-in Qdrant
integration test that uses a uniquely named temporary collection to verify
revision scope, meeting scope, repeated deletion, and owner isolation. The
guarded live Qdrant integration tests passed on 2026-11-12 against an isolated
test endpoint. They verified revision and meeting cleanup, repeated deletion,
and preservation of other-owner, other-meeting, and newer-revision points.
They used deterministic fixture vectors and do not verify Ollama embedding
connectivity or deployed Search/Worker integration.

Changing the embedding model or vector dimensions requires a compatible
collection generation and rebuild; vectors of different dimensions or model
identities must not be mixed. Search defaults to provider `ollama`, model
`qwen3-embedding:0.6b`, dimensions `1024`, Cosine distance, and collection
`meeting_chunks_qwen3_v1`. The local model manifest was verified as
`sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`;
its GGUF layer is
`sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`.
Each point records the configured embedding identity and model manifest
digest. The collection itself validates dimensions and distance, not the
provider/model identity. The explicit OpenAI adapter remains available only
when `EMBEDDING_PROVIDER=openai`, its model, dimensions, and credentials are
configured, and `QDRANT_COLLECTION_NAME=meeting_chunks` is explicitly set for
the legacy 1536-dimensional vectors. No hidden provider fallback exists.

The Qwen default selects a separate versioned collection. Even if the legacy
name is explicitly configured, Qwen settings reject it before any Qdrant
operation. The repository also checks existing vector size and distance and
never recreates a mismatch. The legacy collection and its points remain
untouched. No automatic copy, reindex, alias switch, or cutover is performed.
Rollback remains a configuration/release operation: restore the prior
provider/model/dimension and explicitly select the matching legacy collection.
Do not rename, merge, or delete either collection as part of rollback. No
application cutover or rollback was exercised in this implementation task.
The Ollama model and `/api/embed` were smoke-tested locally with deterministic
strings; that smoke test did not contact Qdrant.

## Phase 10.4 persistence behavior

`QdrantVectorRepository` lives in Search Service and accepts only typed
`TranscriptIndexBatch` values. `initialize_collection()` is explicit: it
creates `QDRANT_COLLECTION_NAME` when absent, or checks the existing unnamed
vector configuration against the configured dimensions and distance. A
mismatch raises a controlled error; the repository never recreates or deletes
an incompatible collection.

`upsert_transcript_batch()` scrolls the configured collection by
`transcript_id`, validates the incoming configured model/dimensions, upserts
all desired points using their deterministic UUIDs, and then removes stale
IDs found by that transcript filter. The point payload is the typed
`TranscriptChunk` data plus `embedding_model` and configured
`embedding_model_digest`; the vector remains the point's vector field. Empty
batches remove all points for the transcript. Repeating an identical batch
reuses the same IDs and is idempotent at the point-write level.

Replacement is not atomic. If scrolling fails, no write begins. If upsert
fails, stale deletion is not attempted (the server may still have applied an
ambiguous request, so retry uses the same deterministic IDs). If stale deletion
fails after upsert, desired and stale points may coexist until a successful
retry. Meeting/transcript deletes use Qdrant payload filters. None of these
operations participates in a PostgreSQL transaction; PostgreSQL remains the
source of truth and Phase 9 owns durable job retries.

The repository does not authorize users or read ORM state. Its internal caller
must pass records produced from a trusted `TranscriptIndexScope`; the repository
persists only the typed chunk and embedding metadata carried by those records.
The authenticated manual indexing route is
`POST /api/v1/search/meetings/{meeting_id}/index`; it runs synchronously. The
automatic path uses typed transcript-index outbox events and the registered
`mannerai.index_transcript_job` task. The legacy `run_embedding_job` stub is
not the indexing entry point. The opt-in Qdrant integration test is enabled only by
`RUN_QDRANT_INTEGRATION=1`; its deterministic vectors test repository
operations, not embedding generation or deployed service integration.

Public Gateway semantic and cross-meeting retrieval now batch-validates each
distinct meeting/transcript reference with Meeting Service. Meeting Service
derives owner scope from the verified Gateway principal and confirms that the
reference is the latest persisted transcript revision. Missing meetings or
transcripts and superseded revisions are filtered before results leave the
Gateway, even if stale Qdrant points remain. Separate cleanup events and a
bounded Meeting Service reconciler now recover eligible durable index/cleanup
jobs, but this does not scan Qdrant for missing points or clean points whose
source job is already completed. The source validation remains mock-tested
only and has not been run against live PostgreSQL.

Meeting Service registers a durable `transcript_index_jobs` row and typed
`transcript.indexing.requested.v1` event for each submitted transcript revision
in the source write transaction. The registration uses deterministic job and
event IDs plus a unique source/generation key. Migration
`0012_transcript_index_jobs` adds the lifecycle table and
`0013_transcript_index_outbox` adds the typed outbox reference; neither
has been applied or verified against live PostgreSQL.

The Meeting-owned dispatcher publishes through AI Service, which signs and
publishes a purpose-specific Worker job. Worker validates and claims the
persisted job, reads the immutable source through Meeting Service, and calls
Search's signed indexing endpoint. Search requires the fixed Ollama Qwen
provider, model digest, 1024 dimensions, and this versioned collection before
embedding or Qdrant mutation. Point IDs are deterministic and source payloads
retain owner, meeting, transcript revision, chunk and segment provenance. Job
completion follows a successful Search response and is fenced by lease and
current-revision checks. Retries are at-least-once; an ambiguous timeout after
a Qdrant upsert may repeat the same deterministic writes. This path is covered
by mock and in-memory Qdrant tests, but broker delivery, PostgreSQL locking,
and live Qdrant behavior remain unverified. Tombstones make deleted sources
ineligible for Gateway retrieval even while points remain. Physical stale-point
cleanup, durable cleanup retries/reconciliation, and an audited operator
requeue procedure remain open.

The Qwen collection lifecycle integration tests are opt-in with
`RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1`. They use a unique
`phase103_<uuid>_qwen3_v1` collection and delete only that test-owned
collection. `QDRANT_INTEGRATION_URL` defaults to `http://localhost:6333` and
`QDRANT_API_KEY` is optional. Safe invocation:

```powershell
$env:PYTHONPATH = "$PWD\backend;$PWD\backend\search-service"
$env:RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION = "1"
& .\.venv\Scripts\python.exe -m unittest backend.tests.test_qdrant_qwen3_collection_integration -v
```

Do not set the opt-in flag against a shared or production Qdrant service.
The Qwen live integration tests were not run for this implementation, and no
collection was created or queried by this task.

## Phase 10.5 authenticated retrieval

Search Service accepts a strict query/top-k request and does not accept owner,
organization, scope, or raw Qdrant filter fields. Gateway authenticates the
external user, then signs a short-lived RS256 internal principal for the
`search-service` audience using the existing Gateway key. Search verifies
signature, issuer, expiry, internal-principal type, and exact audience using
its configured public verification key. The external access JWT is not
forwarded or accepted as an internal principal.

The current authorization model supports only the meeting creator. Search
uses the verified principal subject as `owner_id` and Qdrant requires that
payload match in the vector query itself. There is no unfiltered fallback or
post-query authorization filter. `organization_id` is never used as proof of
membership. Production deployments must configure the matching public key in
Search Service; private signing material remains only in Gateway. Docker
configuration was not changed in Phase 10.5.

Results validate the point UUID against `chunk_id`, validate the persisted
`TranscriptChunk` payload and finite score, and return only meeting/transcript/
chunk provenance, text, language, source speaker/time metadata, and score.
Scores are the raw configured Qdrant distance scores; higher scores rank as
more similar. Vectors, owner/organization IDs, the embedding identity payload,
and arbitrary payload fields are not returned. This retrieval flow is covered
with fake embeddings/Qdrant in tests; live Qdrant and embedding-provider calls
remain unverified. The cross-meeting evidence and citation-validated answer
path is implemented through Gateway and AI Service; actual local Ollama answer
generation remains blocked by the fail-closed Phase 7.1 token-budget gate.
Reranking and hybrid search are not implemented. A separate meeting-level
similarity aggregation contract is also not defined.

## Indexing and retrieval lifecycle

The public indexing action fetches the persisted latest transcript revision
through the owner-authorized Meeting Service endpoint, then sends it to Search
using a Gateway-signed Search-audience principal. Search builds owner scope
from that verified principal, not the request body. Semantic query requests
likewise omit owner fields; Search derives the owner from the verified
principal and includes it in Qdrant's server-side filter. Optional meeting IDs
only narrow that owner filter.

Index preparation, embedding, and Qdrant writes currently happen synchronously
in the Search request. The default local Ollama provider is implemented, but
the project still needs a durable, idempotent trigger that handles new
transcript revisions and deletes, plus reconciliation for partial Qdrant
writes and stale revision points. Do not make PostgreSQL and Qdrant look like
one transaction; PostgreSQL remains the source of truth.
