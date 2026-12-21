import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "../../components/ui/Button";
import { Dialog } from "../../components/ui/Dialog";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { meetingApi, type ParticipantRecord } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";

type Mode = { kind: "edit" | "merge"; id: string } | null;

// Gateway messages for expected owner mistakes are safe to show; anything else is generic.
function describe(error: unknown, fallback: string): { message: string; stale: boolean } {
  if (error instanceof ApiError && [403, 404, 409, 422].includes(error.status) && error.message) {
    return { message: error.message, stale: error.status === 409 || error.status === 404 };
  }
  return { message: fallback, stale: false };
}

export function ParticipantsPanel({ meetingId, initial, onReload }: { meetingId: string; initial: ParticipantRecord[]; onReload: () => void }) {
  const [items, setItems] = useState(initial);
  const [mode, setMode] = useState<Mode>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; stale: boolean } | null>(null);
  const [notice, setNotice] = useState("");
  const [removal, setRemoval] = useState<{ participant: ParticipantRecord; tasks: number } | null>(null);
  useEffect(() => setItems(initial), [initial]);
  const container = useRef<HTMLDivElement>(null);
  // Return focus to the row's action after an editor closes (the trigger was unmounted while it was open).
  function closeEditor(id: string, action: "edit" | "merge") {
    setMode(null);
    requestAnimationFrame(() => container.current?.querySelector<HTMLElement>(`[data-participant-action="${action}:${id}"]`)?.focus());
  }

  function replace(updated: ParticipantRecord) {
    setItems((current) => current.map((item) => (item.id === updated.id ? updated : item)));
  }
  async function run(action: () => Promise<void>, fallback: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(describe(reason, fallback));
    } finally {
      setBusy(false);
    }
  }
  const confirmIdentity = (participant: ParticipantRecord) => run(async () => {
    replace(await meetingApi.updateParticipant(meetingId, participant.id, { expected_version: participant.version, confirmed: true }));
    setNotice(`${participant.display_name} confirmed.`);
  }, "Couldn’t confirm this participant. Try again.");
  async function askRemove(participant: ParticipantRecord) {
    await run(async () => {
      const impact = await meetingApi.participantImpact(meetingId, participant.id);
      setRemoval({ participant, tasks: impact.assigned_tasks });
    }, "Couldn’t check what removing this participant affects. Try again.");
  }
  const remove = () => run(async () => {
    if (!removal) return;
    await meetingApi.removeParticipant(meetingId, removal.participant.id, removal.tasks > 0, removal.participant.version);
    setItems((current) => current.filter((item) => item.id !== removal.participant.id));
    setNotice(`${removal.participant.display_name} removed.`);
    setRemoval(null);
  }, "Couldn’t remove this participant. Try again.");

  return <div className="participants-panel" ref={container}>
    <p className="field-hint">Names come from the meeting form. Correct spellings, add anyone missing, and confirm who each person is. An email is only what you enter: nothing is guessed from a name, and the transcript is never changed.</p>
    <AddParticipant meetingId={meetingId} busy={busy} run={run} onAdded={(created) => { setItems((current) => [...current, created]); setNotice(`${created.display_name} added.`); }} />
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert" className="form-message form-error">{error.message}{error.stale && <> <Button type="button" onClick={onReload}>Reload participants</Button></>}</p>}
    {items.length === 0 ? <p className="meetings-empty">No participants listed yet.</p> : <ul className="detail-list participant-list">
      {items.map((participant) => <li key={participant.id}>
        <div className="record-title-line"><strong>{participant.display_name}</strong>
          <StatusBadge status={participant.identity_state === "confirmed" ? "completed" : "queued"} label={participant.identity_state === "confirmed" ? "Confirmed" : "Unconfirmed"} /></div>
        <div className="task-meta">
          <span>{participant.email ?? "No email address"}</span>
          {participant.original_name !== participant.display_name && <span>Originally listed as “{participant.original_name}”</span>}
          {participant.aliases.length > 0 && <span>Also known as: {participant.aliases.join(", ")}</span>}
          {participant.source === "owner_added" && <span>Added by you</span>}
        </div>
        {mode?.id === participant.id && mode.kind === "edit" && <EditForm meetingId={meetingId} participant={participant} busy={busy} run={run}
          onSaved={(updated) => { replace(updated); closeEditor(updated.id, "edit"); setNotice(`${updated.display_name} saved.`); }} onCancel={() => closeEditor(participant.id, "edit")} />}
        {mode?.id === participant.id && mode.kind === "merge" && <MergeForm meetingId={meetingId} participant={participant} others={items.filter((item) => item.id !== participant.id)} busy={busy} run={run}
          onMerged={(target, removedId, moved) => { setItems((current) => current.filter((item) => item.id !== removedId).map((item) => (item.id === target.id ? target : item))); setMode(null); setNotice(`Merged into ${target.display_name}${moved ? `; ${moved} task(s) moved.` : "."}`); }} onCancel={() => closeEditor(participant.id, "merge")} />}
        {!(mode?.id === participant.id) && <div className="participant-actions">
          <Button type="button" disabled={busy} aria-label={`Edit ${participant.display_name}`} data-participant-action={`edit:${participant.id}`} onClick={() => { setError(null); setMode({ kind: "edit", id: participant.id }); }}>Edit</Button>
          {participant.identity_state !== "confirmed" && <Button type="button" disabled={busy} aria-label={`Confirm identity of ${participant.display_name}`} onClick={() => void confirmIdentity(participant)}>Confirm identity</Button>}
          {items.length > 1 && <Button type="button" disabled={busy} aria-label={`Merge ${participant.display_name} into another participant`} data-participant-action={`merge:${participant.id}`} onClick={() => { setError(null); setMode({ kind: "merge", id: participant.id }); }}>Merge…</Button>}
          <Button type="button" disabled={busy} aria-label={`Remove ${participant.display_name}`} onClick={() => void askRemove(participant)}>Remove</Button>
        </div>}
      </li>)}
    </ul>}
    {removal && <Dialog title={`Remove ${removal.participant.display_name}?`} onDismiss={() => setRemoval(null)}>
      <p>{removal.tasks > 0
        ? `${removal.tasks} task${removal.tasks === 1 ? " is" : "s are"} assigned to this participant. ${removal.tasks === 1 ? "It" : "They"} will become unassigned; the original AI suggestion stays visible. The transcript is not changed.`
        : "No tasks are assigned to this participant. The transcript is not changed."}</p>
      <div className="dialog-actions">
        <Button type="button" data-cancel onClick={() => setRemoval(null)}>Cancel</Button>
        <Button type="button" variant="primary" disabled={busy} onClick={() => void remove()}>{busy ? "Removing…" : "Remove participant"}</Button>
      </div>
    </Dialog>}
  </div>;
}

