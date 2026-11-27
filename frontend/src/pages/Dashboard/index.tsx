import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../utils/apiClient";
import { analyticsApi, type AnalyticsOverview, type UpcomingFollowup } from "../../services/analyticsApi";
import { meetingApi, type MeetingListItem } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { Icon } from "../../components/ui/Icon";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";
import { StatusBadge } from "../../components/ui/StatusBadge";

type DashboardData = {
  overview: AnalyticsOverview;
  followups: UpcomingFollowup[];
  followupTotal: number;
  meetings: MeetingListItem[];
};

function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : "Unable to load dashboard data. Try again.";
}

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export default function DashboardPage() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [overview, followups, meetings] = await Promise.all([
        analyticsApi.getOverview(),
        analyticsApi.getUpcomingFollowups(),
        meetingApi.list(1, 5),
      ]);
      setData({ overview, followups: followups.items, followupTotal: followups.pagination.total, meetings: meetings.items });
    } catch (reason) {
      setError(messageFor(reason));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load, attempt]);

  if (loading) return (
    <section className="dashboard" aria-busy="true" aria-labelledby="dashboard-title">
      <PageHeader eyebrow="Your workspace" title="Your meetings, in focus" titleId="dashboard-title" description="A clear view of the conversations and commitments that matter." />
      <p className="sr-only" role="status">Loading dashboard…</p>
      <div className="dashboard-skeleton" aria-hidden="true"><span /><span /><span /><span /></div>
      <div className="dashboard-content-grid"><div className="dashboard-panel skeleton-panel" /><div className="dashboard-panel skeleton-panel" /></div>
    </section>
  );

  if (error) return (
    <section className="dashboard" aria-labelledby="dashboard-title">
        <PageHeader eyebrow="Your workspace" title="Your meetings, in focus" titleId="dashboard-title" description="A clear view of the conversations and commitments that matter." />
      <StatePanel kind="error" title="We couldn’t reach your workspace" description={error} action={<Button variant="primary" icon={<Icon name="refresh" />} onClick={() => setAttempt((value) => value + 1)} type="button">Try again</Button>} />
    </section>
  );
  if (!data) return null;

  const cards = [
    { label: "Meetings", value: data.overview.total_meetings, tone: "blue" },
    { label: "Open tasks", value: data.overview.open_tasks, tone: "amber" },
    { label: "Completed tasks", value: data.overview.completed_tasks, tone: "green" },
    { label: "Decisions", value: data.overview.decisions, tone: "violet" },
  ] as const;

  return (
    <section className="dashboard" aria-labelledby="dashboard-title">
      <PageHeader
        eyebrow="Your workspace"
        title="Your meetings, in focus"
        titleId="dashboard-title"
        description="A clear view of the conversations and commitments that matter."
        action={<Button variant="quiet" icon={<Icon name="refresh" />} onClick={() => setAttempt((value) => value + 1)} type="button" disabled={loading}>Refresh</Button>}
      />

      <div className="metric-grid" aria-label="Workspace overview">
        {cards.map((card) => <article className={`metric-card metric-${card.tone}`} key={card.label}>
          <span className="metric-dot" aria-hidden="true" />
          <h2>{card.label}</h2>
          <p>{card.value.toLocaleString()}</p>
        </article>)}
        <article className="metric-card metric-cobalt">
          <span className="metric-dot" aria-hidden="true" />
          <h2>Upcoming follow-ups</h2>
          <p>{data.followupTotal.toLocaleString()}</p>
        </article>
      </div>

      <div className="dashboard-content-grid">
        <Panel id="recent-meetings-title" className="recent-panel" eyebrow="Meeting library" title="Recent meetings" action={<Link className="text-action" to="/meetings">All meetings <Icon name="arrow" size={16} /></Link>}>
          {data.meetings.length === 0 ? (
            <StatePanel kind="empty" className="dashboard-empty-state" title="Your meeting space starts here" description="Bring in a transcript to create your first meeting record." action={<Link className="button button-primary" to="/upload"><Icon name="plus" /><span>Add transcript</span></Link>} />
          ) : (
            <ul className="recent-meeting-list">{data.meetings.map((meeting) => <li key={meeting.id}>
              <Link className="meeting-link" to={`/meetings/${encodeURIComponent(meeting.id)}`}>
                <span className="meeting-monogram" aria-hidden="true">{meeting.title.trim().charAt(0).toUpperCase() || "M"}</span>
                <span className="meeting-copy"><strong>{meeting.title}</strong><span>{meeting.scheduled_at ? formatDate(meeting.scheduled_at) : `Added ${formatDate(meeting.created_at)}`}</span></span>
              </Link>
              <div className="meeting-state"><StatusBadge status={meeting.processing_status ?? meeting.status} /><Icon name="arrow" size={16} /></div>
            </li>)}</ul>
          )}
        </Panel>

        <Panel id="upcoming-title" className="followups-panel" eyebrow="Keep momentum" title="Up next" action={<span className="count-badge" aria-label={`${data.followupTotal} scheduled follow-ups`}>{data.followupTotal}</span>}>
          {data.followups.length === 0 ? <div className="compact-empty"><span className="empty-state-mark" aria-hidden="true"><Icon name="calendar" size={20} /></span><p>No follow-ups are scheduled yet.</p></div> : <ul className="followup-list">{data.followups.map((item) => <li key={item.id}>
            <span className="followup-marker" aria-hidden="true" />
            <span className="followup-content"><Link className="followup-subject" to={`/meetings/${encodeURIComponent(item.meeting_id)}`}>{item.subject}</Link><time dateTime={item.scheduled_at}>{formatDate(item.scheduled_at)}</time></span>
          </li>)}</ul>}
          {data.followupTotal > data.followups.length && <p className="panel-footnote">Showing the next {data.followups.length} of {data.followupTotal} scheduled.</p>}
        </Panel>
      </div>
      <p className="dashboard-data-note">Overview reflects saved meeting records and follow-up schedules.</p>
    </section>
  );
}
