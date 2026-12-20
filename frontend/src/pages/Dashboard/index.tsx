import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { analyticsApi, type AnalyticsOverview, type AttentionFollowup, type OverviewCategory } from "../../services/analyticsApi";
import { meetingApi, type MeetingListItem } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { Icon } from "../../components/ui/Icon";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { OverviewPreviewDrawer } from "./OverviewPreviewDrawer";

type DashboardData = {
  overview?: AnalyticsOverview;
  followups?: AttentionFollowup[];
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
  const [drawer, setDrawer] = useState<OverviewCategory | null>(null);
  const [followupPage, setFollowupPage] = useState(1);
  const [followupLoading, setFollowupLoading] = useState(false);
  const requestVersion = useRef(0);
  const followupRequestVersion = useRef(0);

  const load = useCallback(async () => {
    const version = ++requestVersion.current;
    followupRequestVersion.current += 1;
    setFollowupPage(1);
    setFollowupLoading(false);
    setLoading(true);
    setError(null);
    try {
      const [overview, followups, meetings] = await Promise.allSettled([
        analyticsApi.getOverview(),
        analyticsApi.getAttentionFollowups(1, 5),
        meetingApi.list(1, 5),
      ]);
      if (version !== requestVersion.current) return;
      const failed = [
        overview.status === "rejected" && "totals",
        meetings.status === "rejected" && "recent meetings",
        followups.status === "rejected" && "follow-ups requiring attention",
      ].filter(Boolean);
      if (failed.length) setError(`Couldn’t load ${failed.join(", ")}.`);
      setData({
        overview: overview.status === "fulfilled" ? overview.value : undefined,
        meetings: meetings.status === "fulfilled" ? meetings.value.items : undefined,
        followups: followups.status === "fulfilled" ? followups.value.items : undefined,
        followupTotal: followups.status === "fulfilled" ? followups.value.pagination.total : 0,
      });
    } finally {
      if (version === requestVersion.current) setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); return () => { requestVersion.current += 1; followupRequestVersion.current += 1; }; }, [load, attempt]);

  const loadMoreFollowups = useCallback(async () => {
    const version = followupRequestVersion.current;
    const nextPage = followupPage + 1;
    setFollowupLoading(true);
    try {
      const next = await analyticsApi.getAttentionFollowups(nextPage, 5);
      if (version !== followupRequestVersion.current) return;
      setData((current) => current ? { ...current, followups: [...(current.followups ?? []), ...next.items] } : current);
      setFollowupPage(nextPage);
    } catch {
      if (version === followupRequestVersion.current) setError("Couldn’t load more follow-ups requiring attention.");
    } finally {
      if (version === followupRequestVersion.current) setFollowupLoading(false);
    }
  }, [followupPage]);

  if (loading) return (
    <section className="dashboard" aria-busy="true" aria-labelledby="dashboard-title">
      <PageHeader eyebrow="Your workspace" title="Overview" titleId="dashboard-title" description="Recent meetings, commitments and follow-ups requiring attention." />
      <p className="sr-only" role="status">Loading dashboard…</p>
      <div className="dashboard-skeleton" aria-hidden="true"><span /><span /><span /><span /></div>
      <div className="dashboard-content-grid"><div className="dashboard-panel skeleton-panel" /><div className="dashboard-panel skeleton-panel" /></div>
    </section>
  );

  if (!data) return null;

  const cards: { label: string; value: number; tone: string; category: OverviewCategory; icon: "calendar" | "tasks" | "check" | "decision" }[] = data.overview ? [
    { label: "Meetings", value: data.overview.total_meetings, tone: "blue", category: "meetings", icon: "calendar" },
    { label: "Open tasks", value: data.overview.open_tasks, tone: "amber", category: "open_tasks", icon: "tasks" },
    { label: "Completed tasks", value: data.overview.completed_tasks, tone: "green", category: "completed_tasks", icon: "check" },
    { label: "Decisions", value: data.overview.decisions, tone: "violet", category: "decisions", icon: "decision" },
  ] : [];

  return (
    <section className="dashboard" aria-labelledby="dashboard-title">
      <PageHeader
        eyebrow="Your workspace"
        title="Overview"
        titleId="dashboard-title"
        description="Recent meetings, commitments and follow-ups requiring attention."
        action={<div className="actions"><Button variant="quiet" icon={<Icon name="refresh" />} onClick={() => setAttempt((value) => value + 1)} type="button" disabled={loading}>Refresh</Button>{!!data.meetings?.length && <Link className="button button-primary" to="/upload"><Icon name="plus" /> Add transcript</Link>}</div>}
      />

      {error && <div className="dashboard-message" role="alert">{error}
        <Button variant="quiet" onClick={() => setAttempt(value => value + 1)} type="button">Try again</Button>
      </div>}
      {data.overview && <div className="metric-grid" aria-label="Workspace overview">
        {cards.map((card) => <button className={`metric-card metric-${card.tone} metric-card-button`} key={card.label} type="button" aria-label={`Preview ${card.label}: ${card.value.toLocaleString()}`} onClick={() => setDrawer(card.category)}>
          <Icon name={card.icon} size={20} />
          <h2>{card.label}</h2>
          <p>{card.value.toLocaleString()}</p><Icon className="metric-affordance" name="arrow" size={16} />
        </button>)}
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
        {data.followups && <Panel id="attention-title" className="followups-panel" eyebrow="Owner review" title="Follow-ups requiring attention" action={<span className="count-badge" aria-label={`${data.followupTotal} follow-ups requiring attention`}>{data.followupTotal}</span>}>
          {data.followups.length === 0 ? <div className="compact-empty followups-caught-up"><strong>You're all caught up!</strong><p>No follow-ups currently require your attention.</p></div> : <ul className="followup-list">{data.followups.map((item) => <li key={item.id}>
            <span className="followup-marker" aria-hidden="true" />
            <span className="followup-content"><Link className="followup-subject" to={`/meetings/${encodeURIComponent(item.meeting_id)}?tab=Follow-up`}>{item.meeting_title}</Link><span>{item.subject}</span><small>{item.delivery_uncertain ? "Delivery status uncertain · review Gmail Sent before action" : item.status === "failed" ? "Delivery failed · review required" : item.recipients_confirmed ? "Approved draft · explicit sending required" : "Draft · owner review required"}</small></span>
          </li>)}</ul>}
          {data.followupTotal > data.followups.length && <><p className="panel-footnote">Showing {data.followups.length} of {data.followupTotal} follow-ups requiring attention.</p><Button variant="quiet" type="button" disabled={followupLoading} onClick={() => void loadMoreFollowups()}>{followupLoading ? "Loading…" : "Show more"}</Button></>}
        </Panel>}
        <nav className="quick" aria-label="Workspace shortcuts">
          <Link to="/search"><Icon name="search" /><span>Search transcripts<small>Locate a passage</small></span><Icon name="chevron" /></Link>
          <Link to="/intelligence"><Icon name="branch" /><span>Intelligence<small>Compare meeting evidence</small></span><Icon name="chevron" /></Link>
          <Link to="/analytics"><Icon name="chart" /><span>Analytics<small>Track completed work</small></span><Icon name="chevron" /></Link>
        </nav>
        </aside>
      </div>
      {drawer && <OverviewPreviewDrawer key={drawer} category={drawer} aggregateTotal={cards.find((card) => card.category === drawer)?.value ?? 0} onDismiss={() => setDrawer(null)} />}
    </section>
  );
}
