# Task editing and assignee verification (stabilization Gate C, IMP-09 and IMP-11)

## What existed

`PATCH /meetings/{id}/tasks/{task_id}` accepted title, description, `assignee_id`
(an organization member's user ID), `due_at` and `status`, with last write wins
(no lock, no version, no provenance). The UI only had Mark done / Reopen and
showed "Suggested assignee (unverified)". AI persistence
(`processing_result_persistence.py`) only ever **inserts** task rows.

## Design

Migration `0021_task_owner_edit_tracking` adds two columns to `tasks`:

* `version` (int, default 1, `>= 1`): optimistic-concurrency token, +1 per change.
* `owner_edits` (JSONB, default `{}`): for each owner-edited field
  (`title`, `description`, `assignee`, `due_at`) the value before the owner's
  **first** change and when. Later edits keep the first original.

AI output stays in the ordinary columns and `suggested_assignee_name`; nothing in
AI persistence reads or writes `version` or `owner_edits`.

The assignee an owner picks is a **participant of the same meeting**
(`tasks.assignee_participant_id`, added in Gate B with a composite same-meeting
foreign key). It is a display identity, not a login, and choosing it does not
confirm the participant's email or touch any recipient. The AI's
`suggested_assignee_name` is never converted into a participant automatically. While
the owner has not decided, it is shown as an unverified suggestion. An explicit "no
assignee" (clearing the assignee, rejecting the suggestion in the editor, or confirming
the removal of the assigned participant) is the owner's decision and is authoritative: it
clears `suggested_assignee_name`, records the old value in
`owner_edits.assignee.original_suggestion`, and every reader (task list, dashboard,
analytics, "unassigned" questions, assignee questions, answers) then sees a task with no
assignee. Re-processing never restores it (AI persistence is insert-only). The existing `assignee_id` (organization member)
path is unchanged.

### API contract

`TaskUpdate` (Gateway and Meeting Service, `extra="forbid"`):

| Field | Meaning |
|---|---|
| `title`, `description` | Trimmed; title 1 to 300; description at most 2000, blank means none |
| `assignee_participant_id` | A participant of this meeting. `null` clears the assignment |
| `due` | `{day, at?}` in the meeting timezone. `null` clears. No `at` means date-only |
| `due_at` | Legacy raw instant, still accepted; cannot be sent together with `due` |
| `status` | As before |
| `expected_version` | Required whenever a content field above is sent; optional for status-only |

**Behavior change:** a content edit without `expected_version` is now a 422.
Status-only requests (the existing Mark done / Reopen client) need no version.

`TaskInDB` adds `assignee_participant_id`, `assignee_participant_name` (the
participant's *current* name, so a rename shows on tasks), `version` and
`owner_edited_fields`.

### Rules

* Owner is checked first; the meeting row is locked (the same lock participant
  edits take) and the task re-read under its own row lock. A stale
  `expected_version` is a 409 with no change.
* Every input is validated before anything is applied, so a rejected field
  leaves the task untouched.
* A participant ID from another meeting, another owner, or that is malformed is
  rejected with the same generic "not eligible" message.
* `due` is converted with the Gate A resolver (`deadline_instant`) in the meeting
  timezone. No timezone on the meeting, or a local time skipped by a clock
  change, is refused; nothing is guessed. Date-only keeps the documented
  end-of-local-day convention and is shown as a date.
* A no-op edit does not bump the version. A status change bumps it but is not a
  content edit (not in `owner_edited_fields`).
* Merging or removing a participant (Gate B) now also bumps the version of every
  task it re-points or unassigns, so an editor opened before that is rejected as
  stale instead of silently re-applying an old assignee. A removal clears the AI
  suggestion too (see above); a merge keeps the target participant as the assignee.
* The overview drawer's open-task rows include `assignee_participant_name`, so
  the dashboard no longer shows only the AI suggestion after the owner assigned
  someone.

## AI retry and reprocessing

Verified in code and by test: AI persistence never updates an existing task, so a
retry or reprocess cannot overwrite an owner edit or assignment. Selective
retry re-runs only *failed* operations. A full reprocess of a meeting that
already has tasks appends new rows (this duplicate-on-reprocess behavior is
pre-existing and was not changed; de-duplication would be a separate decision).
A new transcript revision does not touch participants or the owner's edits.

## UI

Each task has an **Edit** button opening an inline form: title, description,
assignee (Unassigned or a participant; the one matching the AI suggestion is
labelled but never preselected), deadline date plus optional time shown in the
meeting timezone, **Clear deadline**, Save and Cancel. States: "Assigned to X
(set by you)", "Suggested assignee (unverified)", "Unassigned", "Edited by you".
Stale saves show the server message with **Reload tasks**; unexpected failures
show a generic message. Deadline fields are locked with an explanation when the
meeting has no timezone. If participants cannot load, other fields stay
editable.

## Migration, rollout and rollback

* `0021` is additive with defaults; existing rows get version 1 and no edits.
* **The Task 06 launcher now pins head 0021.** An isolated database must run
  `task06.py migrate` (it already refuses while jobs or sessions are active).
  `diagnose` still accepts 0018 to 0020. Nothing was migrated on any existing
  database.
* Rollback: `alembic downgrade 0020_meeting_participants` drops both columns and
  loses the edit provenance and versions; edited values stay.

## Verification

* Disposable PostgreSQL 16.2: 0021 upgrade with a legacy row (defaults applied),
  `version >= 1` enforced, downgrade and re-upgrade.
* 9 opt-in integration tests on that database run the real services: assign,
  rename-propagation, clear, foreign/forged participant rejection with no partial
  write, stale and 4-way concurrent edits (exactly one wins), deadline
  resolution with date-only/timed/clear/no-timezone/DST-gap, provenance and
  no-op/status semantics, cross-owner denial, **AI persistence after an owner
  edit leaves it unchanged**, invalidation after merge/remove, and the overview
  query.
* Unit tests need no database: contract rules, migration/model parity, gateway
  passthrough and forged-field rejection.
* Frontend: editor tests (assign, unassign, deadline prefill/edit/clear, validation,
  stale and generic errors, participant load failure, no-timezone lock), the task
  row states, `formatDeadline`/`deadlineParts`.

Not verified: the live Docker stack, a browser walkthrough, and keyboard/screen
reader behavior beyond what the component tests assert (labelled controls,
`role="alert"`, focus-safe cancel).

## Hardening after the independent audit

* Authorization now happens before the meeting row is locked (task and participant
  edits), so a non-owner can never hold the owner's lock.
* A participant-list echo in `PATCH /meetings/{id}` is compared after the same
  normalization as creation, so legacy blank or duplicate entries do not make an
  identical list look different.
* An editor saves against the version it was opened on; Mark done is disabled while
  editing; a background reload keeps an open editor and refreshes other rows; focus
  moves into the editor and returns to its trigger.
* Editing a confirmed participant's email unticks the confirmation by default.
