# Converra production security review · 6d738e8

**Hold public startup.** This is a local candidate. No Azure access, production migration, secret change, push or deployment was performed.

## Baseline

The ten supplied Trivy tables reconcile to 1,154 observations (1,075 HIGH and 79 CRITICAL), 369 package/identifier pairs and 260 distinct advisory IDs. See [converra-security-inventory.csv](converra-security-inventory.csv). The variant_details column preserves per-image installed versions, severity, fix and status across distributions and multiple installed versions. The scanner's fixed status means a fix was listed for that package stream. It does not mean it was applied. Vendor lookup links are research pointers, not individually confirmed advisories. Scanner totals, including merged cells, were checked separately per target. Reachability is based on source and packaging, without binary tracing. All unresolved entries remain on hold pending scan or review.

| Baseline image | HIGH | CRITICAL | Candidate HIGH | Candidate CRITICAL |
|---|---:|---:|---|---|
| converra-gateway:local |156|11|pending|pending|
| converra-meeting:local |156|11|pending|pending|
| converra-ai:local |156|11|pending|pending|
| converra-search:local |156|11|pending|pending|
| converra-worker:local |156|11|pending|pending|
| converra-frontend:local |74|3|pending|pending|
| postgres:16.2-alpine |13|1|pending|pending|
| redis:7.2.7-alpine |85|6|pending|pending|
| qdrant/qdrant:v1.12.5 |121|14|pending|pending|
| ollama/ollama:0.40.25 |2|0|pending|pending|

## Changes and remaining risks

