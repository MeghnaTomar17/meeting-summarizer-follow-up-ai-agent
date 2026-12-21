# Task deadline resolution (stabilization Gate A, IMP-10)

## Defect

A meeting dated 20 December 2026 produced task deadlines such as "December 27"
stored and shown as 27 December **2023**, at 11:59 PM IST.

Root cause (verified in code; the raw model output and stored rows were not
inspected):

1. `Meeting.scheduled_at` was stored but never reached the task agent. The
   prompt had no meeting date and the queue path rejects free-form context
   (`celery_submission.py`).
2. The prompt asked the model for `YYYY-MM-DD` for "explicit" dates. For a
   year-less phrase the 3B model had to supply a year; 2023 matches its
   training cutoff (inference).
3. Nothing validated the year afterwards. `domain_mapping.py` kept whatever
   year it received, and the UI, DB column and overdue analytics passed it
   through faithfully.

## Design: the model quotes, code calculates

| Concern | Before | After |
|---|---|---|
| Meeting date to the model | none | trusted `meeting_date`, `meeting_weekday`, `meeting_timezone` in the task request, from `scheduled_at` + `timezone_name` (`MeetingReference`) |
| Deadline output | `due_date` (model-computed `YYYY-MM-DD`) | `due_text` (verbatim words from the transcript); `due_date` only for a complete date with year |
| Year / relative days / time | model | `backend/shared/utils/deadlines.py` |
| Hallucinated quote | n/a | rejected unless it occurs in the transcript text |
| Display | browser zone, always with a time | meeting zone; date-only shown as a date |

Data flow: `Meeting.scheduled_at` → `TranscriptInDB.meeting_scheduled_at`
(Meeting Service read path) → `meeting_reference_for()` → `AgentInput.meeting_reference`
→ task prompt and `map_task_output(meeting_reference_date=…, source_text=…)`.

No migration. No queue, lease, retry or timeout change.

## Policy

* **Reference date** is the meeting's local calendar date, derived from
  `scheduled_at` and IANA `timezone_name`. Never the host clock or a default
  year. If either is missing or `scheduled_at` is timezone-naive, there is no
  reference.
* **Explicit full date** ("December 27, 2023", `2027-01-15`) is preserved as
  stated, provided the quoted words occur in the transcript.
* **Year-less date** ("December 23") is the next occurrence on or after the
  meeting date. More than 180 days ahead (`MAX_YEARLESS_LOOKAHEAD_DAYS`) is
  ambiguous and yields no deadline. A meeting on 28 Dec 2026 and "January 5"
  gives 2027-01-05; a meeting on 3 Jan 2027 and "December 20" gives none.
* **Relative words**: `today`, `tomorrow`, and a bare or "this" weekday (the next
  such weekday strictly after the meeting date) resolve only with a reference.
  `next/last <weekday>`, "next week" are ambiguous: no deadline.
* **Ambiguity beats a wrong date** (found by the independent audit and fixed):
  numeric `12/23` anywhere; a day number that cannot be tied to a month ("the 23rd",
  "Monday the 28th"); ranges and choices ("22-24", "Dec 22 to 24", "22 or 23"); and an
  explicit year more than 5 years from the meeting (a misread "2000") all give no
  deadline. "1930 hours" is a time, never a year.
* **Clock time**: kept only when unambiguous ("5 PM", "17:30", "09:30", "noon",
  "1930 hours"). Several different times, a bare "5:00", "12 AM", or any phrase naming
  a zone ("5 PM EST") keep the date and store it date-only; the instant is never guessed.
* **Date-only** deadlines are stored as the last microsecond of the local day
  (`…23:59:59.999999`). `is_date_only` (backend) and `isDateOnlyDeadline`
  (frontend) recognise this convention, so the UI shows a date and never an
  invented "11:59 PM". Overdue checks (`due_at < now`) therefore treat a
  date-only deadline as overdue after that local day ends.
* **Unknown stays null**: ungrounded quotes, ambiguous phrases, a missing
  reference for a year-less phrase, and a model date it did not quote all give
  `due_at = NULL` unless the task's own source text writes out that exact date ("December
  28", "28 Dec", "2026-12-28") and it lies in `[meeting date, +366 days]`: a plausible date
  is not evidence. The task is kept.
* **Fail closed**: a deadline that resolved to a date but has no meeting timezone, an
  unknown timezone, or a local time skipped by a clock change raises
  `DeadlineRepresentationError`, which fails the tasks operation with
  `domain_mapping_failed`. Text that resolves to nothing never raises. (The audit
  noted that, because `due_text` is now filled for almost every deadline, this trigger
  is broader than before for meetings **without a timezone**; the web form always
  sends one.)

## Compatibility and behavior changes

* `TaskCandidate.due_text` is optional; outputs without it still validate.
* **Changed**: a model `due_date` with no quote and no meeting reference is now
  dropped (it used to be stored). With a reference it is accepted only inside
  the window above. This is the deliberate cost of never trusting a model year.
* A meeting created without a date or timezone gets deadlines only from
  explicit full dates in the transcript (a timezone is still required to store
  any deadline).
* The overview drawer now receives each task's meeting timezone and formats in it
  (it previously used the browser zone, which showed the wrong day for any viewer
  east or west of the meeting's offset).
* Rollback: revert the Gate A commit(s). No data was rewritten, no schema changed.

## Existing records

Nothing was modified. Tasks already stored with a wrong year are not corrected
by this change, and the selective-retry path re-runs only *failed* operations,
so it will not regenerate a completed tasks section. A read-only check the owner
can run against their own database (adjust the window as needed):

```sql
SELECT t.id, t.meeting_id, m.title, m.scheduled_at, m.timezone_name, t.title, t.due_at
FROM tasks t
JOIN meetings m ON m.id = t.meeting_id
WHERE t.due_at IS NOT NULL
  AND m.scheduled_at IS NOT NULL
  AND (t.due_at < m.scheduled_at - interval '1 day'
       OR t.due_at > m.scheduled_at + interval '366 days')
ORDER BY m.scheduled_at DESC;
```

Correcting or regenerating affected rows needs an owner-approved, per-meeting
plan (and must not overwrite manual edits). That is a separate decision.

## Tests

* `backend/tests/test_deadline_resolution.py`: resolver policy, formats,
  timezones, DST gaps, year boundary, ambiguity, grounding, model-year distrust.
* `test_ai_processing_service.py`, `test_ai_integration.py` (through the real
  `MeetingService` transcript path), `test_ai_task_agent.py`,
  `test_ai_transcript_mapping.py`: the recorded 2023 defect, quoted time, null
  cases, reference derivation, prompt content.
* Frontend: `meetingTime.test.ts`, `MeetingDetailsPage.test.tsx`.

Not tested: real Ollama output. Whether llama3.2:3b reliably fills `due_text`
verbatim is unmeasured here (the resolver drops a quote that does not match the
transcript, so a paraphrase costs a deadline rather than producing a wrong one).
Measure on the owner's isolated stack before release.
