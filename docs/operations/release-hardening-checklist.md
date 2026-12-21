# Release hardening checklist (stabilization Gate G5)

Facts below were read from the checked-out code; items marked **verify** need the
deployment environment. Nothing here deploys anything or invents a cloud provider.

## Verified in the repository

| Area | Finding |
|---|---|
| CI | **None.** There is no `.github/` or other CI configuration. Tests are run by hand (commands in the live test guide). Adding CI is recommended before release. |
| Health | Each service exposes `/health`, `/health/live`, `/health/ready` (gateway, meeting, AI). Search and worker health were not audited here. |
| Auth/session | Gateway JWT access tokens (60 min default), refresh sessions (30 days default, stored server side). The browser keeps tokens **in memory only** (a full page load needs sign-in again). |
| Service trust | Signed internal principals (service-specific audiences) and purpose-bound RS256 job authorizations with hard TTL caps (indexing 120 s). Compose tests assert key distribution (`test_docker_compose_security.py`). |
| Secrets | Settings use `SecretStr` for keys/tokens; `.env` is git-ignored; `.env.example` holds names only. Logs in the new code paths carry counts and ids, never transcript text, rejected values or tokens. |
| CORS | The Gateway has **no CORS middleware**. Locally the Vite dev proxy makes the browser same-origin. A production deployment must serve the UI and `/api` from one origin (reverse proxy) or add an explicit, minimal CORS allowlist. **verify** |
| Request size | No application-level request-body size limit was found at the Gateway. Question length (2000), transcript segments and participant lists are bounded by schemas; large uploads rely on the proxy. Set a proxy body limit. **verify** |
| Rate limiting | No gateway rate limiting found (only the provider client has retry logic). Add at the proxy/gateway before exposing publicly. **verify** |
| Transport | Services speak plain HTTP on the internal network; TLS termination is expected at the edge. **verify** |
| Persistence | Compose volumes exist for the regular stack. The Task 06 containers are **tmpfs by design**: never use them for production or for data you need. |
| Migrations | Linear chain to `0021_task_owner_edit_tracking`. 0020 and 0021 are additive; downgrade notes are in each migration docstring and in `participant-management.md` / `task-editing.md`. 0020 needs PostgreSQL 15+ (`ON DELETE SET NULL (column)`); the repo uses `postgres:16`. |
| Launcher | `scripts/task06.py` pins head 0021 and refuses to migrate while jobs or sessions are active; `diagnose` accepts 0018 to 0021. |

## Budget chain (local Task 06 profile; unchanged by this work)

Browser answer 1,020 s, Gateway to AI 750 s, answer service 720 s, Ollama request 180 s,
AI job 1,800 s, Celery hard limit 2,100 s, lease 2,400 s, Redis visibility 3,600 s,
consumer concurrency 1, indexing request 300 s with a **120 s indexing authorization**
(see `index-authorization-window.md`). Code defaults differ (for example 110 s answer
deadline, 45 s gateway to AI). The local overrides are a local profile, not production
service objectives; define production values separately.

## Before release

* [ ] Choose and document the production topology: single origin or CORS allowlist; TLS;
      body-size and rate limits at the edge. 
* [ ] Persistent PostgreSQL, Redis and Qdrant (not tmpfs); backups; a restore test.
* [ ] Apply migrations 0020 and 0021 to each target database only after a backup, using
      the launcher's guarded `migrate` for isolated stacks and an approved procedure
      elsewhere. Confirm head with `alembic current`.
* [ ] Secrets provisioned through the deployment mechanism: signing key pair, internal
      principal keys, Google client credentials. Rotate anything ever pasted into logs.
* [ ] Decide whether Ask AI / answer generation is enabled in the production build. It is
      off by default. The explicit production switch is `VITE_ANSWERS_ENABLED=1` at build
      time (baked into the bundle; `VITE_LOCAL_ANSWERS=1` still works for dev servers only).
      It only reveals the UI: the endpoints require sign-in and enforce owner and meeting
      scope on the server. Before enabling, complete the live guide sections 6 to 8 on the
      production model host and confirm answer timeouts fit the edge proxy.
* [ ] Model availability and digests verified on the host; context size confirmed
      (`AI_CONTEXT_TOKENS`); token-parity evidence file present and matching.
* [ ] Health checks wired to the orchestrator; background workers and the outbox
      dispatcher supervised and monitored (queue depth, stuck jobs, failure categories).
* [ ] Add CI running the backend, frontend, type-check and build commands.
* [ ] Resolve or accept the open items in `docs/engineering/stabilization-status.md`.

## Local memory and residency (IMP-07), what to measure

Observed on the owner's machine (not reproduced here): generation model about 3.1 GiB and
embedding model about 1.2 GiB resident, low-memory warnings, 0.33 GiB available at one
sample. No OOM is claimed. Existing controls: one generation slot (file lock), concurrency 1,
`MANNERAI_SHORT_RESIDENCY=1` (30 s generation `keep_alive`, set by the launcher),
`MANNERAI_RELEASE_EMBEDDINGS=1` (embedding unloaded after each embed, set by the launcher), and
the launcher's RAM sampler and startup thresholds. Details and the decision rule are in
`local-memory-and-residency.md`. This change reduces prompt size sharply (fewer tokens
to evaluate, smaller KV cache) but adds no model process and changes no residency policy.
The live guide has a sampling procedure and a decision rule; adjust residency only if the
numbers justify it.
