import { Excerpt } from "../../components/ui/Excerpt";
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
  if (error instanceof ApiError) {
    if ([401, 403].includes(error.status)) return "Check your account and sign in again.";
    if (error.code === "CLIENT_TIMEOUT") return "Finding evidence timed out. Try again.";
  }
  return "Cross-meeting evidence is unavailable. Try again.";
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
    if (loading || asking) return;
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
      if (typeof result?.answer !== "string" || typeof result.insufficient_evidence !== "boolean"
        || !Array.isArray(result.citations) || (!result.insufficient_evidence && !result.citations.length)) throw new ApiError("Missing citations", 502, "ANSWER_MALFORMED_OUTPUT");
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
  const meetingLink = (id: string) => <Link to={`/meetings/${encodeURIComponent(id)}`}>{meetingTitles.get(id) ?? "Open meeting"}</Link>;

  const records = data?.structured;
  const recordCount = records ? records.meetings.items.length + records.decisions.items.length
    + records.insights.items.length + records.tasks.items.length : 0;

  return <section className="intelligence-page" data-results={!!data} aria-labelledby="intelligence-title">
    <PageHeader eyebrow="Evidence workspace" title="Intelligence" titleId="intelligence-title" description="Ask questions across your meetings and explore the evidence behind each answer." />
    {!canAsk && <p>Answer generation remains unavailable in this configuration. You can browse the retrieved sources.</p>}
      <form className="search-form" onSubmit={submit} noValidate>
        <label htmlFor="intelligence-query">Question or topic</label>
        <div className="search-controls"><textarea rows={2} id="intelligence-query" disabled={asking} role="searchbox" aria-invalid={!!validation} maxLength={MAX_QUERY_LENGTH} value={query} placeholder="Which meetings discussed the launch risks?" aria-describedby={validation ? "intelligence-validation" : "intelligence-help"} onChange={(event) => { seq.current += 1; setAnswer(null); setAnswerError(""); setQuery(event.target.value); setData(null); setError(null); setValidation(null); setLoading(false); }} /><Button variant="primary" type="submit" disabled={loading || asking}>Explore evidence</Button></div>
        {validation ? <p id="intelligence-validation" className="form-message form-error" role="alert">{validation}</p> : <p id="intelligence-help" className="field-hint">Explore sources first. Check any generated answer against its citations.</p>}
      </form>
    {asking && <p role="status">Generating an answer from your sources. Keep this page open.</p>}
    {loading && <p role="status" aria-busy="true">Finding evidence…</p>}
    {!loading && error && <StatePanel kind="error" title="Evidence is unavailable" description={error} action={<Button variant="primary" onClick={() => void retrieve(submitted)}>Retry retrieval</Button>} />}
    {!loading && data && <div className="evidence-workspace" aria-label={`Evidence for ${submitted}`}>
      <div className="evidence-summary"><p><strong>{recordCount + data.semantic.results.length} candidates</strong> for “{submitted}”</p>
        {canAsk && !answer && <Button variant="primary" type="button" disabled={asking} onClick={() => void ask()}>{asking ? "Generating answer…" : "Generate answer"}</Button>}
      </div>
      {answerError && <p className="form-error" role="alert">{answerError} The retrieved sources are still available below.</p>}
      {answer && <Panel id="local-answer" className={answer.insufficient_evidence ? "answer abstention" : "answer"} title={answer.insufficient_evidence ? "Insufficient evidence" : "Answer"}>
        {answer.insufficient_evidence
          ? <p role="status">There isn’t enough relevant evidence in your meetings to answer this question.</p>
          : <>
            <p className="answer-text" role="status">{answer.answer.split(/(\[\d+\])/g).map((part, i) => {
              const number = Number(part.slice(1, -1));
              return i % 2 && answer.citations[number - 1]
                ? <a className="citation" key={i} href={`#source-${number}`}>{part}</a> : part;
            })}</p>
            <aside className="cited" aria-label="Cited sources"><h3>Cited sources</h3>
            <ol className="sources">{answer.citations.map((item, index) => {
              const excerpt = data.semantic.results.find(result => item.source_type === "transcript_chunk"
                && result.chunk_id === item.record_id && result.meeting_id === item.meeting_id);
              return <li id={`source-${index+1}`} tabIndex={-1} key={item.source_type + item.record_id + index}>
                <span>[{index+1}]</span> {meetingLink(item.meeting_id)}
                <span>{item.source_type === "transcript_chunk" ? "Transcript excerpt" : item.source_type.replaceAll("_", " ")} {clock(item.start_ms, item.end_ms)}</span>
                {excerpt && <details><summary>View passage</summary><blockquote>{excerpt.text}</blockquote></details>}
              </li>;
            })}</ol></aside>
          </>}
      </Panel>}
      <details className="candidates" key={answer ? "answered" : "retrieved"} open={!answer}>
        <summary><strong>Retrieved candidates</strong> · {recordCount + data.semantic.results.length}</summary>
        <p>These results may be related. Only cited sources support an answer.</p>
        {!data.semantic.results.length && !recordCount
          ? <StatePanel kind="empty" title="No current evidence found" description="Try a broader topic. Empty retrieval is not an answer about whether the event occurred." />
          : <div className="evidence-grid">
            <details className="evidence-panel" open><summary>{`Transcript excerpts · ${data.semantic.results.length}`}</summary>
              {data.semantic.results.length ? <ol className="evidence-list">{data.semantic.results.map(item =>
                <li key={item.chunk_id}><Excerpt text={item.text}/><div className="evidence-meta">
                  {Array.from(new Set(item.source_segments.map(segment => segment.speaker))).filter(Boolean).map(name => <span key={name}>Speaker {name}</span>)}
                  {meetingLink(item.meeting_id)}</div></li>)}</ol> : <p>No transcript excerpts in current sources.</p>}
            </details>
            <details className="evidence-panel" open><summary>{`Related meeting records · ${recordCount}`}</summary>
              <ul className="evidence-list">
                {data.structured.meetings.items.map(item=><li key={item.id}><strong>{item.title}</strong>{meetingLink(item.id)}</li>)}
                {data.structured.decisions.items.map(item=><li key={item.id}><strong>{item.statement}</strong>{item.context&&<p>{item.context}</p>}{meetingLink(item.meeting_id)}</li>)}
                {data.structured.tasks.items.map(item=><li key={item.id}><strong>{item.title}</strong><span>Status · {item.status.replaceAll("_"," ")}</span>{meetingLink(item.meeting_id)}</li>)}
                {data.structured.insights.items.map(item=><li key={item.id}><strong>{item.title}</strong><p>{item.description}</p>{meetingLink(item.meeting_id)}</li>)}
              </ul>
              {!recordCount&&<p>No related meeting records.</p>}
            </details>
          </div>}
      </details>
      <p className="evidence-pagination">Showing up to 10 transcript excerpts and 25 records of each type.</p>
    </div>}
  </section>;
}
