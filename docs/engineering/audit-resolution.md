# Independent audit resolution (final defect round)

Source: the independent read-only audit written against commit `434e129`
(`audit report.txt`). This document reconciles each finding with the repository as it is
now, says what was independently verified, what was fixed (and where it is tested), what is
deliberately deferred, and what remains unverified.

Severity labels below are the auditor's unless marked "re-rated". Re-rating reasons are
given where this review disagrees.

## Summary

* Findings already fixed by commits made after the audited head: **E-01, E-02, E-06
  (prompt level), F-02, H** (the full-suite claim), and part of **G2**.
* Fixed in this round, each with a regression test: **C-01, A-01, E-05,
  E-04 (fit), E-08, D-01, B-01, F-01**.
* Verified not reproducible: **G1** (polling hides the summary).
* Deferred with a justification: **A-02, A-03, B-02, C-02, D-02, E-03, E-07, G3, G4, G5**.
* Owner decision / not verifiable here: **G2 (long indexing), live acceptance**.
* Not run on this machine (Docker, Ollama, browser, Gmail): all live acceptance. That
  includes answer accuracy, token counts and latency; **no live number is claimed**.

## Resolution matrix

| ID | Finding (auditor severity) | Status | Implementation evidence | Tests | Remaining limitation |
|---|---|---|---|---|---|
| E-01 (P0) | Ranked-fill loop skipped (`() if chosen else ranked`) | **Fixed** (before this round, `fa23cbb`) | `evidence_engine.py`: `kept_whole` computed once before both loops | `test_strong_units_beyond_the_first_per_meeting_are_selected_while_budget_allows`, `test_the_trace_explains_why_each_unit_was_kept_or_dropped` | Live effect on false abstention is unmeasured |
| E-02 (P0) | Deterministic answers ignore question constraints | **Fixed** (`fa23cbb`) | `question_analysis.py`: a filter applies only if every word of the question is explained; the audit's four examples now give assignee+date, status+date, no filter (project), no filter (extra clause); verified against the current analyzer | `test_a_typed_filter_is_discarded_when_the_question_adds_anything_it_cannot_express`, `test_filters_combine_only_when_each_word_is_explained` | Project names are not resolved to meeting filters (they go to the model) |
| E-03 (P1) | No absolute semantic confidence floor | **Deferred, documented** | Re-rated P2: the min-max prior only affects *selection*; abstention is the model's job and no deterministic "not found" is produced from it (`answer-pipeline.md`, "Abstention") | n/a | Raw Qdrant scores are not calibrated across queries; an absolute floor needs live score distributions before it can be set safely |
| E-04 (P1) | Budget estimated from text, not the serialized prompt | **Fixed (fit)** | `CrossMeetingAnswerService._select_fitting` measures the real request and tightens the selection (max 5 passes); provider preflight kept | `test_the_serialized_prompt_not_just_the_raw_text_fits_the_evidence_budget` | The estimator is still characters/3.2, not the model tokenizer; exact counting stays the provider preflight's job |
| E-05 (P1) | Overdue/unresolved/recurrence/task-filter paths bypass the selector | **Fixed** | Same `_select_fitting`, with the question's tasks pinned first (`pinned_record_ids`) whenever the full bundle exceeds the budget | `test_overdue_and_unresolved_questions_never_send_an_unbounded_bundle` | The compound-question path uses its own passage-choice schema (bounded by construction, not by `select_evidence`) |
| E-06 (P1) | Corrections not protected in generated answers | **Fixed at prompt level; deterministic path unchanged** | `cross_meeting_agent.py` INSTRUCTIONS: `assignee_source "owner"` / `due_local` override conflicting transcript wording, `ai_suggestion` is unverified; unassignment is now stored (C-01) so there is no stale suggestion to contradict | `test_the_prompt_tells_the_model_to_prefer_the_owners_corrected_task_facts`, `test_an_owner_edit_is_what_the_next_query_reports` (PostgreSQL) | There is no post-check that the model's wording respects the instruction; its behavior on a contradiction is a live-test item |
| E-07 (P1) | Structured rows lack a current-revision boundary | **Deferred, documented** | Re-rated P2: tasks and decisions are durable, owner-maintained records that are meant to survive a transcript change; only transcript chunks are revision-bound, and they are validated | existing transcript-revision tests | A question about "the current transcript" can include historical AI-extracted rows the owner never edited; distinguishing them needs a revision column on tasks (a migration), a product decision |
| E-08 (P1) | Revision validated before generation only | **Fixed** | Gateway `_evidence_still_current`: re-validates after generation; stale means discard with a notice; a failing re-check fails closed | `test_a_transcript_replaced_while_the_answer_was_generated_discards_the_answer`, `test_a_failing_freshness_recheck_fails_closed` | A replacement between the re-check and the HTTP response is still possible (milliseconds) |
| A-01 (P0) | Plausible unquoted model date persisted | **Fixed** | `resolve_task_deadline`: without a quote the model date is accepted only if the task's source text writes out that exact date; no source text means dropped | `test_a_plausible_unquoted_model_date_is_not_evidence`, updated `test_unquoted_model_date_must_fall_after_the_meeting` | Spellings the parser does not know ("the 28th") are dropped (fail closed) |
| A-02 (P1) | A stated time with a zone name is discarded | **Deferred, documented** | Re-rated P2: the date is kept date-only; the instant is never guessed (`deadline-resolution.md`) | existing tests | "5 PM IST" loses its time; honoring it needs a vetted zone-abbreviation table (EST/IST/CST are ambiguous) |
| A-03 (P1) | A quote is checked against the transcript, not the task | **Deferred, documented** | The quote must occur in the task's own `source_text`, which is the transcript passed for that operation; per-task proximity is not enforced | `QuotedWordsMustComeFromTheTranscript` | A valid date of one person's task could be attached to another's; a task-local window needs live fidelity data to avoid dropping true deadlines |
| C-01 (P0) | Unassignment resurrects the old AI suggestion | **Fixed** | `task_service.update_task` and `reassign_tasks` (participant removal): the owner's "no assignee" clears `suggested_assignee_name` and records it in `owner_edits.assignee.original_suggestion`; the editor has an explicit "Leave unassigned (reject the AI suggestion)" | `test_assign_rename_and_clear_a_participant_keep_the_ai_suggestion` (now asserts cleared + provenance), `test_rejecting_an_ai_suggestion_with_no_participant_is_recorded_and_idempotent` (list, unassigned filter, assignee filter), removal test; frontend `lets the owner reject an AI suggestion with an explicit unassignment` | Data from before this change (a suggestion left after an earlier clear) is not back-filled |
| C-02 (P1) | Full reprocessing can add duplicate tasks | **Deferred, documented** | Pre-existing and acknowledged; AI persistence stays insert-only so owner edits can never be overwritten; selective retry is the safe path | existing persistence tests | Reconciling new AI tasks with existing canonical ones needs a matching policy decision |
| B-01 (P1) | Participant removal lacks a version check | **Fixed** | `expected_version` required end to end (route, Gateway, service, UI); stale gets 409 | `test_removing_a_participant_changed_since_the_dialog_opened_is_refused`, route test requiring the parameter, PostgreSQL removal tests, `ParticipantsPanel.test.tsx` | |
| B-02 (P1) | Follow-up drafts carry no canonical participant reference | **Deferred, documented** | Drafts are text a human reviews; recipients are never filled by AI and sending needs explicit confirmation (verified by the auditor) | n/a | A participant correction does not rewrite an existing draft's suggested recipients |
| D-01 (P1) | Name-near-address association is only proximity | **Fixed** | `recipients._associated`: local-part match or direct introduction through link words inside one sentence | `test_several_people_near_one_address_only_the_one_it_belongs_to_keeps_it`, `..._a_name_that_merely_precedes_an_address...`, `..._an_address_the_transcript_ties_to_the_person_is_kept` | A genuine pair phrased in an unlisted way keeps only the name (the safe direction; the resolution UI handles it) |
| D-02 (P1) | An address with no name bypasses association | **Deferred, justified** | Re-rated P2: it must still occur in the transcript, it is a review-only suggestion, and `recipients` stays empty until the owner confirms the list; no automatic send exists (auditor confirmed) | `test_an_address_without_a_name_is_review_only_but_must_be_in_the_transcript` | |
| F-01 (P1) | Answers cannot be enabled in a production build | **Fixed (explicit switch)** | `answersEnabled()`: `VITE_ANSWERS_ENABLED=1` at build time works in any build; the dev flag still works only in dev; default off. Server-side authentication and scope are unchanged | `answerErrors.test.ts` (`answersEnabled`) | Turning it on is still a release decision; see `release-hardening-checklist.md` |
| F-02 (P2) | Processing notice shown as "Not found" | **Fixed** (before this round, `e6decb9`; stale and failed-index notices added now) | `answerErrors.ts` notices, `AskMeetingPanel` | `AskMeetingPanel.test.tsx`, `answerErrors.test.ts`, `test_meeting_scope.py` | |
| G1 (P2) | Status polling may hide a shown summary | **Not reproducible** | Reading the code suggested it could; a test with a running job and a poll shows the summary stays and is requested once, also without any change to the component | `a status poll never hides or reloads a summary that is already shown` | |
| G2 (P1) | Long indexing exceeds the signed window | **Bounded design; real fix = owner decision** | Fail-fast, elapsed-time accounting, cleanup of unverified vectors, distinct worker failure label (`authorization_window_exceeded`); decision record with the recommended option and the measurement to take | `test_index_authorization_window.py` (+3), `test_transcript_indexing_lifecycle.py` (+2) | Transcripts that embed slower than about 100 s cannot index until option 1 or 3 is approved |
| G3 (P1) | No new memory policy | **Deferred, documented** | `local-memory-and-residency.md` states the policy and the decision rule; no change is justified without numbers | n/a | Needs the live sampling |
| G4 (P1) | Browser abort does not prove Ollama stops | **Deferred (live)** | Cancel is fenced client-side; downstream stop is a live test | live guide | Unverified |
| G5 (P1) | Production edge controls | **Documented** | `release-hardening-checklist.md` | n/a | Deployment work (TLS, limits, persistence, backups) |
| H (P0) | Full suite never passed cleanly | **Resolved here** | See "Verification" | see below | Live gates remain |

