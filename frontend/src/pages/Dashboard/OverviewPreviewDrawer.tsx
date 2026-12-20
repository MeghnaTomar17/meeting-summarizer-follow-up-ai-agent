import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Dialog } from "../../components/ui/Dialog";
import { Button } from "../../components/ui/Button";
import { Icon } from "../../components/ui/Icon";
import { analyticsApi, type OverviewCategory, type OverviewRecord } from "../../services/analyticsApi";
import { ApiError } from "../../utils/apiClient";
import { formatDeadline } from "../../utils/meetingTime";

const PAGE_SIZE = 10;
const titles: Record<OverviewCategory, string> = { meetings: "Meetings", open_tasks: "Open tasks", completed_tasks: "Completed tasks", decisions: "Decisions" };
function date(value: string | null) {
  if (!value) return null;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(parsed);
}

export function OverviewPreviewDrawer({ category, aggregateTotal, onDismiss }: { category: OverviewCategory; aggregateTotal: number; onDismiss: () => void }) {
  const [items, setItems] = useState<OverviewRecord[]>([]);
  const [detailTotal, setDetailTotal] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    setLoading(true); setError(null);
    void analyticsApi.getOverviewRecords(category, page, PAGE_SIZE).then((result) => {
      if (!current) return;
      setItems((existing) => page === 1 ? result.items : [...existing, ...result.items]);
      setDetailTotal(result.pagination.total);
    }).catch((cause: unknown) => {
      if (!current) return;
      setError(cause instanceof ApiError
        ? cause.status === 0 ? "Gateway unreachable (NETWORK_ERROR)." : `HTTP ${cause.status} · ${cause.code}.`
        : "Request failed before records were returned.");
    }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [category, page, attempt]);
  const more = () => setPage((value) => value + 1);
  const total = detailTotal ?? aggregateTotal;
  const retry = () => setAttempt((value) => value + 1);
  const emptyButNonzero = !loading && !error && detailTotal !== null && detailTotal > 0 && items.length === 0;
  return <Dialog title={titles[category]} onDismiss={onDismiss} variant="overview-drawer">
    <div className="overview-drawer-body" aria-live="polite" aria-busy={loading}>
      <p className="drawer-summary">{total.toLocaleString()} {category === "open_tasks" ? "open tasks" : category === "completed_tasks" ? "currently completed tasks" : category}</p>
      {loading && items.length === 0 && <p role="status">Loading {titles[category].toLowerCase()}…</p>}
      {error && <div role="alert" className="drawer-error">Couldn’t load these records. <span>{error}</span> <Button variant="quiet" type="button" onClick={retry}>Try again</Button></div>}
      {emptyButNonzero && <div role="alert" className="drawer-error">The service reported records but returned none. <Button variant="quiet" type="button" onClick={retry}>Try again</Button></div>}
      {!loading && !error && detailTotal === 0 && items.length === 0 && <p className="drawer-empty">No {titles[category].toLowerCase()} found.</p>}
      <ul className="overview-record-list">{items.map((item) => <li key={item.id}>
        <article>
          <div className="overview-record-heading"><h3>{item.title}</h3><span className="record-status">{(category === "meetings" ? item.processing_status ?? item.status : item.status) ?? "Meeting"}</span></div>
          {category === "meetings" && <p>{date(item.scheduled_at) ?? "Occurrence time not recorded"}</p>}
          {item.indexing_status && <p>Transcript indexing · {item.indexing_status}</p>}
          {category === "open_tasks" && <>
            {item.description && <p>{item.description}</p>}
            {item.assignee_email && <p>Owner-confirmed assignee · {item.assignee_email}</p>}
            {item.assignee_participant_name ? <p>Assigned to · {item.assignee_participant_name}</p>
              : item.suggested_assignee_name && <p>Suggested assignee · {item.suggested_assignee_name}</p>}
            {item.due_at && <p>Due · {formatDeadline(item.due_at, item.meeting_timezone)}</p>}
          </>}
          {category === "completed_tasks" && <>{item.assignee_email && <p>Assignee · {item.assignee_email}</p>}{item.completed_at && <p>Completed · {date(item.completed_at)}</p>}</>}
          {category === "decisions" && <>{item.context && <p>{item.context}</p>}{item.participants.length > 0 && <p>Participants · {item.participants.join(", ")}</p>}{item.scheduled_at && <p>Meeting · {date(item.scheduled_at)}</p>}</>}
          <Link className="overview-record-source" to={`/meetings/${encodeURIComponent(item.meeting_id)}?tab=${category === "open_tasks" || category === "completed_tasks" ? "Tasks" : category === "decisions" ? "Decisions" : "Summary"}`} onClick={onDismiss}>
            {category === "meetings" ? "Open meeting workspace" : `Open ${item.meeting_title} · ${category === "decisions" ? "Decisions" : category.includes("tasks") ? "Tasks" : "Meeting"}`} <Icon name="arrow" size={15} />
          </Link>
        </article>
      </li>)}</ul>
      {!error && !emptyButNonzero && detailTotal !== null && items.length > 0 && items.length < total && <><p className="panel-footnote">Showing {items.length} of {total} records.</p><Button type="button" variant="quiet" disabled={loading} onClick={more}>{loading ? "Loading…" : "Show more records"}</Button></>}
    </div>
  </Dialog>;
}
