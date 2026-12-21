# Indexing authorization window (stabilization Gate G, IMP-08)

## Finding (verified in code; live behavior not reproduced)

* A transcript-indexing job carries an RS256 authorization signed by the AI service. Its
  lifetime is hard-capped at **120 s** (`_MAX_TTL_SECONDS` in
  `shared/security/transcript_indexing_authorization.py`, enforced when issuing and
  verifying).
* The Search service verifies it on entry, embeds the whole transcript, and re-checks
  the source with the **same bearer** against the Meeting Service three times: before
  embedding, after embedding, and after the vector write. The Meeting Service verifies
  the token again each time (`routes/transcripts.py`), so an expired token fails closed.
* The Worker's HTTP budget for the Search request is 300 s in the local profile (60 s is
  the code default of `index_request_timeout_seconds`; confirm the value in your launcher
  or settings). The "120 s" validity is the token cap in
  `shared/security/transcript_indexing_authorization.py`; the "about 100 s" below is that
  cap minus the 15 s reserve, minus the time the eligibility check before embedding takes.
* Therefore a transcript whose embedding takes longer than the remaining validity (about
  120 s after issue) can never complete: the work finishes, the post-embedding re-check
  is rejected, nothing is published (fail closed), a bounded retry is consumed, and a
  fresh authorization has the same 120 s. Slow CPU embedding of a long transcript fails
  every attempt until retries are exhausted. It did not occur in the three-meeting run
  (embedding was fast enough), so this is a demonstrated *design limit*, not an observed
  failure.

Nothing here was weakened: the TTL was not extended, post-write validation was not
disabled, and no expired authorization is accepted.

## Change made (safe subset)

`TranscriptIndexingService.index(..., embedding_deadline_seconds=...)`: the Search route
now reads the remaining validity of the already-verified token and gives the embedding
stage `remaining - 15 s` (reserved for the two re-checks and the upsert). If embedding would
outlive that, it is cancelled and the request fails with `INDEX_AUTHORIZATION_WINDOW`
(HTTP 503) **before any write**; an already-spent window never starts embedding. Time
already spent inside the call (the pre-embedding source check is an HTTP request) counts
against the window. If the final re-check after the vector write cannot run at all (for
example the authorization expired meanwhile), the vectors just written are removed on a
best-effort basis before the request fails, so nothing unverified stays searchable; a
failing cleanup never hides the original failure and the retry replaces the vectors.

This does not make long transcripts index; it stops wasting up to 300 s of CPU and memory
on a result that would be rejected, leaves no partial vectors, and gives a distinct error
instead of a generic "unavailable": in the Search service logs and response code
`INDEX_AUTHORIZATION_WINDOW`, and in the Worker's job record as failure category
`authorization_window_exceeded` (stored in the same retryable way as `search_unavailable`;
retry counts, leases and queue behaviour are unchanged). Counting these needs a query on
the job table or the Search logs; there is no metric endpoint. Tests: `test_index_authorization_window.py`
(no write on timeout, all three re-checks still enforced, a revision that changes after
embedding is still rejected and cleaned, ordinary failures still sanitized, TTL cap and
expiry rejection unchanged).

## Proposal for the real fix (needs the owner's decision; not implemented)

Options that stay inside the threat model:

1. **Embed in bounded batches with a fresh authorization per stage.** Search asks the AI
   service (the only holder of the signing key) for a new purpose-bound, job-bound,
   revision-bound token for the post-embedding re-check. New AI-service endpoint,
   authenticated service-to-service; each token keeps the 120 s cap. Smallest conceptual
   change; adds one internal call and a new trust edge to threat-model.
2. **Resumable writes.** Split embedding into batches that are upserted under a
   per-attempt staging marker and only made visible (current) after a final authorized
   check. Longest work, strongest against slow hardware; needs a staging state in the
   vector payload and cleanup of abandoned attempts.
3. **A separate, longer recheck window for the read-only eligibility check only** (for
   example, accept the same token up to 120 s + the 300 s HTTP budget at
   `/internal/transcript-indexing/current-source`). Simple, but it extends a replay
   window for a boolean read, which the plan says not to do blindly; if chosen, it needs
   an explicit risk acceptance.

Recommendation: option 1. Alternatively accept the fail-closed bounded behavior as a
documented local limitation (transcripts that embed in under about 100 s), which is the
state after this change.

Rollback of the change made: revert the commit; no data or contract change (the new field
is an optional keyword argument and the new error is a 503 like the existing ones).

## To verify on the Ollama machine

See the live test guide, "Indexing authorization window": index a deliberately long
synthetic transcript on an isolated stack and confirm either success under the window or
`INDEX_AUTHORIZATION_WINDOW` with no vectors and a counted retry; confirm no stale or
duplicate vectors are queryable afterwards.


## Decision record (audit resolution, bounded operational design)

Status: **the safe, bounded behavior is the shipped design; the long-transcript fix is an
owner decision, deliberately not implemented here.** Reasons: every real fix adds a new
trust edge or relaxes a replay window, which the stabilization constraints forbid doing
without the owner's explicit approval, and nothing in the audit shows a transcript that
actually exceeds the window on the target machine.

What is guaranteed today (all tested):

* Embedding is bounded by the signed authorization's remaining validity, reduced by the
  reserve and by the time already spent in the call; an overrun fails before any write.
* If the post-write re-check cannot run, the written vectors are removed; nothing
  unverified is queryable.
* The Worker records the failure as `authorization_window_exceeded` (retryable exactly
  like `search_unavailable`; attempts, leases and queue behavior unchanged), so a job that
  is failing for this reason is distinguishable in the job table from an outage.

Operational envelope until the owner chooses: transcripts must embed in about 100 s on the
target host. Measure it once with the live guide section 8 (index a 150+ turn transcript on
the isolated stack and record the Search log's embedding time). If the measured time is under
roughly 60 s for the largest expected transcript there is ample margin and no change is
needed. If it is not, adopt option 1 above: add one service-to-service endpoint on the AI
service that mints a purpose-, job- and revision-bound token (120 s cap kept) for the final
re-check only, covered by a threat-model review and tests that a replayed or wrong-job token
is refused. Choosing option 3 instead needs an explicit written risk acceptance.
