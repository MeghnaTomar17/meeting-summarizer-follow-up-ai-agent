# Follow-up recipient reliability (stabilization Gate D, IMP-01)

## What the logs and code showed

Across four recorded executions the first generation was valid once in four. The
recorded failures were `invalid_follow_up_email_value_error` on the recipient
`email` field, followed by `followup_correction_started` and sometimes a second
failure. The rejected values themselves were never logged, so the exact strings
are unconfirmed; the mechanism is clear from the code:

* `FollowUpRecipient.email` was a strict `EmailStr`. Ollama receives the JSON
  schema as `format`, and `"format": "email"` is a hint that grammar-constrained
  decoding does not enforce. A small model that wrote a name, `""`, `"N/A"` or a
  placeholder there failed validation of the **entire** operation.
* The single correction call reused the same prompt, schema and input, so a
  deterministic failure often repeated (about 100 s each on this hardware).

## Fix

The model proposes; code decides. Nothing about generation limits, retries,
timeouts or queue semantics changed (a retry was removed, none added).

* `FollowUpRecipient` is lenient at the model boundary (`name`/`email` are plain
  optional text, extra keys ignored). `recipients` accepts a missing list, bare
  strings (`"Ravi"` becomes a name, `"a@b.com"` becomes an address), stray junk,
  and caps at 20 instead of failing. Subject/body rules are unchanged.
* `shared/utils/recipients.py` cleans suggestions when drafts are mapped:
  * an email survives only if it is **valid, appears word for word in the
    transcript** (case-insensitive, not a fragment of a longer address) **and, when
    the recipient has a name, the transcript itself ties that name to the address**:
    either a distinct part of the name is in the address's local part (`priya@` for
    Priya Mehta), or the name directly introduces the address through link words only
    ("Priya: my email is ...", "Priya's address: ...", "Priya (priya@...)") inside one
    sentence. A name that merely occurs near the address is not enough ("Priya: my email
    is priya@x.com. Rahul will prepare the report" does not give Rahul Priya's address;
    neither does "Rahul, please send it to ops@x.com"). Unproven pairs keep the name only;
    an address with no name must still occur in the transcript and is a review-only
    suggestion that nothing sends until the owner confirms the recipients;
  * anything else becomes a name-only suggestion; a name is never converted to
    an address; blank/placeholder/UUID names and empty recipients are dropped;
    duplicates collapse; length capped;
  * only counts are logged (`followup_recipients_sanitized invalid_email=…
    ungrounded_email=… dropped_empty=… duplicates=…`), never rejected values.
* The recipient correction retry was removed: recipients can no longer fail
  validation, so it could never help. Real schema failures (subject, body, shape)
  still raise `malformed_output` and are logged as `followup_invalid_schema`,
  with no second model call.
* The prompt now states the recipient rule once, positively and concretely
  (`{"name": "Ravi", "email": null}`), and the schema description carries the same
  rule.

## Identity, confirmation and sending stay separate

| Step | Who | Where |
|---|---|---|
| Draft content | AI | `subject`, `body_html` |
| Suggested recipient (name, optional transcript address) | AI, unverified | `suggested_recipients` |
| Address the owner will use | Owner | typed in the review form, or added from a **confirmed** participant email |
| Confirmation | Owner | existing approval checkbox and send dialog |
| Sending | Owner, explicit | unchanged Gmail claim/send/confirm flow |

Unchanged: no automatic send, `recipients` is never filled by AI, Gmail
connection checks, allowlist and ReviewedMessage validation, owner and revision
checks.

## UI

In "Review for Gmail", **Suggested recipients** lists each suggestion with why it
is or is not usable:

* address stated in the transcript (unverified): **Add address** button;
* name matching exactly one participant of this meeting (name, original name or
  merged alias, ignoring case) whose email the owner **confirmed**: **Add**
  button for that address;
* a participant with no email, an unconfirmed email, or an ambiguous match:
  explained, pointing to the Participants tab, no button;
* nobody known: told to type an address or add a participant.

Buttons only append to the editable recipient field and reset the approval
checkbox. If participants cannot load, transcript addresses are still offered.

## Tests

* `test_followup_recipients.py`: grounding (case, fragments, invented), malformed
  and placeholder values, names never becoming addresses, dedupe/cap/empty,
  mapping of a draft with several bad recipients, counts-only logging, prompt and
  schema content.
* `test_ai_followup_agent.py`: loose recipient shapes parse; one provider call and
  no correction; real schema failures not retried.
* Frontend: `RecipientHelper.test.tsx` (resolution rules and the click-only fill).

## Not measured here (needs the Ollama machine)

How often llama3.2:3b still produces a usable first-pass draft, and the latency
saved by removing the correction call, are unmeasured. The test guide has a
procedure that replays the three fixtures and reports first-pass success, the
sanitization counters and latency, without promising deterministic LLM output.
