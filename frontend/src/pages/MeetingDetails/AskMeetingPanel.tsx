import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { Button } from "../../components/ui/Button";
import { crossMeetingApi, type CrossMeetingAnswer } from "../../services/crossMeetingApi";
import { ApiError } from "../../utils/apiClient";
import { answersEnabled, describeAnswerError, isIndexingFailedNotice, isProcessingNotice, isStaleNotice, isUsableAnswer } from "../../utils/answerErrors";

const MAX_QUESTION = 2000;
const sourceLabels: Record<string, string> = { transcript_chunk: "Transcript", task: "Task", decision: "Decision", insight: "Insight", meeting: "Meeting" };

function clock(ms: number | null | undefined): string | null {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return null;
  const total = Math.floor(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

// Ask about exactly one meeting. The server restricts retrieval to it and rejects any evidence outside
// it; this panel also discards an answer that cites another meeting, and never falls back to others.
export function AskMeetingPanel({ meetingId, meetingTitle }: { meetingId: string; meetingTitle: string }) {
  const [question, setQuestion] = useState("");
  const [validation, setValidation] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<{ asked: string; result: CrossMeetingAnswer } | null>(null);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  // Move focus to the result when it arrives so keyboard and screen-reader users land on it.
  useEffect(() => { if (answer) heading.current?.focus(); }, [answer]);
  const sequence = useRef(0);
  // Leaving the tab (or switching meetings) cancels any request still running and drops its result.
  useEffect(() => () => { sequence.current += 1; controller.current?.abort(); }, [meetingId]);

  async function ask(event: FormEvent) {
    event.preventDefault();
    if (asking) return;
    const asked = question.trim();
    if (!asked) { setValidation("Enter a question about this meeting."); return; }
    if (asked.length > MAX_QUESTION) { setValidation(`Keep the question to ${MAX_QUESTION} characters or fewer.`); return; }
    setValidation(""); setError(""); setAnswer(null); setAsking(true);
    const id = ++sequence.current;
    controller.current?.abort();
    controller.current = new AbortController();
    try {
      const result = await crossMeetingApi.answer(asked, meetingId, controller.current.signal);
      // A supported answer must cite; the only citation-free answer is an exact "no matching task" result.
      if (!isUsableAnswer(result)) throw new ApiError("Missing citations", 502, "ANSWER_MALFORMED_OUTPUT");
      if (result.citations.some((citation) => citation.meeting_id !== meetingId)) {
        throw new ApiError("Out of scope", 502, "ANSWER_MALFORMED_OUTPUT");
      }
      if (sequence.current === id) setAnswer({ asked, result });
    } catch (reason) {
      if (sequence.current === id && !(reason instanceof DOMException && reason.name === "AbortError")) setError(describeAnswerError(reason));
    } finally {
      if (sequence.current === id) setAsking(false);
    }
  }
  function cancel() { sequence.current += 1; controller.current?.abort(); setAsking(false); }

  if (!answersEnabled()) {
    return <p>Answer generation remains unavailable in this configuration. You can still browse this meeting’s summary, tasks, decisions and transcript.</p>;
  }
  return <div className="ask-meeting">
    <p className="field-hint">Ask a question about <strong>{meetingTitle}</strong> only. Answers use this meeting’s own transcript and records and cite them; other meetings are never searched, even if the answer is not here.</p>
    <form className="search-form" onSubmit={(event) => void ask(event)} noValidate aria-label={`Ask about ${meetingTitle}`}>
      <label htmlFor="ask-meeting-question">Question about this meeting</label>
      <textarea id="ask-meeting-question" rows={2} maxLength={MAX_QUESTION} readOnly={asking} aria-busy={asking} value={question}
        placeholder="Who is responsible for the payment webhook fix?" aria-invalid={!!validation}
        onChange={(event) => { setQuestion(event.target.value); setValidation(""); }} />
      <div className="participant-actions">
        <Button type="submit" variant="primary" disabled={asking}>{asking ? "Generating answer…" : "Ask this meeting"}</Button>
        {asking && <Button type="button" onClick={cancel}>Cancel</Button>}
      </div>
      {validation && <p role="alert" className="form-message form-error">{validation}</p>}
    </form>
    {asking && <p role="status">Generating an answer from this meeting. Keep this page open.</p>}
    {error && <p role="alert" className="form-message form-error">{error}</p>}
    <div aria-live="polite">{answer && (answer.result.insufficient_evidence
      ? (isProcessingNotice(answer.result.answer) || isIndexingFailedNotice(answer.result.answer) || isStaleNotice(answer.result.answer))
        ? <section aria-label="Answer" className="answer-card">
            <h3 ref={heading} tabIndex={-1}>{isProcessingNotice(answer.result.answer) ? "Still processing" : isStaleNotice(answer.result.answer) ? "The meeting changed" : "This meeting can’t be searched yet"}</h3>
            <p>{answer.result.answer}</p>
          </section>
        : <section aria-label="Answer" className="answer-card">
          <h3 ref={heading} tabIndex={-1}>Not found in this meeting</h3>
          <p>This meeting’s transcript and records do not contain enough to answer “{answer.asked}”. Other meetings were not searched. Try the Intelligence page to ask across all your meetings.</p>
        </section>
      : <section aria-label="Answer" className="answer-card">
          <h3 ref={heading} tabIndex={-1}>Answer</h3>
          <p style={{ whiteSpace: "pre-line" }}>{answer.result.answer}</p>
          <h4>Sources in this meeting</h4>
          <ul className="detail-list">
            {answer.result.citations.map((citation, index) => <li key={citation.record_id}>
              <span>{index + 1}. {sourceLabels[citation.source_type] ?? "Source"}</span>
              {citation.source_type === "transcript_chunk" && clock(citation.start_ms) && <> <small>at {clock(citation.start_ms)}</small></>}
              {" "}<Link to={`/meetings/${encodeURIComponent(meetingId)}?tab=${citation.source_type === "task" ? "Tasks" : citation.source_type === "decision" ? "Decisions" : citation.source_type === "insight" ? "Insights" : "Transcript"}`}>Open in this meeting</Link>
            </li>)}
          </ul>
          <p className="field-hint">Check the answer against its sources before relying on it.</p>
        </section>)}</div>
  </div>;
}
