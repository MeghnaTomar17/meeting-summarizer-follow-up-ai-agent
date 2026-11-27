import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { meetingApi, type MeetingSubmissionInput, type PersonalOrganization, type TranscriptInput, type TranscriptSegment } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";
import { MAX_TRANSCRIPT_CHARACTERS, MAX_TRANSCRIPT_SEGMENTS, parseTranscriptFile, TranscriptFileError } from "../../utils/transcriptFileParser";

const initialSegments = JSON.stringify([{ index: 0, speaker: null, text: "", start_ms: null, end_ms: null }], null, 2);
const requestedOperations = ["summary", "tasks", "decisions", "follow_ups", "insights"] as const;

function validateSegments(raw: string): TranscriptSegment[] {
  const parsed: unknown = JSON.parse(raw);
  if (!Array.isArray(parsed) || parsed.length === 0) throw new Error("Provide at least one transcript segment.");
  const segments = parsed.map((candidate, index) => {
    if (!candidate || typeof candidate !== "object" || Array.isArray(candidate)) throw new Error("Each segment must be an object.");
    const item = candidate as Record<string, unknown>;
    if (Object.keys(item).some((key) => !["index", "speaker", "text", "start_ms", "end_ms"].includes(key))) throw new Error("Transcript segment contains an unsupported field.");
    if (item.index !== index || typeof item.text !== "string" || !item.text.trim()) throw new Error("Segments need nonblank text and indexes ordered from zero.");
    if (item.speaker !== undefined && item.speaker !== null && typeof item.speaker !== "string") throw new Error("Speaker must be text or null.");
    for (const key of ["start_ms", "end_ms"]) if (item[key] !== undefined && item[key] !== null && (!Number.isSafeInteger(item[key]) || (item[key] as number) < 0)) throw new Error("Segment times must be nonnegative integer milliseconds or null.");
    if (item.start_ms != null && item.end_ms != null && (item.end_ms as number) < (item.start_ms as number)) throw new Error("Segment end time cannot precede its start time.");
    return { index, speaker: (item.speaker as string | null | undefined) ?? null, text: item.text, start_ms: (item.start_ms as number | null | undefined) ?? null, end_ms: (item.end_ms as number | null | undefined) ?? null };
  });
  if (segments.reduce((sum, segment) => sum + [...segment.text].length, 0) > MAX_TRANSCRIPT_CHARACTERS) throw new Error(`Transcript text exceeds ${MAX_TRANSCRIPT_CHARACTERS} characters.`);
  if (segments.length > MAX_TRANSCRIPT_SEGMENTS) throw new Error(`Transcripts may contain at most ${MAX_TRANSCRIPT_SEGMENTS} segments.`);
  return segments;
}

