import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";
import { crossMeetingApi, type CrossMeetingEvidenceResponse } from "../../services/crossMeetingApi";
import { ApiError } from "../../utils/apiClient";

const MAX_QUERY_LENGTH = 2000;
function message(error: unknown) {
  return error instanceof ApiError ? error.message : "Cross-meeting evidence is unavailable. Try again.";
}
function clock(start: number | null, end: number | null) {
  const fmt = (value: number | null) => value === null ? null : `${Math.floor(value / 60000)}:${String(Math.floor(value % 60000 / 1000)).padStart(2, "0")}`;
  const a = fmt(start); const b = fmt(end);
  return a && b ? `${a}–${b}` : a || b;
}

export default function IntelligencePage() {
  const [query, setQuery] = useState("");
  const [submitted, setSubmitted] = useState("");
  const [data, setData] = useState<CrossMeetingEvidenceResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [validation, setValidation] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const seq = useRef(0);
  useEffect(() => () => { seq.current += 1; }, []);

  async function retrieve(value: string) {
    const id = ++seq.current;
    const normalized = value.trim();
    if (!normalized) { setValidation("Enter a question or topic to explore."); setData(null); setError(null); setLoading(false); return; }
    if (normalized.length > MAX_QUERY_LENGTH) { setValidation(`Keep the query to ${MAX_QUERY_LENGTH} characters or fewer.`); setData(null); setError(null); setLoading(false); return; }
    setValidation(null); setError(null); setData(null); setSubmitted(normalized); setLoading(true);
    try { const result = await crossMeetingApi.retrieveEvidence(normalized); if (seq.current === id) setData(result); }
    catch (reason) { if (seq.current === id) setError(message(reason)); }
    finally { if (seq.current === id) setLoading(false); }
  }
  function submit(event: FormEvent) { event.preventDefault(); void retrieve(query); }
  const meetingTitles = new Map(data?.structured.meetings.items.map((meeting) => [meeting.id, meeting.title]) ?? []);
  const meetingLink = (id: string) => <Link to={`/meetings/${encodeURIComponent(id)}`}>{meetingTitles.get(id) ?? `Open meeting ${id}`}</Link>;

  return <section className="intelligence-page" aria-labelledby="intelligence-title">
    <PageHeader eyebrow="Evidence workspace" title="Across your meetings" titleId="intelligence-title" description="Explore owner-scoped transcript and domain evidence across current meetings." />
    <div className="intelligence-safety-note"><strong>Evidence, not an AI answer.</strong><span>Answer generation remains unavailable while model-budget verification is parked. Results below are retrieved source records only.</span></div>
    <Panel id="cross-meeting-query" eyebrow="Ask about your history" title="Find the supporting evidence">
      <form className="search-form" onSubmit={submit} noValidate>
        <label htmlFor="intelligence-query">Question or topic</label>
        <div className="search-controls"><input id="intelligence-query" type="search" maxLength={MAX_QUERY_LENGTH} value={query} placeholder="Which meetings discussed the launch risks?" aria-describedby={validation ? "intelligence-validation" : "intelligence-help"} onChange={(event) => { seq.current += 1; setQuery(event.target.value); setData(null); setError(null); setValidation(null); setLoading(false); }} /><Button variant="primary" type="submit" disabled={loading}>Explore evidence</Button></div>
        {validation ? <p id="intelligence-validation" className="form-message form-error" role="alert">{validation}</p> : <p id="intelligence-help" className="field-hint">Searches transcript excerpts and bounded meeting, task, decision and insight records. Identity is derived from your authenticated session.</p>}
      </form>
    </Panel>
    {loading && <p role="status" aria-busy="true">Retrieving current evidence…</p>}
    {!loading && error && <StatePanel kind="error" title="Evidence is unavailable" description={error} action={<Button variant="primary" onClick={() => void retrieve(submitted)}>Retry retrieval</Button>} />}
    {!loading && data && <div className="evidence-workspace" aria-label={`Evidence for ${submitted}`}>
      <div className="evidence-summary"><span className="eyebrow">Retrieved evidence</span><p>Sources matching “{submitted}”. No generated conclusion is being presented.</p></div>
      {data.semantic.results.length === 0 && data.structured.meetings.items.length === 0 && data.structured.tasks.items.length === 0 && data.structured.decisions.items.length === 0 && data.structured.insights.items.length === 0
        ? <StatePanel kind="empty" title="No current evidence found" description="Try a broader topic. Empty retrieval is not an answer about whether the event occurred." />
        : <div className="evidence-grid">
          <Panel id="evidence-transcripts" eyebrow="Semantic sources" title={`Transcript excerpts · ${data.semantic.results.length}`} className="evidence-panel">
            {data.semantic.results.length ? <ol className="evidence-list">{data.semantic.results.map((item) => <li key={item.chunk_id}><blockquote>{item.text}</blockquote><div className="evidence-meta"><span>Transcript source · {item.transcript_id}</span>{clock(item.start_ms, item.end_ms) && <span>{clock(item.start_ms, item.end_ms)}</span>}{item.source_segments.map((segment) => <span key={segment.index}>{segment.speaker ? `Speaker ${segment.speaker}` : `Segment ${segment.index + 1}`}</span>)}{meetingLink(item.meeting_id)}</div></li>)}</ol> : <p className="analytics-empty">No matching transcript excerpts in current sources.</p>}
          </Panel>
          <Panel id="evidence-structured" eyebrow="Persisted records" title="Meetings and decisions" className="evidence-panel">
            <ul className="evidence-list">{data.structured.meetings.items.map((item) => <li key={item.id}><strong>{item.title}</strong><div className="evidence-meta">{item.scheduled_at && <time dateTime={item.scheduled_at}>{new Date(item.scheduled_at).toLocaleDateString()}</time>}{meetingLink(item.id)}</div></li>)}{data.structured.decisions.items.map((item) => <li key={item.id}><strong>{item.statement}</strong>{item.context && <p>{item.context}</p>}<div className="evidence-meta">Decision · {meetingLink(item.meeting_id)}</div></li>)}</ul>
            {!data.structured.meetings.items.length && !data.structured.decisions.items.length && <p className="analytics-empty">No meeting or decision records in this evidence page.</p>}
          </Panel>
          <Panel id="evidence-tasks-insights" eyebrow="Persisted records" title="Tasks and insights" className="evidence-panel">
            <ul className="evidence-list">{data.structured.tasks.items.map((item) => <li key={item.id}><strong>{item.title}</strong><div className="evidence-meta"><span>Status · {item.status.replaceAll("_", " ")}</span>{item.due_at && <time dateTime={item.due_at}>Due {new Date(item.due_at).toLocaleDateString()}</time>}{meetingLink(item.meeting_id)}</div></li>)}{data.structured.insights.items.map((item) => <li key={item.id}><strong>{item.title}</strong><p>{item.description}</p><div className="evidence-meta"><span>{item.category}</span>{meetingLink(item.meeting_id)}</div></li>)}</ul>
            {!data.structured.tasks.items.length && !data.structured.insights.items.length && <p className="analytics-empty">No task or insight records in this evidence page.</p>}
          </Panel>
        </div>}
      <p className="evidence-pagination">Structured records are bounded to the first 25 results per type. Transcript retrieval is bounded to the API’s top 10.</p>
    </div>}
  </section>;
}