## Verification (this machine; Windows; no Docker, Ollama, browser or Gmail)

See `stabilization-status.md`, "Final verification results", for the numbers of the last
complete run. Every fix above has a regression test. The tests were written to assert the
defect's symptom; the selection-loop test and the existing tests whose expectations changed
(unassignment, removal, unquoted dates) were seen failing against the old behavior. This
review did not mechanically revert every fix to prove each new test fails without it. G1
passed without any change and is therefore recorded as not reproducible.

## Release readiness

* **Code-level blockers (the auditor's P0 list): resolved.** E-01, E-02, C-01, A-01 and
  H are closed with regression tests.
* **Not releasable as "production verified" until**: the live acceptance sequence has been run
  on the isolated machine (live guide sections 1 to 8 and 7b), the owner has decided the
  indexing option (G2) and the production answer switch (F-01), and the deployment edge items
  in the hardening checklist are done.
* No claim is made about live answer accuracy, citation behavior with the real model, token
  usage or latency. Those are recorded by running the guide and are not estimated here.

## Deferred and non-blocking (for the backlog)

A-02 explicit-zone times, A-03 task-local date evidence, B-02 draft participant references,
C-02 reprocessing reconciliation, D-02 name-less addresses, E-03 absolute relevance floor,
E-07 durable-versus-extracted row provenance, CI configuration and browser E2E tests.
