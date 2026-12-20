import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { analyticsApi, type AnalyticsOverview, type UpcomingFollowup } from "../../services/analyticsApi";
import { meetingApi, type MeetingListItem } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { Icon } from "../../components/ui/Icon";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";
import { StatusBadge } from "../../components/ui/StatusBadge";

type DashboardData = {
  overview?: AnalyticsOverview;
  followups?: UpcomingFollowup[];
  followupTotal: number;
  meetings?: MeetingListItem[];
};

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" }).format(date);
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
      const [overview, followups, meetings] = await Promise.allSettled([
        analyticsApi.getOverview(),
        analyticsApi.getUpcomingFollowups(),
        meetingApi.list(1, 5),
      ]);
      const failed = [
        overview.status === "rejected" && "totals",
        meetings.status === "rejected" && "recent meetings",
        followups.status === "rejected" && "upcoming follow-ups",
      ].filter(Boolean);
      if (failed.length) setError(`Couldn’t load ${failed.join(", ")}.`);
      setData({
        overview: overview.status === "fulfilled" ? overview.value : undefined,
        meetings: meetings.status === "fulfilled" ? meetings.value.items : undefined,
        followups: followups.status === "fulfilled" ? followups.value.items : undefined,
        followupTotal: followups.status === "fulfilled" ? followups.value.pagination.total : 0,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load, attempt]);

  if (loading) return (
    <section className="dashboard" aria-busy="true" aria-labelledby="dashboard-title">
      <PageHeader eyebrow="Your workspace" title="Overview" titleId="dashboard-title" description="Recent meetings, commitments and upcoming follow-ups." />
      <p className="sr-only" role="status">Loading dashboard…</p>
      <div className="dashboard-skeleton" aria-hidden="true"><span /><span /><span /><span /></div>
      <div className="dashboard-content-grid"><div className="dashboard-panel skeleton-panel" /><div className="dashboard-panel skeleton-panel" /></div>
    </section>
  );

  if (!data) return null;

  const cards = data.overview ? [
    { label: "Meetings", value: data.overview.total_meetings, tone: "blue" },
    { label: "Open tasks", value: data.overview.open_tasks, tone: "amber" },
    { label: "Completed tasks", value: data.overview.completed_tasks, tone: "green" },
    { label: "Decisions", value: data.overview.decisions, tone: "violet" },
  ] : [];

  return (
    <section className="dashboard" aria-labelledby="dashboard-title">
      <PageHeader
        eyebrow="Your workspace"
        title="Overview"
        titleId="dashboard-title"
        description="Recent meetings, commitments and upcoming follow-ups."
        action={<div className="actions"><Button variant="quiet" icon={<Icon name="refresh" />} onClick={() => setAttempt((value) => value + 1)} type="button" disabled={loading}>Refresh</Button>{!!data.meetings?.length && <Link className="button button-primary" to="/upload"><Icon name="plus" /> Add transcript</Link>}</div>}
      />

      {error && <div className="dashboard-message" role="alert">{error}
        <Button variant="quiet" onClick={() => setAttempt(value => value + 1)} type="button">Try again</Button>
      </div>}
      {data.overview && data.overview.total_meetings > 0 && <div className="metric-grid" aria-label="Workspace overview">
        {cards.map((card) => <article className={`metric-card metric-${card.tone}`} key={card.label}>
          <Icon name={card.tone === "blue" ? "calendar" : card.tone === "amber" ? "tasks" : card.tone === "green" ? "check" : "decision"} size={20} />
          <h2>{card.label}</h2>
          <p>{card.value.toLocaleString()}</p>
        </article>)}
      </div>}

      <div className="dashboard-content-grid">
        {data.meetings && <Panel id="recent-meetings-title" className="recent-panel" eyebrow="Meeting library" title="Recent meetings" action={<Link className="text-action" to="/meetings">All meetings <Icon name="arrow" size={16} /></Link>}>
          {data.meetings.length === 0 ? (
            <StatePanel kind="empty" className="dashboard-empty-state" title="Your meeting space starts here" description="Bring in a transcript to create your first meeting record." action={<Link className="button button-primary" to="/upload"><Icon name="plus" /><span>Add transcript</span></Link>} />
          ) : (
            <ul className="recent-meeting-list">{data.meetings.map((meeting) => <li key={meeting.id}>
              <Link className="meeting-link" to={`/meetings/${encodeURIComponent(meeting.id)}`}>
                <span className="meeting-monogram" aria-hidden="true">{meeting.title.trim().charAt(0).toUpperCase() || "M"}</span>
                <span className="meeting-copy"><strong>{meeting.title}</strong><span>{meeting.scheduled_at ? formatDate(meeting.scheduled_at) : `Added ${formatDate(meeting.created_at)}`}</span></span>
              </Link>
              <div className="meeting-state"><StatusBadge status={meeting.processing_status ?? meeting.status} label={meeting.processing_status === "partial" ? "Needs attention" : undefined} /><Icon name="arrow" size={16} /></div>
            </li>)}</ul>
          )}
        </Panel>}

        <aside className="attention">
        {data.meetings?.some(m => ["partial","failed"].includes(m.processing_status ?? "")) &&
          <section><h2>Needs attention</h2>{data.meetings.filter(m => ["partial","failed"].includes(m.processing_status ?? "")).map(m =>
            <Link key={m.id} to={`/meetings/${encodeURIComponent(m.id)}`}>{m.title} · Review processing <Icon name="chevron" size={14} /></Link>)}</section>}
        {data.followups && <Panel id="upcoming-title" className="followups-panel" eyebrow="Keep momentum" title="Upcoming follow-ups" action={<span className="count-badge" aria-label={`${data.followupTotal} scheduled follow-ups`}>{data.followupTotal}</span>}>
          {data.followups.length === 0 ? <div className="compact-empty"><span className="empty-state-mark" aria-hidden="true"><Icon name="calendar" size={20} /></span><p>No follow-ups are scheduled yet.</p></div> : <ul className="followup-list">{data.followups.map((item) => <li key={item.id}>
            <span className="followup-marker" aria-hidden="true" />
            <span className="followup-content"><Link className="followup-subject" to={`/meetings/${encodeURIComponent(item.meeting_id)}`}>{item.subject}</Link><time dateTime={item.scheduled_at}>{formatDate(item.scheduled_at)}</time></span>
          </li>)}</ul>}
          {data.followupTotal > data.followups.length && <p className="panel-footnote">Showing the next {data.followups.length} of {data.followupTotal} scheduled.</p>}
        </Panel>}
        <nav className="quick" aria-label="Workspace shortcuts">
          <Link to="/search"><Icon name="search" /><span>Search transcripts<small>Locate a passage</small></span><Icon name="chevron" /></Link>
          <Link to="/intelligence"><Icon name="branch" /><span>Intelligence<small>Compare meeting evidence</small></span><Icon name="chevron" /></Link>
          <Link to="/analytics"><Icon name="chart" /><span>Analytics<small>Track completed work</small></span><Icon name="chevron" /></Link>
        </nav>
        </aside>
      </div>
    </section>
  );
}
