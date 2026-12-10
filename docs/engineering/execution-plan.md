# Engineering Execution Plan — MannerAI Meetings Platform

**Roadmap authority:** roadmap.md. The repository defines Phases 0–24; do not invent Phase 25.
**Git baseline:** the initial roadmap and engineering handoff checkpoint on main in the original history. This documentation task is not authorized for push.
This plan is a dependency-ordered strategy, not a replacement roadmap or a completion claim.

## 1. Audit summary and evidence boundary

### Phase inventory

| Phase | Roadmap status | Audit classification | Evidence and remaining scope |
|---|---|---|---|
| 0 Product Definition | Complete | COMPLETE (documented scope) | Product vision and scope are in roadmap.md. |
| 1 Architecture Design | Complete | COMPLETE (documented architecture) | Service boundaries and design decisions are documented. |
| 2 Backend Foundation, including 2.7 repositories and 2.8 service layer | Complete / scoped complete | COMPLETE FOR CURRENT DOMAIN SCOPE | ORM, repositories, services, shared config/logging/errors exist; later migration/live work is separate. |
| 3 Meeting API | Complete | COMPLETE FOR IMPLEMENTED CONTRACTS | Meeting/transcript/domain routes exist; deployment is not implied. |
| 4 Authentication & Authorization | Complete | COMPLETE FOR IMPLEMENTED OWNER CONTRACTS | JWT/session, Gateway auth, signed service principals and owner filters exist; deployed key provisioning and adversarial verification remain open. |
| 5 Meeting Domain MVP | Complete | COMPLETE FOR CURRENT DOMAIN SCOPE | Meetings, transcript revisions, domain results and migrations exist. Persistent DB compatibility remains unknown. |
| 6 AI Service Foundation | Complete | COMPLETE AS FOUNDATION | Provider-neutral agents/orchestration and typed outputs exist. Real generation remains blocked by Phase 7.1. |
| 7 AI Meeting Intelligence Integration | In progress | PARTIALLY COMPLETE / NOT VERIFIED | Processing and mapping exist. Real Ollama generation is fail-closed; exact tokenizer/request parity, runtime context/output policy, assignee identity and recipient policy remain unresolved. |
| 8 Background Processing | In progress | PARTIALLY COMPLETE / NOT VERIFIED | Atomic submission, outbox, bounded retry, ambiguity recovery, one-shot relay and separate polling dispatcher exist. Live publication/consumption is unverified. |
| 9 Redis & Celery Production Integration | In progress | PARTIALLY COMPLETE / NOT VERIFIED | Celery app, task modules, signed jobs, DB lifecycle and Worker HTTP API exist. A separate consumer is required; deployed consumption and PostgreSQL lease behavior are not established. |
| 10 Vector Search & RAG | In progress | PARTIALLY COMPLETE / NOT VERIFIED | Qwen adapter, versioned collection, owner-filtered retrieval, revision-bound index/cleanup jobs, tombstones and reconciliation exist. Historical isolated tests exist; deployed service and persistent migration state are unverified. |
| 11 Search Service | In progress | PARTIALLY COMPLETE | Search/index APIs and provenance exist. Search quality, application-level provider execution and deployed composition need verification. |
| 12 Cross-Meeting Intelligence | In progress | PARTIALLY COMPLETE / GENERATION BLOCKED | Evidence retrieval/citation checks exist. Evidence exploration is not a generated answer; generation is blocked by the budget gate. |
| 13 Analytics | In progress | PARTIALLY COMPLETE | Owner-scoped APIs/charts exist. Completion history is not persisted, so historical task-completion trend is unavailable; PostgreSQL query behavior needs guarded verification. |
| 14 Frontend | In progress | PARTIALLY COMPLETE / VISUAL REVIEW NOT VERIFIED | Authenticated pages, transcript import, details, search, intelligence, analytics and settings exist. 82 frontend tests, typecheck and build passed; no browser screenshots or deployed API flow are established. |
| 15 Gateway Integration | Partially complete | PARTIALLY COMPLETE / LIVE PATH NOT VERIFIED | Public API and mocked boundaries exist. Deployed Gateway→Meeting/Search/AI integration remains open. |
| 16 Gmail Integration | Not started | NOT IMPLEMENTED | No Gmail OAuth/provider/send workflow. Requires product approval for scopes, account linking, revocation, owner confirmation and secret handling. |
| 17 Production Quality | Partially complete | PARTIALLY COMPLETE | Logging, health, validation, ownership and reliability foundations exist. Metrics, key lifecycle, rate limiting, adversarial review, performance/load and deployed failure evidence remain. |
| 18 Testing | Ongoing | PARTIALLY COMPLETE | Unit/mock, guarded DB/Qdrant, and frontend tests exist. Deployed E2E coverage is absent. Managed-runner backend discovery stalled before assertions; inconclusive. |
| 19 Docker & Local Platform | Deferred | DEFERRED / PARTIALLY CONFIGURED | Compose defines infrastructure/APIs and outbox dispatcher, but no Celery consumer service. Default Compose has persistent volumes/development defaults; it is not an isolated test target. |
| 20 Infrastructure & Deployment | Not started | NOT IMPLEMENTED | No verified reproducible deployed environment or deployment pipeline is established. |
| 21 Resume-Level AI Enhancements | Not started | NOT IMPLEMENTED (planned enhancement) | Speaker analytics, sentiment, risk extraction, deadline intelligence and recurring issue detection are roadmap items, not current behavior. |
| 22 Documentation | Ongoing | PARTIALLY COMPLETE | Architecture/runbooks exist, but README.md is stale and contradicts current code/roadmap. |
| 23 Engineering / Problem-Solving Log | Ongoing | PARTIALLY COMPLETE | Engineering log is extensive; continue recording decisions and evidence. |
| 24 Portfolio Preparation | Not started | NOT IMPLEMENTED | Portfolio demo/architecture presentation remain future work. |

