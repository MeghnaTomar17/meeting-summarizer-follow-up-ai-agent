# Final security verification - run 50884559094, 2026-12-22

**HOLD: no production or exception approval.** [Workflow run](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/50884559094), commit dcae5935e4dd3b99a8d484a47753ed5547016cae. Downloaded all 15 artifacts and complete suite log archive 137481471273, compared all 15 ZIP SHA-256 digests to GitHub's published digests. Local archive: D:/workspace/converra-ci-50884559094. Original main 6d738e8 and Azure untouched.

## Functional gates

| Job | Evidence |
|---|---|
| Baseline backend | 1283 passed, 71 opt-in skips (1354 total) |
| Candidate backend | 1287 passed, 71 opt-in skips (1358 total) |
| Baseline PostgreSQL | 63 passed; migrations through head |
| Candidate PostgreSQL | 63 passed; migrations through head |
| Baseline frontend | 196 passed; typecheck/build passed |
| Candidate frontend | 196 passed; typecheck/build passed |

All six jobs passed. Full automatic rerun keeps six gates, with the chosen candidate PostgreSQL build used in candidate PostgreSQL only.

## Actual image comparison

| Variant | HIGH | CRITICAL | Runtime |
|---|---:|---:|---|
| PostgreSQL 16.16 Bookworm |119|4|63 passed|
| PostgreSQL 16.16 Trixie |102|2|63 passed|
| PostgreSQL 16.16 Alpine 3.25 |32|1|63 passed|
| Redis 7.2.17 Bookworm |9|1|4 pass, 1 timeout|
| Redis 7.2.17 Alpine 3.22 |13|0|4 pass, 1 timeout|
| Nginx 1.30.9 patched Debian |66|0|TLS, SPA, callback, redirect and health pass|
| Nginx 1.30.9 Alpine 3.24 slim |0|0|same smoke passes|
| Qdrant 1.20.4 patched |75|0|5 pass; 1 explicitly skipped real Ollama round-trip; dashboard 404 verified|

Aggregate (not alternate variants) 564 HIGH, 5 CRITICAL: five backend images 59/0 each, frontend 66/0, PostgreSQL Bookworm 119/4, Redis Bookworm 9/1, Qdrant 75/0, Ollama 0/0. All ten scans completed; script final exit 1 is the existing strict finding gate, not build failure.

## Redis exact root cause and correction

Both [Bookworm](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/50884559094/job/157064649137) and [Alpine](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/50884559094/job/157064649086) start Redis 7.2.17; the authenticated redis-py ping succeeds. The exact live test fails at `backend/tests/test_phase9_3_redis_celery.py:246`, `_wait_until_worker_ready:277`. Four other tests pass, worker does not exit, but publisher ping never returns; signed task submission and AOF restart are not reached.

Reproduced without network using locally installed identical Celery 5.4.0, Kombu 5.6.2, redis-py 5.2.1: setting CELERY_BROKER_URL to the intentionally unreachable guard URL redis://127.0.0.1:1/1, then constructing Celery with the approved disposable Redis broker, resolves both read/write to the guard URL. Celery Settings.broker_url explicitly prioritizes the environment. The worker subprocess gets the correct integration URL already, but the publisher inherits the guard URL. This is a test harness routing defect, not a demonstrated Redis server, password, AOF, or Celery protocol defect. [Celery 5.4 broker configuration](https://docs.celeryq.dev/en/v5.4.0/userguide/configuration.html).

Test-only helper explicitly binds broker_read_url and broker_write_url to the guard-validated target and rejects conflicting overrides before connecting. Worker child receives all three correct routing variables, guard remains unchanged in parent. Two offline regressions prove exact read/write connection target with sentinel environment intact and rejection of alternate override. A second offline pipeline probe then reproduced a latent stale bootstrap fixture (missing meeting.scheduled_at required by MeetingService.get_transcript_revision). Added an actual timezone-aware scheduled_at; the unchanged deterministic executor now reports completed. A third offline regression executes the fixture with only the Redis report sink mocked. Local focused run: 7 passed, 1 opt-in live test skipped. CI now adds invalid password/no password, AOF/noeviction checks and preserves signed execution and persistence restart. No application, dependency, queue pacing, retry or auth code change. Full live confirmation pending.

## Chosen candidate images, not yet promoted

