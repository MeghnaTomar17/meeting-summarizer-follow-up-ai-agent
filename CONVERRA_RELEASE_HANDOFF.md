# Converra — Release closure and interview handoff

**22 December 2026 | Public Azure release | Owner: Meghna Tomar**

Live: https://converra.meghnatomar.live  
Portfolio: https://meghnatomar.live/converra  
Privacy: https://meghnatomar.live/converra/privacy

## Release summary and revision ledger

| Role | Revision / reference |
|---|---|
| Original immutable release baseline | 50812ddb287497088eff75e0e29b60c37dc21497 |
| Analytics overlay source (Stage A) | 30fe581f507869843cbef1e525c8a93faa9f9f56 |
| Approval-only request (not application source) | f569e20aef88cf3058ec4890674127776b056b40 |
| Main merge of application hotfix PR #2 | 78fedac82ddf9398aca2b758c3eee4a145744052 |
| Azure Compose project reported by owner | converra-release-50812dd |

[PR #2](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/pull/2) is merged. PR #1 was already merged and reused solely for the owner approval comment. The analytics mapping defect was positional projection mapping; explicit named mappings prevent inconsistent tuple interpretation across overview categories. The initially failing PostgreSQL assertion was a separate test expectation issue: the accepted contract suppresses the suggested assignee after an explicit owner clear. The minimal correction in 30fe581 retained that contract rather than restoring the AI suggestion. The 107 focused regressions and 22 guarded PostgreSQL tests passed without skips in Stage A.

The incremental release changes only the meeting and worker image contents using the reviewed analytics repository/service overlay. Eight other approved images retain their identities; the four affected services are meeting-service, worker-service, celery-worker and outbox-dispatcher. No schema migration is part of this hotfix.

## Immutable release and evidence

[Stage A run 51079841340](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/51079841340) passed (107 focused and 22 PostgreSQL). 
[Stage B run 51084676446](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/51084676446) passed in 6m 55s for the approval-only job; preparation/rebuild job skipped. Stage B verified 10 exact configuration digests and sealed raw reports, authenticated the owner comment, freshly scanned the full archived release and uploaded 32 evidence files.

| Artifact | ID | SHA-256 (ZIP) |
|---|---:|---|
| [Full reviewable images](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/51079841340/artifacts/17556207483) | 17556207483 | 7afc4238f612b3d8b22d34e35b8eab79341589654a9ce5d8bac117f36951bcaf |
| [Two-image deployment](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/51079841340/artifacts/17556267443) | 17556267443 | cbb38cee1bd7789876ac4d6d90fccd2e3c87f3e6766b9a5bc8c9eab0ba2750c1 |
| [Stage B evidence](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/51084676446/artifacts/17559760389) | 17559760389 | 0cb07dc2bc3d9585bf25f1a39011bcf5e341191783b363285516f78650ac2e42 |

The locally downloaded delta and Stage B ZIPs were independently hashed and the three internal delta checksums reconciled with Stage B. Replacement archive SHA-256: b2d26e09eb93254d3b3c6781c113d52393146c91d05a8655ec576717cce59d13. Full images archive SHA-256: 7be328e152911e2984e64e455b8f53e3cf5833d571acecbb3830c5b62f1e790d. Sealed scan manifest SHA-256: 6eb70023581bd12ca34c2f1c7bebed46bee366609d1c052c72d026a3e729667e.

Exact configuration digests (SHA-256, not registry/manifest digests):

| Image | Approved config digest (hex) | Change |
|---|---|---|
| converra-meeting:local | d5e3aa077c9bdd77c7edd6410a443f72ee55435a28b9bdf88bed364cdbf3257c | Replaced |
| converra-worker:local | 7b91c508a07a38ec08b7aec9066c507128da14d2f370bc6cee53c16bc0986add | Replaced |
| converra-ai:local | 7122ab77ad42443ee700206e7b0d578805b1a1b2dfc3bec8041abfd2127740e8 | Unchanged |
| converra-frontend:local | 59f15bcdd33f7895d0cdb0f415657e723286a9b3c6e5817515b1ea057cfd56d1 | Unchanged |
| converra-gateway:local | f3b66bef01f229192110c2d785a1b419921600489664a78fba9a011374e0e6ee | Unchanged |
| converra-ollama:security-candidate | a56897cc360377deb342f555341c3423c5611ba29b125c25109f6445095da5a6 | Unchanged |
| converra-postgres:security-candidate | 8ef2d89c1f57ed3761e7aaf3496b6a9540e4b12dc0a59e542c1bd0d8fc5939f3 | Unchanged |
| converra-qdrant:security-candidate | 86e89df7668b020c058a115321de5669c4bc0da3c333cec23517e03511f8cb35 | Unchanged |
| converra-redis:security-candidate | e4d0fc6968ef09e11be2f6c11bdc424fe8b6441e500af80ba89feb378e532911 | Unchanged |
| converra-search:local | effc4a9cab7003e4b71981ebf7692bedbe2116354157e8f2c887aa5ceaec9dc6 | Unchanged |

The approved pre-hotfix meeting config was c5d63b8d5bd33d6e2780ffbe5d1dd5a22f2c6611c989f642a33ed3d60850d063, worker 2fe95dd841a2c863be0b7de9c8645670aaae446f6e1118e524a7cc5cce33154c. Preserve rollback tags and evidence. On Docker's containerd store, a displayed manifest ID is not a configuration digest; verify the config blob referenced by the manifest or saved archive and hash the exact bytes. The CI evidence establishes these release identities; final Azure terminal image inventory and backup output were not provided to the documentation reviewer, so this does not claim independent reinspection of the live host.

### Security approval

[Owner comment #7954909851](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/pull/1#issuecomment-7954909851) was authenticated as OWNER by Stage B. Approval digest: sha256:1aa6c440b43ddc2b556e0990577a6f0929a45b6ec013ae90e04372712a7a1709. Stage A comparison had 2,256 identical raw finding identities, no new/removed findings, no patchability changes. Fresh Stage B policy PASS: 402 accepted HIGH, zero CRITICAL, zero unresolved. Thirty historical observations absent in the fresh scan are not proof of patches. Exceptions approved 22 December 2026, expire **21 January 2027**. Review exact identity, applicability, compensating controls and expiry before renewal; never silently extend or use stale approval for another image.

## Live acceptance

Owner reports successful public HTTPS, external Google sign-in, fresh meeting processing, analytics and Intelligence following deployment. The closure reviewer also observed the HTTPS dashboard. These are owner-confirmed manual results, not a new automated production test run. The Stage A suites cover overview categories (meetings, open tasks, completed tasks, decisions), pagination, assignment/unassignment, participant mapping and owner isolation; Stage B covers image/security identity. Do not represent unprovided individual production acceptance logs (e.g. every owner-isolation assertion or queue/backup output) as independently verified.

Pending: Google branding verification and Gmail sensitive-scope verification. Google sign-in success is separate from Gmail send permission; do not claim public Gmail approval or send real email without consent/recipient review. Maintain the published privacy policy and OAuth redirect configuration.

## Reproducible metric accounting

Snapshot: main merge 78fedac (before this documentation-only update). Count physical lines by splitlines over tracked backend .py files and frontend/src .ts, .tsx, .css files: 71,820 backend + 7,822 frontend = **79,642** (69,681 nonblank). Excluding backend/tests and frontend .test./.spec./__tests__ paths gives **37,691** physical lines; comments and blanks are included in physical counts. Exclude docs, dependencies, generated files, lockfiles and build output. Five FastAPI apps (gateway, meeting, AI, search, worker); background processes and infra are not microservices. Six concrete agents, excluding base/orchestrator. AST count of explicit HTTP verb decorators in the five service apps, including mounted routers: gateway 59 business, meeting 49 business, AI 4, search 4, worker 0; 3 health per service. 131 total, 59 public business operations. Do not count generated OpenAPI/docs, duplicate proxy/backend operations as public endpoints, or HTTP verbs implied by middleware. Twenty-one versioned Alembic Python migrations (0001–0021).

Automated tests: evidence from [security candidate run 51019097413](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/actions/runs/51019097413), revision 5a6503db77a0a7cdf92ee915e961241b34544fef, candidate backend 1,290 passing (71 skipped), guarded PostgreSQL 63 passing, frontend 196 passing; backend and PostgreSQL overlap by 18 test identities. The Stage A 107 offline + 22 PostgreSQL passed and are already in the candidate union. Deduplicate by JUnit (classname, name), discard skipped/failure/error cases: 1,335 distinct backend/PG + 196 frontend = **1,531 unique passing test identities evidenced**. This is not a fresh full-suite result on the merged revision; subsequent focused hotfix coverage supplements the historical broad evidence. No tests rerun during documentation closure.

## Interview handoff

**One-minute pitch:** Converra converts meeting transcripts into structured, actionable records and searchable evidence. I designed a React workspace backed by five FastAPI services and async Celery processing, using PostgreSQL for authoritative state and Qdrant for a revision-bound semantic index. Six Llama/Qwen-backed agent and answer workflows provide summaries, decisions, tasks, follow-ups and evidence-grounded retrieval. I handled identity provenance, owner isolation, asynchronous failure recovery, immutable deployment and a verified analytics hotfix on Azure.

**Architecture discussion:** Browser → Nginx → authenticated Gateway → Meeting / AI / Search; PostgreSQL owns the data and durable outbox, Redis brokers work to the Celery consumer; Ollama hosts local generation/embeddings and Qdrant stores derived vectors. Explain outbox transactional publication, signed scoped authorization, idempotency, leases, retry/cleanup, immutable transcript revisions, evidence citations, fail-closed model parity and owner filtering. Five extraction agents are orchestrated separately from cross-meeting answers. Explain why owner clear must suppress a live AI suggestion, and why projection-name mapping is safer than positional tuples. Describe the two-image overlay, digest-specific approval, 8 unchanged images and independent fresh security scan.

**Resume bullets (verified scope):**
- Designed and deployed an AI meeting intelligence platform on Azure with React/TypeScript, five FastAPI microservices, six concrete AI agents, Celery/Redis, PostgreSQL and Qdrant.
- Implemented 59 public REST operations, 21 schema migrations and owner-scoped evidence-grounded semantic retrieval, with 1,531 unique passing automated test identities evidenced across regression suites.
- Released a two-image immutable analytics hotfix preserving eight approved image identities; authenticated owner approval and fresh full-release security gate with zero unresolved HIGH/CRITICAL findings.

## Maintenance and controlled future releases

- Monitor TLS certificate validity, Azure budget/disk/CPU/RAM, container health, logs and durable job status. Keep exposure limited to approved ingress; restrict SSH and never publish internal DB/model ports.
- Keep exact release project and all active Compose overlays, secrets/keys, certificates, six persistent volumes, models and Linux parity artifact. Do not print rendered secrets, rotate credentials casually, prune or use down -v.
- Before any update: quiesce new submissions, allow publisher and worker to drain, verify active/reserved/scheduled jobs and broker/DB outbox states; preserve rollback images and take consistent PostgreSQL logical plus Qdrant/Redis backups. Validate recovery in a separate environment; keep encrypted backups and credentials under owner control.
- Use immutable, authenticated artifacts. Verify checksum, image configuration identities and security policy fresh for exact release. Redeploy only affected containers with no build/pull/dependency recreation; do not apply migrations unless separately approved and required. Retain rollback and private acceptance gate before public re-exposure.
- Review pending Google branding/Gmail verification and security exception expiry (2027-01-21); do not bypass verification or renew without explicit approval. Preserve model/version and parity evidence; recalibration is a separate controlled action only if necessary.
- Repeat private acceptance after future changes: all four analytics categories, pagination, confirmed participant vs AI suggestion, explicit unassignment, two-account owner isolation, Google sign-in/refresh/logout, genuine semantic retrieval with citations, fresh meeting processing and idle indexing/processing queues; confirm TLS/exposure before public authorization.

This is a documentation closure, not a deployment, a new scan, a policy change or a test rerun.