### Product-wide findings

**Implemented with offline evidence:** authenticated registration/login and owner-scoped service contracts; meeting/transcript APIs; atomic submission contract; result mapping/persistence contracts; Search provider/Qdrant repositories; frontend pages/import parsing. Unit/mock evidence does not prove deployed integration.

**Partially implemented:** durable background processing and indexing; AI result persistence; cross-meeting evidence; analytics; Gateway routes; responsive UI. The separate Celery worker command exists, but run-service worker starts only the Worker HTTP API. Compose has no Celery consumer service.

**Blocked or unverified:** real AI generation; exact model/request tokenizer parity and budget fit; active task consumer/event consumption; persistent PostgreSQL migration version; deployed service authentication; live application-level Qdrant indexing/retrieval; browser-rendered visual/accessibility review; Gmail.

**Known documentation defect:** README.md claims an older Phase 11 checkpoint, says indexing is only synchronous, lists TailwindCSS, and describes OpenAI as the AI provider. Current frontend package uses React/Vite and styles.css; roadmap/source describe durable revision-bound indexing, local Qwen embeddings, and Phase 10 in progress. Correct README after verifying commands.

**No application defect is confirmed by this static audit.** “Pending / AI Queued” does not prove Redis accepted a message. The reported redis-cli LLEN celery command uses Redis DB 0 by default; Compose CELERY_BROKER_URL uses DB 1. In addition, worker_queue/celery_app.py does not set task_routes/task_queues/task_default_queue and send_task calls do not pass a queue. Do not infer runtime queue name from a Redis key; inspect effective Celery configuration and active_queues. The Celery app uses backend=None and tasks ignore results, so lifecycle/status is stored in PostgreSQL. Compose's CELERY_RESULT_BACKEND setting should be reconciled with this code.

## 2. Sequential execution phases

Run phases in order. Begin each with git status, branch/HEAD/upstream, roadmap section and target files. Do not begin the next phase until the owner explicitly approves it after reviewing the prior phase report, even if the next phase appears independent. Stop if unrelated or ambiguous changes exist.

### Phase 1 — Diagnose and establish the durable processing consumer

**Status (2026-12-01): COMPLETE** — see docs/engineering/project-handoff.md update and docs/operations/run-and-unblock-processing.md.

**Priority:** Critical | **Complexity:** Medium | **Type:** Bug investigation, integration, deployment/configuration, tests
**Blocking dependency:** Exact intended local/test broker and DB identity; no persistent target without approval.

