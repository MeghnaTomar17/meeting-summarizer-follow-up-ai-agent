# Converra — AI Meeting Intelligence

Converra turns meeting transcripts into actionable, evidence-backed workspaces. It extracts structured meeting results, tracks commitments and decisions, and lets an authenticated owner retrieve information across meetings using local AI.

**Live:** [converra.meghnatomar.live](https://converra.meghnatomar.live) · **Portfolio:** [Project case study](https://meghnatomar.live/converra) · **Privacy:** [Privacy policy](https://meghnatomar.live/converra/privacy)

**Release status (22 December 2026): publicly deployed on Azure.** The owner manually verified public HTTPS, external Google sign-in, fresh meeting processing, analytics and Intelligence. Google app branding and Gmail sensitive-scope verification remain pending; public sign-in is not evidence of Gmail approval.

## Features

- Meeting transcript submission, immutable transcript revisions and durable processing status/recovery.
- AI-generated summaries, action items, decisions, insights and follow-up drafts.
- Participant identity management, owner-confirmed task assignments, explicit unassignment and completion tracking. AI suggestions are not confirmed assignments.
- Owner-scoped transcript search with Qwen embeddings and Qdrant; evidence-grounded Intelligence for individual and cross-meeting questions, citations and abstention when evidence is insufficient.
- Dashboard and analytics for meetings, open/completed tasks, decisions, follow-ups, trends, blockers and speaker activity; paginated detail records.
- Google sign-in and authenticated workspace boundaries. Gmail delivery integration exists, subject to explicit consent, recipient review and Google's outstanding verification.

## Architecture

```mermaid
flowchart LR
  U["Browser / React"] --> N["Nginx / HTTPS"]
  N --> G["Gateway API"]
  G --> M["Meeting Service"]
  G --> S["Search Service"]
  G --> A["AI Service"]
  M --> P["PostgreSQL"]
  G --> P
  M --> D["Outbox dispatcher"]
  D --> R["Redis / Celery broker"]
  R --> C["Celery worker"]
  C --> A
  C --> S
  C --> P
  A --> O["Ollama / Llama"]
  S --> O
  S --> Q["Qdrant"]
  W["Worker HTTP service"] -. health / worker image .- C
```

| FastAPI service | Local port | Responsibility |
|---|---:|---|
| Gateway | 8000 | Public API, authentication, integration and owner-scoped orchestration |
| Meeting | 8001 | Meetings, transcripts, participants, domain results, analytics and durable workflows |
| AI | 8002 | Structured agent generation and evidence-grounded answers |
| Search | 8003 | Embeddings, revision-bound vector indexing and semantic retrieval |
| Worker | 8004 | Worker HTTP health boundary; Celery separately executes background jobs |

Five transcript-processing agents (summary, task, decision, follow-up and insight) plus one cross-meeting answer agent. The orchestrator is not counted as an agent. PostgreSQL is authoritative; Qdrant is a derived owner/revision-filtered index. The transactional outbox, signed service/job boundaries, idempotency, leases and recovery protect asynchronous processing. The worker HTTP API is not a queue consumer.

## Technology stack

| Layer | Technologies |
|---|---|
| Frontend | React 19, TypeScript, Vite, React Router, CSS |
| Backend | Python 3.12, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Data and jobs | PostgreSQL, Redis, Celery, Qdrant |
| AI | Ollama 0.40.25, Llama 3.2 3B, Qwen3-Embedding 0.6B; exact token-budget and runtime parity gates |
| Authentication | Google OAuth, short-lived JWTs, rotating refresh sessions, scoped signed internal principals |
| Delivery | Docker/Compose, Nginx, TLS, Azure Linux VM, GitHub Actions, Trivy |

## Verified engineering metrics

Measured from the release source snapshot [78fedac](https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/commit/78fedac82ddf9398aca2b758c3eee4a145744052), before documentation closure.

| Metric | Count |
|---|---:|
| Physical source lines (backend Python + frontend src TS/TSX/CSS, including tests) | 79,642 |
| Non-test physical source lines within the same scope | 37,691 |
| FastAPI microservices | 5 |
| Concrete AI agents | 6 |
| Public gateway business REST operations | 59 |
| Internal business HTTP operations | 57 |
| Health operations | 15 |
| Total HTTP operations (all five services) | 131 |
| Alembic migration files | 21 |
| Unique passing automated test identities evidenced | 1,531 |

The test figure is a deduplicated union of passing JUnit test identities from the security candidate regression evidence and authenticated analytics hotfix, not a new final-commit full-suite run. See the [release and interview handoff](CONVERRA_RELEASE_HANDOFF.md) for methodology, immutable image provenance and limitations.

## Local development

Prerequisites: Python 3.12, Node.js (CI uses 22.16.0), npm, Git, Docker with Compose, and the reviewed local Ollama runtime/models. Use a dedicated development database and local credentials; never point development or tests at production.

```bash
git clone https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent.git
cd meeting-summarizer-follow-up-ai-agent
bash scripts/setup.sh
bash scripts/start-infra.sh
```

Review the generated repository-root .env against .env.example; supply the required independent signing keys, OAuth configuration (if exercising Google login), and local service URLs. Keep secrets out of Git. Apply the committed Alembic migrations *only to the intended disposable/local development database*, after checking DATABASE_URL and the current schema:

```bash
source .venv/bin/activate
python -m alembic current
python -m alembic upgrade head
```

Start each in a separate terminal from the repository root:

```bash
bash scripts/run-service.sh gateway
bash scripts/run-service.sh meeting
bash scripts/run-service.sh ai
bash scripts/run-service.sh search
bash scripts/run-service.sh worker
bash scripts/run-service.sh dispatcher
bash scripts/run-service.sh celery
```

On Windows use the corresponding setup.ps1, start-infra.ps1 and run-service.ps1 scripts (e.g. .\scripts\run-service.ps1 gateway). Configure Ollama and the exact runtime/token parity evidence following [background processing and AI setup](docs/operations/run-and-unblock-processing.md); generation fails closed if that evidence is missing or mismatched.

Frontend in a separate terminal:

```bash
cd frontend
npm ci
npm run dev
```

Use the Vite URL shown by the command, with the frontend gateway API URL configured for the local gateway (http://localhost:8000/api/v1). Gateway liveness: http://localhost:8000/health. The root Compose file is for local development; the production Compose and deployment overlays are separate.

## Release and maintenance

- [Release and interview handoff](CONVERRA_RELEASE_HANDOFF.md) — exact revisions, evidence, test accounting, acceptance and maintenance.
- [Production deployment guide](docs/operations/production-deployment.md) — historical first-start and backup procedures; use the existing release project/overlays on Azure, not the generic example project name.
- [Architecture](docs/architecture/overview.md) · [Model context budgeting](docs/architecture/model-context-budgeting.md) · [API reference](docs/api/README.md) · [Database guide](docs/database/README.md). Some historical documents retain older phase names/API examples; the committed source and release handoff govern the deployed release.

Production uses an immutable 10-image release: the analytics hotfix replaced only meeting and worker images (four containers). Stage B authenticated the exact owner approval and passed the fresh security policy gate: 402 accepted HIGH findings, zero CRITICAL, zero unresolved. These are time-limited risk exceptions, not claims of zero vulnerabilities. Approval expires **21 January 2027**; review before expiry or any identity/configuration/exposure change. Do not rebuild, migrate, prune volumes or open additional ingress as routine maintenance.