- PostgreSQL 16.16 Alpine 3.25 base manifest `sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93`; same musl family as original 16.2-alpine; vendor lower-bound patch BusyBox/ssl_client >=1.38.0-r12 for CVE-2026-124747. Original variant scan image config `sha256:f67ed0fd71923a18e1e67a6a1a3592056b3b85616fdff9c8dc17ef2ea0ebc729`. No direct attachment of old data until restore rehearsal.
- Nginx 1.30.9 Alpine 3.24 slim manifest `sha256:2192246648c6f5e77d39051cc572201eca0eb006a4bad0347eeab4768415b682`; observed variant config `sha256:1095445b755f4589fef36827d4261a5d35ea4d0a5b6874baee4aa052cbf938ba`. Already passed synthetic original routing contract. Production Dockerfile now uses same exact base and upgrade command, no frontend code change.
- Prefer Redis 7.2.17 Alpine 3.22 manifest `sha256:2f66de68111e64c3927859f158f8e666066dae2b97d9f82770a6f37a5aa1c335` conditioned on corrected live suite; patch same-family BusyBox/ssl_client >=1.37.0-r24 and libcrypto3/libssl3 >=3.5.10-r0. Vendor fixes from Trivy Alpine database. Bookworm retained as fallback verification only, not deemed broken. Alpine main support through 2027-05-01; schedule patch review before deadline.
- Qdrant existing patched 1.20.4 Dockerfile unchanged; dashboard disabled, original 1.12 volume untouched. No real Ollama round-trip claim.
- Backend Python dependencies, Ollama 0.40.25 and model digests unchanged. All candidate images rebuilt and rescanned in aggregate job; only five remaining comparison jobs (selected PostgreSQL, both Redis, selected Nginx and Qdrant). No further variant shopping.

## Risk register and proposed approvals (not activated)

[Per-observation register](security-selected-observations-dcae593.csv) records the ten selected observed images BEFORE the new fixes: 415 HIGH, 1 CRITICAL. Each row has image config ID, exact package/version, CVE, advisory, evidence, checks and explicit NOT_APPROVED. 16 observations have available same-distro package fixes and are targeted for removal (must verify rescan). 333 proposed non-applicable, 25 proposed mitigated, 42 unresolved. No finding is suppressed, no exception applied to a new/unscanned digest.

