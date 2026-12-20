import { Excerpt } from "../../components/ui/Excerpt";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { searchApi, type SemanticSearchResult } from "../../services/searchApi";
import { ApiError } from "../../utils/apiClient";
import { PageHeader } from "../../components/ui/PageHeader";
import { Icon } from "../../components/ui/Icon";
import { StatePanel } from "../../components/ui/StatePanel";
import { Button } from "../../components/ui/Button";

const MAX_QUERY_LENGTH = 2000;

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Unable to search meetings. Try again.";
}

function sourceTime(startMs: number | null, endMs: number | null): string | null {
  if (startMs === null && endMs === null) return null;
  const format = (value: number | null) => value === null ? null : `${Math.floor(value / 60000)}:${String(Math.floor((value % 60000) / 1000)).padStart(2, "0")}`;
  const start = format(startMs);
  const end = format(endMs);
  return start && end ? `${start}–${end}` : start || end;
}

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [results, setResults] = useState<SemanticSearchResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const requestSequence = useRef(0);

  useEffect(() => () => { requestSequence.current += 1; }, []);

  async function runSearch(value: string) {
    const requestId = ++requestSequence.current;
    const normalized = value.trim();
    if (!normalized) {
      setValidationError("Enter a search query.");
      setResults(null);
      setSubmittedQuery("");
      setError(null);
      setLoading(false);
      return;
    }
    if (normalized.length > MAX_QUERY_LENGTH) {
      setValidationError(`Search queries must be ${MAX_QUERY_LENGTH} characters or fewer.`);
      setResults(null);
      setSubmittedQuery("");
      setError(null);
      setLoading(false);
      return;
    }

    setValidationError(null);
    setError(null);
    setSubmittedQuery(normalized);
    setResults(null);
    setLoading(true);
    try {
      const response = await searchApi.search(normalized);
      if (requestId === requestSequence.current) setResults(response.results);
    } catch (reason) {
      if (requestId === requestSequence.current) setError(errorMessage(reason));
    } finally {
      if (requestId === requestSequence.current) setLoading(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void runSearch(query);
  }

  return (
    <section className="search-page" aria-labelledby="search-title">
      <PageHeader eyebrow="Find in your workspace" title="Search your meetings" titleId="search-title" description="Find a passage in your transcripts and open the original meeting." />
      <form className="search-form" onSubmit={submit} noValidate>
        <label className="sr-only" htmlFor="meeting-search-query">Search query</label>
        <div className="search-controls">
          <Icon name="search" />
          <input
            id="meeting-search-query"
            type="search"
            value={query}
            maxLength={MAX_QUERY_LENGTH}
            onChange={(event) => {
              requestSequence.current += 1;
              setQuery(event.target.value);
              setValidationError(null);
              setSubmittedQuery("");
              setResults(null);
              setError(null);
              setLoading(false);
            }}
            placeholder="What did we decide about hiring?"
            aria-describedby={validationError ? "search-validation-error" : "search-score-help"}
          />
          <Button variant="primary" type="submit" disabled={loading}>Search</Button>
        </div>
        {validationError
          ? <p id="search-validation-error" className="form-message form-error" role="alert">{validationError}</p>
          : <p id="search-score-help" className="field-hint">Looking for an answer across meetings? <Link to="/intelligence">Explore Intelligence</Link></p>}
      </form>

      {loading && <p className="search-message" role="status" aria-busy="true">Searching transcripts…</p>}
      {!loading && error && <StatePanel kind="error" title="Search could not be completed" description={error} action={<Button variant="primary" type="button" onClick={() => void runSearch(submittedQuery)}>Retry search</Button>} />}
      {!loading && results && results.length === 0 && <StatePanel kind="empty" title="No matching excerpts" description="Try different words or a broader question. Only current transcript sources are returned." />}
      {!loading && results && results.length > 0 && <>
        <p className="search-result-count" role="status">{results.length} {results.length === 1 ? "result" : "results"} for “{submittedQuery}”</p>
        <ol className="search-results">
          {results.map((result, index) => {
            const time = sourceTime(result.start_ms, result.end_ms);
            return <li className="search-result-card" key={result.chunk_id}>
              <div className="search-result-topline">
                <span>Transcript excerpt · Part {result.chunk_index + 1}</span>
                {result.language && <span>{languageName(result.language)}</span>}
              </div>
              <Excerpt text={result.text} />
              <div className="search-source">
                {Array.from(new Set(result.source_segments.map(segment => segment.speaker))).filter(Boolean).map(name =>
                  <span key={name}>Speaker {name}</span>)}
                {time && <span>Transcript time · {time}</span>}
                <Link to={`/meetings/${encodeURIComponent(result.meeting_id)}`} aria-label={`Open source meeting for result ${index + 1}`}>Open source meeting</Link>
              </div>
              <details className="source-identifiers"><summary>Source details</summary>
                <p title="Higher scores indicate closer matches">Similarity score: {result.score}</p>
                <p>Higher scores indicate closer matches. Scores are not percentages.</p>
                <code>Meeting {result.meeting_id} · Transcript {result.transcript_id} · chunk {result.chunk_id}</code>
                {result.source_segments.map(segment => <div key={segment.index}>Segment {segment.index+1} · {segment.speaker || "Unknown speaker"}</div>)}
              </details>
            </li>;
          })}
        </ol>
      </>}
    </section>
  );
}

function languageName(code: string) {
  try { return new Intl.DisplayNames(["en"], {type:"language"}).of(code) ?? code; }
  catch { return code; }
}