**Current state:** Meeting submission stores job/idempotency receipt/outbox atomically. The Meeting-owned dispatcher publishes signed envelopes. Worker Service HTTP health on 8004 is FastAPI/Uvicorn. scripts/run-service.ps1 worker launches that API, not a Celery consumer. Compose defines worker-service and outbox-dispatcher but no consumer. The consumer command is in docs/architecture/project-foundation.md. Task names: mannerai.process_ai_job, mannerai.index_transcript_job, mannerai.cleanup_transcript_index_job; imports are in backend/worker-service/worker_queue/celery_app.py.

**Mandatory read-only stop/go boundary:** Begin Phase 1 without changing runtime state. Perform these steps in order:
1. Inspect Git status, branch, HEAD and upstream; note user changes and do not overwrite them.
2. Inspect effective Celery broker configuration without printing credentials or reading unrelated secrets. Confirm the exact intended environment.
3. Confirm broker host, port and logical Redis DB for that environment. Do not assume DB 0 or use localhost/default Compose resources without confirming identity.
4. Inspect Celery registered tasks, active workers and active queues using read-only inspection. Never infer queue names from Redis key names.
5. Trace outbox publication and the PostgreSQL job lifecycle using read-only source/runtime inspection. Do not consume, retry, republish or modify the user's existing queued meeting/job.
6. Identify the exact point where processing stops, supported by evidence; distinguish a persisted queued status from confirmed broker publication and consumer execution.
7. Report findings and propose the smallest safe correction.
8. Stop and obtain explicit owner approval before starting a Celery consumer, changing runtime configuration, publishing synthetic jobs, or running tests that mutate infrastructure.

Do not print secrets, signed principals, task payloads or transcript contents. Preserve existing outbox acknowledgment, retry, idempotency and lease semantics.

**Tasks after approval:** trace submit→outbox commit→dispatcher claim→authenticated publish→Celery→consumer→lifecycle/result→owner status; verify effective queue configuration and resolve the DB0-versus-DB1 diagnostic; decide whether a distinct Celery process belongs in Compose; do not duplicate task/outbox logic.

**Relevant files:** backend/ai-service/app/celery_submission.py; backend/meeting-service/app/services/job_outbox_relay.py; job_outbox_dispatcher.py; app/outbox_dispatcher.py; backend/worker-service/worker_queue/celery_app.py; jobs/ai_processing_task.py; transcript_indexing_task.py; transcript_cleanup_task.py; jobs/runtime.py; docker-compose.yml; docs/architecture/project-foundation.md; docs/operations/deferred-live-verification.md; backend/tests/test_phase9_3_redis_celery.py.

**Acceptance:** publication/acknowledgment and consumer process/task/queue are independently observable; a synthetic disposable job is consumed and status persists under at-least-once semantics; no sensitive payload logged; HTTP and Celery health distinguished.
**Tests:** worker/Celery unit tests; opt-in backend.tests.test_phase9_3_redis_celery.LiveRedisCeleryExecutionTests only with the explicit disposable endpoint guard; persistence in separately guarded PostgreSQL tests. Use Celery inspect ping/registered/active/active_queues and Redis only after target confirmation. Never enqueue or consume a user job for diagnosis.
**Risks:** wrong Redis DB, ack ambiguity, persistent Compose volumes, signing key ownership. Guard identity is an operator allowlist, not server attestation.
**Commit:** fix(worker): run a dedicated Celery consumer
**Completion evidence:** redacted target identity, task/consumer/queue output, persistence outcome and exact tests.

### Phase 2 — Unblock AI generation only with complete budget evidence

**Status (2026-12-01): IMPLEMENTED** — exact counter and evidence gate in place; operator calibration against the real Ollama runtime is the remaining step.

**Priority:** Critical | **Complexity:** Large | **Type:** Verification/research, provider, tests, config, docs
**Blocking dependency:** Phase 1 understood; exact Ollama runtime/source/tokenizer evidence.

