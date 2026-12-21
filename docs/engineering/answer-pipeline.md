# Shared answer pipeline and meeting-scoped Ask AI (stabilization Gates E and F)

Covers IMP-02, IMP-03, IMP-05 (Gate E) and IMP-15, IMP-16 (Gate F). IMP-12 (answer
diagnostics) is partly done: see "Trace/logging" and "Not done".
Everything below that needs a running model is **unmeasured here**; the test guide
(`docs/operations/stabilization-live-test-guide.md`) has the procedures.

## What the code showed (root cause of the false abstention)

For "Who is responsible for fixing duplicate payment webhooks, and what is the
deadline?" the answer path was:

1. The UI's "71 candidates" is a frontend count: structured rows (up to 20 per
   type, newest first, never ranked) plus the semantic chunks (here 7).
2. The question contains the word "deadline", so it is treated as a task question
   and skips the compound-question selector. `build_question_request` then
   serialized **every** structured row and **every** chunk, with no relevance
   floor, de-duplication or token trimming (`answer_input_tokens=7700`).
3. Transcript chunk text carried no speaker names. Only a de-duplicated speaker
   list per chunk was sent, so "who said / who owns" attribution was lost.
4. Structured tasks carried no assignee and a raw UTC `due_at`, so the one record
   that states ownership and deadline could not answer the question.

So the retrieval found the right excerpt (the UI showed it) and the model, a 3B
model reading ~70 mostly irrelevant records with no speakers, abstained. This is
the diagnosis from the code; the model's actual input was never captured. The
live ablation in the test guide confirms or refutes it.

## Gate E design

```
question + owner-scoped retrieval (structured page + semantic chunks)
   -> analysis (shared/utils/question_analysis.py): intents, entities, quoted phrases,
      typed filters (due_on, unassigned, statuses, assignee) - allowlisted values, never
      SQL, never a model; applied only when EVERY word of the question is explained by a
      filter, otherwise no filter is used and the question takes the normal path
   -> exact data first:
        list/count with a typed filter  -> answered from the authorized DB page
        one clearly matching task       -> owner/deadline from its canonical record
   -> otherwise the evidence engine (ai-service/app/evidence_engine.py):
        units = records + single speaker turns (speaker kept)
        score = idf-weighted term overlap + entities + phrases + intent cues + semantic prior
        select = coverage per meeting, near-duplicate removal, low-relevance tail dropped,
                 neighbouring turns of a strong hit, token budget from the real context
   -> model sees only the selected evidence; may cite only what it was shown
   -> existing citation / amount / recurrence / overdue validation (unchanged)
```

Key properties:

* **Breadth vs width**: retrieval stays broad (recall); the model reads a ranked,
  budgeted subset. The budget is `context - output reserve (2048) - safety margin -
  fixed prompt (1500)`, so it follows `AI_CONTEXT_TOKENS` (8192 default, 10240 local),
  floor 800. A set of 12 units or fewer that fits the budget is kept whole.
* **Speaker attribution**: chunk lines map one-to-one onto `source_segments`, so each
  selected turn is sent as `Speaker: text`. The compound path also shows speakers.
  Where the alignment does not hold, no speaker is invented.
* **Structured facts**: `CrossMeetingTaskRecord` now has `assignee_name`,
  `assignee_source` (`owner` for a chosen participant, `ai_suggestion` otherwise) and
  `meeting_timezone`; meetings expose their timezone. Deadlines are rendered in the
  meeting's zone ("22 Dec 2026, 17:00 IST", "23 Dec 2026 (date only)").
