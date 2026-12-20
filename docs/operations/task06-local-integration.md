**Historical procedure for Tasks 06–09.** The Task 10 launcher now requires
Google credentials and a newer revision (the head is now 0021). Use [Task 10 acceptance](task10-acceptance.md)
for the current checkout. Password signup is no longer available.

# MannerAI local acceptance · Task 09 on the Tasks 06–08 stack

Run from the repository root in Windows PowerShell. Use only these synthetic
records. The three disposable stores must remain running. Stopping them loses
their temporary data. Do not use the root Compose stack, start-infra or
run-service scripts for this workflow.

## Safely restart the isolated application

1. If the previous launcher is open, wait for all processing and indexing to
   finish and any answer request to return. Press **Ctrl+C** once in the
   launcher terminal. Wait for the prompt. Close any SQL client attached to
   the disposable database. Leave Docker Desktop and local Ollama running.
   If the containers have been stopped or work is stuck, pause and diagnose.
2. In Windows PowerShell run the following block once. Startup runs only after
   migration succeeds. The launcher pins the local Docker engine, Compose
   project, tmpfs PostgreSQL, network and server identity. It refuses an
   unexpected revision, another database session or unfinished jobs.

```powershell
# Run from the repository root.
if (-not (Test-Path -LiteralPath '.\scripts\task06.py')) { throw 'Open PowerShell in the repository root.' }
.\.venv\Scripts\python.exe .\scripts\task06.py migrate
if ($LASTEXITCODE -ne 0) { throw 'Isolated migration failed. Startup cancelled.' }
.\.venv\Scripts\python.exe .\scripts\task06.py start
```

Expect **Verified task06_browser on 127.0.0.1:55436 at revision 0017.**
or **Already at revision 0018. Verifying schema.** Then expect
**Task 06 migration committed: 0018_task_completion_events (head), completion trigger and participant columns verified.**
Revision 0018 adds completion history from this point forward. Existing records
are preserved. Older completions have no inferred dates.

### Later restarts after migration

Skip this command if the launcher above is running.

```powershell
.\.venv\Scripts\python.exe .\scripts\task06.py start
```

Wait for **READY http://127.0.0.1:5173/signup** and keep the terminal open.
Startup checks isolated container bindings, revision 0018, outstanding work,
Redis DB 1, Qdrant, model identities, the parity file and available RAM.
It starts five HTTP services, Vite, the solo Celery consumer and the Meeting
outbox dispatcher. It checks signed and unsigned Meeting reads, Gateway
authentication through Vite, task registration, queue selection and the
first dispatcher poll. Model execution still verifies runtime identity,
token counts, budgets and schemas per request. No calibration is required.

## Browser checklist

Use one private browser window and fresh accounts so old stored extractions
cannot mask changes. Leave existing meetings untouched. After login, navigate using the sidebar.
A full page load can require sign-in again because the browser keeps tokens
in memory.