**Current state:** backend/ai-service/llm/token_budget.py has no approximate counter. Reserves/margins and effective context are unset. OllamaModelProvider.generate calls require_verified_fit before HTTP. Unknown identity/context/output ceiling/counter/reserve blocks generation. Request includes system/user messages, num_ctx, num_predict and optional JSON schema.

**Tasks:** prove Ollama build/llama.cpp provenance; exact count parity for messages/template/BOS/EOS/special tokens/schema/grammar/options; prove applied runtime context/output ceiling; define approved per-agent reserves/margin; test input+reserve+margin <= context. Keep gate closed for any unknown; do not use character counts, synthetic fixture parity alone or embedding tokenizer evidence.

**Relevant files:** backend/ai-service/llm/token_budget.py; ollama_client.py; model_registry.py; service settings; request/render diagnostics and tests; docs/architecture/model-context-budgeting.md if present; roadmap and engineering log.

**Acceptance:** immutable model/runtime identity, exact full-request tokenizer parity including schema, effective context/output evidence, approved finite per-agent policy, deterministic tests and unchanged fail-closed behavior.
**Tests:** focused provider/budget unit tests; no generation for count-only research. Later live generation needs separate approval and synthetic inputs.
**Risks:** runtime/template mismatch, schema accounting gaps, truncation, model tag drift.
**Commit:** feat(ai): verify exact Ollama request budget
**Completion evidence:** hashes/revisions, request audit, context/output evidence, limits and test output.

### Phase 3 — Resolve trusted identity and recipient policy

**Status (2026-12-10): COMPLETE FOR CURRENT SCOPE** — owner-confirmed assignment to current organization members; model suggestions stored separately; owner-confirmed recipients with `recipients_confirmed_at`; drafts review-only. See roadmap Phase 7.3 and docs/engineering/problems-and-solutions.md PS-057.

**Priority:** High | **Complexity:** Medium | **Type:** Product decision, domain feature, auth tests
**Blocking dependency:** owner-approved participant→user link and recipient rule.

**Current state:** date-only due dates use persisted optional IANA Meeting timezone. AI assignee names remain unresolved. User email/membership does not link a transcript speaker to an identity. Follow-up recipient needs owner review; no automatic send.

**Tasks:** obtain membership/participant/owner-assignment decision; model only approved trusted links; reject unmatched/ambiguous candidates; preserve partial success; keep drafts review-only; sending is conditional on Phase 16.

**Relevant files:** backend/ai-service/app/domain_mapping.py; shared meeting/task/follow-up schemas/models; Meeting Service repositories/services/routes; processing/mapping tests; roadmap.

**Acceptance/tests:** trusted provenance and owner authorization for every identity; unique/missing/ambiguous/unauthorized/cross-owner tests and partial success; no AI-supplied ID/email grants authorization.
**Risks:** cross-user identity disclosure or incorrect assignment.
**Commit:** feat(meetings): resolve approved participant identities
**Completion evidence:** product rule, migration/API if needed and tests.

### Phase 4 — Verify Phase 10 indexing/reconciliation safely

**Priority:** High | **Complexity:** Large | **Type:** Integration, reliability, database/vector tests
**Blocking dependencies:** Phase 1; disposable PostgreSQL/Qdrant identities; persistent migration audit before deployment.

**Current state:** Qwen3 adapter/versioned collection; revision-bound indexing/cleanup jobs; typed outbox; signed envelopes; Worker runtimes; Search deletion; tombstones and bounded reconciliation exist. Historical isolated tests are recorded, not proof of current deployment. Terminal operator requeue is not designed.

**Tasks:** inspect migrations 0011–0016 and constraints; only read alembic_version from an exact approved persistent target. Old/unknown IDs require target-specific review; never blindly stamp. Run guarded DB/Qdrant suites independently on fresh disposable targets. Test concurrency, batch bounds, lease expiry/reclaim/stale-token, deleted/superseded rows, retries/duplicate delivery. Design audited terminal recovery before adding it. Verify application embedding/retrieval without touching legacy 1536 collection.

**Relevant files:** backend/migrations/versions/0011–0016; shared transcript-index/cleanup/outbox models; Meeting repositories/services; Search indexing/vectorstore; Worker transcript jobs; backend/tests/test_transcript_work_reconciliation.py; test_transcript_indexing_*; test_transcript_cleanup_execution.py; test_qdrant*; integration_target_safety.py; docs/operations/phase10-live-integration-safety.md.

