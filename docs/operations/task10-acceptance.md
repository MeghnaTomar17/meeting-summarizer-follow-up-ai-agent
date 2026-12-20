# Task 10 · Owner acceptance on Windows

The owner runs this procedure. Keep the disposable Docker containers running.
Stopping or recreating their temporary stores loses the acceptance records.
Do not use root Compose, reset a database, flush Redis, or reprocess old
meetings to create test coverage. This procedure never contacts Google for
inference. Google sign-in and Gmail require internet access.

## 1. Configure a test client once

In [Google Cloud Console](https://console.cloud.google.com/) select a test
project. Enable **Gmail API** under APIs & Services → Library. In Google Auth
Platform configure Branding with the application name MannerAI, a support email
and a developer contact. Use **External** with publishing status **Testing**
for personal Google accounts. Under Audience add two approved Google test
accounts A and B. Use accounts with Gmail enabled. Use A as the sender and
only an explicitly approved test inbox as the recipient.

Under Data Access register `openid`, `email` (Google may display
`https://www.googleapis.com/auth/userinfo.email`) and
`https://www.googleapis.com/auth/gmail.send`. Sign-in requests only the
first two. A separate **Connect Gmail** flow requests identity plus the
send scope, offline access and explicit consent. No inbox read or modify
scope is needed. See [Google OIDC](https://developers.google.com/identity/openid-connect/openid-connect),
[authorization and refresh](https://developers.google.com/identity/protocols/oauth2/web-server)
and [Gmail send](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send).

Create a client under Clients → Create client → **Web application**.
Register this exact authorized redirect URI, without a trailing slash.

```text
http://127.0.0.1:5173/google-callback.html
```

The server exchanges the code. JavaScript origins are unnecessary for this
flow. If configured, the local origin is `http://127.0.0.1:5173`. Do not use
localhost or another port. Download the Web client JSON **outside the repo**.
Never paste its contents, a token or a key into chat, logs or command history.

The launcher reads the file once and uses Windows DPAPI. The Gateway receives
`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` and
`GMAIL_ENCRYPTION_KEY`. The last is generated locally and separately protected.
Preserve the .mannerai DPAPI files. The same Windows user must run the launcher.
No VITE variable should contain secrets. A changed or lost key requires
reconnection and a reviewed replacement procedure. Avoid overwriting existing keys.

## 2. Start once

If an older application launcher is running, wait for both jobs and any answer
to finish, then press Ctrl+C in that terminal. Keep Docker Desktop and Ollama
running. Close SQL clients using the disposable database. In PowerShell run
the following block. At the path prompt enter the path to the downloaded JSON.

```powershell
# Run from the repository root.
if (-not (Test-Path -LiteralPath '.\scripts\task06.py')) { throw 'Open PowerShell in the repository root.' }
$python = '.\.venv\Scripts\python.exe'
$launcher = '.\scripts\task06.py'
if (-not (Test-Path -LiteralPath '.\.mannerai\google-client.dpapi')) {
    & $python $launcher google
    if ($LASTEXITCODE -ne 0) { throw 'Google configuration stopped.' }
}
& $python $launcher migrate
if ($LASTEXITCODE -ne 0) { throw 'Isolated migration stopped. Do not start the app.' }
& $python $launcher start
```

Expect the first three lines on initial configuration and migration, followed
by readiness checks and the final READY line. A subsequent run may report
that 0021 is already installed. A database at 0018, 0019 or 0020 is upgraded
by `migrate` (the stabilization work added 0020 participants and 0021 task edit
tracking); it refuses while jobs or sessions are active.

```text
Google Web client and Gmail key protected for this Windows account.
Verified task06_browser on 127.0.0.1:55436 at revision 0018.
Task 06 migration committed: 0021_task_owner_edit_tracking (head), Google identity, delivery fields, participants and completion trigger verified.
READY http://127.0.0.1:5173/login | Leave open. Ctrl+C after jobs finish.
```

Startup checks PostgreSQL, Redis 56379 DB 1, empty broker and pending-work
guards, Qdrant 16336, model digests, reviewed parity checksum, RAM, unsigned
and signed requests, task registration and dispatcher readiness. The eight
processes are Gateway, Meeting, AI, Search, Worker HTTP, one solo Celery
consumer, the outbox dispatcher and Vite. Stop on mismatched targets,
unfinished jobs, missing credentials or unsafe memory. Never purge a queue.

## 3. Browser checklist

Use a private Edge window with pop-ups allowed for 127.0.0.1. Navigate inside
the app. Tokens stay in memory, so a full refresh may require another login.
Use only synthetic business content.

- [ ] Open [Sign in](http://127.0.0.1:5173/login). Cancel **Continue with
  Google** once and verify safe recovery. Sign in with approved account A.
  There must be no password flow or Gmail send consent at sign-in. Verify
  a single personal workspace and **Gmail disconnected** in Settings.
  Log out and sign back in. The same account and workspace should return.
- [ ] **Add transcript**. Paste two lines, `Kai: Ready?` and
  `Mira: Waiting on access.` Verify two preview rows. Try invalid JSON
  in the advanced editor. Check validation and cancel without creating a meeting.
- [ ] Create **Cedar launch** dated December 19, 2026 at 10:00 in Asia/Kolkata.
  Use English, participants Mira, Jonah, Kai and
  [cedar-launch.json](synthetic/cedar-launch.json). Preview four turns, then
  submit once. Wait for indexing and AI processing to complete before
  continuing. Require saved summary, offline mode disabled in version one,
  Mira's release notes due December 21, the unavailable test account blocker
  and a draft to Kai. Emailing materials is an action. No message should be sent.
- [ ] Create **Cedar pilot** on the same date at 11:00 with the same timezone,
  language and participants using [cedar-pilot.json](synthetic/cedar-pilot.json).
  Expect five turns, blue banner decision, Jonah's December 22 checklist,
  unresolved vendor approval and a draft to Mira. Check both meetings
  persist and each operation displays a status. No invented recipients or approvals.
- [ ] **If an eligible partial occurs**, note the original operation counts,
  open the affected workspace, click **Retry failed operations** once and
  wait for completion. The new job should cover only failed operations.
  Reopen each result tab. Verify successful records and index were not
  duplicated. Keep the original partial record. Never force a live failure.
  If none occurs, record manual recovery as unexercised. A permanent error
  or a second failure without per-operation evidence requires diagnosis.
- [ ] In Search ask **Who is waiting for legal sign-off on the vendor
  contract?** Check the linked pilot excerpt. In Intelligence enter
  **What did we decide about offline mode for Cedar, and is legal approval
  of the Cedar vendor contract confirmed?** Click **Explore evidence**,
  verify both excerpts, then **Generate answer** once. Require disabled
  offline mode in version one and explicitly unknown legal approval,
  linked to the correct sources. A refusal, 503 or invented approval fails
  this case. An unsupported question such as **What is the catering budget?**
  should not produce a fabricated figure. On failure capture the reason
  and existing sources before any retry.
- [ ] In Analytics note current completed tasks and 12-week UTC history.
  Open Cedar launch → Tasks. Mark one task done, reopen, then mark it done
  again. Visit Analytics → Refresh after each action. Expect changes in
  completed totals of +1, 0, +1 relative to baseline, and historical
  event increases of 1, 1, 2. Refresh again to rule out duplication.
  Check the two meeting totals, other analytics and speaker counts.
- [ ] In Settings click **Connect Gmail**. Deny once or choose B while
  signed in as A. Require no connection. Authorize A explicitly. Verify
  connected status persists after logout and Google sign-in. No email
  should have been sent. Disconnect and confirm the status changes, then
  reconnect for the approved test.
- [ ] Open Cedar launch → Follow-up → **Review for Gmail**. Require blank
  recipient entry. Enter only the approved test inbox. Replace the subject
  with **MannerAI owner test 10** and replace the body with
  **Synthetic acceptance message. No action needed.** Check that changing
  any field clears approval. Cancel once. Confirm nothing was sent.
- [ ] **Owner only, with explicit permission to send to that inbox.**
  Re-enter the approved address, subject and body. Read all final fields,
  tick the confirmation box, then click **Send via Gmail** once.
  Verify one Sent entry, one received message and a persisted sent state
  without a second send option. A definitive Gmail rejection closes the
  attempt as failed. An uncertain outcome requires checking
  Gmail Sent manually. Never recreate or resend the message to find out.
- [ ] Log out, sign in with B and check Meetings, Search, Intelligence,
  Analytics and Gmail status. No A data, completion events or Gmail
  connection should appear. Return to A, check persistence and disconnect
  Gmail. If remote revocation is unconfirmed, remove access in
  [Google Account connections](https://myaccount.google.com/connections).
- [ ] Observe the launcher while testing. If low memory appears, pause new
  submissions, close unrelated programs and let current jobs finish.
  Do not run an answer alongside meeting analysis. After the session, wait
  for all operations to finish before Ctrl+C. Leave the stores running.

## 4. Diagnostics and limits

From a second PowerShell in the repository root use one command.

```powershell
.\.venv\Scripts\python.exe .\scripts\task06.py diagnose
```

Keep the failing step, local time, visible error, sanitized operation counts,
RAM and model residency. Do not share headers, browser storage, HAR files,
tokens, email bodies or OAuth callback URLs. If startup stopped, service
connection errors are expected. A missing initial summary can be transient,
but repeated 404s after completion require the route and source status.

The 15.43 GiB CPU machine is a serial acceptance target. The launcher requires
2.5 GiB available initially and 2 GiB during startup. It samples every three
seconds. Low RAM triggers warnings and a residency snapshot. Local generation
uses one interprocess slot. Busy interactive generation fails safely while
background generation can wait. Llama stays warm for 30 seconds and embedding
requests ask Ollama to unload Qwen after use. Embedding requests and unrelated
Ollama clients are outside the generation lock. See [Ollama embedding options](https://docs.ollama.com/api/embed).
The Gateway answer timeout is 120 seconds. A timed-out provider request may
still be running. A production host must fit the models, context cache,
service processes, databases and OS with measured headroom under planned
concurrency. Start capacity testing at 32 GiB for CPU-only operation as a
planning estimate. No production minimum, throughput or GPU target is verified.

The previous synthetic accounts stay unlinked and cannot be accessed by
Google email matching. For a genuine legacy migration independently verify
control of both identities, obtain explicit owner approval, check for
conflicts, bind the stable subject to the original user UUID in a reviewed
transaction and invalidate old sessions. Never merge organizations by email.
No legacy binding or deletion is part of this procedure. The testing suite
uses dependency overrides and mocked providers confined to tests. There is
no development authentication bypass. Audio input is post-release.

## Change map

Task 10 extends the uncommitted Tasks 06–09 tree. See the
[engineering findings](../engineering/problems-and-solutions.md#task-10--december-19-stabilization-evidence)
for the incident timeline and [earlier file map](task06-local-integration.md#review-notes-and-file-map)
for the pre-existing work. The following groups describe files touched by Task 10.

| Area | Paths |
|---|---|
| AI | `backend/ai-service/agents/followup_agent.py`, `app/{cross_meeting_answers,routes}.py`, `llm/{ollama_client,ollama_runtime,structured_output}.py` within the AI service |
| Gateway | Under `backend/gateway-service/app` the changes cover `api/v1/router.py`, `auth/dependencies.py`, `config/settings.py`, `repositories/user_repository.py`, `routes/{auth,integrations,meeting_results}.py` and `services/{ai_client,authentication_service,cross_meeting_evidence,gmail,google_oauth,meeting_client,user_service}.py` |
| Meeting | Under `backend/meeting-service/app` the changes cover `repositories/followup_repository.py`, `routes/{followups,meeting_resources}.py`, `services/{followup_service,meeting_service}.py` |
| Search and shared contracts | `backend/search-service/embeddings/ollama_provider.py`, `backend/shared/database/models/{__init__,followup,user}.py`, `backend/shared/schemas/{followup,processing_status}.py`, `backend/migrations/versions/0019_google_delivery.py` |
| Backend tests | Under `backend/tests` the affected test modules cover AI follow-up and Ollama provider, auth PostgreSQL, auth routes and authentication service, current user dependency, database metadata, cross-meeting answers, Gateway AI client, meeting detail and domain services, Ollama offline verification, search embedding and transcript index foundation |
| Frontend | `frontend/public/google-callback.html`, `frontend/src/context/AuthContext.tsx`, Auth, Intelligence, MeetingDetails and Settings pages and tests, `services/{authApi,authApi.test,meetingApi}.ts` |
| Local operations | `scripts/task06.py`, `scripts/task06_stack.py`, `requirements.txt`, `roadmap.md`, `docs/engineering/{project-handoff,problems-and-solutions}.md`, `docs/operations/{task06-local-integration,task10-acceptance}.md` |

Revision 0019 adds nullable `users.google_sub` (unique), `users.gmail_refresh_encrypted`,
`followups.delivery_attempt` (unique) and `followups.provider_message_id`.
Existing accounts and drafts are not backfilled. New Google users are provisioned
with their own organization and existing rotating app sessions. One-use PKCE
state is held by the local Gateway for five minutes. The callback delivers a
code through a same-origin browser channel. Google tokens remain server-side.
The encrypted grant includes the owner and Google subject. Each approved send
refreshes access before reserving a draft. The reservation commits before Gmail
is contacted, and only a valid receipt records sent time and provider ID. The
API accepts one to twenty distinct ASCII email addresses and sends plain text.
A reserved draft with no receipt cannot be replayed. Review uncertain sends
against Gmail manually. This local callback and single-process OAuth state
require a separate production configuration review before deployment.
