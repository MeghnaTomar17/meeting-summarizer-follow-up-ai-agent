# Security closure evidence — 2026-12-22

**HOLD.** [Run 50888829741](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/50888829741), branch `security/production-remediation`, local and remote commit `0acc3816f1d1def308cd3bf82903aa46b024ca35`; main `6d738e87cd1eee5b1d2717d7c8c9003e1102db4b`. Work is isolated at `D:/workspace/converra-security-candidate`. All 12 artifact archives match GitHub's published SHA-256. Complete run logs downloaded, locally hashed; extracted evidence at `D:/workspace/converra-ci-50888829741`. Artifact IDs and checksums in `security-artifact-manifest-0acc381.tsv`. Trivy 0.77.0 with DB updated 2026-12-21 19:15 UTC. Ten report JSON image IDs match counts.tsv. IDs are local image configuration digests, not deployable registry manifest digests.

## Verified CI results

| Job | Result |
|---|---|
| baseline backend | 1283 passed, 71 skipped (1354 total) |
| candidate backend | 1290 passed, 71 skipped (1361 total) |
| baseline PostgreSQL | 63 passed |
| candidate PostgreSQL | 63 passed |
| baseline frontend | 196 passed, typecheck/build passed |
| candidate frontend | 196 passed, typecheck/build passed |
| PostgreSQL Alpine 16.16 variant | 63 passed, scan 29 HIGH/1 CRITICAL |
| Redis Alpine 7.2.17 variant | 8 passed, authenticated persistence/restart, scan 0/0 |
| Redis Bookworm 7.2.17 variant | 8 passed, authenticated persistence/restart, scan 9/1 (unselected) |
| Nginx Alpine slim variant | TLS/SPA/OAuth callback/redirect/health passed, scan 0/0 |
| Qdrant patched variant | 5 passed, 1 actual Ollama embedding probe skipped, dashboard 404; scan 75/0 |
| aggregate images | all ten built and scanned; strict exit 1, 399 HIGH/1 CRITICAL |

All image-level counts below are from aggregate, not alternative variants. Prior selected-image evidence from dcae593 was 415 HIGH/1 CRITICAL. The last Alpine package changes removed 16 HIGH in total.

| Image | Prior selected HIGH/CRITICAL | 0acc381 HIGH/CRITICAL | After new changes |
|---|---:|---:|---|
| gateway |59/0|59/0| not scanned |
| meeting |59/0|59/0| not scanned |
| AI |59/0|59/0| not scanned |
| search |59/0|59/0| not scanned |
| worker |59/0|59/0| not scanned |
| PostgreSQL |32/1|29/1| not scanned; aim 0/0 |
| Qdrant |75/0|75/0| not scanned |
| Redis Alpine |13/0|0/0| unchanged recipe |
| frontend/Nginx Alpine |0/0|0/0| unchanged recipe |
| Ollama |0/0|0/0| unchanged recipe |
| total |415/1|399/1| not verified; if only all gosu findings clear, 370/0 |

## Root cause and narrow changes

