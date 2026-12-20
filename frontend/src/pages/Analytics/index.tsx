import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { analyticsApi, type AnalyticsOverview, type AnalyticsTrends, type RecurringBlockersResponse, type SpeakerParticipationResponse, type TaskCompletionTrends } from "../../services/analyticsApi";
import { ApiError } from "../../utils/apiClient";
import { Icon, type IconName } from "../../components/ui/Icon";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";

type AnalyticsData = { overview: AnalyticsOverview; trends: AnalyticsTrends; taskCompletion: TaskCompletionTrends; blockers: RecurringBlockersResponse; speakers: SpeakerParticipationResponse };
type Point = { label: string; value: number; date?: string };
function errorMessage(error: unknown) { return error instanceof ApiError ? error.message : "Unable to load analytics. Try again."; }
function Series({ points, line, max }: { points: Point[]; line: boolean; max: number }) {
  const [active, set] = useState<number | null>(null);
  const selected = active === null ? null : points[active];
  const ceiling = Math.max(4, Math.ceil(max / 4) * 4);
  const steps = 4;
  const stride = Math.max(1, Math.ceil(points.length / 4));
  const showLine = line && points.length >= 3 && points.filter(point => point.value).length > 1;
  return <div className="series" onMouseLeave={() => set(null)}>
    <div id="chart-tooltip" className="plot-caption" aria-live="polite">{selected
      ? <strong>{selected.date} · {selected.value.toLocaleString()} events</strong>
      : <span>{points[0].label} – {points[points.length - 1].label}</span>}</div>
    <div className="plot">
      <div className="scale" aria-hidden="true">{Array.from({length: steps+1}, (_,i) =>
        <span key={i}>{(ceiling-i*ceiling/steps).toLocaleString()}</span>)}</div>
      <div className="buckets">
        {Array.from({length: steps}, (_,i) => <i className="gridline" key={i} style={{top: `${i/steps*100}%`}} />)}
        {showLine && <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <polyline vectorEffect="non-scaling-stroke" fill="none" stroke="currentColor" strokeWidth={2.5}
            points={points.map((point,i) => `${(i+.5)*100/points.length},${100-point.value*100/ceiling}`).join(" ")} />
        </svg>}
        {points.map((point,i) => <button type="button" key={point.label} aria-describedby="chart-tooltip" aria-label={`Week starting ${point.label}, ${point.value}`}
          aria-pressed={active === i} onMouseEnter={() => set(i)} onFocus={() => set(i)} onClick={() => set(i)}
          onBlur={() => set(null)} onKeyDown={e => { if (e.key === "Escape") set(null); }}>
          {showLine ? <i className="datum" style={{bottom: `${point.value/ceiling*100}%`}} />
            : <i className="column-fill" style={{height: `${point.value/ceiling*100}%`}} />}
          {i % stride === 0 && <span>{point.date?.slice(5).replace("-", "/")}</span>}
        </button>)}
      </div>
    </div>
    <small>Week starting (UTC) · MM/DD</small>
  </div>;
}

function Chart({ title, description, points, emptyMessage, kind }: {
  title: string; description: string; points: Point[]; emptyMessage: string;
  kind: "completions" | "activity" | "decisions" | "status" | "topics";
}) {
  const id = `analytics-${title.toLowerCase().replaceAll(" ", "-")}`;
  const max = Math.max(0, ...points.map(point => point.value));
  const tied = points.every(point => point.value === max);
  return <Panel id={id} title={title} className={`analytics-panel ${kind}`}>
    <p className="analytics-description">{description}</p>
    {!max ? <p className="analytics-empty">{emptyMessage}</p> : <>
      <span className="sr-only" role="img" aria-label={`${title}. ${points.map(point => `${point.label}: ${point.value}`).join(", ")}`} />
      {kind === "status" ? <dl className="snapshot">{points.map(item =>
        <div key={item.label}><dt>{item.label}</dt><dd>{item.value.toLocaleString()}</dd></div>)}</dl>
        : kind === "topics" ? <ul className="ranking">{points.map(item =>
          <li key={item.label}><span>{item.label}</span><strong>{item.value.toLocaleString()}</strong>
            {!tied && <i style={{width: `${item.value*100/max}%`}} />}</li>)}</ul>
          : <Series points={points} line={kind === "decisions"} max={max} />}
    </>}
    {points.length > 0 && <details className="chart-data"><summary>View exact counts</summary>
      <table><caption>{title}</caption><thead><tr><th>{points[0].date ? "Week starting (UTC)" : "Category"}</th><th>Count</th></tr></thead>
        <tbody>{points.map(point => <tr key={point.label}><th scope="row">{point.label}</th><td>{point.value}</td></tr>)}</tbody>
      </table>
    </details>}
  </Panel>;
}