- [ ] **Landing and authentication.** Open [Home](http://127.0.0.1:5173/).
  Choose **Create your workspace**. Use cedar.review09@example.com and
  a unique throwaway password of at least 12 characters. Click **Create
  account**, confirm success, follow **Sign in** and use the same credentials.
  Check Overview and Meetings for an empty workspace.
- [ ] **Navigation.** In Edge DevTools use Ctrl+Shift+M with Responsive
  widths 1366, 1051, 1050, 768, 390 and 320 px. Check Overview, Meetings,
  Add transcript, Settings and the account menu. Tab to the account control,
  press Enter, verify the full email and press Escape. All links must be
  reachable, with visible focus and no account/button overlap or clipped
  text. At narrow widths scroll the navigation strip as needed. Repeat at
  390 px on the populated workspace, Intelligence and Analytics.
- [ ] **Input checks without submitting.** Open **Add transcript**. Verify
  the device timezone and browser language defaults. Paste these two lines
  into **Paste transcript** and expect two speaker-labelled preview rows.

  ```text
  Kai: Is the release ready?
  Mira: The test account is missing.
  ```

  Expand **Edit transcript segments as JSON**, replace the contents with
  `[` and check the validation message. Drop a synthetic unsupported file
  such as a blank .docx and check the format error and disabled submit.
  Click **Cancel**. The meeting list must still be empty.
- [ ] **Create the first meeting.** Click **Add transcript** and
  confirm your personal workspace appears. Enter **Cedar launch** for the title,
  **19 December 2026, 10:00** for local date/time, **Asia/Kolkata** for the
  meeting timezone (type Kolkata to find it). Expand **Description and
  participants** and enter **Mira, Jonah, Kai** as participants. Leave description
  blank. Search for English in Language and choose **en**. Drop
  [cedar-launch.json](synthetic/cedar-launch.json) in docs/operations/synthetic.
  Confirm language en and four segments. Click **Create meeting and submit
  transcript** once. Expect a unique meeting page and submission notice.
- [ ] **Wait for both jobs.** Check **Transcript** for four turns by three speakers.
  Track **AI processing** and **Transcript indexing** until both show completed.
  The page polls every five seconds. CPU inference can take several minutes.
  Stop on failed, partial, repeated unavailable status or no progress for 15
  minutes. Do not resubmit. A queued job alone does not pass.
- [ ] **Inspect all outputs.** Summary should describe the launch decision.
  Tasks should attribute the release notes to Mira as an unverified suggestion,
  due December 21 in the meeting timezone. The checklist review has no assigned
  owner. Decisions must keep offline mode disabled for version one. Insights
  should identify the unavailable test account. Follow-up should show an
  unsent draft to Kai about the release notes, without invented addresses,
  confirmed recipients or claims that delivery already happened.
- [ ] **Create the second meeting** only when both first jobs finish. Repeat
  the same form with **Cedar pilot**, **19 December 2026, 11:00**, the same
  timezone and participants, and use **Choose a file** for [cedar-pilot.json](synthetic/cedar-pilot.json).
  Expect five segments, a distinct meeting and both completed statuses.
  Check Summary and Decisions for the blue banner, Tasks for Jonah's checklist
  due December 22, Insights for unknown vendor approval and Follow-up for an
  unsent draft to Mira. Neither meeting should list a promise to
  email materials as a decision. Flag duplicate claims or invented approvals. Never
  authorize Gmail or send a message.
- [ ] **Check persistence.** Open Meetings and reopen both entries. Expect
  exactly two meetings for this fresh account, distinct transcripts, saved
  summaries and the same job outcomes.
- [ ] **Search.** In Search (/search), enter **Who is waiting for legal sign-off
  on the vendor contract?** and click **Search**. Find the pilot excerpt,
  expand **Source references**, then choose **Open source meeting**. Confirm
  the linked transcript supports the excerpt.
- [ ] **Cross-meeting answer.** In Intelligence (/intelligence), enter
  **What did we decide about offline mode for Cedar, and is legal approval
  of the Cedar vendor contract confirmed?** Click **Explore evidence**. Check
  that both meetings are represented. Click **Generate answer** once.
  Require disabled offline mode and unknown legal approval, with citations
  linking to both correct meetings. Check each source. Insufficient evidence
  is a safe refusal, but does not pass this specific two-source case.
- [ ] **Analytics.** Open Analytics (/analytics) and click **Refresh**.
  Expect two meetings, four and five segments in speaker participation, and
  task, decision and follow-up totals consistent with the saved records.
  Under **Task completion over time** expect an empty 12-week history.
  Record the current Completed tasks total.
- [ ] **Complete and reopen.** Open Meetings → Cedar launch → Tasks.
  Click **Mark done** once on the release notes task. Wait for **Reopen**.
  Navigate away and back to verify persistence. In Analytics click **Refresh**.
  Expect the Completed tasks total to rise by one and the current UTC week
  to show one completion. Reopen the same task and refresh Analytics.
  The total should return to baseline and history stay at one. Mark it done
  again and refresh. Expect baseline plus one completed task and two events
  across the weekly bars. Another refresh must leave both counts unchanged.
- [ ] **Loading and recovery.** With no jobs running, open Analytics. In
  DevTools → Network, select Slow 4G and click Refresh. Expect a pending
  indicator and disabled Refresh until the request finishes. Select Offline
  and refresh using the in-app button. Expect a visible failure with saved
  results retained. Restore No throttling and click **Retry**. Expect the
  same totals, no stale error and no duplicate completion. Avoid browser reload.
- [ ] **Owner isolation.** Open the account menu, click **Log out** and repeat signup and login with
  cedar.other09@example.com and a different temporary password. Meetings
  and Analytics must show no Cedar data or completion events. Repeat the same search and evidence
  retrieval. No first-account source or answer should be exposed. Sign back
  in as the original owner and confirm both meetings and two completion
  events remain. Do not delete fixtures. Record pass/fail for each check.
  Acceptance is pending until the owner completes this workflow.

## If anything fails

In another PowerShell terminal at the same root, run once while the first
terminal remains open.

```powershell
.\.venv\Scripts\python.exe .\scripts\task06.py diagnose
```

Record the failing checklist item, time, visible status and diagnostic output.
For an unexpected refusal, record whether both excerpts were visible, the
answer heading, synthetic answer text and the linked meeting titles. Evidence
exploration and generation retrieve independently. Never share tokens, request
headers, browser storage, credentials or HAR exports.
Diagnostics show recent filtered events, memory, service readiness, aggregate
job states and error categories, persisted counts, queue depth and vector
count. They do not read transcript text or queue payloads. A worker busy with
one job can have an empty queue. Keep failed results for review.

The launcher samples available RAM every three seconds and reports it each
minute. Its local startup thresholds are 2.5 GiB initially and 2 GiB while
launching. On a low-memory warning, pause submissions and close unrelated
applications. Wait until both jobs finish before using Ctrl+C in the startup
terminal to stop this session. Do not stop Docker or remove the stores.

## Review notes and file map

The gateway re-runs owner-scoped retrieval for each answer and validates
the sources against current records. The AI service previously asked for
`record_id` while presenting structured rows with `id`. The prompt also
failed to distinguish an explicitly unknown status from missing evidence.
All source types now carry the requested citation key. The prompt asks for
support for each part. Duplicate or unrecognized identifiers fail validation.
The page shows the returned insufficiency flag. Given two valid chunks,
the Cedar question bypasses the empty-source and missing-decision exits.
The original generation payload is unavailable, so the specific earlier
refusal remains unconfirmed. Do not reinterpret a refusal as success.

A schema-valid decision could also describe a personal delivery assignment.
The decision prompt distinguishes the two, and a narrow English-language
filter excludes common one-off delivery statements. Review both false
positives and missed paraphrases. These changes apply to new processing.

Task 09 changes, relative to the existing uncommitted integration work

- `frontend/src` — `styles.css`, `routes/index.tsx`, `components/ui/{Brand,Icon,StatePanel}.tsx`,
  `pages/{Auth,Upload,MeetingDetails,Search,Intelligence,Analytics,Settings}/index.tsx`,
  `services/{analyticsApi,meetingApi}.ts`, `utils/meetingTime.ts` and its tests,
  plus Upload, MeetingDetails and Analytics page tests. Overview and Meetings
  use the shared layout, tokens and components.
- `backend/ai-service` — `agents/{cross_meeting_agent,decision_agent}.py`
  and `app/cross_meeting_answers.py`.
- `backend` — `migrations/versions/0018_task_completion_events.py`,
  `shared/database/models/task.py`, `shared/schemas/analytics.py`,
  `meeting-service/app/repositories/analytics_repository.py` and
  `meeting-service/app/services/analytics_service.py`.
- `backend/tests` — `test_ai_decision_agent.py`, `test_ai_ollama_provider.py`,
  `test_cross_meeting_answer_service.py`, `test_cross_meeting_evidence_service.py`,
  `test_analytics_service.py` and `test_analytics_postgres_integration.py`.
- `scripts/task06.py`, `scripts/task06_stack.py` and this runbook extend the
  earlier launcher and checks. The disposable Compose configuration, Cedar
  fixtures, prior migration connection support, dispatcher, outbox, worker,
  existing local answer API and their earlier test changes remain in place.
