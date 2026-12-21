# Stabilization status (Gates A to H)

Audit findings and their resolution: `audit-resolution.md`.
Source of scope: `CONVERRA_FINAL_STABILIZATION_PLAN.md` (the 16 items, IMP-01 to IMP-16).
This file records what changed, the evidence, and what is **not** verified. It separates
automated results from things that need the model machine. Nothing was pushed or deployed.

## Item by item

| ID | Outcome | Evidence | Not verified / open |
|---|---|---|---|
| IMP-01 follow-up recipients | Fixed in code: lenient model boundary, deterministic grounding and name association, no recipient retry, resolution UI | `followup-recipients.md`; `test_followup_recipients.py`, `test_ai_followup_agent.py`, `RecipientHelper.test.tsx` | Live first-pass rate and latency saved (guide §5) |
| IMP-02 false abstention | Root cause found in code (every candidate sent, no speakers, no assignee facts); fixed by the evidence engine and exact-data answers | `answer-pipeline.md`; `test_evidence_engine.py` (Atlas scenario at most 40% of baseline tokens; offline ablation shows about 6,700 to about 270 estimated tokens) | Live confirmation with llama3.2:3b (guide §6, ablation script) |
| IMP-03 ranking/selection/context | Engine: scoring, coverage, de-dup, budget from the real context | same | Parameters (floor 0.2, tail 0.35, small-set 12) chosen on synthetic fixtures; tune on the live matrix |
| IMP-04 latency/tokens | Prompt reduced structurally; no model or budget change | offline estimates only | p50/p95 before/after (guide §8) |
| IMP-05 speaker identity | Speaker kept per turn in prompts (engine and compound path) | `test_evidence_engine.py` | Whether the 3B model uses it better |
| IMP-06 summary 404s | Expected absence confirmed; request now waits for durable status; real errors still distinct | `MeetingDetailsPage.test.tsx` (5 new tests) | Network-tab check on a live job |
| IMP-07 memory | Admission, residency and release policy read from the code and documented with a decision rule; no change made (not justified without numbers) | `docs/operations/local-memory-and-residency.md`, guide §8 | All measurements; Ollama behavior after a cancelled request |
| IMP-08 indexing authorization | Limit demonstrated in code; early-stop guard added (elapsed-time aware, unverified vectors removed, distinct worker failure label); real fix proposed, needs owner choice | `index-authorization-window.md`, `test_index_authorization_window.py` | Live behavior on a long transcript; owner decision on the proposed fix |
| IMP-09 assignee correction | Done: assign a participant of the meeting, clear, edit; AI suggestion kept as provenance | `task-editing.md`; PostgreSQL integration tests | Browser walkthrough |
| IMP-10 deadline year | Root cause found and fixed; policy documented; audit found and fixed further wrong-date cases | `deadline-resolution.md`; `test_deadline_resolution.py` (30 tests) | `due_text` fidelity of the 3B model (guide §2) |
| IMP-11 task editing/protection | Done: versioned edits, provenance, AI persistence proven insert-only | PostgreSQL integration (disposable embedded PostgreSQL 16.2 with timezone data) | 32 passed on the final tree: participants, task editing (including explicit unassignment and removal provenance) and cross-meeting (daylight saving, unknown-zone fallback, status/assignee filters, owner edit reflected in the next query). |
| IMP-12 hybrid structured+semantic | Exact filters for due date (meeting timezone), unassigned, status and assignee, applied only when the whole question is explained by them; strict task-fact answers; partial-coverage wording; redacted per-unit trace and budget summary (a persisted answer-log store is not built) | `test_cross_meeting_postgres_integration.py`, `test_evidence_engine.py` | Other aggregates ("pending approval", ranges, project qualifiers) still rely on retrieval |
| IMP-13 participant editing | Done: new table, add/edit/confirm/merge/remove, UI | `participant-management.md`; PostgreSQL integration | |
| IMP-14 reference integrity | Done: same-meeting composite FK, SET NULL on the participant column only, version bumps on re-pointing | migration checks on real PostgreSQL 16 | Follow-up drafts hold no participant id (by design, documented) |
| IMP-15 meeting Ask AI | Done in dev builds (answers are off in production builds by default): tab, explicit scope, no fallback, discards out-of-scope citations | `AskMeetingPanel.test.tsx`, `test_meeting_scope.py` | Live matrix (guide §7); answers stay dev-only by default |
| IMP-16 scoped citation/auth | Done (dev builds for the UI) at Gateway, Meeting Service SQL and AI service; each fails closed | `test_meeting_scope.py`, PostgreSQL cross-owner tests | |