**Acceptance:** clean disposable migration upgrade; exact source cleanup preserves other owners/meetings/revisions; bounded/idempotent work; terminal failures visible; no assumptions about persistent schema.
**Tests:** offline structure/lifecycle/repository/composed tests first; then guarded PG/Qdrant modules with explicit target identity. Never use .env/default Compose target.
**Risks:** destructive downgrade fixtures, shortened revision compatibility, point loss, stale vectors, lease races.
**Commit:** test(search): verify revision-bound indexing recovery
**Completion evidence:** target guard, revision, counts, collection identity, cleanup assertions and deployed gaps.

### Phase 5 — Validate Search, cross-meeting evidence and analytics

**Priority:** High | **Complexity:** Large | **Type:** Backend correctness, API integration, tests
**Blocking dependencies:** Phase 4 data correctness; Phase 2 before generated answers.

**Current state:** Gateway/Search passes authenticated owner identity and validates sources through Meeting Service. Search returns chunk provenance. Cross-meeting evidence/citation validation exists; answer generation is blocked. Analytics APIs/charts exist; completion history is not persisted and UI discloses unavailable trend. README/API docs may be stale.

**Tasks:** verify contracts/pagination/errors/owner/currentness across Gateway→Meeting→Search; validate relevance/provenance with deterministic data; verify citations reference current authorized sources; keep evidence exploration distinct from answers; run analytics JSONB queries on disposable synthetic PostgreSQL; document chunk-level search/no title/date if API lacks them, missing completion dates and non-identity-linked speakers; fix only reproduced defects.

**Relevant files:** backend/gateway-service/app/routes/search.py and services/cross_meeting_evidence.py; Meeting cross_meeting/analytics routes, repositories and services; backend/search-service/app/routes/search.py; backend/ai-service/app/cross_meeting_answers.py; backend/tests/test_gateway_search.py; test_cross_meeting_evidence_service.py; test_analytics_service.py; test_analytics_postgres_integration.py; frontend services/pages; docs/api/README.md.

**Acceptance/tests:** no owner/revision leakage; stale/deleted sources excluded; accurate empty/error behavior; analytics equals fixture truth; no answer while gate is closed. Run mocked tests first and guarded PG analytics only on approved disposable target.
**Risks:** tenant leakage, stale citations, misleading scores/trends and DB-specific behavior.
**Commit:** fix(analytics): verify owner-scoped analytics queries
**Completion evidence:** contract matrix, expected/actual fixture and tests.

### Phase 6 — Finish frontend integration and visual/accessibility review

**Priority:** High | **Complexity:** Large | **Type:** Frontend feature, accessibility, integration, visual QA
**Blocking dependencies:** Stable APIs; browser/manual review.

**Current state:** routes cover login/signup/dashboard/meetings/details/upload/search/intelligence/analytics/settings. Upload parses bounded TXT/VTT/SRT/JSON in browser and submits normalized JSON. Settings uses email update/logout; unsupported controls are not faked. Intelligence is evidence exploration. Tests are mocked; no rendered screenshots exist.

**Tasks:** reconcile README; run test/typecheck/build; browser-inspect all routes at desktop/tablet/320–390px, capture real screenshots, fix overflow/focus/contrast/labels/async announcements/transcript readability; keyboard-check nav/forms/tabs; add only missing interaction tests; later test real Gateway integration through isolated harness.

**Relevant files:** frontend/src/routes/index.tsx; context/AuthContext.tsx; pages/services/components/ui/styles.css; frontend/package.json/tests; README.md; docs/frontend/design-audit.md.

**Acceptance/tests:** data only from contracts; clear loading/empty/error/retry/auth states; documented responsive/keyboard evidence; no fake progress/data or email sending. Run npm --prefix frontend test -- --run, npm --prefix frontend run typecheck, npm --prefix frontend run build, git diff --check. Screenshots are separate evidence.
**Risks:** regressions in redesign, stale requests, unsupported API assumptions, unverified WCAG claims.
**Commit:** feat(frontend): complete meeting workspace integration
**Completion evidence:** outputs, viewport screenshots if captured, accessibility findings and contract gaps.

