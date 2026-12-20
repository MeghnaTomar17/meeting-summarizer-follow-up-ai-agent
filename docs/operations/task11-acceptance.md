# Task 11C · Recover local Cedar acceptance

The owner has completed local acceptance. This recovery procedure is for a
confirmed empty disposable database only. Do not repeat it on a populated
workspace. At the Task 11C inspection the original containers were healthy,
but shutdown had discarded temporary storage and left task06_browser empty. Use this
procedure once for that installation. An independent backup, if one exists,
would require a separate restore decision before proceeding. Keep Docker
Desktop, the three containers and Ollama running until acceptance ends.
Do not run infra, root Compose, a generic Alembic command or Google setup.

## Owner PowerShell

Use the Windows account that protected the credentials. Close unnecessary
memory-heavy programs first. The launcher requires at least 2.5 GiB free
before startup. The previous Intelligence requests dropped below 1.2 GiB
free. Allow more headroom than the startup gate where possible.

~~~powershell
# Run from the repository root.
if (-not (Test-Path -LiteralPath '.\scripts\task06.py')) { throw 'Open PowerShell in the repository root.' }
$python = '.\.venv\Scripts\python.exe'
$launcher = '.\scripts\task06.py'
foreach ($file in 'task06.dpapi','google-client.dpapi','gmail-key.dpapi') {
    if (-not (Test-Path -LiteralPath ".\.mannerai\$file" -PathType Leaf)) { throw "Missing protected file $file" }
}
& $python $launcher migrate
if ($LASTEXITCODE -ne 0) { throw 'Migration stopped. Do not start services.' }
& $python $launcher start
~~~

Expected milestones on the inspected empty database include

~~~text
Verified empty task06_browser on 127.0.0.1:55436.
Task 06 migration committed: 0021_task_owner_edit_tracking (head), Google identity, delivery fields, participants and completion trigger verified.
READY http://127.0.0.1:5173/login
~~~

The migration verifies the container and database identities, uses the
isolated connection for all 19 revisions and checks the head, seven columns
and completion trigger. No separate database creation or vector collection
setup is needed. An empty Qdrant before indexing is expected. Wait for eight
ready processes. Leave this window open. On a failed gate stop and diagnose.
After a successful migration, subsequent application restarts only require the final start command in the same terminal while the stores remain up.

## Restore only the two synthetic meetings

1. Open [Sign in](http://127.0.0.1:5173/login) and use **Continue with Google**
   with the original Cedar account. Expect a newly provisioned local user and
   personal workspace. Do not connect Gmail or send anything. If the original
   meetings are already visible, do not duplicate them.
2. In **Add transcript**, check the occurrence controls without submitting.
   In UTC, tomorrow should be unavailable. A later time today should be blocked
   or display “Meeting date and time cannot be in the future.” If the day is
   nearly over, enter the current UTC date and minute and change the timezone
   to America/Los_Angeles. Require immediate rejection. Switch to Asia/Kolkata
   and enter the historical Launch values below. The time error must clear.
3. Use English and participants `Mira, Jonah, Kai` for both. Select the
   existing JSON files from `docs\operations\synthetic` using **Choose a file**.
   Verify preview counts and click **Create meeting and submit transcript**
   once per meeting, in order.

| Title | Date and time in Asia/Kolkata | File | Turns |
| --- | --- | --- | ---: |
| Cedar launch | 2026-12-19 10:00 | [cedar-launch.json](synthetic/cedar-launch.json) | 4 |
| Cedar pilot | 2026-12-19 11:00 | [cedar-pilot.json](synthetic/cedar-pilot.json) | 5 |

Wait for both AI processing and **Transcript indexing** to complete on Launch
before starting Pilot. Repeat the wait for Pilot. For an eligible partial
use **Retry failed operations** once on that meeting only. Never resubmit
to resolve an error. Stop on persistent failure, stalled indexing or unsafe
memory. No Maple, email approval, delivery, analytics or account tests.
The two new records replace only the synthetic test inputs. Prior receipts,
identifiers, history and Gmail connection state cannot be recreated this way.

## Final Intelligence checks

In Intelligence use **Explore evidence**, then **Generate answer** once per
question. Run sequentially with no other processing. Time each from Generate
to the displayed result. Check that controls disable during generation.

1. **What did we decide about offline mode for Cedar, and is legal approval of the Cedar vendor contract confirmed?**

   Require offline mode disabled for version one and approval explicitly
   unknown or unconfirmed. Check the citations against Cedar launch and pilot.
   Open the links and verify each claim against the corresponding content.
   Two Launch citations describing the same decision fail. Check the actual
   Pilot statement for documented uncertainty. Expect two meeting citations, with [1] and [2]
   in answer order. A missing part, false abstention, timeout or incorrect
   support fails. Record the result before navigating to the meeting links.
   Wait for RAM to recover before submitting the second question.

2. **What is the catering budget?**

   Require **Insufficient evidence**, no amount and no purported supporting
   citation. Retrieved excerpts can still be visible. A timeout, error,
   invented answer or assertion of a documented pending budget fails.

## Measurements and failures

Record elapsed seconds, result and citation checks for both questions.
Capture the launcher measurements after each. Compare answer_input_tokens
against prompt_eval_count (cache can reduce the latter). Compare load_ms,
prompt_eval_ms and eval_ms when present. Note slot, preflight, chat, service
and Gateway milliseconds, resident models and available RAM before, during
and after. Durations overlap. The roughly three-second samples can miss peaks.
Allow at least one sample after completion. Missing counters are unknown.

Interpret the latest timestamps only. answer_records and answer_chunks count
AI inputs. answer_passages counts retained passages. answer_parts counts
parsed questions. Compare each answer_part with its answer_candidates count.
answer_missing_part identifies an explicit gap. answer_duplicate_part or
answer_invalid_citation means the answer failed validation. For
question one expect answer_supported_parts=2 answer_citations=2. Zero or one
indicates missed support. Counts alone cannot prove relevance. Wrong sources with two selections indicate a relevance
failure. Expect answer_model_abstention for question two with candidates.
answer_missing_evidence means empty input. answer_application_abstention means
an application rule. answer_invalid_citation, answer_invalid_generation and
answer_unsupported_claim signal validation failures. answer_timeout_* and
answer_failure_* identify execution failures. No error counts as abstention.

On any failure pause submissions. Preserve the failed record and retrieved
sources. In a second PowerShell window run the following block.

~~~powershell
# Run from the repository root.
if (-not (Test-Path -LiteralPath '.\scripts\task06.py')) { throw 'Open PowerShell in the repository root.' }
.\.venv\Scripts\python.exe .\scripts\task06.py diagnose
~~~

Report the time, step, visible error code, sanitized event names, timing and
memory readings. Omit any personal data, prompts, raw logs, tokens and keys.
For low RAM free unrelated applications and wait for recovery. Do not stop
Docker or purge anything. No repeat of the other accepted workflows is needed.