function newIdempotencyKey(): string {
  return globalThis.crypto?.randomUUID?.() ?? `meeting-submit-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function isPersonalOrganization(value: unknown): value is PersonalOrganization {
  if (!value || typeof value !== "object") return false;
  const organization = value as Partial<PersonalOrganization>;
  return typeof organization.id === "string" && organization.id.trim().length > 0
    && typeof organization.name === "string" && organization.name.trim().length > 0
    && organization.role === "owner"
    && typeof organization.created_at === "string" && organization.created_at.length > 0;
}

function organizationErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 401) {
    return "Your session has expired. Sign in again to continue.";
  }
  return "Unable to load your personal workspace. Retry before submitting.";
}

export default function UploadPage() {
  const navigate = useNavigate();
  const idempotencyKeysRef = useRef(new Map<string, string>());
  const submittingRef = useRef(false);
  const [organization, setOrganization] = useState<PersonalOrganization | null>(null);
  const [organizationError, setOrganizationError] = useState<string | null>(null);
  const [organizationLoading, setOrganizationLoading] = useState(true);
  const [organizationAttempt, setOrganizationAttempt] = useState(0);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [scheduledAt, setScheduledAt] = useState("");
  const [timezoneName, setTimezoneName] = useState("");
  const [participants, setParticipants] = useState("");
  const [language, setLanguage] = useState("en");
  const [segments, setSegments] = useState(initialSegments);
  const [selectedFilename, setSelectedFilename] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [parsing, setParsing] = useState(false);

  useEffect(() => {
    let active = true;
    setOrganizationLoading(true);
    setOrganizationError(null);
    void meetingApi.getPersonalOrganization().then((result: unknown) => {
      if (!active) return;
      if (!isPersonalOrganization(result)) {
        setOrganization(null);
        setOrganizationError("No valid personal workspace was returned. Retry or contact support.");
        return;
      }
      setOrganization(result);
    }).catch((reason: unknown) => {
      if (!active) return;
      setOrganization(null);
      setOrganizationError(organizationErrorMessage(reason));
    }).finally(() => {
      if (active) setOrganizationLoading(false);
    });
    return () => { active = false; };
  }, [organizationAttempt]);

  function changed<T>(setter: (value: T) => void, value: T) {
    setter(value);
  }

  async function selectFile(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (!file) return;
    setFileError(null);
    setError(null);
    setSelectedFilename(file.name);
    setParsing(true);
    try {
      const transcript = await parseTranscriptFile(file, language);
      setLanguage(transcript.language);
      setSegments(JSON.stringify(transcript.segments, null, 2));
    } catch (reason) {
      setFileError(reason instanceof TranscriptFileError ? reason.message : "Unable to read the selected transcript file.");
    } finally {
      setParsing(false);
      input.value = "";
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submittingRef.current || parsing) return;
    setError(null);
    let transcript: TranscriptInput;
    try { transcript = { language: language.trim() || "en", segments: validateSegments(segments) }; }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Transcript segments are invalid."); return; }
    if (!organization) { setError("Your personal workspace is not available. Retry the workspace lookup before submitting."); return; }
    if (!title.trim()) { setError("Meeting title is required."); return; }
    let scheduled: string | undefined;
    if (scheduledAt) {
      const date = new Date(scheduledAt);
      if (Number.isNaN(date.getTime())) { setError("Enter a valid meeting date and time."); return; }
      scheduled = date.toISOString();
    }
    const input: MeetingSubmissionInput = {
      meeting: {
        organization_id: organization.id,
        title: title.trim(),
        description: description.trim() || undefined,
        scheduled_at: scheduled,
        timezone_name: timezoneName.trim() || undefined,
        participants: participants.split(",").map((value) => value.trim()).filter(Boolean),
      },
      transcript,
      requested_operations: [...requestedOperations],
    };
    submittingRef.current = true;
    setBusy(true);
    const canonicalPayload = JSON.stringify(input);
    let idempotencyKey = idempotencyKeysRef.current.get(canonicalPayload);
    if (!idempotencyKey) {
      idempotencyKey = newIdempotencyKey();
      idempotencyKeysRef.current.set(canonicalPayload, idempotencyKey);
    }
    try {
      const receipt = await meetingApi.submit(input, idempotencyKey);
      navigate(`/meetings/${encodeURIComponent(receipt.meeting_id)}`, {
        state: { notice: `Submission accepted. Processing status: ${receipt.processing_status}. Transcript indexing status is shown when persisted.` },
      });
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Unable to submit the meeting. Retry to reuse the same submission key safely.");
    } finally {
      submittingRef.current = false;
      setBusy(false);
    }
  }

  return <section className="upload-page" aria-labelledby="upload-title">
    <p className="eyebrow">Workspace</p><h1 id="upload-title">Add a meeting transcript</h1>
    <p className="muted">Choose a UTF-8 transcript file or enter JSON segments. Files are parsed in this browser; normalized transcript data is submitted through the authenticated atomic meeting submission API. The original file is not uploaded or stored.</p>
    {organizationLoading && <p className="workspace-context" role="status" aria-busy="true">Loading your personal workspace…</p>}
    {!organizationLoading && organization && <p className="workspace-context" role="status">Using workspace: <strong>{organization.name}</strong></p>}
    {organizationError && <div role="alert" className="dashboard-message dashboard-error"><p>{organizationError}</p><button className="button button-primary" type="button" onClick={() => setOrganizationAttempt((value) => value + 1)} disabled={organizationLoading || busy}>Retry workspace</button></div>}
    {selectedFilename && <p role="status">Selected file: {selectedFilename}</p>}
    {fileError && <div role="alert" className="dashboard-message dashboard-error"><p>{fileError}</p></div>}
    {error && <div role="alert" className="dashboard-message dashboard-error"><p>{error}</p></div>}
    <form className="upload-form" onSubmit={(event) => void submit(event)}>
      <label>Meeting title<input required value={title} onChange={(event) => changed(setTitle, event.target.value)} /></label>
      <label>Description<input value={description} onChange={(event) => changed(setDescription, event.target.value)} /></label>
      <label>Meeting date and time<input type="datetime-local" value={scheduledAt} onChange={(event) => changed(setScheduledAt, event.target.value)} /></label>
      <label>Meeting timezone (IANA, optional)<input value={timezoneName} onChange={(event) => changed(setTimezoneName, event.target.value)} placeholder="Example: Asia/Kolkata" /></label>
      <label>Participants (comma-separated)<input value={participants} onChange={(event) => changed(setParticipants, event.target.value)} /></label>
      <label>Transcript file (.txt, .vtt, .srt, .json)<input type="file" accept=".txt,.vtt,.srt,.json" onChange={(event) => void selectFile(event)} disabled={busy || parsing} /></label>
      {parsing && <p role="status">Reading and validating transcript…</p>}
      <label>Transcript language<input value={language} onChange={(event) => changed(setLanguage, event.target.value)} /></label>
      <label>Transcript segments (JSON)<textarea required rows={12} value={segments} onChange={(event) => changed(setSegments, event.target.value)} spellCheck={false} /></label>
      <p className="field-hint">Import supports strict UTF-8 text, WebVTT cues, SRT cues, or JSON containing language and segments. Import limit: 1 MiB, 5,000 segments, 100,000 text characters, and 24 hours of cue timestamps. The JSON submission is atomic; no percentage progress is calculated.</p>
      <p className="field-hint">If the meeting has a configured timezone, enter its IANA name explicitly. The form never infers a timezone from this device.</p>
      <button className="button button-primary" type="submit" disabled={busy || parsing || organizationLoading || !organization}>{busy ? "Submitting…" : "Create meeting and submit transcript"}</button>
    </form>
    <p><Link to="/meetings">Cancel</Link></p>
  </section>;
}
