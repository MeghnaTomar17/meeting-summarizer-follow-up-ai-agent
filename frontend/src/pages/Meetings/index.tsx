import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ApiError } from "../../utils/apiClient";
import { meetingApi, type MeetingListItem, type MeetingListResponse, type ProcessingStatus } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { Icon } from "../../components/ui/Icon";
import { PageHeader } from "../../components/ui/PageHeader";
import { StatePanel } from "../../components/ui/StatePanel";
import { StatusBadge } from "../../components/ui/StatusBadge";

const PAGE_SIZE = 20;
const processingStatuses: { value: ProcessingStatus; label: string }[] = [
  { value: "queued", label: "Queued" },
  { value: "running", label: "Running" },
  { value: "completed", label: "Completed" },
  { value: "partial", label: "Partial" },
  { value: "failed", label: "Failed" },
];

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Unable to load meetings. Try again.";
}

function meetingDate(value: string | null): string {
  if (!value) return "Date not set";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" }).format(date);
}

function restoredLibraryState(value: unknown): { page: number; query: string; processingFilter: ProcessingStatus | "all" } {
  if (!value || typeof value !== "object") return { page: 1, query: "", processingFilter: "all" };
  const state = value as { page?: unknown; query?: unknown; processingFilter?: unknown };
  const page = state.page;
  const query = state.query;
  const filter = state.processingFilter;
  return {
    page: typeof page === "number" && Number.isInteger(page) && page > 0 ? page : 1,
    query: typeof query === "string" ? query : "",
    processingFilter: filter === "all" || processingStatuses.some((status) => status.value === filter)
      ? filter as ProcessingStatus | "all"
      : "all",
  };
}