* Five shared Python images each had 158 Debian and nine Python findings. Python 3.12.10 slim Bookworm moves to 3.12.16 slim Trixie with package upgrades, preserving non-root UID 10001. The Node build stage moves to 22.24.0 Debian. The public Nginx runtime moves from 1.28.0 Alpine to 1.30.9 Debian with OS upgrades and a loopback curl health probe. Public HTTP and TLS processing warrants blocking until the edge image is verified. See [Nginx advisories](https://nginx.org/en/security_advisories.html). No TLS validation changes for external clients.
* FastAPI 0.115.6, Starlette 0.41.3 and python-multipart 0.0.20 move to 0.168.4, 1.11.2 and 0.0.37. These exceed the reported fixes and [FastAPI's 0.163.2 security floor for newer releases](https://github.com/fastapi/fastapi/security/advisories/GHSA-f56c-v883-vx8r). Preserve the 2 MiB ingress cap. Tests use FastAPI's effective route contexts to include nested routers and still assert the original paths and dependencies.
* [CVE-2026-85394](https://github.com/advisories/GHSA-3qf3-8w2g-rqmx) affects python-jose through 3.5.0, including after the CVE-2024-33663 fix. Replaced 3.3.0 with PyJWT[crypto] 2.15.1, pinned cryptography 49.0.0 and removed the jose dependency on ecdsa. Confirm both old packages are absent in fresh images. Gateway access uses HS256 only, a dedicated string secret, exp/iat/sub, access purpose and persisted Google-linked user. Google ID tokens remain independently verified by google-auth with client ID, nonce, verified email and authorized party checks. Internal principals and outbox publication accept only RS256 using typed RSA keys of at least 2048 bits. Job, indexing and cleanup verification retain explicit RS256, RSA checks and exact purpose, audience, issuer, identity, lifetime and envelope checks. Background-job leeway uses the PyJWT argument. The indexing time estimate reads exp only after verify_indexing_owner_id succeeds on the same credential in search-service/app/routes/search.py. It cannot grant authorization. Public authentication is blocked pending complete regression results.
* [PostgreSQL 16.16](https://www.postgresql.org/support/security/16/) and [Redis 7.2.17](https://github.com/redis/redis/releases/tag/7.2.17) remain within their existing series. Both use pinned Debian Bookworm images. Redis retains AOF, noeviction, password, broker DB 1 and cache DB 0. Its 64 Go findings belong to the gosu startup binary. They require checking binary reachability separately from Redis wire commands. Private networking limits access but does not eliminate lateral risk. Rehearse UID/GID, directory permissions, AOF recovery, PostgreSQL locale/collation and extension compatibility on isolated restored copies before promotion. Never assume Alpine musl data can be mounted safely under glibc.
* [Qdrant](https://qdrant.tech/documentation/upgrades/) 1.12.5 has 71 Debian and 64 Node findings. The dashboard is private with no Nginx route. Packaging alone cannot prove that vulnerable JS executes. [Upstream still reports dashboard fixes pending](https://github.com/qdrant/qdrant/issues/12191). The 1.20.4 candidate is restricted to an isolated overlay. Production retains 1.12.5 and client 1.12.1 pending sequential migration and SDK testing. Directly attaching 1.20.4 to 1.12 storage is unsafe. Block until the data rehearsal and rescan pass. Check [server advisories](https://github.com/qdrant/qdrant/security) separately from OS and UI findings.
* Ollama login and passwd share [CVE-2026-150246](https://ubuntu.com/security/notices/USN-9867-1). This requires local access and privileged account utility invocation with a controlled argument. No app path was identified. The private endpoint and no-new-privileges reduce exposure. The separate candidate keeps Ollama 0.40.25 and upgrades just those packages to at least 1:4.13+dfsg1-4ubuntu3.4. Block promotion until Linux parity and rescan. No model or evidence changes.
* Upstream registry index digests are in the Dockerfiles, Compose and isolated overlay. They are candidate inputs, not proof of deployed identity. The local application image IDs, immutable pushed manifests and full Linux dependency freeze are pending. OS updates and transitive dependencies can change. Promote only the exact scanned artifacts.

## Verification and handoff

Local frontend 196/196, typecheck, production bundle with both AI flags, pip check, Python syntax, production and candidate Compose validation, diff check and Alembic head 0021_task_owner_edit_tracking passed. Direct synthetic JWT checks passed 3 positive and 7 negative cases. The first restricted test run had 64 passes and 14 failures, including 13 Windows asyncio socketpair failures and one FastAPI route enumeration failure. Route introspection was updated. Automatic approval review blocked completion of subsequent tests and guarded disposable PostgreSQL attempts because an unexpected external telemetry request had unidentified content. No final pass or temporary cluster shutdown is confirmed. Docker engine/Buildx and Git Bash access failed locally. Trivy was unavailable. The scan script is unexecuted.

Use a fresh, non-production Linux amd64 CI runner with Docker Compose v2, Bash, Python 3.12, Node 22, jq and verified Trivy. No production env file, secrets, sockets from other hosts or data mounts. Deny outbound telemetry at the runner. Permit only required package, registry and security database downloads. Preserve all logs privately without environment dumps.

1. In a disposable checkout test the production pins first. For the Qdrant 1.20 candidate, in a second disposable checkout change only qdrant-client==1.12.1 to qdrant-client==1.20.1 before running the same tests and image script. Record the candidate diff. The overlay alone does not change the SDK. Promote that client pin only after the server reaches the tested minor. Run each checkout in a separate runner.

~~~bash
set -euo pipefail
python -m pip install -r requirements.txt pytest==8.3.4
python -m pip check
python -m pytest backend/tests -q --junitxml=backend.xml
python -m alembic heads
(cd frontend && export VITE_GATEWAY_API_URL=/api/v1 VITE_ANSWERS_ENABLED=1 VITE_TASK06_LONG_ANSWER=1 && npm ci && npm run test && npm run typecheck && npm run build)
docker compose --env-file infrastructure/production/.env.example -f docker-compose.production.yml config --quiet
bash -n scripts/verify-security-images.sh
bash scripts/verify-security-images.sh
~~~

2. Run the PostgreSQL job from .github/workflows/verification.yml on an empty runner with its existing disposable credentials, distinct application URL, host/port/database guards and migration step. Substitute the pinned production PostgreSQL 16.16 image for its 16.2 service. With RUN_POSTGRES_INTEGRATION=1 run all nine guarded files using the following command. Keep unrelated integration switches off.

~~~bash
python -m pytest -q $(git grep -l RUN_POSTGRES_INTEGRATION -- backend/tests) --junitxml=postgres.xml
~~~

3. Archive the scan script's printed directory even on failure. Exit 1 after counts means review findings. A missing report, skipped target, build failure or scan failure also blocks. For every residual record image ID, advisory, fixed release, loaded component, attacker input, required privilege, controls, owner and decision. Check current advisories for server binaries even if Trivy lists only OS packages. No ignore lists or ignore-unfixed. Record docker image inspect IDs, registry digests after authorized publication and pip freeze from each exact backend image. Compare to baseline by package and ID. A distro change requires reassessing vendor status. No zero-count inference from source edits.

4. On the isolated runner only, use a fresh project and synthetic volumes. Test Qdrant using a loopback-only ephemeral container port and the repository guards.

~~~bash
docker compose -p converra-security-ci --env-file infrastructure/production/.env.example -f docker-compose.production.yml -f infrastructure/production/security-candidates.yml build qdrant
qimage=converra-qdrant:security-candidate
qid=$(docker run -d -p 127.0.0.1:16333:6333 "$qimage")
curl --retry 20 --retry-connrefused --retry-delay 1 -fsS http://127.0.0.1:16333/readyz
export QDRANT_URL=http://127.0.0.1:6333 QDRANT_COLLECTION_NAME=meeting_chunks_qwen3_v1
export QDRANT_INTEGRATION_URL=http://127.0.0.1:16333 QDRANT_INTEGRATION_EXPECTED_HOST=127.0.0.1 QDRANT_INTEGRATION_EXPECTED_PORT=16333
RUN_QDRANT_INTEGRATION=1 RUN_QDRANT_QWEN3_COLLECTION_INTEGRATION=1 python -m pytest -q backend/tests/test_qdrant_integration.py backend/tests/test_qdrant_qwen3_collection_integration.py
docker stop "$qid"
~~~

5. On a separate isolated Linux runner with the scanned images and sufficient memory, use only fresh project volumes. Pull models only there. Fail on any change to the expected digests, tokenizer identity, 1024 dimensions, reviewed checksum or any of the 16 probes.

~~~bash
dc=(docker compose -p converra-parity-ci --env-file infrastructure/production/.env.example -f docker-compose.production.yml -f infrastructure/production/security-candidates.yml)
"${dc[@]}" up -d --no-build --wait ollama
"${dc[@]}" exec -T ollama ollama pull llama3.2:3b
"${dc[@]}" exec -T ollama ollama pull qwen3-embedding:0.6b
"${dc[@]}" run --rm --no-deps model-check python /app/backend/scripts/verify-models.py --allow-generation
"${dc[@]}" run --rm --no-deps model-check
"${dc[@]}" stop ollama
~~~

## Azure promotion after separate owner authorization

Keep public ingress and application writers stopped. Preserve the existing VM, DNS, TLS, OAuth registration, secrets, Compose project and all original volumes. Validate with scripts/production.sh validate. Inventory actual running image IDs and volume mappings. Take encrypted backups, a PostgreSQL custom-format dump and consistent stopped-service snapshots. Prove restoration into new isolated volumes before making changes. Retain originals untouched for rollback.

Rehearse PostgreSQL 16.16 logical restore to a fresh compatible cluster on a separate volume, verify roles, locale, indexes, extension versions, schema head and counts. Check Redis on a separate restored AOF copy with matching permissions, queue depths, durability, restart and signed synthetic task execution. Keep production consumers disconnected during rehearsal. Use separate working copies of Qdrant storage, upgrade through the newest verified patch of each 1.13, 1.14, 1.15, 1.16, 1.17, 1.18 and 1.19 release before 1.20.4. Record each digest before use. Stop at any failed step. Check readiness, collection counts, 1024-dimensional cosine configuration, payload filters and owner-isolated retrieval after each step. Never downgrade a converted volume. Use the old binaries with untouched originals for rollback before accepting writes.

Only after review promote the tested SDK, exact scanned images and verified new volume mappings via an owner-reviewed deployment override. Do not apply the CI overlay to Azure. Keep the existing model volume and parity evidence intact. Run schema-check and model-check without generation before any startup authorization. Do not run data, models, migrate, start, down -v or prune as part of this review. Require separate authorization for public startup. Verify TLS, OAuth, owner access, worker pacing, retry, approval and rollback before opening traffic. Once writes resume, reconcile state before any rollback.

## Exact working-tree changes

- `backend/ai-service/app/auth.py`
- `backend/gateway-service/app/auth/dependencies.py`
- `backend/gateway-service/app/auth/jwt.py`
- `backend/gateway-service/app/config/settings.py`
- `backend/meeting-service/app/auth/dependencies.py`
- `backend/search-service/app/auth/dependencies.py`
- `backend/shared/security/background_job_authorization.py`
- `backend/shared/security/internal_principal.py`
- `backend/shared/security/rsa_keys.py`
- `backend/shared/security/service_principal.py`
- `backend/shared/security/transcript_index_cleanup_authorization.py`
- `backend/shared/security/transcript_indexing_authorization.py`
- `backend/tests/test_auth_routes.py`
- `backend/tests/test_config.py`
- `backend/tests/test_current_user_dependency.py`
- `backend/tests/test_indexing_search_flow.py`
- `backend/tests/test_internal_principal.py`
- `backend/tests/test_meeting_routes.py`
- `backend/tests/test_outbox_celery_publisher.py`
- `backend/tests/test_outbox_publication_boundary.py`
- `backend/tests/test_phase9_2_job_authorization.py`
- `backend/tests/test_phase9_celery_boundary.py`
- `backend/tests/test_semantic_search.py`
- `backend/tests/test_transcript_indexing_outbox.py`
- `backend/tests/test_transcript_indexing_worker_search_composed.py`
- `backend/tests/test_transcript_routes.py`
- `backend/tests/test_user_routes.py`
- `docker-compose.production.yml`
- `docs/engineering/evidence/converra-production-security-remediation.md`
- `docs/engineering/evidence/converra-security-inventory.csv`
- `infrastructure/docker/frontend.Dockerfile`
- `infrastructure/docker/ollama-security.Dockerfile`
- `infrastructure/docker/production.Dockerfile`
- `infrastructure/production/security-candidates.yml`
- `requirements.txt`
- `scripts/verify-security-images.sh`