All 30 PostgreSQL findings are Go standard-library observations in `/usr/local/bin/gosu`, version 1.20.0 built with go1.24.6; not PostgreSQL server or libpq findings. The critical CVE-2025-68121 concerns TLS session resumption after mutation of certificate authority configuration ([Go advisory](https://pkg.go.dev/vuln/GO-2026-4337)); gosu is a privilege-drop/exec helper, not a TLS client or listener ([upstream security policy](https://github.com/tianon/gosu/blob/HEAD/SECURITY.md)). Do not request an exception for this patchable finding. Same official PostgreSQL 16.16/Alpine 3.25 base and same [gosu 1.20 source commit](https://github.com/tianon/gosu/commit/29b939aa5bd4dc588af765b8248f6e39150d2565) are retained. The [Go 1.26.12 release](https://go.dev/doc/devel/release) covers latest scanner fixes dated Dec 8; [official download checksums](https://go.dev/dl/) are checked for amd64/arm64. Only static gosu output enters runtime, with build-info checks for source commit, Go version and unchanged dependency versions; no builder tools enter image. Build checks privilege drop and exit status; variant checks identity and all 63 integrations. No binary replacement is claimed successful before Linux CI.

DNS warnings at `0_security-variant-evaluation (postgres-alpine).txt:720-721` and `11_images.txt:1752-1753,1778-1779` are from inventory queries on isolated/no-network containers, not the package install. Exact aggregate packages show PostgreSQL busybox/binsh/ssl_client 1.38.0-r13 (minimum r12), frontend 1.37.0-r35 and Redis 1.37.0-r24. Inventory queries now explicitly use `apk --no-network info -vv`. PostgreSQL build retries `apk update` and fails if no attempt succeeds; installed versions and repository policy logged. Offline inventory is not patch availability evidence. No new clean-image recipe changes.

## Remaining findings and proposed risk dispositions

`security-residual-observations-0acc381.csv` lists every observation, exact image configuration ID, distribution, scan target/binary location, installed/fixed versions, advisory, prerequisites, controls, proposed expiry, approval status. `security-residual-deduplicated-0acc381.csv` groups by CVE/package/version/binary or available target/distribution/type: 400 observations, 114 groups, 73 CVEs. When Trivy has no binary path, the record explicitly says so rather than guessing. The previous independently reviewed per-finding dispositions are carried forward with new image IDs, not approvals. 30 remediate/rescan, 309 proposed non-applicable (including six CLI-only SQLite observations), 25 proposed mitigated, 36 review required. All are NOT_APPROVED. Proposed expiry 2027-01-21 for high-risk review/proposals; critical is not eligible for an exception here. The actual rebuilt IDs require a fresh disposition match; any new finding is blocked. Full scan policy remains unchanged.

SQLite 3.46.1-7+deb13u2: six CVEs, each on five backends + Qdrant. Debian stable tracker confirms vulnerable/not fixed for CVE-2026-119373/-119374/-119379/-119586/-154739/-154740. First three require FTS5 or external session changeset; latter two FTS5 malicious SQL/index; 119586 is SQLite shell recovery piped to sqlite3, absent executable on exact images. Each has separate advisory and prerequisite in CSV. No app SQLite/FTS5, arbitrary SQLite SQL or SQLite file ingestion found; asyncpg PostgreSQL and text/JSON contracts. Do not remove CPython's libsqlite3 dependency; Qdrant ldd from actual variant has no libsqlite3, but lack of linkage alone does not prove no dynamic/static route. Collect apt reverse dependencies, CPython _sqlite3 ldd/version and exact Qdrant linkage with revised image script, plus review import/caller reachability. No stable channel patch for all six verified; no testing/unstable cross-distribution upgrades.

ACL CVE-2026-54369: libacl1 2.3.2-2+b1. [Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-54369) says trixie vulnerable, forky/sid 2.4.0-1 fixed; stable point release planned, fix adds ABI. Requires privileged caller and attacker-controlled pathname/symlink. All five exact backend images run UID 10001, CapEff=0, NoNewPrivs=1. Qdrant variant actually runs root (bash entrypoint and native binary), no direct libacl ldd, private network, no-new-privileges; cannot infer non-applicability solely from those facts. Retain coreutils dependency and existing storage ownership; review path callers/reverse dependencies, particularly Qdrant root, before any exception. No verified supported fixed stable package. Do not change user ownership blindly on existing volume.

Other Debian findings: no scanner FixedVersion for any of 59/backend or 50/Qdrant OS findings. Previous advisory-specific prerequisites/control dispositions retained; these are upstream-unfixed **in this scan**, not proof that all vendor channels have no patch. Recheck supported vendor channels before approval. Qdrant 25 npm findings (22 tar, 3 react-router) report fixes, but exact Node/npm command inventory absent, dashboard 404 and native binary process/private network. Upstream dashboard bundle rather than a Converra npm runtime; verify actual asset/package paths and final dashboard negative. Do not delete scanner metadata or unsafe patch vendor internals; proposals only. See prior review dcae593 for vendor-specific rows; no approved exceptions, no threshold changes.

## Local verification and next CI

`git diff --check` and production Compose config --quiet passed. Focused offline suites (`test_docker_compose_security.py`, `test_phase9_3_redis_celery.py`) 13 passed/1 intentionally skipped live integration with telemetry disabled. Local Docker API permission denied; Git Bash syntax invocation fails Windows MSYS permission 0xC0000022. No local rebuild/rescan, no database, no test of actual replacement binary. All prior regression results are for 0acc381, not modified worktree. No app code changed. No commit or push yet.

After owner review, commit the exact reviewed paths and push only `security/production-remediation`. Workflow triggers on branch push; check all six functional jobs, all five variants and ten-image gate. On a fresh Linux runner use `bash -n scripts/verify-security-images.sh && bash -n scripts/verify-security-variants.sh`, `bash scripts/verify-security-images.sh`; GitHub jobs provide the isolated variant runner environment. Download and verify fresh artifacts. An aggregate gate still failing on raw findings is expected if approved dispositions have not been implemented; it is not a release pass. No exceptions activated. Scope approvals to CVE/package/version/exact deployable image digest with expiry and controls, never suppress severity. Retain raw counts.

Before deployment: exact final successful patch verification, evidence-based disposition of every residual (especially Qdrant root ACL and SQLite runtime), explicit approval and digest-bound risk gate, all 16 Ollama probes and actual Qdrant/Ollama embedding round-trip, guarded data recovery and private live functional acceptance. Existing Azure resources and volumes untouched. Follow `security-final-verification-dcae593.md` controlled rollout instructions: keep ingress blocked, independently verify Qdrant old volume empty on a copy before selecting fresh candidate volume (original preserved); otherwise compatible migration on copies; preserve credentials, models, PostgreSQL 16 and restore checks. No merge or public start without explicit approval.
