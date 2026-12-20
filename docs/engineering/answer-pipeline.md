# Shared answer pipeline and meeting-scoped Ask AI (stabilization Gates E and F)

Covers IMP-02, IMP-03, IMP-05, IMP-12 (Gate E) and IMP-15, IMP-16 (Gate F).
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
      typed filters (due_on, unassigned) - allowlisted values, never SQL, never a model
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
  timezone) and `unassigned_only` are parameterized SQL filters. For these the
  gateway fetches one page of up to 100 and the answer states "Showing N of M ...
  partial" when `M > N`. A definite empty result is "No tasks ... were found", not an
  abstention, because the query is exhaustive for the owner. Top-k is never used to
  claim completeness.
* **Task-fact answers** need the task itself to cover at least 60% of the question's
  topic words, a score of at least 0.55 and a 0.15 margin over the runner-up;
  otherwise the engine-selected evidence goes to the model. The answer names the
  task, labels an AI-suggested assignee "AI-suggested, unconfirmed", and says "no
  assignee / no deadline recorded" instead of guessing. (For "Who owns payment
  idempotency?" the task title lacks "payment", so it deliberately goes to the model.)
* **Abstention**: deterministic only when there is no evidence at all, or a topic
  question has neither a lexical nor a semantic match. Otherwise the model decides,
  as before; the semantic score is a prior, so approximate retrieval still reaches it.
* **Safety unchanged**: citations are rebuilt server-side from retrieved records and
  must be among the ids the model was shown; money, recurrence, overdue and unresolved
  checks are untouched; transcript text stays untrusted data; nothing is cached across
  requests; no model, timeout, retry, lease or queue setting changed.
* **Trace/logging**: `answer_selection candidates=.. selected=.. omitted=.. est_tokens=..
  top_score=..` and `answer_aggregate` / `answer_task_fact` lines carry counts only.
  `EvidenceSelection.trace` has ids, kinds, scores and sizes for diagnostics, never text.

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

* **Hybrid breadth**: aggregates are exact for `due_on` and `unassigned`. Other
  aggregates (status counts, "pending approval", "deferred items") still rely on
  retrieval and the model and are reported as non-exhaustive by the model's wording.
  Typed filters for them would be a further extension.
* **Conflict handling** between a corrected canonical fact and an old AI extraction is
  covered only where structured facts are used directly (they are canonical); the model
  path is told to prefer structured task facts (existing instruction).
* **Cross-meeting source coverage** is enforced per meeting for relevant units; no
  claim is made for questions whose evidence is not retrieved at all.
* **Live measurements** (accuracy on the section 12 matrix, abstention rates, token and
  latency before/after, cold/warm, memory) need the Ollama machine.

## Tests

* `test_evidence_engine.py`: question analysis (intents, typed filters, hostile text),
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