### Phase 7 — Gmail integration (conditional and deferred)

**Priority:** Medium; High only if launch requires send | **Complexity:** Large | **Type:** Product decision, integration, security, tests
**Blocking dependencies:** Phase 10 verifies the core workflow; Phase 8 establishes the security/secret-management foundations; Phase 9 supplies isolated infrastructure; and the owner explicitly approves OAuth scope, account-linking, revocation, send-confirmation and secret-store policy. Do not implement Gmail before these are satisfied. Gmail may remain deferred if it is not required for the initial portfolio demonstration; do not remove Phase 16 from roadmap.md or imply that it is implemented.

**Current state:** persisted follow-up drafts and review UI exist; OAuth/provider/token/send lifecycle is absent.

**Tasks after all dependencies are approved:** approve scope; implement OAuth state/CSRF, least privilege, refresh token storage/revocation, provider adapter and draft/approved/sent/failed lifecycle; require explicit confirmation; sanitize errors; never auto-send.

**Relevant files:** roadmap Phase 16; follow-up schemas/models/APIs; Gateway integrations if approved; new provider/tests only after design.

**Acceptance/tests:** confirmed owner only; secure token lifecycle and idempotent send; mock OAuth/authorization/revocation/provider errors; isolated test account only after approval.
**Risks:** irreversible email, duplicate messages, credential/scope exposure.
**Commit:** feat(integrations): add owner-approved Gmail sending
**Completion evidence:** product approval, threat review, mock and approved sandbox evidence.

### Phase 8 — Production quality, security and performance

**Priority:** High | **Complexity:** Large | **Type:** Security, observability, performance, reliability
**Blocking dependencies:** pipeline understood. Phase 8 is split into two parts so safe baseline work can begin before Phase 9, while deployment-dependent verification waits for Phase 9.

**Current state:** structured logs/request IDs, health/readiness, owner checks, signed principals, leases and retries exist. Metrics, rate limiting, key lifecycle, adversarial review, load and deployed resilience remain.

**Part 1 — Pre-deployment production-quality baseline (may begin before Phase 9):** threat-model transcript/prompt injection and tenant boundaries; review authorization and tenant isolation; improve structured logging, request IDs and safe redaction; define observability/metrics foundations; design rate-limiting and key lifecycle requirements; add unit and isolated failure tests that do not mutate shared infrastructure.

**Part 2 — Deployment-dependent verification (blocked until Phase 9 establishes an isolated environment):** provision production secrets and keys through an approved secret store; apply deployment-specific security configuration; verify runtime metrics; test prolonged database/broker failures, shutdown/restart behavior, deployment-specific resilience and performance; profile SQL/Qdrant before tuning; reconcile Compose CELERY_RESULT_BACKEND with app backend=None/task_ignore_result. Do not use persistent/shared resources for these tests.

**Relevant files:** backend/shared middleware/config/security/lifecycle/repositories; docker-compose.yml; infrastructure; tests; operations docs.

**Acceptance/tests:** preserve the existing Phase 8 scope: documented threat/key owners; no sensitive telemetry; bounded failures and metrics; isolated failure tests; deployment-specific reliability/performance evidence after Phase 9. Part 1 acceptance can be reviewed before Phase 9, but Phase 8 is not complete until Part 2 is verified.
**Risks:** telemetry leakage, key mismatch, alert noise, tuning without baseline.
**Commit:** feat(ops): add production processing observability
**Completion evidence:** threat model, settings, safe metrics and failure evidence.

### Phase 9 — Reproducible local platform and deployment

**Priority:** High for reproducibility | **Complexity:** Large | **Type:** Infrastructure, deployment, docs
**Blocking dependencies:** Phase 1 and Phase 8 Part 1. Phase 8 Part 2 depends on this phase, so do not require all of Phase 8 to be complete before establishing the isolated platform.

**Current state:** Dockerfiles/Compose exist, but persistent named volumes/development defaults and no Celery consumer service. Phase 19 deferred; Phase 20 not started.