## Verification run (this machine, Windows, no Docker/Ollama)

* Backend `backend/tests` full run, frontend full run, type-check and build, and the
  opt-in PostgreSQL integration suites on a disposable embedded PostgreSQL 16.2 (with
  timezone data) are recorded in the final section below.
* Migration chain 0001 to 0021 upgraded, constrained, downgraded and re-upgraded on real
  PostgreSQL; backfill checked.

## Contract and behavior changes to know about

1. `PATCH /tasks/{id}` content edits (`title`, `description`, `assignee_id`, `due_at`, ...)
   now require `expected_version` (422 otherwise); status-only changes do not.
2. `PATCH /meetings/{id}` no longer replaces `participants` (a different list is
   rejected); creation normalizes names (trim, de-duplicate ignoring case, 100 names of
   200 characters at most).
3. Task output has `due_text`; a model-only `due_date` without a quote or a meeting date is
   dropped. Deadlines are date-only (end of local day, shown as a date) unless a clock
   time is unambiguous.
4. Follow-up recipients: an address survives only if valid, present in the transcript and
   near the named person. The recipient correction retry was removed.
5. Structured evidence tasks gained `assignee_name`, `assignee_source`, `meeting_timezone`;
   the question request gained `meeting_id`; the answer request gained `due_on`,
   `unassigned_only`, `scope_meeting_id`. Overview records gained `assignee_participant_name`
   and `meeting_timezone`.
6. Migrations 0020 (participants) and 0021 (task version and edit provenance). The Task 06
   launcher pins 0021 and requires `task06.py migrate` before `start` on an older isolated
   database. No existing database was migrated.
7. Transcript indexing can now fail with `INDEX_AUTHORIZATION_WINDOW` (503) before any write.

## Residual risks and decisions for the owner

* All model-quality claims are unmeasured: run the live guide before release.
* Indexing of transcripts that embed slower than about 100 s is still impossible until an
  option in `index-authorization-window.md` is chosen.
* Ask AI and global answers remain enabled only for dev builds with `VITE_LOCAL_ANSWERS=1`.
* A full reprocess of a meeting that already has tasks appends new task rows (pre-existing,
  unchanged); de-duplication is a separate decision.
* No CI exists; CORS, body limits, rate limits and TLS must be set at the deployment edge
  (`release-hardening-checklist.md`).
* The three synthetic fixtures were reconstructed from the plan's condensed oracle, not from
  the original transcripts; supply the originals if exact reproduction matters.

## Final verification results (this machine)

| Suite | Result |
|---|---|
| Backend `backend/tests` (full) | 1263 passed, 70 skipped (opt-in live/PostgreSQL/Redis suites), 0 failed, after the audit-resolution fixes. Run alone; the Celery heartbeat test is timing-sensitive under load. |
| PostgreSQL integration (disposable PostgreSQL 16.2 with timezone data) | 25 passed: 9 participants, 10 task editing (including overdue counts against the date-only and timed conventions and AI-persistence safety), 6 cross-meeting filters and scope. Run after the audit fixes; later commits did not touch the Meeting Service. |
| Migration 0001 to 0021 | Upgrade, backfill, every constraint, downgrade and re-upgrade verified on real PostgreSQL. |
| Frontend | 196 passed in 21 files; type-check and production build pass. Upload page tests are timing-sensitive under CPU load (do not run suites concurrently). |
| Independent audits | Two separate reviewers. Audit 1 (plan sections 4 to 7: dates, ownership/lock order, timezone, recipients, stale editors) and audit 2 (Gates E to G: typed-filter over-reach, task-fact wording, empty-result handling, scope notices, indexing guard accounting, trace fields, accessibility) found defects that were fixed and tested; doc claims were corrected. A selection-loop defect (second ranking pass skipped) was found while testing the trace and fixed. |

Not run anywhere: Docker stack, Ollama, a browser, Gmail, and the Celery/Redis opt-in
integration. See the live test guide.
