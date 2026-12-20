import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";
import { crossMeetingApi, type CrossMeetingAnswer, type CrossMeetingEvidenceResponse } from "../../services/crossMeetingApi";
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
  const [answer, setAnswer] = useState<CrossMeetingAnswer | null>(null);
  const [answerError, setAnswerError] = useState("");
  const [asking, setAsking] = useState(false);
  const canAsk = import.meta.env.DEV && import.meta.env.VITE_LOCAL_ANSWERS === "1";
  const seq = useRef(0);
  useEffect(() => () => { seq.current += 1; }, []);

  async function retrieve(value: string) {
    const id = ++seq.current;
    setAnswer(null); setAnswerError(""); setAsking(false);
    const normalized = value.trim();
    if (!normalized) { setValidation("Enter a question or topic to explore."); setData(null); setError(null); setLoading(false); return; }
    if (normalized.length > MAX_QUERY_LENGTH) { setValidation(`Keep the query to ${MAX_QUERY_LENGTH} characters or fewer.`); setData(null); setError(null); setLoading(false); return; }
    setValidation(null); setError(null); setData(null); setSubmitted(normalized); setLoading(true);
    try { const result = await crossMeetingApi.retrieveEvidence(normalized); if (seq.current === id) setData(result); }
    catch (reason) { if (seq.current === id) setError(message(reason)); }
    finally { if (seq.current === id) setLoading(false); }
  }
  async function ask() {
    if (asking) return;
    const id = ++seq.current;
    setAsking(true); setAnswerError("");
    try {
      const result = await crossMeetingApi.answer(submitted);
      if (!result.insufficient_evidence && !result.citations.length) throw new Error("Missing citations");
      if (seq.current === id) setAnswer(result);
    } catch (error) {
      const reasons: Record<string,string> = {
        ANSWER_TOKEN_BUDGET_EXCEEDED: "The evidence exceeds the verified context. Narrow the question.",
        ANSWER_TOKEN_BUDGET_UNVERIFIED: "Runtime or token verification failed. Check local diagnostics.",
        ANSWER_MALFORMED_OUTPUT: "The answer or citations failed validation. Review the sources before retrying.",
        CLIENT_TIMEOUT: "The request timed out. Check local diagnostics before retrying.",
        ANSWER_PROVIDER_TIMEOUT: "Local inference timed out. Wait for processing to finish before retrying.",
        ANSWER_PROVIDER_REJECTED: "The model rejected this request. Check local diagnostics.",
        ANSWER_INTERNAL_AUTH: "Internal service authorization failed. Check local diagnostics.",
        ANSWER_PROVIDER_NOT_CONFIGURED: "Configure the local model provider before retrying.",
      };
      const reason = error instanceof ApiError && [401,403].includes(error.status)
        ? "Check your account and sign in again."
        : error instanceof ApiError && reasons[error.code] || "Local inference is unavailable. Check diagnostics before retrying.";
      if (seq.current === id) setAnswerError(reason);
    } finally {
      if (seq.current === id) setAsking(false);
    }
  }
  function submit(event: FormEvent) { event.preventDefault(); void retrieve(query); }
  const meetingTitles = new Map(data?.structured.meetings.items.map((meeting) => [meeting.id, meeting.title]) ?? []);
  const meetingLink = (id: string) => <Link to={`/meetings/${encodeURIComponent(id)}`}>{meetingTitles.get(id) ?? `Open meeting ${id}`}</Link>;

  return <section className="intelligence-page" aria-labelledby="intelligence-title">
    <PageHeader eyebrow="Evidence workspace" title="Across your meetings" titleId="intelligence-title" description="Find a decision or open question and see which conversations support it." />
    <div className="intelligence-safety-note">{canAsk
      ? <><strong>Explore your sources first.</strong><span>Then ask the local model for an answer and check its citations.</span></>
      : <span>Answer generation remains unavailable in this configuration. You can browse the retrieved sources.</span>}</div>
    <Panel id="cross-meeting-query" eyebrow="Ask about your history" title="Find the supporting evidence">
      <form className="search-form" onSubmit={submit} noValidate>
        <label htmlFor="intelligence-query">Question or topic</label>
        <div className="search-controls"><input id="intelligence-query" disabled={asking} type="search" maxLength={MAX_QUERY_LENGTH} value={query} placeholder="Which meetings discussed the launch risks?" aria-describedby={validation ? "intelligence-validation" : "intelligence-help"} onChange={(event) => { seq.current += 1; setQuery(event.target.value); setData(null); setError(null); setValidation(null); setLoading(false); }} /><Button variant="primary" type="submit" disabled={loading || asking}>Explore evidence</Button></div>
        {validation ? <p id="intelligence-validation" className="form-message form-error" role="alert">{validation}</p> : <p id="intelligence-help" className="field-hint">Search your transcripts, tasks, decisions and insights.</p>}
      </form>
    </Panel>
    {asking && <p role="status">Checking sources and generating locally. Keep this page open. This may take up to two minutes after retrieval.</p>}
    {loading && <p role="status" aria-busy="true">Retrieving current evidence…</p>}
    {!loading && error && <StatePanel kind="error" title="Evidence is unavailable" description={error} action={<Button variant="primary" onClick={() => void retrieve(submitted)}>Retry retrieval</Button>} />}
    {!loading && data && <div className="evidence-workspace" aria-label={`Evidence for ${submitted}`}>
      <div className="evidence-summary"><span className="eyebrow">Retrieved evidence</span><p>Sources for “{submitted}”</p>
        {canAsk && !answer && <Button variant="primary" type="button" disabled={asking} onClick={() => void ask()}>{asking ? "Generating answer…" : "Generate answer"}</Button>}
      </div>
      {answerError && <p role="alert">{answerError} The retrieved sources are still available below.</p>}
      {answer && <Panel id="local-answer" eyebrow="Local AI" title={answer.insufficient_evidence ? "Insufficient evidence" : "Answer"}>
        <p>{answer.answer}</p>
        <ol className="evidence-list">{answer.citations.map((item) =>
          <li key={item.source_type + item.record_id}>{item.source_type.replaceAll("_", " ")} · {meetingLink(item.meeting_id)} {clock(item.start_ms, item.end_ms)}</li>
        )}</ol>
      </Panel>}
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
