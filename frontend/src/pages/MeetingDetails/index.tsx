import { Dialog } from "../../components/ui/Dialog";
import { authApi } from "../../services/authApi";
import { MeetingTitle } from "../../routes/Navigation";
import { useContext, useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { ApiError } from "../../utils/apiClient";
import { formatDeadline } from "../../utils/meetingTime";
import { ParticipantsPanel } from "./ParticipantsPanel";
import { TaskEditor } from "./TaskEditor";
import { RecipientHelper } from "./RecipientHelper";
import { AskMeetingPanel } from "./AskMeetingPanel";
import { meetingApi, type DecisionRecord, type FollowupRecord, type InsightRecord, type MeetingDetails as Meeting, type ParticipantRecord, type MeetingProcessingStatus, type ProcessingStatus, type SummaryRecord, type TaskRecord, type TranscriptRecord } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { Icon } from "../../components/ui/Icon";
import { PageHeader } from "../../components/ui/PageHeader";
import { StatePanel } from "../../components/ui/StatePanel";
import { StatusBadge } from "../../components/ui/StatusBadge";

const tabs = ["Summary", "Tasks", "Decisions", "Transcript", "Insights", "Participants", "Ask AI", "Follow-up"] as const;
type Tab = typeof tabs[number];
type SectionData = TranscriptRecord | SummaryRecord | TaskRecord[] | DecisionRecord[] | InsightRecord[] | ParticipantRecord[] | FollowupRecord[];
const loaders: Record<Tab, (id: string) => Promise<SectionData>> = {
  Transcript: meetingApi.getTranscript,
  Summary: meetingApi.getSummary,
  Tasks: async (id) => (await meetingApi.listTasks(id)).items,
  Decisions: async (id) => (await meetingApi.listDecisions(id)).items,
  Insights: async (id) => (await meetingApi.listInsights(id)).items,
  Participants: async (id) => (await meetingApi.listParticipants(id)).items,
  "Ask AI": async () => [],
  "Follow-up": async (id) => (await meetingApi.listFollowups(id)).items,
};

function isMissing(error: unknown): boolean { return error instanceof ApiError && error.status === 404; }
function formatDate(value: string | null | undefined): string | null {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" }).format(date);
}
function formatTranscriptTime(milliseconds: number | null): string | null {
  if (milliseconds === null || !Number.isFinite(milliseconds) || milliseconds < 0) return null;
  const seconds = Math.floor(milliseconds / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`
    : `${minutes}:${String(remainder).padStart(2, "0")}`;
}
function tabId(tab: Tab): string { return `meeting-tab-${tab.toLowerCase().replaceAll(" ", "-")}`; }
function returnLibraryStateFromState(state: unknown): { page: number; query: string; processingFilter: ProcessingStatus | "all" } | null {
  if (!state || typeof state !== "object" || !("fromMeetingLibrary" in state)) return null;
  const from = (state as { fromMeetingLibrary?: unknown }).fromMeetingLibrary;
  if (!from || typeof from !== "object") return null;
  const context = from as { page?: unknown; query?: unknown; processingFilter?: unknown };
  const processingStatuses: ProcessingStatus[] = ["queued", "running", "completed", "partial", "failed"];
  const processingFilter = context.processingFilter === "all" || processingStatuses.includes(context.processingFilter as ProcessingStatus)
    ? context.processingFilter as ProcessingStatus | "all"
    : "all";
  return {
    page: typeof context.page === "number" && Number.isInteger(context.page) && context.page > 0 ? context.page : 1,
    query: typeof context.query === "string" ? context.query : "",
    processingFilter,
  };
}

function draftHtmlToText(bodyHtml: string): string {
  const textOnlyMarkup = bodyHtml
    .replace(/<(script|style|iframe|object|embed|svg|math|template|noscript)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, "")
    .replace(/<br\s*\/?\s*>/gi, "\n")
    .replace(/<\/(?:p|div|li|h[1-6]|blockquote|tr)\s*>/gi, "\n")
    .replace(/<[^>]*>/g, "");

  const namedEntities: Record<string, string> = {
    amp: "&", apos: "'", copy: "©", gt: ">", hellip: "…", lt: "<",
    mdash: "—", nbsp: " ", ndash: "–", quot: '"',
  };
  return textOnlyMarkup.replace(/&(#x[\da-f]+|#\d+|[a-z][a-z\d]+);/gi, (entity, reference: string) => {
    if (reference.startsWith("#")) {
      const codePoint = reference[1]?.toLowerCase() === "x"
        ? Number.parseInt(reference.slice(2), 16)
        : Number.parseInt(reference.slice(1), 10);
      if (!Number.isInteger(codePoint) || codePoint < 0 || codePoint > 0x10ffff || (codePoint >= 0xd800 && codePoint <= 0xdfff)) return "�";
      return String.fromCodePoint(codePoint);
    }
    return namedEntities[reference.toLowerCase()] ?? entity;
  })
    .replace(/\u00a0/g, " ")
    .replace(/\r\n?/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export default function MeetingDetailsPage() {
  const { meetingId = "" } = useParams();
  const location = useLocation();
  const returnLibraryState = returnLibraryStateFromState(location.state);
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [meetingError, setMeetingError] = useState<string | null>(null);
  const [meetingAttempt, setMeetingAttempt] = useState(0);
  const requestedTab = tabs.find((tab) => tab.toLowerCase() === new URLSearchParams(location.search).get("tab")?.toLowerCase());
  const [activeTab, setActiveTab] = useState<Tab>(requestedTab ?? "Summary");
  const [sections, setSections] = useState<Partial<Record<Tab, { data?: SectionData; error?: string; loading?: boolean; empty?: boolean; pending?: boolean }>>>({});
  const [sectionAttempt, setSectionAttempt] = useState(0);
  const [recovering, setRecovering] = useState(false);
  const [recoveryError, setRecoveryError] = useState(false);
  const [processing, setProcessing] = useState<MeetingProcessingStatus | null>(null);
  const [processingError, setProcessingError] = useState(false);
  const [processingLoading, setProcessingLoading] = useState(true);
  const [statusAttempt, setStatusAttempt] = useState(0);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    const tab = tabs.find((value) => value.toLowerCase() === new URLSearchParams(location.search).get("tab")?.toLowerCase());
    if (tab) setActiveTab(tab);
  }, [location.search]);

  useEffect(() => {
    let active = true;
    setMeeting(null); setMeetingError(null);
    void meetingApi.getById(meetingId).then((value) => { if (active) setMeeting(value); }).catch(() => { if (active) setMeetingError("Unable to load this meeting. Try again."); });
    return () => { active = false; };
  }, [meetingId, meetingAttempt]);

  // The summary does not exist until its operation completes. While processing is known to be
  // running and the summary is not done, asking for it only produces a 404 (the expected absence),
  // so wait for the durable status instead. Real 404s, errors and authorization failures after that
  // are still reported as before.
  const summaryPending = activeTab === "Summary" && (processingLoading
    || ((processing?.status === "queued" || processing?.status === "running")
      && processing.operation_statuses?.summary !== "completed"));

  useEffect(() => {
    let active = true;
    if (summaryPending) {
      setSections((current) => ({ ...current, [activeTab]: { pending: true } }));
      return () => { active = false; };
    }
    // Keep what is already shown while reloading, so an open editor is not thrown away.
    setSections((current) => ({ ...current, [activeTab]: { data: current[activeTab]?.data, loading: true } }));
    void loaders[activeTab](meetingId).then((data) => {
      if (!active) return;
      const empty = Array.isArray(data) ? data.length === 0 : false;
      setSections((current) => ({ ...current, [activeTab]: { data, empty } }));
    }).catch((error: unknown) => {
      if (!active) return;
      setSections((current) => ({ ...current, [activeTab]: isMissing(error) ? { empty: true } : { error: "Unable to load this section. Try again." } }));
    });
    return () => { active = false; };
  }, [meetingId, activeTab, sectionAttempt, summaryPending, processing?.status === "completed" || processing?.status === "partial"]);

  const refreshStatus = useCallback(async (active: () => boolean): Promise<MeetingProcessingStatus | null> => {
    if (active()) setProcessingLoading(true);
    try {
      const status = await meetingApi.getProcessingStatus(meetingId);
      if (active()) { setProcessing(status); setProcessingError(false); }
      return status;
    } catch {
      if (active()) { setProcessing(null); setProcessingError(true); }
      return null;
    } finally {
      if (active()) setProcessingLoading(false);
    }
  }, [meetingId]);

  useEffect(() => {
    let mounted = true;
    let timer: number | undefined;
    const poll = async () => {
      const status = await refreshStatus(() => mounted);
      if (mounted && (
        status?.status === "queued" || status?.status === "running" ||
        status?.indexing_status === "pending" || status?.indexing_status === "running"
      )) timer = window.setTimeout(() => void poll(), 5000);
    };
    void poll();
    return () => { mounted = false; if (timer !== undefined) window.clearTimeout(timer); };
  }, [refreshStatus, statusAttempt]);

  function activateTab(index: number) {
    const nextIndex = (index + tabs.length) % tabs.length;
    const nextTab = tabs[nextIndex];
    setActiveTab(nextTab);
    setSectionAttempt(0);
    tabRefs.current[nextIndex]?.focus();
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key === "ArrowRight") { event.preventDefault(); activateTab(index + 1); }
    else if (event.key === "ArrowLeft") { event.preventDefault(); activateTab(index - 1); }
    else if (event.key === "Home") { event.preventDefault(); activateTab(0); }
    else if (event.key === "End") { event.preventDefault(); activateTab(tabs.length - 1); }
  }

  const section = sections[activeTab];
  const setTitle = useContext(MeetingTitle);
  useEffect(() => {
    setTitle(meeting?.title ?? "");
    return () => setTitle("");
  }, [meeting?.title, setTitle]);
  const backState = returnLibraryState;

  return <section className="detail-page" aria-labelledby="meeting-detail-title">
    <Link className="back-link" to="/meetings" state={backState}><span aria-hidden="true">←</span> Meeting library</Link>
    {(location.state as { notice?: string } | null)?.notice && <p role="status">{(location.state as { notice: string }).notice}</p>}
    {meetingError ? <StatePanel kind="error" title="This meeting couldn’t load" description={meetingError} action={<Button variant="primary" icon={<Icon name="refresh" />} onClick={() => setMeetingAttempt((number) => number + 1)} type="button">Try again</Button>} /> : !meeting ? <div className="meeting-detail-loading" role="status" aria-busy="true">
      <h1 id="meeting-detail-title" className="sr-only">Loading meeting</h1>
      <span className="sr-only">Loading meeting and {activeTab.toLowerCase()}…</span>
      <div className="meeting-detail-loading-visual" aria-hidden="true">
        <div className="page-header meeting-detail-loading-header">
          <div className="page-heading-copy"><p className="eyebrow">Meeting workspace</p><span className="meeting-detail-title-skeleton meeting-skeleton-block" /></div>
          <span className="meeting-detail-status-skeleton meeting-skeleton-block" />
        </div>
        <dl className="meeting-quick-meta meeting-detail-meta-loading">
          <div><dt>Date</dt><dd><span className="meeting-detail-meta-skeleton meeting-skeleton-block" /></dd></div>
          <div><dt>Participants</dt><dd><span className="meeting-detail-meta-skeleton meeting-skeleton-block" /></dd></div>
        </dl>
        <div className="detail-tabs meeting-detail-tabs-loading">
          {tabs.map((tab) => <span className={`meeting-detail-tab-skeleton meeting-skeleton-block${tab === activeTab ? " is-active" : ""}`} key={tab} />)}
        </div>
        <section className="detail-section meeting-detail-panel-loading">
          <div className="detail-section-heading"><div><p className="eyebrow">Meeting record</p><h2>{activeTab === "Summary" ? "AI summary" : activeTab === "Follow-up" ? "Follow-up drafts" : activeTab}</h2></div></div>
          <div className="meeting-detail-content-skeleton"><span className="meeting-detail-content-line meeting-skeleton-block" /><span className="meeting-detail-content-line meeting-skeleton-block" /><span className="meeting-detail-content-line meeting-skeleton-block" /></div>
        </section>
      </div>
    </div> : <>
      <PageHeader eyebrow="Meeting workspace" title={meeting.title} titleId="meeting-detail-title" action={processing?.status === "partial" ? <StatusBadge status="partial" label="Needs attention" /> : <StatusBadge status={meeting.status} />} />

      <dl className="meeting-quick-meta" aria-label="Meeting details">
        <div><dt>Date</dt><dd>{formatDate(meeting.scheduled_at) ?? "No occurrence recorded"}</dd></div>
        <div><dt>Participants</dt><dd>{meeting.participants.length ? meeting.participants.join(", ") : "None listed"}</dd></div>
        {meeting.description && <div className="meeting-description-meta"><dt>About this meeting</dt><dd>{meeting.description}</dd></div>}
      </dl>

      <section className="meeting-processing-strip" aria-label="Processing status">
        <div className="processing-indicator"><span className="processing-icon" aria-hidden="true">AI</span><span><strong>AI processing</strong><small>{processing?.updated_at ? `Updated ${formatDate(processing.updated_at)}` : "Meeting analysis"}</small></span>{processingLoading ? <span role="status" className="status-unavailable">Checking</span> : processingError ? <><span className="status-unavailable">Unavailable</span><Button variant="quiet" onClick={() => setStatusAttempt((number) => number + 1)} type="button">Retry</Button></> : processing?.status ? <StatusBadge status={processing.status} /> : <span className="status-unavailable">No job</span>}</div>
        <div className="processing-indicator"><span className="processing-icon processing-icon-index" aria-hidden="true"><Icon name="search" size={17} /></span><span><strong>Transcript indexing</strong><small>{processing?.indexing_updated_at ? `Updated ${formatDate(processing.indexing_updated_at)}` : "Search availability"}</small></span>{processingLoading ? <span className="status-unavailable">Checking</span> : processingError ? <span className="status-unavailable">Unavailable</span> : processing?.indexing_status ? <StatusBadge status={processing.indexing_status} /> : <span className="status-unavailable">No current index</span>}</div>
      </section>

      <div aria-live="polite" className="processing-message">
        {(processing?.status === "queued" || processing?.status === "running") && "Preparing your meeting insights…"}
        {processing?.status === "partial" && "Some results need attention."}
        {processing?.status === "failed" && "Meeting processing failed. Check the operation results below."}
      </div>
      {processing?.operation_statuses && <details className="operations" open={processing.status !== "completed"}>
        <summary>AI operation details</summary><ul className="topic-list" aria-label="Latest AI operations">
        {Object.entries(processing.operation_statuses).map(([name, status]) =>
          <li key={name} className="topic-chip">{name.replaceAll("_"," ")} · {status.replaceAll("_"," ")}</li>)}
      </ul></details>}
      {processing?.recovery_job_id && <div role="status">
        Failed operations: {processing.failed_operations?.join(", ")}. Successful results are preserved.{" "}
        <Button type="button" disabled={recovering} onClick={async () => {
          setRecovering(true);
          setRecoveryError(false);
          try {
            setProcessing(await meetingApi.recover(meetingId, processing.recovery_job_id!));
          } catch { setRecoveryError(true); }
          finally { setRecovering(false); setStatusAttempt(n => n + 1); }
        }}>{recovering ? "Queuing…" : "Retry failed operations"}</Button>
        {recoveryError && <p role="alert">Could not confirm recovery. Check the latest processing status.</p>}
      </div>}
      <div className="detail-tabs" role="tablist" aria-label="Meeting workspace sections" aria-orientation="horizontal">
        {tabs.map((tab, index) => <button
          key={tab}
          ref={(element) => { tabRefs.current[index] = element; }}
          role="tab"
          id={tabId(tab)}
          aria-controls="meeting-tabpanel"
          aria-selected={activeTab === tab}
          tabIndex={activeTab === tab ? 0 : -1}
          onClick={() => { setActiveTab(tab); setSectionAttempt(0); }}
          onKeyDown={(event) => handleTabKeyDown(event, index)}
          type="button"
        >{tab}</button>)}
      </div>

      <section className={`detail-section detail-section-${activeTab.toLowerCase().replaceAll(" ", "-")}`} role="tabpanel" id="meeting-tabpanel" aria-labelledby={tabId(activeTab)} tabIndex={0}>
        <div className="detail-section-heading"><div><p className="eyebrow">Meeting record</p><h2>{activeTab === "Summary" ? "AI summary" : activeTab === "Follow-up" ? "Follow-up drafts" : activeTab}</h2></div>{activeTab === "Follow-up" && <span className="draft-review-label">Owner review required</span>}</div>
        {section?.pending && <p role="status">The summary is being generated. It will appear here when processing finishes.</p>}
        {section?.loading && <p role="status">Loading {activeTab.toLowerCase()}…</p>}
        {section?.error && <StatePanel kind="error" title={`${activeTab} couldn’t load`} description={section.error} action={<Button variant="primary" onClick={() => setSectionAttempt((number) => number + 1)} type="button">Try again</Button>} />}
        {section?.empty && activeTab !== "Participants" && activeTab !== "Ask AI" && <StatePanel kind="empty" title={activeTab === "Tasks" && (processing?.operation_statuses?.tasks === "completed" || processing?.status === "completed") ? "No action items identified" : `No ${activeTab.toLowerCase()} available.`} description={activeTab === "Summary" ? "A summary will appear here when processing has produced one." : `There is no ${activeTab.toLowerCase()} content for this meeting yet.`} />}
        {section?.data && <SectionContent tab={activeTab} data={section.data} zone={meeting.timezone_name} meetingId={meeting.id} meetingTitle={meeting.title} reloadToken={sectionAttempt} onReload={() => setSectionAttempt((number) => number + 1)} />}
      </section>
    </>}
  </section>;
}

function SectionContent({ tab, data, zone, meetingId, meetingTitle, onReload, reloadToken }: { tab: Tab; data: SectionData; zone?: string | null; meetingId: string; meetingTitle: string; onReload: () => void; reloadToken: number }) {
  if (tab === "Ask AI") return <AskMeetingPanel key={meetingId} meetingId={meetingId} meetingTitle={meetingTitle} />;
  if (tab === "Participants") return <ParticipantsPanel key={reloadToken} meetingId={meetingId} initial={data as ParticipantRecord[]} onReload={onReload} />;
  if (tab === "Transcript") {
    const transcript = data as TranscriptRecord;
    return transcript.segments.length ? <div className="transcript-reading-region" role="region" aria-label="Transcript segments" tabIndex={0}><ol className="transcript-reading-list">{transcript.segments.map((segment) => {
      const start = formatTranscriptTime(segment.start_ms);
      const end = formatTranscriptTime(segment.end_ms);
      return <li key={segment.index} className="transcript-segment">
        <div className="transcript-segment-meta">{segment.speaker && <span className="avatar" aria-hidden="true">{segment.speaker.trim().charAt(0).toUpperCase()}</span>}<strong>{segment.speaker || "Speaker not identified"}</strong>{(start || end) && <time>{start && end ? `${start}–${end}` : start ?? end}</time>}</div>
        <p className="transcript-text">{segment.text}</p>
      </li>;
    })}</ol></div> : <p className="meetings-empty">Transcript has no segments.</p>;
  }
  if (tab === "Summary") {
    const summary = data as SummaryRecord;
    return <article className="summary-reading"><p>{summary.content}</p>{summary.key_topics.length > 0 && <div className="topic-list" aria-label="Key topics">{summary.key_topics.map((topic) => <span className="topic-chip" key={topic}>{topic}</span>)}</div>}<p className="source-provenance">Saved meeting summary{summary.model_name ? ` · ${summary.model_name}` : ""}{summary.version ? ` · Version ${summary.version}` : ""}</p></article>;
  }
  if (tab === "Tasks") return <ul className="detail-list task-list">{(data as TaskRecord[]).map((item) =>
    <TaskRow key={`${item.id}:${reloadToken}`} initial={item} zone={zone} onReload={onReload} />)}</ul>;
  if (tab === "Decisions") return <ul className="detail-list decision-list">{(data as DecisionRecord[]).map((item) => <li key={item.id}><span className="record-marker" aria-hidden="true" /><div><strong>{item.statement}</strong>{item.context && <p>{item.context}</p>}{item.participants.length > 0 && <small>Participants: {item.participants.join(", ")}</small>}</div></li>)}</ul>;
  if (tab === "Insights") {
    const insights = data as InsightRecord[];
    return Array.from(new Set(insights.map(item => item.category))).map(category =>
      <section key={category}><h3><StatusBadge status={category} /></h3>
        <ul className="detail-list insight-list">{insights.filter(item => item.category === category).map(item =>
          <li key={item.id}><strong>{item.title}</strong><p>{item.description}</p></li>)}</ul>
      </section>);
  }
  return <ul className="detail-list follow-up-list">{(data as FollowupRecord[]).map(item =>
    <Draft key={`${item.id}:${reloadToken}`} initial={item} />)}</ul>;
}

function Draft({ initial }: { initial: FollowupRecord }) {
  const [item, setItem] = useState(initial);
  const [review, setReview] = useState(false);
  // Pick up a background reload unless the owner is mid-review (an open review keeps its own state).
  useEffect(() => { if (!review) setItem(initial); }, [initial]);
  const [connection, setConnection] = useState<"checking" | "connected" | "disconnected" | "unknown">("checking");
  useEffect(() => {
    if (!review) return;
    let active = true;
    authApi.connection().then(result => {
      if (active) setConnection(result.connected ? "connected" : "disconnected");
    }).catch(() => { if (active) setConnection("unknown"); });
    return () => { active = false; };
  }, [review]);
  const [recipient, setRecipient] = useState("");
  const [subject, setSubject] = useState(item.subject);
  const [body, setBody] = useState(draftHtmlToText(item.body_html));
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [prompt, setPrompt] = useState(false);
  const [uncertain, setUncertain] = useState(item.delivery_uncertain);
  async function deliver() {
    if (!prompt || busy || !confirmed || connection !== "connected" || uncertain || item.status !== "draft") return;
    setPrompt(false);
    setBusy(true);
    setError("");
    try {
      setItem(await meetingApi.send(item.meeting_id, item.id, {recipients: recipient.split(",").map(address => address.trim()), subject, body, confirmed}));
    } catch (err) {
      setConfirmed(false);
      if (err instanceof ApiError && [401,403,422].includes(err.status)) setError("Verify your session, recipient and message before approving again.");
      else if (err instanceof ApiError && (err.code === "GMAIL_AUTH" || err.code === "GMAIL_CONNECT")) setError("Check Gmail in Settings and reconnect if needed. No send attempted.");
      else setUncertain(true);
    } finally { setBusy(false); }
  }
  return <li>
    <div className="record-title-line"><strong>{item.subject}</strong><StatusBadge status={item.status} label={item.status === "draft" ? "Draft" : item.status} /></div>
    {item.status === "draft" && !uncertain && <p className="draft-owner-note">Draft for owner review. Recipients and content need confirmation before any use.</p>}
    <h3>Draft message</h3>
    <p className="followup-draft-body" role="note" aria-label="Draft message">{draftHtmlToText(item.body_html) || "No draft content."}</p>
    {item.recipients_confirmed_at && item.recipients.length > 0
      ? <p className="draft-recipients"><strong>Confirmed recipients:</strong> {item.recipients.join(", ")}</p>
      : item.recipients.length > 0 && <p className="draft-recipients"><strong>Unconfirmed recipients — review before any use:</strong> {item.recipients.join(", ")}</p>}
    <p className="draft-recipients"><strong>Suggested recipients (unverified, from the transcript):</strong> {formatSuggestedRecipients(item.suggested_recipients) || "None suggested"}</p>
    {item.scheduled_at && <small>Scheduled <time dateTime={item.scheduled_at}>{formatDate(item.scheduled_at)}</time></small>}
    {uncertain && <p role="alert">Delivery unconfirmed. Check Gmail Sent before taking any action. Automatic retries are blocked.</p>}
    {item.status === "failed" && <p role="alert">Delivery failed. Check the recipient and Gmail permissions. This attempt is closed.</p>}
    {item.status === "sent" && <p role="status">Sent via Gmail. {formatDate(item.sent_at)}</p>}
    {item.status === "draft" && !uncertain && (!review
      ? <Button type="button" onClick={() => setReview(true)}>Review for Gmail</Button>
      : <form className="settings-form" onSubmit={async e => {
          e.preventDefault();
          if (!confirmed || busy || connection !== "connected") return;
          setPrompt(true);
        }}>
        <p>Suggested names are not verified addresses. Enter the email addresses you confirmed.</p>
        <RecipientHelper meetingId={item.meeting_id} suggestions={item.suggested_recipients ?? []} value={recipient}
          onChange={(next) => { setRecipient(next); setConfirmed(false); }} />
        <fieldset disabled={busy} onChange={() => setConfirmed(false)}>
          <label>Recipient emails (comma-separated)<input required multiple type="email" value={recipient} autoComplete="off" onChange={e => setRecipient(e.target.value)} /></label>
          <label>Subject<input required maxLength={200} value={subject} onChange={e => setSubject(e.target.value)} /></label>
          <label>Plain text message<textarea required maxLength={8000} rows={6} value={body} onChange={e => setBody(e.target.value)} /></label>
        </fieldset>
        {error && <p role="alert">{error}</p>}
        <section className="review-box"><h3>Delivery review</h3>
        <p role="status">Gmail {connection}. {connection !== "connected" && <>Check your connection in <Link to="/settings">Settings</Link> before sending. </>}All recipients will see each other’s addresses. Review the complete message and approve to enable sending.</p>
          <label><input type="checkbox" disabled={busy} checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> I reviewed the recipients and message and approve sending this email.</label>
          <Button type="submit" disabled={connection !== "connected" || busy || !confirmed || !recipient || !subject.trim() || !body.trim()}>{busy ? "Sending…" : "Send via Gmail"}</Button>
        <Button type="button" variant="quiet" disabled={busy} onClick={() => { setReview(false); setConfirmed(false); }}>Cancel</Button>
        </section>
        {prompt && <Dialog title="Send via Gmail?" onDismiss={() => setPrompt(false)}>
          <dl><dt>To</dt><dd>{recipient}</dd><dt>Subject</dt><dd>{subject}</dd></dl>
          <p>This sends the reviewed message to all listed addresses. Everyone can see the other recipients.</p>
          <footer>
            <button className="button button-secondary" type="button" data-cancel onClick={() => setPrompt(false)}>Cancel send</button>
            <button className="button button-primary" type="button" onClick={() => void deliver()}>Send email</button>
          </footer>
        </Dialog>}
      </form>)}
  </li>;
}

function formatSuggestedRecipients(items: FollowupRecord["suggested_recipients"]): string {
  return (items ?? []).map((item) => item.name && item.email ? `${item.name} <${item.email}>` : item.name ?? item.email ?? "").filter(Boolean).join(", ");
}

function TaskRow({ initial, zone, onReload }: { initial: TaskRecord; zone?: string | null; onReload: () => void }) {
  const [task, setTask] = useState(initial);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);
  const row = useRef<HTMLLIElement>(null);
  // Pick up a reload while nothing is being edited; an open editor keeps its own snapshot.
  useEffect(() => { if (!editing) setTask(initial); }, [initial]);
  function closeEditor() {
    setEditing(false);
    requestAnimationFrame(() => row.current?.querySelector<HTMLElement>("[data-task-edit]")?.focus());
  }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const done = task.status === "done";
  async function toggle() {
    if (busy) return;
    setBusy(true);
    setError(false);
    try {
      setTask(await meetingApi.setTaskStatus(task.meeting_id, task.id, done ? "open" : "done"));
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return <li ref={row}>
    <div className="record-title-line"><strong>{task.title}</strong><StatusBadge status={task.status} /></div>
    {task.description && <p>{task.description}</p>}
    <div className="task-meta">{task.assignee_participant_name ? <span className="task-assignee">Assigned to {task.assignee_participant_name}{task.owner_edited_fields?.includes("assignee") ? " (set by you)" : ""}</span>
      : task.assignee_id ? <span className="task-assignee">Confirmed member linked</span>
      : task.suggested_assignee_name ? <span className="task-assignee-suggested">Suggested assignee (unverified): {task.suggested_assignee_name}</span>
      : <span className="task-assignee-suggested">Unassigned</span>}
      {task.due_at && <span>Due <time dateTime={task.due_at}>{formatDeadline(task.due_at, zone)}</time></span>}
      {task.owner_edited_fields?.some((field) => field !== "assignee") && <span>Edited by you</span>}
      {!editing && <Button type="button" disabled={busy} aria-label={`Edit task ${task.title}`} data-task-edit onClick={() => { setSaved(false); setEditing(true); }}>Edit</Button>}
      {task.status !== "cancelled" && <Button type="button" disabled={busy || editing} onClick={() => void toggle()}>{busy ? "Saving…" : done ? "Reopen" : "Mark done"}</Button>}
    </div>
    {editing && <TaskEditor task={task} zone={zone} onReload={onReload} onCancel={closeEditor} onSaved={(updated) => { setTask(updated); closeEditor(); setSaved(true); }} />}
    {saved && <p role="status">Task saved.</p>}
    {error && <p role="alert">Couldn’t confirm the change. Reopen the Tasks tab to check its status.</p>}
  </li>;
}
