import { useEffect, useRef, useState, type FormEvent } from "react";
import { futureMeetingMessage, languages, localZone, meetingOccurrence, zones } from "../../utils/meetingTime";
import { Icon } from "../../components/ui/Icon";
import { Link, useNavigate } from "react-router-dom";
import { meetingApi, type MeetingSubmissionInput, type PersonalOrganization, type TranscriptInput, type TranscriptSegment } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";
import { MAX_TRANSCRIPT_CHARACTERS, MAX_TRANSCRIPT_SEGMENTS, parseTranscriptFile, TranscriptFileError } from "../../utils/transcriptFileParser";

function plainSegments(text: string) {
  return text.split(/\r?\n/).filter(line => line.trim()).map((line, index) => {
    const match = /^([^:]{1,60}):\s+(.+)$/.exec(line.trim());
    return { index, speaker: match?.[1].trim() ?? null, text: match?.[2] ?? line.trim() };
  });
}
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
  const [day, setDay] = useState("");
  const [time, setTime] = useState("");
  const [plain, setPlain] = useState("");
  const [dragging, setDragging] = useState(false);
  const [timezoneName, setTimezoneName] = useState(localZone);
  const [, refreshClock] = useState(0);
  const [serverTimeError, setServerTimeError] = useState("");
  const occurrence = meetingOccurrence(day, time, timezoneName.trim());
  const timeError = occurrence.error || serverTimeError;

  useEffect(() => {
    let timer: number;
    function refresh() {
      window.clearTimeout(timer);
      refreshClock(tick => tick + 1);
      setServerTimeError("");
      timer = window.setTimeout(refresh, 60000 - Date.now() % 60000);
    }
    timer = window.setTimeout(refresh, 60000 - Date.now() % 60000);
    window.addEventListener("focus", refresh);
    return () => { window.clearTimeout(timer); window.removeEventListener("focus", refresh); };
  }, []);

  const [participants, setParticipants] = useState("");
  const [language, setLanguage] = useState(navigator.language.split("-")[0] || "en");
  const [segments, setSegments] = useState("");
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

  let preview: TranscriptSegment[] = [];
  let issue = "";
  if (segments) {
    try { preview = validateSegments(segments); }
    catch { issue = "Check your JSON. Each segment needs an ordered index and nonblank text within the size limits."; }
  }

  async function selectFile(file?: File) {
    if (!file || busy || parsing) return;
    setFileError(null);
    setError(null);
    setParsing(true);
    try {
      const transcript = await parseTranscriptFile(file, language);
      setSelectedFilename(file.name);
      setPlain("");
      setLanguage(transcript.language);
      setSegments(JSON.stringify(transcript.segments, null, 2));
    } catch (reason) {
      setFileError(reason instanceof TranscriptFileError ? reason.message : "Unable to read the selected transcript file.");
    } finally {
      setParsing(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submittingRef.current || parsing) return;
    setError(null);
    if (fileError) return;
    if (!preview.length) { setError(issue || "Add a transcript before submitting."); return; }
    const code = languages.find(item => item.label.toLowerCase() === language.trim().toLowerCase())?.code ?? language.trim();
    try { Intl.getCanonicalLocales(code); }
    catch { setError("Select a valid transcript language."); return; }
    const transcript: TranscriptInput = { language: code, segments: preview };
    if (!organization) { setError("Your personal workspace is not available. Retry the workspace lookup before submitting."); return; }
    if (!title.trim()) { setError("Meeting title is required."); return; }
    const { scheduled, error: invalidTime } = meetingOccurrence(day, time, timezoneName.trim());
    if (invalidTime || serverTimeError) {
      setServerTimeError(invalidTime || serverTimeError);
      return;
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
      if (reason instanceof ApiError && Array.isArray(reason.details) &&
          reason.details.some(detail => detail?.type === "future_meeting")) {
        setServerTimeError(futureMeetingMessage);
        return;
      }
      setError(reason instanceof ApiError ? reason.message : "Unable to submit the meeting. Retry to reuse the same submission key safely.");
    } finally {
      submittingRef.current = false;
      setBusy(false);
    }
  }

  return <section className="upload-page" aria-labelledby="upload-title">
    <p className="eyebrow">New meeting</p><h1 id="upload-title">Add a meeting transcript</h1>
    <p className="muted">Add a file or paste the conversation. You can review it before processing.</p>
    {organizationLoading && <p className="workspace-context" role="status" aria-busy="true">Loading your personal workspace…</p>}
    {!organizationLoading && organization && <p className="workspace-context" role="status">Using workspace: <strong>{organization.name}</strong></p>}
    {organizationError && <div role="alert" className="dashboard-message dashboard-error"><p>{organizationError}</p><button className="button button-primary" type="button" onClick={() => setOrganizationAttempt((value) => value + 1)} disabled={organizationLoading || busy}>Retry workspace</button></div>}
    <form className="upload-form" onSubmit={(event) => void submit(event)} aria-busy={busy || parsing}>
      <fieldset disabled={busy || parsing}>
        <label>Meeting title<input required value={title} placeholder="Weekly planning" onChange={e => setTitle(e.target.value)} /></label>
        <div className="input-grid">
          <label>Date<input type="date" max={occurrence.maxDay} value={day} aria-invalid={!!timeError}
            onChange={e => { setDay(e.target.value); setServerTimeError(""); }} /></label>
          <label>Time<input type="time" max={occurrence.maxTime} value={time} aria-invalid={!!timeError}
            onChange={e => { setTime(e.target.value); setServerTimeError(""); }} /></label>
          <label>Timezone<input aria-label="Meeting timezone (IANA, optional)" list="zones" value={timezoneName} onFocus={e => e.target.select()} onChange={e => { setTimezoneName(e.target.value); setServerTimeError(""); }} /></label>
          <datalist id="zones">{zones.map(zone => <option key={zone} value={zone} />)}</datalist>
        </div>
        {timeError && <p role="alert" className="form-error">{timeError}</p>}
        <details><summary>Description and participants</summary>
          <label>Description<input value={description} onChange={e => setDescription(e.target.value)} /></label>
          <label>Participants (comma-separated)<input value={participants} onChange={e => setParticipants(e.target.value)} /></label>
        </details>
        <div className="import-heading"><h2>Transcript</h2>
          <label>Language<input list="languages" aria-label="Transcript language" value={language} onFocus={e => e.target.select()} onChange={e => setLanguage(e.target.value)} /></label>
          <datalist id="languages">{languages.map(item => <option key={item.code} value={item.code} label={item.label} />)}</datalist>
        </div>
        <label className={"file-zone" + (dragging ? " dragging" : "")}
          onDragOver={e => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={e => { e.preventDefault(); setDragging(false);
            if (e.dataTransfer.files.length !== 1) { setFileError("Choose one transcript at a time."); return; }
            void selectFile(e.dataTransfer.files[0]);
          }}>
          <Icon name="upload" size={24} />
          <strong>{selectedFilename ? "Selected file: " + selectedFilename : "Choose a file or drop it here"}</strong>
          <span>UTF-8 · TXT, VTT, SRT or JSON · up to 1 MiB</span>
          <input type="file" aria-label="Transcript file (.txt, .vtt, .srt, .json)" accept=".txt,.vtt,.srt,.json"
            onChange={e => { void selectFile(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        {fileError && <div role="alert" className="form-error">{fileError} <button type="button" className="button" onClick={() => setFileError(null)}>Dismiss</button></div>}
        {!selectedFilename && <label>Paste transcript<textarea rows={4} value={plain} placeholder="One turn per line, for example Mira: I’ll send the notes."
          onChange={e => { setPlain(e.target.value); setFileError(null); setSegments(JSON.stringify(plainSegments(e.target.value))); setError(null); }} /></label>}
        {selectedFilename && <button className="text-action" type="button" onClick={() => { setSegments(""); setSelectedFilename(null); }}>Remove file</button>}
        <details><summary>Edit transcript segments as JSON</summary>
          <label>Transcript segments (JSON)<textarea rows={7} value={segments} spellCheck={false} onChange={e => {
            setSegments(e.target.value); setSelectedFilename(null); setPlain(""); setError(null); setFileError(null);
          }} /></label>
        </details>
        {issue && !error && <p className="form-error">{issue}</p>}
        {preview.length > 0 && <section className="preview" aria-label="Transcript preview">
          <strong>Preview · {preview.length} segments</strong>
          {preview.slice(0, 5).map(s => <p key={s.index}>{s.speaker && <b>{s.speaker} · </b>}{s.text}</p>)}
          {preview.length > 5 && <small>First five shown. Expand the JSON editor to view all segments.</small>}
        </section>}
      </fieldset>
      {error && <p role="alert" className="form-error">{error}</p>}
      {(parsing || busy) && <p role="status">{parsing ? "Reading and validating transcript…" : "Saving meeting and queuing analysis…"}</p>}
      <div className="form-actions"><Link to="/meetings">Cancel</Link>
        <button className="button button-primary" type="submit" disabled={busy || parsing || organizationLoading || !organization || !!fileError || !!timeError}>{busy ? "Submitting…" : "Create meeting and submit transcript"}</button>
      </div>
    </form>
  </section>;
}