export default function MeetingsPage() {
  const location = useLocation();
  const [restoredState] = useState(() => restoredLibraryState(location.state));
  const [page, setPage] = useState(restoredState.page);
  const [result, setResult] = useState<MeetingListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [query, setQuery] = useState(restoredState.query);
  const [processingFilter, setProcessingFilter] = useState<ProcessingStatus | "all">(restoredState.processingFilter);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    void meetingApi.list(page, PAGE_SIZE).then((response) => {
      if (active) setResult(response);
    }).catch((reason: unknown) => {
      if (active) setError(errorMessage(reason));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [page, attempt]);

  const normalizedQuery = query.trim().toLocaleLowerCase();
  const meetings = (result?.items ?? []).filter((meeting) => {
    const matchesQuery = !normalizedQuery || meeting.title.toLocaleLowerCase().includes(normalizedQuery);
    const matchesStatus = processingFilter === "all" || meeting.processing_status === processingFilter;
    return matchesQuery && matchesStatus;
  });
  const pageCount = Math.max(1, result?.pagination.total_pages ?? 1);

  return (
    <section className="meetings-page" aria-labelledby="meetings-title" aria-busy={loading}>
      <PageHeader
        eyebrow="Workspace · Meeting library"
        title="Meetings"
        titleId="meetings-title"
        description="A searchable record of your conversations and the work they set in motion."
        action={<div className="actions"><Button variant="quiet" icon={<Icon name="refresh" />} onClick={() => setAttempt((value) => value + 1)} type="button" disabled={loading}>Refresh</Button>{loading ? <span className="meeting-action-skeleton" aria-hidden="true" /> : result && result.pagination.total > 0 && <Link className="button button-primary" to="/upload"><Icon name="plus" /> Add transcript</Link>}</div>}
      />

      <div className={`meeting-library-tools${loading ? " is-loading" : ""}`}>
        <label className="meeting-search-field">
          <span className="sr-only">Search meeting titles on this page</span>
          <Icon name="search" />
          <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder={loading ? "Loading meeting search…" : "Search meeting titles on this page"} disabled={loading} />
        </label>
        <label className="meeting-filter-field">
          <span>Processing</span>
          <select value={processingFilter} onChange={(event) => setProcessingFilter(event.target.value as ProcessingStatus | "all")} disabled={loading}>
            <option value="all">All statuses</option>
            {processingStatuses.map((status) => <option key={status.value} value={status.value}>{status.label}</option>)}
          </select>
        </label>
      </div>
      {result && <p className="meeting-library-count" aria-live="polite"><strong>{result.pagination.total.toLocaleString()}</strong> {result.pagination.total === 1 ? "meeting" : "meetings"} in your library <span>· Filters apply to this page of results{(query || processingFilter !== "all") && ` · ${meetings.length} matching on this page`}</span></p>}

      {loading && <div className="meeting-library-loading" role="status" aria-busy="true">
        <span className="sr-only">Loading meetings…</span>
        <div className="meeting-library-count-skeleton" aria-hidden="true"><span className="meeting-skeleton-block" /><span className="meeting-skeleton-block" /></div>
        <ul className="meeting-library-list meeting-library-skeleton" aria-hidden="true">
          {[0, 1, 2].map((row) => <li className="meeting-library-card meeting-library-skeleton-row" key={row}>
            <div className="meeting-library-main"><span className="meeting-skeleton-monogram meeting-skeleton-block" /><div className="meeting-library-copy meeting-skeleton-copy"><span className="meeting-skeleton-title meeting-skeleton-block" /><span className="meeting-skeleton-date meeting-skeleton-block" /></div></div>
            <div className="meeting-library-status"><span className="meeting-skeleton-status meeting-skeleton-block" /></div>
            <span className="meeting-skeleton-open meeting-skeleton-block" />
          </li>)}
        </ul>
      </div>}
      {!loading && error && <StatePanel kind="error" title="Your meetings couldn’t load" description={error} action={<Button variant="primary" icon={<Icon name="refresh" />} onClick={() => setAttempt((value) => value + 1)} type="button">Try again</Button>} />}
      {!loading && !error && result && result.pagination.total === 0 && <StatePanel kind="empty" title="Your library is ready" description="Add a transcript to create your first meeting record." action={<Link className="button button-primary" to="/upload"><Icon name="plus" /><span>Add transcript</span></Link>} />}
      {!loading && !error && result && result.pagination.total > 0 && meetings.length === 0 && <StatePanel kind="empty" title="No meetings match these filters" description="Try another title or processing status. Filters only search the current page." action={<Button variant="quiet" onClick={() => { setQuery(""); setProcessingFilter("all"); }} type="button">Clear filters</Button>} />}

      {!loading && !error && meetings.length > 0 && <ul className="meeting-library-list" aria-label="Meetings on this page">
        {meetings.map((meeting: MeetingListItem) => (
          <li className="meeting-library-card" key={meeting.id}>
            <div className="meeting-library-main">
              <span className="meeting-monogram" aria-hidden="true">{meeting.title.trim().charAt(0).toUpperCase() || "M"}</span>
              <div className="meeting-library-copy">
                <h2><Link to={`/meetings/${encodeURIComponent(meeting.id)}`} state={{ fromMeetingLibrary: { page, query, processingFilter } }}>{meeting.title}</Link></h2>
                <p><time dateTime={meeting.scheduled_at ?? meeting.created_at}>{meetingDate(meeting.scheduled_at ?? meeting.created_at)}</time>{!meeting.scheduled_at && <span>Added</span>}</p>
              </div>
            </div>
            <div className="meeting-library-status" aria-label="Meeting and processing status">
              {meeting.processing_status !== "partial" && <span className="administrative" title="Meeting record state">{meeting.status}</span>}
              {meeting.processing_status ? <StatusBadge status={meeting.processing_status} label={meeting.processing_status === "partial" ? "Needs attention" : `AI ${meeting.processing_status.replaceAll("_", " ")}`} /> : <span className="status-unavailable">No AI job</span>}
            </div>
            <Link className="meeting-open-link" to={`/meetings/${encodeURIComponent(meeting.id)}`} state={{ fromMeetingLibrary: { page, query, processingFilter } }} aria-label={`Open ${meeting.title}`}><span>Open</span><Icon name="arrow" size={17} /></Link>
          </li>
        ))}
      </ul>}

      {!error && result && result.pagination.total > 0 && <nav className="pagination-controls" aria-label="Meeting list pagination">
        <span className="muted">Page {page} of {pageCount} <span aria-hidden="true">·</span> {result.pagination.total.toLocaleString()} total</span>
        <div><Button variant="quiet" disabled={page <= 1} onClick={() => setPage((current) => current - 1)} type="button">Previous</Button><Button variant="quiet" disabled={page >= pageCount} onClick={() => setPage((current) => current + 1)} type="button">Next</Button></div>
      </nav>}
    </section>
  );
}