export default function AnalyticsPage() {
  const [data, setData] = useState<AnalyticsData | null>(null); const [loading, setLoading] = useState(true); const [error, setError] = useState<string | null>(null); const [refresh, setRefresh] = useState(0); const sequence = useRef(0);
  const load = useCallback(async () => {
    const id = ++sequence.current; setLoading(true); setError(null);
    try {
      const [overview, trends, taskCompletion, blockers, speakers] = await Promise.all([analyticsApi.getOverview(), analyticsApi.getTrends(), analyticsApi.getTaskCompletionTrends(), analyticsApi.getRecurringBlockers(), analyticsApi.getSpeakerParticipation()]);
      if (sequence.current === id) setData({ overview, trends, taskCompletion, blockers, speakers });
    } catch (reason) { if (sequence.current === id) setError(errorMessage(reason)); }
    finally { if (sequence.current === id) setLoading(false); }
  }, []);
  useEffect(() => { void load(); return () => { sequence.current += 1; }; }, [load, refresh]);
  if (loading && !data) return <section className="analytics-page" aria-busy="true"><h1>Analytics</h1><p role="status">Loading analytics…</p>
    <div className="dashboard-skeleton" aria-hidden="true"><span /><span /><span /><span /></div>
    <div className="skeleton-panel" /></section>;
  if (error && !data) return <section className="analytics-page"><PageHeader eyebrow="Workspace" title="Analytics" titleId="analytics-title" description="A clear view of your persisted meeting activity." /><StatePanel kind="error" title="Analytics could not load" description={error} action={<Button variant="primary" onClick={() => setRefresh((value) => value + 1)}>Retry</Button>} /></section>;
  if (!data) return null;
  const topics = new Map<string, number>(); data.trends.topic_trends.forEach((week) => week.topics.forEach(({ topic, count }) => topics.set(topic, (topics.get(topic) ?? 0) + count)));
  const topicPoints = [...topics].map(([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
  return <section className="analytics-page" aria-labelledby="analytics-title">
    <PageHeader eyebrow="Workspace intelligence" title="Analytics" titleId="analytics-title" description="Activity, decisions and follow-through across your meetings." action={<Button variant="quiet" onClick={() => setRefresh((value) => value + 1)} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</Button>} />
    {error && <StatePanel kind="error" title="Refresh failed" description={error} action={<Button variant="primary" onClick={() => setRefresh((value) => value + 1)}>Retry</Button>} />}{loading && <p role="status" className="analytics-refresh-status">Refreshing analytics…</p>}
    <div className="analytics-metrics" aria-label="Current totals">
      <section><h2>Activity</h2>
        <Metric icon="calendar" label="Meetings" value={data.overview.total_meetings} />
        <Metric icon="decision" label="Decisions" value={data.overview.decisions} />
        <Metric icon="mail" label="Follow-ups" value={data.overview.followups} />
      </section>
      <section><h2>Commitments</h2>
        <Metric icon="tasks" label="Open tasks" value={data.overview.open_tasks} />
        <Metric icon="check" label="Completed tasks" value={data.overview.completed_tasks} />
        <Metric icon="clock" label="Overdue tasks" value={data.overview.overdue_tasks} />
      </section>
    </div>
    <div className="analytics-grid">
      <Chart kind="completions" title="Task completion over time"
        description="Weekly completions in UTC. Last 12 weeks, counted by event. Reopening keeps earlier completions. Completing again adds a new event."
        points={(data.taskCompletion.weeks ?? []).map(({ week_start, count }) => ({ label: week_start, date: week_start, value: count }))}
        emptyMessage={data.taskCompletion.available ? "No completions recorded in the last 12 weeks. Older tasks have no inferred completion date." : data.taskCompletion.reason ?? "Completion history is unavailable."} />
      <Chart kind="status" title="Current task status" description="Open includes tasks in progress. Counts reflect current status." points={[{ label: "Open", value: data.overview.open_tasks }, { label: "Completed", value: data.overview.completed_tasks }]} emptyMessage="No open or completed tasks are currently recorded." />
    </div>
    <div className="analytics-secondary">
      <Chart kind="activity" title="Meeting frequency" description="Meetings by scheduled date, grouped into UTC calendar weeks." points={data.overview.meetings_per_week.map(({ week_start, count }) => ({ label: week_start, date: week_start, value: count }))} emptyMessage="No meeting activity in the returned weekly window." />
      <Chart kind="decisions" title="Decisions over time" description="Decisions by creation date, grouped into UTC calendar weeks." points={data.trends.decision_trends.map(({ week_start, count }) => ({ label: week_start, date: week_start, value: count }))} emptyMessage="No decisions in the returned weekly window." />
      <Chart kind="topics" title="Recurring topics" description="Counts group matching topic labels across weekly summaries." points={topicPoints} emptyMessage="No persisted summary topics in the returned weekly window." />
      <Panel id="analytics-blockers" eyebrow="Persisted insight evidence" title="Recurring blockers" className="analytics-panel">
        {data.blockers.recurring_blockers.length ? <ul className="analytics-evidence-list">{data.blockers.recurring_blockers.map((blocker) => <li key={blocker.group_id}><strong>{blocker.description}</strong><p>{blocker.meeting_count} meetings · {blocker.evidence_count} evidence records{blocker.evidence_truncated ? " · evidence list truncated" : ""}</p><ul>{blocker.evidence.slice(0, 3).map((item) => <li key={item.insight_id}><Link to={`/meetings/${encodeURIComponent(item.meeting_id)}`}>{item.title}</Link></li>)}</ul></li>)}</ul> : <p className="analytics-empty">No recurring blocker groups were returned.</p>}
      </Panel>
      <Panel id="analytics-speakers" eyebrow="Transcript-derived counts" title="Speaker participation" className="analytics-panel">
        <p className="analytics-description">Attributed transcript segment counts, per meeting. Speaker labels are not matched across meetings.</p>
        {data.speakers.meetings.length ? <div className="speaker-meeting-list">{data.speakers.meetings.map((meeting) => <div className="speaker-meeting" key={meeting.transcript_id}><h3><Link to={`/meetings/${encodeURIComponent(meeting.meeting_id)}`}>Open meeting</Link></h3><p>{meeting.segment_count} segments · {meeting.unknown_speaker_segment_count} without a speaker label</p>{meeting.speakers.length ? <ul>{meeting.speakers.map((speaker) => <li key={speaker.speaker}><span>{speaker.speaker}</span><span>{speaker.segment_count} segments</span></li>)}</ul> : <p className="analytics-empty">No speaker labels in this transcript.</p>}{meeting.speakers_truncated && <small>Speaker list is truncated.</small>}</div>)}</div> : <p className="analytics-empty">No transcript participation data was returned.</p>}
        {data.speakers.truncated && <p className="analytics-unavailable">Showing a bounded set of meetings ({data.speakers.total_transcripts} transcripts total).</p>}
      </Panel>
    </div>
  </section>;
}

function Metric({ label, value, icon }: { label: string; value: number; icon: IconName }) {
  return <div className="analytics-metric"><span><Icon name={icon} size={16} /> {label}</span><strong>{value.toLocaleString()}</strong></div>;
}
