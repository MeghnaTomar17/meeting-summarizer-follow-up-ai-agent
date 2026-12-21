import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "../../components/ui/Button";
import { meetingApi, type ParticipantRecord, type TaskEditInput, type TaskRecord } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";
import { deadlineParts } from "../../utils/meetingTime";

function describe(error: unknown): { message: string; stale: boolean } {
  if (error instanceof ApiError && [403, 404, 409, 422].includes(error.status) && error.message) {
    return { message: error.message, stale: error.status === 409 || error.status === 404 };
  }
  return { message: "Couldn’t save this task. Check the fields and try again.", stale: false };
}

// Edits an existing task. Assignees come only from this meeting's participants, a deadline is
// interpreted in the meeting's timezone, and every save is checked against the version the form was
// opened on, so a stale form can never overwrite a newer change.
export function TaskEditor({ task: opened, zone, onSaved, onCancel, onReload }: {
  task: TaskRecord; zone?: string | null; onSaved: (updated: TaskRecord) => void; onCancel: () => void; onReload: () => void;
}) {
  // The form edits the task exactly as it was when opened (and saves against that version), so a
  // change made elsewhere meanwhile is reported as a conflict instead of being overwritten.
  const [task] = useState(opened);
  const titleInput = useRef<HTMLInputElement>(null);
  useEffect(() => titleInput.current?.focus(), []);
  const initialDue = zone ? deadlineParts(task.due_at, zone) : null;
  const [title, setTitle] = useState(task.title);
  const [description, setDescription] = useState(task.description ?? "");
  const [assignee, setAssignee] = useState(task.assignee_participant_id ?? "");
  // The AI's suggestion stays visible until the owner decides; rejecting it is an explicit "no assignee".
  const [rejectSuggestion, setRejectSuggestion] = useState(false);
  const [day, setDay] = useState(initialDue?.day ?? "");
  const [time, setTime] = useState(initialDue?.time ?? "");
  const [participants, setParticipants] = useState<ParticipantRecord[] | null>(null);
  const [participantsFailed, setParticipantsFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [validation, setValidation] = useState("");
  const [error, setError] = useState<{ message: string; stale: boolean } | null>(null);

  useEffect(() => {
    let active = true;
    meetingApi.listParticipants(task.meeting_id)
      .then((result) => { if (active) setParticipants(result.items); })
      .catch(() => { if (active) setParticipantsFailed(true); });
    return () => { active = false; };
  }, [task.meeting_id]);

  const suggestion = task.suggested_assignee_name?.trim().toLowerCase();
  const deadlineLocked = !zone;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const trimmedTitle = title.trim();
    if (!trimmedTitle) { setValidation("Enter a task title."); return; }
    if (time && !day) { setValidation("Choose a date for the time, or clear the time."); return; }
    const change: Omit<TaskEditInput, "expected_version"> = {};
    if (trimmedTitle !== task.title) change.title = trimmedTitle;
    if (description.trim() !== (task.description ?? "")) change.description = description.trim() || null;
    if (assignee !== (task.assignee_participant_id ?? "")) change.assignee_participant_id = assignee || null;
    else if (rejectSuggestion && !assignee && task.suggested_assignee_name) change.assignee_participant_id = null;
    if (!deadlineLocked && (day !== (initialDue?.day ?? "") || time !== (initialDue?.time ?? ""))) {
      change.due = day ? { day, ...(time ? { at: time } : {}) } : null;
    }
    if (Object.keys(change).length === 0) { setValidation("No changes to save."); return; }
    setValidation("");
    setError(null);
    setBusy(true);
    meetingApi.updateTask(task.meeting_id, task.id, { expected_version: task.version ?? 1, ...change })
      .then(onSaved)
      .catch((reason: unknown) => setError(describe(reason)))
      .finally(() => setBusy(false));
  }

  return <form className="participant-form task-editor" onSubmit={submit} aria-label={`Edit task ${task.title}`} noValidate>
    <label>Title<input ref={titleInput} value={title} maxLength={300} onChange={(event) => setTitle(event.target.value)} aria-invalid={!!validation && !title.trim()} /></label>
    <label>Description (optional)<textarea rows={3} value={description} maxLength={2000} onChange={(event) => setDescription(event.target.value)} /></label>
    <label>Assignee
      <select value={assignee} disabled={participants === null} onChange={(event) => setAssignee(event.target.value)}>
        <option value="">Unassigned</option>
        {(participants ?? []).map((participant) => <option key={participant.id} value={participant.id}>
          {participant.display_name}{suggestion && participant.display_name.trim().toLowerCase() === suggestion ? " (matches the AI suggestion)" : ""}
        </option>)}
      </select>
    </label>
    {task.suggested_assignee_name && <p className="field-hint">The AI suggested “{task.suggested_assignee_name}” from the transcript (unverified). Choosing a participant is your confirmation.</p>}
    {task.suggested_assignee_name && !task.assignee_participant_id && <label className="checkbox-row">
      <input type="checkbox" checked={rejectSuggestion} disabled={!!assignee} onChange={(event) => setRejectSuggestion(event.target.checked)} />
      Leave unassigned (reject the AI suggestion)
    </label>}
    {participantsFailed && <p className="field-hint">Participants couldn’t be loaded, so the assignee can’t be changed right now.</p>}
    {participants?.length === 0 && <p className="field-hint">This meeting has no participants yet. Add them in the Participants tab to assign people.</p>}
    <fieldset className="deadline-fields" disabled={deadlineLocked}>
      <legend>Deadline{zone ? ` (${zone})` : ""}</legend>
      <label>Date<input type="date" value={day} onChange={(event) => setDay(event.target.value)} /></label>
      <label>Time (optional)<input type="time" value={time} onChange={(event) => setTime(event.target.value)} /></label>
      <Button type="button" disabled={!day && !time} onClick={() => { setDay(""); setTime(""); }}>Clear deadline</Button>
      <p className="field-hint">{deadlineLocked ? "Set a timezone for this meeting before editing deadlines." : "Leave the time empty for a date-only deadline. No time is assumed."}</p>
    </fieldset>
    <div className="participant-actions">
      <Button type="submit" variant="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
      <Button type="button" data-cancel disabled={busy} onClick={onCancel}>Cancel</Button>
    </div>
    {validation && <p role="alert" className="form-message form-error">{validation}</p>}
    {error && <p role="alert" className="form-message form-error">{error.message}{error.stale && <> <Button type="button" onClick={onReload}>Reload tasks</Button></>}</p>}
  </form>;
}
