# Participant management (stabilization Gate B, IMP-13 and IMP-14)

## What existed

Participants were free-text strings in `meetings.participants` (JSONB), shown
read-only. There was no participant entity, no edit, add, confirm, merge or
remove, and no UI. The identity policy only covered task assignees
(`tasks.suggested_assignee_name`, `assignee_id` to an organization member) and
follow-up recipients (`suggested_recipients`, `recipients_confirmed_at`).

## Design

New table `meeting_participants` (migration `0020_meeting_participants`):

| Column | Meaning |
|---|---|
| `id`, `meeting_id` | Per-meeting identity; deleted with its meeting |
| `display_name` | What the owner currently wants shown |
| `original_name` | How the entry first appeared. Never changes (provenance) |
| `email` | Typed by the owner only. Lower-cased. Never inferred from a name |
| `source` | `meeting_form` (listed at creation) or `owner_added` |
| `confirmed_at` | Set only by an explicit owner confirmation. State is `confirmed` iff set |
| `name_corrected_at` | When the owner last renamed it |
| `aliases` | Names folded into this entry by a merge (provenance) |
| `version` | Optimistic-concurrency token, +1 on every owner change |

Integrity enforced by the database, not only by code:

* Names are unique per meeting ignoring case and surrounding spaces. Two entries
  are never silently the same person; a real duplicate needs an explicit merge,
  and two different people with one name need distinguishing names.
* An email is unique per meeting (when present) and must be well formed.
* `tasks.assignee_participant_id` references a participant of the **same
  meeting** through a composite foreign key `(assignee_participant_id,
  meeting_id)`. If a participant is deleted only that column is cleared
  (`ON DELETE SET NULL (assignee_participant_id)`, PostgreSQL 15+), so no
  dangling reference can exist and a task can never point at another meeting's
  person. It is set by the owner's task editor (Gate C, see task-editing.md).

`meetings.participants` remains and mirrors the current display names so older
readers keep working. It is rewritten in the same transaction as every change.
`PATCH /meetings/{id}` no longer replaces it: a participant list that differs
from the current one is rejected with "Change participants through the
participant endpoints." (an identical list is a no-op).

Creation (`create_meeting`, `submit_meeting`) normalizes the listed names
(trim, drop blanks and case-insensitive repeats, at most 100 names of at most 200
characters) and creates one unconfirmed `meeting_form` row per name, in the same
transaction as the meeting.

## API (Gateway mirrors Meeting Service under `/api/v1/meetings/{id}/participants`)

| Method and path | Purpose |
|---|---|
| `GET` | List |
| `POST` | Add (`display_name`, optional `email`, optional `confirmed`) |
| `PATCH /{pid}` | Edit name/email, confirm or unconfirm. Requires `expected_version` |
| `GET /{pid}/impact` | Count of tasks that reference the participant |
| `POST /{pid}/merge` | Fold into another participant (`into_participant_id`, both versions) |
| `DELETE /{pid}?expected_version=N[&confirm_unassign=true]` | Remove. `expected_version` is required (a participant changed since the dialog opened gets 409); tasks referencing it need the explicit flag and are left with no assignee (the AI suggestion is cleared too) |

Rules:

* The meeting owner is checked first (`require_owned_meeting`, same as every
  other meeting resource). Participant IDs are looked up only inside that one
  meeting, so another meeting's or owner's participant ID behaves exactly like a
  missing one (404). Request bodies are `extra="forbid"`; the owner comes only
  from the authenticated principal.
* Every mutation locks the meeting row (`SELECT … FOR UPDATE`) and checks
  `expected_version`, so a stale editor gets 409 and concurrent edits cannot
  overwrite each other. The unique indexes are the last line of defence.
* Changing or clearing the email withdraws confirmation unless the same request
  confirms again. A rename keeps it (a spelling fix is not a new identity). A
  merge that carries an email into the target also withdraws confirmation. Two
  different non-null emails never merge.
* Merge moves task references to the target, records the removed names as
  aliases, deletes the source, and never infers anything from similarity.
* Removal with referencing tasks returns 409 with the count unless
  `confirm_unassign=true`; the tasks become unassigned in the same transaction.
  The AI's original `suggested_assignee_name` text is kept.
* AI processing, selective retry and reprocessing never write this table, so
  they cannot undo a manual correction. The transcript, decision participant
  lists and speaker labels are immutable evidence and are not rewritten.

## Not in this gate (stated so nothing is assumed)

* **Follow-up recipients** are still raw strings (`recipients`,
  `suggested_recipients`); they hold no participant ID, so nothing can dangle,
  and a participant email change does not touch `recipients_confirmed_at`. Linking
  drafts to participants, and resolving "no email" recipients through this table,
  is Gate D.
* **Search and indexing**: participants are not indexed, so no reindex is needed.
  Speaker counts in analytics still come from the transcript; the overview's open-task rows join the participant's current name (Gate C).
* **Task assignee editor** and showing the participant on a task is Gate C.
* A new transcript revision does not affect participants (they belong to the
  meeting, not a revision).

## Migration, rollout and rollback

* `0020` creates the table, copies the existing JSONB names (de-duplicated
  ignoring case, first spelling wins, blank or over-long entries skipped), then
  adds the task column and constraint. It is additive; old code that ignores the
  table still works.
* **The Task 06 launcher pins the current head** (`scripts/task06.py`,
  `scripts/task06_stack.py`; 0021 after Gate C, which includes this migration). An
  isolated database at an older revision must be migrated with
  `task06.py migrate` (which already refuses to run while jobs or sessions are
  active). `diagnose` still accepts 0018 to 0020. Nothing was migrated on any
  existing database.
* Rollback: `alembic downgrade 0019_google_delivery` drops the column and table.
  Owner edits made through this feature (renames, emails, confirmations, merges,
  added people) are lost; the mirrored names stay in `meetings.participants`.

## Verification

* Real PostgreSQL 16.2 (disposable, embedded, outside any project data): the full
  chain 0001 to 0020 upgrades; backfill de-duplicates; every constraint rejects
  bad data; the cross-meeting task reference is refused; deleting a participant
  clears only the participant column; meeting delete cascades; downgrade and
  re-upgrade work.
* 9 opt-in integration tests against that database run the real services:
  creation, edit/confirm/email rules, stale and duplicate rejection, four
  concurrent edits (exactly one wins), cross-owner and cross-meeting denial,
  removal impact, merge, and the PATCH guard.
* Unit tests need no database: normalization, contracts, service rules with an
  in-memory repository, migration/model parity, gateway routing and body
  validation.
* Frontend: Participants tab tests for state display, add, edit, confirm, stale
  conflict, generic errors, remove impact and merge.

Not verified: the live Docker stack (not available on this machine), a browser
walkthrough, and the Gateway to Meeting Service hop over real HTTP.