* **Exhaustive aggregates**: `due_on` (calendar day in each task's own meeting
  timezone; an unknown zone falls back to UTC), `unassigned_only`, `statuses` and
  `assignee` are parameterized SQL filters. They are derived only from an explicit
  date ("Dec 23"), "unassigned", a status word or "assigned to / <name>'s". Anything
  the filters cannot express discards ALL filters and the question goes to the normal
  path: before/after/by/between, "not", "overdue", relative days (tomorrow, Friday: the
  viewer's timezone is unknown), project or topic qualifiers ("for Atlas"), "completed
  by <person>", "not done" (it would also include cancelled work). For a filtered
  question the gateway fetches one page of up to 100 and the answer states "Showing N
  of M ... the list is partial" when `M > N` or when the 7000-character cap trims the
  list. A zero result for date/status/unassigned filters is "No tasks ... were found in
  your meetings / in this meeting"; the UI accepts that one sentence without citations
  (nothing matched, so nothing can be cited) and rejects any other uncited claim. A
  zero result for an *assignee* filter is not turned into a definite "no tasks": the name
  may be a project or a misread word, so the question continues to the model. A first name
  that matches several people is stated ("The name matches more than one person: ...").
  "Unassigned" means no assignee is recorded (no owner choice, member or AI suggestion);
  the answer says the transcript is not searched for statements that something is
  unassigned.
* **Task-fact answers** are only for an explicit ownership question ("who owns /
  is responsible for / is assigned") or deadline question ("deadline / due date / when
  is it due"), never for a loose "who approved" or "when is the release". The task
  itself must contain EVERY topic word of the question, score at least 0.55 and lead
  the runner-up by 0.15; otherwise the engine-selected evidence goes to the model. The
  answer begins "Closest matching task <title>", words an owner-chosen assignee as
  "assigned to" and an AI guess as "suggested assignee X (AI-suggested, unconfirmed)",
  and when the asked-for fact (owner or deadline) is not recorded it does NOT answer
  "none recorded": the question goes to the model so the transcript can be consulted.
  Owner-chosen assignees may be a meeting participant or a workspace member (shown as
  "a workspace member"; no display name is stored for a login).
* **Abstention**: deterministic only when there is no evidence at all. The relevance
  floor trims the lexical tail of the selected evidence; it does not by itself abstain,
  because the semantic prior is min-max normalised within the retrieved set and so always
  gives the best chunk a high score. Whether the evidence answers the question is the
  model's decision, as before.
* **Conflicts**: the model is told that a task record with `assignee_source "owner"` (and
  its `due_local`) overrides conflicting transcript wording and that `ai_suggestion` is
  unverified. This is an instruction, not a guarantee; it is covered by a prompt test and
  a PostgreSQL test that an owner's edit is what the next query reports, and the model's
  behaviour on a contradiction is a live-test item.
* **Every model path is bounded**: ordinary questions, and the overdue / unresolved /
  recurrence / task-filtered paths, all go through the evidence engine whenever the full
  bundle would exceed the budget (those tasks are pinned first). The selection is measured
  on the *serialized prompt* (ids and field names included) and tightened in up to five
  passes until it fits; the provider's exact token preflight remains the last guard. The
  compound-question path selects short passages through its own small choice schema and is
  bounded by construction.
* **Freshness**: after generation the Gateway re-validates the transcript revisions the
  evidence came from; if any was replaced meanwhile the answer is discarded with a "ask
  again" notice, and a failed re-check fails closed. Structured task and decision rows are
  durable owner-maintained records and are not tied to a transcript revision (see
  `audit-resolution.md`, E-07).
* **Safety unchanged**: citations are rebuilt server-side from retrieved records and
  must be among the ids the model was shown; money, recurrence, overdue and unresolved
  checks are untouched; transcript text stays untrusted data; nothing is cached across
  requests; no model, timeout, retry, lease or queue setting changed.
* **Trace/logging**: `answer_selection candidates=.. selected=.. omitted=.. est_tokens=..
  top_score=..`, `answer_selection_ms`, `answer_retrieval_ms` and `answer_aggregate` /
  `answer_task_fact` lines carry counts and timings only. At DEBUG level `answer_trace`
  lists, per unit, id, kind, score, token size, selected flag, reason (`selected`,
  `context`, `small_set`, `below_cutoff`, `duplicate`, `over_budget`, `not_reached`),
  meeting id and revision (the transcript id of a chunk), and `answer_trace_summary` gives
  the budget, evidence tokens, fixed prompt and output reserve, counts omitted per reason
  and the abstention reason. Never source text.

## Gate F: meeting-scoped Ask AI

* `CrossMeetingQuestionRequest.meeting_id` (optional) is an explicit request field.
  When set, the **Gateway**: verifies the caller owns that meeting (same
  Forbidden/NotFound as every other call), checks processing and indexing state (a
  meeting still processing returns "ask again once processing has finished"), forces
  the structured query to that meeting, restricts semantic search to
  `meeting_ids=[meeting]` (results are re-checked and filtered to current transcript
  revisions), passes `scope_meeting_id` to the AI service, and rejects any returned
  citation outside the scope.
* **Meeting Service**: `meeting_id` is applied in SQL for meetings, tasks, decisions
  and insights, always together with the owner and not-deleted predicates. Another
  owner's meeting id returns empty pages and leaks nothing (tested on PostgreSQL).
* **AI service**: fails closed if any evidence record lies outside `scope_meeting_id`.
* **No fallback**: an absent answer is "Not found in this meeting. Other meetings were
  not searched." Nothing is borrowed from other meetings, in answers, citations, errors
  or candidates.
* **UI** (`Ask AI` tab): shows the meeting title and scope, one question box, loading,
  cancel, answer, sources with "Open in this meeting" links, the not-found state, and
  safe error messages. It discards an answer that cites another meeting, cancels the
  request when leaving the tab, and clears when the meeting changes. It is a single
  question and answer, not a chat with memory.
* **Availability**: unchanged from the Intelligence page. Answer generation is enabled
  only for a dev build with `VITE_LOCAL_ANSWERS=1`; otherwise the tab explains it is
  unavailable. Enabling it for a production build is a deliberate release decision
  (see the release checklist); it was not flipped here.

## Not done (stated so nothing is assumed)

* **Hybrid breadth**: aggregates are exact for `due_on`, `unassigned`, task status and
  assignee, alone or combined, when the whole question is explained by them. Other
  aggregates ("pending approval", "deferred items", date ranges, "by <person> completed",
  project-qualified lists) still rely on retrieval and the model.
* **Conflict handling** between a corrected canonical fact and an old AI extraction is
  instruction-level on the model path (see "Conflicts"); there is no post-check that the
  model's wording respects it.
* **IMP-12 in full** (a persisted answer-log store or dashboard) is not built; logs and
  the DEBUG trace are the diagnostics, summarised by `scripts/summarize_answer_logs.py`.
* **Cross-meeting source coverage** is enforced per meeting for relevant units; no
  claim is made for questions whose evidence is not retrieved at all.
* **Live measurements** (accuracy on the section 12 matrix, abstention rates, token and
  latency before/after, cold/warm, memory) need the Ollama machine.

## Tests

* `test_evidence_engine.py`: question analysis (intents, typed filters and the cases that
  must NOT filter, strict owner/deadline detection, hostile text), trace reasons,
  the Atlas scenario (small speaker-labelled prompt, at most 40% of the baseline),
  budget, coverage, duplicates, determinism, trace without text, citation ids, exact
  list/count/partial/none answers, task-fact answers and their refusals, scope
  violation, no-evidence abstention.
* `test_cross_meeting_postgres_integration.py` (opt-in, real PostgreSQL): the due date
  uses each meeting's own timezone (including a task whose UTC date differs), unassigned
  semantics, assignee facts, meeting scope on every evidence type, and cross-owner
  isolation.
* Existing answer, evidence, repository, route and gateway tests pass unchanged except
  for the new contract fields.
* Frontend: `AskMeetingPanel.test.tsx` (scope, validation, citations, not-found, out of
  scope discard, errors, cancel, scope change).