type Runner = (action: () => Promise<void>, fallback: string) => Promise<void>;

function AddParticipant({ meetingId, busy, run, onAdded }: { meetingId: string; busy: boolean; run: Runner; onAdded: (created: ParticipantRecord) => void }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [validation, setValidation] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) { setValidation("Enter the participant’s name."); return; }
    setValidation("");
    void run(async () => {
      const created = await meetingApi.addParticipant(meetingId, { display_name: name.trim(), ...(email.trim() ? { email: email.trim() } : {}) });
      onAdded(created);
      setName("");
      setEmail("");
    }, "Couldn’t add this participant. Check the name and email, then try again.");
  }
  return <form className="participant-form" onSubmit={submit} aria-label="Add participant" noValidate>
    <label>Name<input value={name} maxLength={200} onChange={(event) => setName(event.target.value)} aria-invalid={!!validation} /></label>
    <label>Email (optional)<input type="email" value={email} maxLength={254} onChange={(event) => setEmail(event.target.value)} /></label>
    <Button type="submit" variant="primary" disabled={busy}>Add participant</Button>
    {validation && <p role="alert" className="form-message form-error">{validation}</p>}
  </form>;
}

function EditForm({ meetingId, participant, busy, run, onSaved, onCancel }: { meetingId: string; participant: ParticipantRecord; busy: boolean; run: Runner; onSaved: (updated: ParticipantRecord) => void; onCancel: () => void }) {
  const [name, setName] = useState(participant.display_name);
  const [email, setEmail] = useState(participant.email ?? "");
  const [confirmed, setConfirmed] = useState(participant.identity_state === "confirmed");
  const [touched, setTouched] = useState(false);
  const [validation, setValidation] = useState("");
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);
  // A different address is a different identity claim: the confirmation is withdrawn until the
  // owner ticks the box again, so it can never be carried over to a new address by default.
  function changeEmail(value: string) {
    setEmail(value);
    if (!touched) setConfirmed(participant.identity_state === "confirmed" && value.trim() === (participant.email ?? ""));
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    const trimmedName = name.trim();
    const trimmedEmail = email.trim();
    if (!trimmedName) { setValidation("Enter the participant’s name."); return; }
    const nameChanged = trimmedName !== participant.display_name;
    const emailChanged = (trimmedEmail || null) !== participant.email;
    const confirmChanged = confirmed !== (participant.identity_state === "confirmed");
    if (!nameChanged && !emailChanged && !confirmChanged) { setValidation("No changes to save."); return; }
    setValidation("");
    void run(async () => {
      onSaved(await meetingApi.updateParticipant(meetingId, participant.id, {
        expected_version: participant.version,
        ...(nameChanged ? { display_name: trimmedName } : {}),
        ...(emailChanged ? { email: trimmedEmail || null } : {}),
        // Changing the address withdraws confirmation unless it is re-confirmed here.
        ...(confirmChanged || emailChanged ? { confirmed } : {}),
      }));
    }, "Couldn’t save this participant. Check the name and email, then try again.");
  }
  return <form className="participant-form" onSubmit={submit} aria-label={`Edit ${participant.display_name}`} noValidate>
    <label>Name<input ref={first} value={name} maxLength={200} onChange={(event) => setName(event.target.value)} aria-invalid={!!validation} /></label>
    <label>Email (optional)<input type="email" value={email} maxLength={254} onChange={(event) => changeEmail(event.target.value)} /></label>
    <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={(event) => { setTouched(true); setConfirmed(event.target.checked); }} /> I confirm this person and email are correct</label>
    {participant.identity_state === "confirmed" && email.trim() !== (participant.email ?? "") && <p className="field-hint">Changing the email withdraws the confirmation. Tick the box to confirm the new address.</p>}
    <div className="participant-actions">
      <Button type="submit" variant="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</Button>
      <Button type="button" data-cancel disabled={busy} onClick={onCancel}>Cancel</Button>
    </div>
    {validation && <p role="alert" className="form-message form-error">{validation}</p>}
  </form>;
}