**Tasks:** define isolated dev/test profiles separate from persistent resources; add distinct Celery consumer with import path, keys, queue config, health/shutdown/resource limits; keep dispatcher separate; fail-closed production config; inspect image pinning/non-root/ports/readiness; document startup/migration/backup/restore; add isolated smoke test.

**Relevant files:** docker-compose.yml; infrastructure/docker; scripts; .dockerignore; .env.example; README; operations docs.

**Acceptance/tests:** isolated platform is reproducible; migration target explicitly checked; consumer/API observable separately; no shared test data; teardown preserves data. Compose security/config tests, image build and isolated health/restart checks.
**Risks:** user data in volumes, development credentials, exposed ports, wrong host Ollama URL.
**Commit:** build: add isolated reproducible local platform
**Completion evidence:** profiles, build/health output and backup docs.

### Phase 10 — Cross-service E2E and release test gate

**Priority:** Critical | **Complexity:** Large | **Type:** Integration, E2E, testing, release
**Blocking dependencies:** Phases 1–6 and Phase 9; Phase 2 must meet its acceptance criteria before including real AI generation. Also require owner-approved disposable PostgreSQL, Redis and Qdrant targets, approved service keys and isolated synthetic test data. Do not begin live cross-service execution before these prerequisites pass.

**Current state:** substantial unit/mock and guarded tests exist. Historical isolated PG/Qdrant evidence is recorded. No verified deployed signup→transcript→outbox→consumer→AI→persistence→index/search→frontend workflow. Managed backend discovery stalled before assertions, inconclusive.

**Tasks:** First prepare mocked/offline E2E coverage and a harness design without contacting live services. Separately, after Phase 9 and all target approvals, execute live cross-service E2E using a harness with endpoint identity, unique resources and scoped cleanup; exercise duplicate submission, retry classes, ambiguity, worker restarts, expired leases, stale tokens/sources, deletion cleanup, current-revision search and tenant isolation. Include real AI only after Phase 2 acceptance and explicit owner approval. Run each opt-in test independently; browser E2E follows the isolated profile. Gmail remains conditional on Phase 7 approval.

**Relevant files:** backend/tests integration modules and integration_target_safety.py; frontend tests; docs/operations/phase10-live-integration-safety.md; deferred-live-verification.md; roadmap.

**Acceptance/tests:** Offline/mock preparation must not contact services and is not live E2E evidence. Live execution begins only after Phases 1–6 and 9, explicit target identities, approved keys and synthetic data are confirmed. Require no unexplained critical failure/skip; record target identities; trace every boundary; prove duplicate/idempotency and isolation; use no real user/production data. Run offline unittest/frontend checks separately from guarded PG/Redis/Qdrant and browser E2E; report each layer separately.
**Risks:** destructive fixtures, hidden opt-ins, mock evidence overstated.
**Commit:** test(e2e): verify isolated meeting intelligence workflow
**Completion evidence:** exact commands/counts/skips, redacted target identities and remaining limits.

### Phase 11 — Documentation and portfolio closeout

**Priority:** Medium | **Complexity:** Medium | **Type:** Docs, developer experience, portfolio
**Blocking dependencies:** verified status from earlier phases.

**Current state:** roadmap, architecture, engineering/API/operations docs exist; README is stale; portfolio work is not started.

**Tasks:** reconcile README to current stack/routes/model/Celery split; verify docs against source/tests; document setup/API/migrations/recovery/backups/limits; log actual evidence; create synthetic privacy-safe demo/diagram if approved; retain roadmap Phases 0–24.

**Relevant files:** README.md; roadmap.md; docs/api, architecture, database, operations, engineering.

**Acceptance/tests:** clean-clone instructions verified; docs match code/evidence; no secrets/personal data; mock/live distinctions clear. Validate links/setup and git diff --check.
**Risks:** docs mistaken for proof, private sample data.
**Commit:** docs: finalize implementation and operations guide
**Completion evidence:** doc review, clean setup record, portfolio artifact inventory.

## 3. Final completion criteria