- The one remaining selected CRITICAL, CVE-2025-68121, and 29 HIGH are in gosu 1.20.0, Go 1.24.6. Exact executable hash b1892636c281590f34bc63c1118f058cd9de66c4ea463772e3909672d8b302ac; Go build evidence and complete nm symbol table in variant-postgres-alpine artifact. No affected network/HTTP/TLS/X509/MIME/XML/ASN.1/template or os.Root entrypoints found in symbols; gosu upstream is a UID/GID switch then exec. CVE-2026-39836 is Windows-specific and GOOS=linux. This supports narrowly proposed non-applicability, not generic stdlib exemption. [Go CVE-2025-68121](https://pkg.go.dev/vuln/GO-2026-4337), [upstream gosu](https://github.com/tianon/gosu). Each exact advisory and symbol prerequisite needs reviewer confirmation on final digest; proposed expiry 2027-01-05 CRITICAL, 2027-01-21 HIGH.
- Debian util-linux mount/cgroup, ncurses infocmp, systemd-homed, KDC, dpkg quilt extraction, Perl Archive::Tar, curl SSH/Negotiate findings lack the corresponding required application pathway; exact row conditions in CSV from previous vendor review. No privileged runtime, SYS_ADMIN, host namespace, Docker socket or attacker-supplied mount/package/Perl input in production Compose or service code. Additional isolated exact-image inventory emitted in next run. Each proposed HIGH exception expires 2027-01-21 or earlier on changed digest/advisory/configuration; no approval today.
- Qdrant 25 Node dashboard dependency observations: dashboard returning 404 verified on isolated variant. No public exposure of collection API. Exact aggregate image linkage, command inventory, dashboard negative, and individual advisory review required; do not treat 404 by itself as proof of no backend Node code execution. Propose narrow mitigation after evidence, not approval now.
- Remaining 42 observations are six SQLite CVEs (119373, 119374, 119379, 119586, 154739, 154740 of 2026) and ACL CVE-2026-54369 across five backends plus Qdrant. Source search finds no application SQLite/FTS5/session changeset or arbitrary SQLite-file input; PostgreSQL parameterized SQL and transcript text/JSON only. [Debian SQLite tracker](https://security-tracker.debian.org/tracker/source-package/sqlite3) and [ACL advisory](https://security-tracker.debian.org/tracker/CVE-2026-54369). Need exact dependency/linked call path evidence; ACL requires privileged caller and attacker-controlled symlink. Backend nonroot and no-new-privileges strongly constrain that path, but Qdrant runtime privileges and linked library call paths still need review. Do not grant exception now. No supported stable vendor fix established for these installed Debian versions. Avoid unsupported distro/package jumps.

**Owner decision:** no blanket exceptions. Review exact observation, image immutable digest, advisory, prerequisite, runtime and control evidence, named approvals/expiry. Proposed rows are not active; raw counts remain visible and strict aggregate gate still fails on any findings. New image digest invalidates old proposals; do not activate until explicit owner approval and independent review of exact rebuilt image.

## Release checklist and tomorrow's deployment (2026-12-23 IST; approval required)

1. Push only security/production-remediation. Require all six differential jobs, five selected variant jobs, actual signed Redis execution, authenticated persistence/restart, PostgreSQL 63 tests, TLS routes, Qdrant five collection tests and dashboard 404. Require exact new scan reports and resolve every reachable or unmatched finding. Current strict gate is still active; user approval plus independently reviewed exact exception records required before any alternative gate may be activated.
2. On an isolated Linux runner, complete all 16 Ollama parity probes and actual Qdrant/Ollama 1024-dimension embedding round-trip. Preserve Ollama 0.40.25/model digests. Record exact image IDs and immutable deployable digest; do not treat a mutable tag or new build as equivalent. Publish/transfer exact scanned custom image identities only with owner authorization, or repeat scan and risk review on VM builds before startup.
3. On explicit owner approval to resume Azure, keep public ingress closed and application writers stopped. Inventory old image/volume IDs and schema revision. Backup original PostgreSQL and consistent Redis/Qdrant volumes; test restore in new volumes. Do not attach a new PostgreSQL base to an existing production data directory without a restore and locale/extension/schema verification. Redis AOF copy must recover queues unchanged. Independently check a copy of original Qdrant 1.12 storage using old image; only if zero collections/points and no application indexing data, use fresh candidate volume and retain original. Otherwise use tested sequential migration on copies. Do not alter original volume metadata, production credentials, model storage or ingress security.
4. Only after the evidence and owner-reviewed deploy override exist, use existing 0600 .env.production.local; never print it. The CI overlay is not the production overlay. Owner-reviewed deployment override must map verified exact image digests and fresh restored candidate volume names (external volumes; retain originals). Validate using:
   ```bash
   dc=(docker compose -p converra-production --env-file .env.production.local -f docker-compose.production.yml -f /secure/path/reviewed-deployment.override.yml)
   "${dc[@]}" config --quiet
   "${dc[@]}" config --images
   # Compare exact IDs/digests with reviewed evidence; only approved images may be loaded/pulled.
   "${dc[@]}" up -d --no-build --wait postgres redis qdrant ollama
   "${dc[@]}" run --rm --no-deps schema-check
   "${dc[@]}" run --rm --no-deps model-check
   ```
   Existing schema through 0021; do not rerun migrations automatically. For model parity generation (only separately authorized; clients stopped), run model-check with python /app/backend/scripts/verify-models.py --allow-generation against the pinned existing model artifacts and reviewed candidate; then model-check normally. Never pull unverified new model digests.
5. Private live acceptance after schema/model/restore checks pass: start the exact approved services with `"${dc[@]}" up -d --no-build --wait --wait-timeout 300` only while public ingress remains blocked. Verify Google login, refresh/logout, owner isolation, six agents, tasks and correction, RAG, revision-aware indexing, signed outbox/Celery retry, follow-up approval/Gmail duplicate prevention, persistent restart and backups. No public ingress or main merge without separate approval. Rollback before writes: stop new services and point reviewed override to untouched original images/volumes; after writes, reconcile data first. Never run down -v, prune or volume rm.

Local constraints: Docker API permission denied; no live container/build/Trivy execution claimed; Compose syntax and workflow structure validated; seven focused offline tests passed. CI rerun and final deployment approval pending.