function MergeForm({ meetingId, participant, others, busy, run, onMerged, onCancel }: { meetingId: string; participant: ParticipantRecord; others: ParticipantRecord[]; busy: boolean; run: Runner; onMerged: (target: ParticipantRecord, removedId: string, moved: number) => void; onCancel: () => void }) {
  const [targetId, setTargetId] = useState("");
  const target = others.find((item) => item.id === targetId);
  return <form className="participant-form" aria-label={`Merge ${participant.display_name}`} onSubmit={(event) => {
    event.preventDefault();
    if (!target) return;
    void run(async () => {
      const result = await meetingApi.mergeParticipant(meetingId, participant.id, { into_participant_id: target.id, expected_version: participant.version, target_expected_version: target.version });
      onMerged(result.participant, result.merged_participant_id, result.reassigned_tasks);
    }, "Couldn’t merge these participants. Try again.");
  }}>
    <label>Merge into<select value={targetId} onChange={(event) => setTargetId(event.target.value)}>
      <option value="">Choose a participant…</option>
      {others.map((item) => <option key={item.id} value={item.id}>{item.display_name}</option>)}
    </select></label>
    <p className="field-hint">{target ? `“${participant.display_name}” will be removed and kept as an alias of “${target.display_name}”. Tasks assigned to them move to ${target.display_name}. Two different email addresses cannot be merged.` : "Merging is never automatic. Pick the entry that should remain."}</p>
    <div className="participant-actions">
      <Button type="submit" variant="primary" disabled={busy || !target}>{busy ? "Merging…" : "Merge"}</Button>
      <Button type="button" data-cancel disabled={busy} onClick={onCancel}>Cancel</Button>
    </div>
  </form>;
}