| Requirement | Classification | Evidence required |
|---|---|---|
| Registration/authentication and owner boundaries | Roadmap-required | API/security and isolated cross-service tests, refresh/revoke and tenant isolation. |
| Meeting and transcript submission | Roadmap-required | Authenticated workflow, atomic job/outbox, idempotency and transaction tests. |
| Reliable async processing | Roadmap-required | Dispatcher and consumer observed; retry/restart/lease/status/result verified. |
| Summaries, topics, decisions, tasks, insights, follow-up drafts | Roadmap-required | Real output after Phase 7.1; validation, persistence and owner UI. |
| Email sending | Phase 16 if retained | Gmail OAuth/test account and explicit confirmation; never automatic. |
| Indexing/search | Roadmap-required | Current revision, approved model generation, owner filter, provenance and cleanup. |
| Cross-meeting Q&A | Roadmap capability, gated | Persisted evidence, valid citations and approved generation. |
| Analytics | Roadmap-required | Owner-scoped results equal synthetic PostgreSQL truth; absent history disclosed. |
| Frontend integration | Roadmap-required | Gateway-backed workflow, browser/responsive/accessibility evidence. |
| Loading/error/empty/retry | Production quality | Page tests and browser/a11y review. |
| Security/isolation | Release blocker | Threat review, cross-owner tests, key provisioning and safe logs. |
| Critical test coverage | Roadmap-required | Unit, guarded DB, Redis/Celery, Qdrant and E2E evidence separated. |
| Reproducible startup/deployment | Phases 19–20 / final DoD | Isolated profile, builds/health, migration/recovery instructions. |
| Resume AI enhancements | Optional planned enhancement | Owner approval after core workflow. |
| Portfolio | Phase 24 polish | Diagram and synthetic demo; not functional evidence. |

Do not declare finished while generation is blocked, consumer operation unknown, deployed isolation unverified, or required integration tests lack safe evidence.

## 4. Strict execution rules

1. Execute phases sequentially except explicitly independent tasks.
2. Before each phase inspect branch, HEAD, status, upstream, roadmap and target files.
3. Preserve user work; never reset, clean, stash, discard, overwrite or stage wildcards.
4. Never run destructive DB operations. Require exact disposable target identity; no implicit .env/localhost fallback.
5. Preserve architecture unless documented and tested reason justifies change.
6. Do not introduce paid OpenAI API dependencies. Explicit legacy embedding is not fallback; local Ollama Qwen3 is default embedding.
7. Add meaningful tests; keep AI generation fail-closed.
8. Mark complete only after acceptance/evidence.
9. Make scoped commits; never amend/rewrite history.
10. Stage explicit reviewed paths; inspect staged diff and run git diff --cached --check.
11. Never push unless user explicitly authorizes it.
12. Update roadmap, engineering log and operations docs when status/behavior changes.
13. Do not begin dependent work with unresolved critical failures.
14. After every phase report files, exact results, limits, commit hash/message, remaining tasks and whether next phase can start.

### Mandatory owner approval gate

After each phase, stop for owner review and report all of the following before beginning another phase:

- Phase objective and outcome.
- Files created or modified.
- Implementation decisions.
- Exact commands executed.
- Test results, including failures and skipped tests.
- Manual verification evidence, where applicable.
- Git diff summary.
- Commit hash and message, if committed.
- Remaining issues, risks and limitations.
- Whether the next phase is technically unblocked.

Wait for explicit owner approval before beginning the next phase, even if that phase appears independent. This plan is not blanket authorization to implement every phase, start services, mutate infrastructure, or push commits.

## 5. First actions

1. Read this plan, roadmap.md, docs/engineering/project-handoff.md and docs/operations/deferred-live-verification.md.
2. Inspect Git state. The two backend-test-results*.txt files were local output artifacts; preserve and do not commit unless ownership/content is confirmed.
3. Begin Phase 1 read-only: verify effective broker target/Redis DB; inspect Celery ping, registered tasks and active queues; inspect outbox/job status only through authorized local tooling. Operator reported Worker Uvicorn only, Redis PING PONG, LLEN celery zero, and Pending/AI Queued; not independently validated here. Compose broker uses Redis DB 1 while bare redis-cli selects DB 0.
4. Do not start a worker or alter/consume/retry a queued user task until exact target and owner approval.
5. After diagnosis, propose the smallest safe correction and validation plan before runtime mutation.
