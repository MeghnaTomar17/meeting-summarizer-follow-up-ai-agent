import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { analyticsApi, type AnalyticsOverview, type AnalyticsTrends, type RecurringBlockersResponse, type SpeakerParticipationResponse, type TaskCompletionTrends } from "../../services/analyticsApi";
import { ApiError } from "../../utils/apiClient";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";

type AnalyticsData = { overview: AnalyticsOverview; trends: AnalyticsTrends; taskCompletion: TaskCompletionTrends; blockers: RecurringBlockersResponse; speakers: SpeakerParticipationResponse };
type Point = { label: string; value: number; date?: string };
function errorMessage(error: unknown) { return error instanceof ApiError ? error.message : "Unable to load analytics. Try again."; }
function BarChart({ title, description, points, emptyMessage }: { title: string; description: string; points: Point[]; emptyMessage: string }) {
  const id = `analytics-${title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "")}`;
  const max = Math.max(0, ...points.map((point) => point.value));
  return <Panel id={id} title={title} className="analytics-panel"><p className="analytics-description">{description}</p>
    {points.length === 0 || max === 0 ? <p className="analytics-empty">{emptyMessage}</p> : <div className="analytics-bars" role="img" aria-label={`${title}. ${points.map((point) => `${point.label}: ${point.value}`).join(", ")}`}>
      {points.map((point) => <div className="analytics-bar-row" key={`${point.label}-${point.date ?? ""}`}><span className="analytics-bar-label" title={point.date}>{point.label}</span><span className="analytics-bar-track"><span className="analytics-bar-fill" style={{ width: `${point.value / max * 100}%` }} /></span><span className="analytics-bar-value">{point.value.toLocaleString()}</span></div>)}
    </div>}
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
  if (loading && !data) return <section className="analytics-page" aria-busy="true"><p role="status">Loading analytics…</p></section>;
  if (error && !data) return <section className="analytics-page"><PageHeader eyebrow="Workspace" title="Analytics" titleId="analytics-title" description="A clear view of your persisted meeting activity." /><StatePanel kind="error" title="Analytics could not load" description={error} action={<Button variant="primary" onClick={() => setRefresh((value) => value + 1)}>Retry</Button>} /></section>;
  if (!data) return null;
  const topics = new Map<string, number>(); data.trends.topic_trends.forEach((week) => week.topics.forEach(({ topic, count }) => topics.set(topic, (topics.get(topic) ?? 0) + count)));
  const topicPoints = [...topics].map(([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
  return <section className="analytics-page" aria-labelledby="analytics-title">
    <PageHeader eyebrow="Workspace intelligence" title="Analytics" titleId="analytics-title" description="Activity, decisions and follow-through across your meetings." action={<Button variant="quiet" onClick={() => setRefresh((value) => value + 1)} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</Button>} />
    {error && <StatePanel kind="error" title="Refresh failed" description={error} action={<Button variant="primary" onClick={() => setRefresh((value) => value + 1)}>Retry</Button>} />}{loading && <p role="status" className="analytics-refresh-status">Refreshing analytics…</p>}
    <div className="analytics-metrics" aria-label="Current totals"><Metric label="Meetings" value={data.overview.total_meetings} /><Metric label="Open tasks" value={data.overview.open_tasks} /><Metric label="Completed tasks" value={data.overview.completed_tasks} /><Metric label="Overdue tasks" value={data.overview.overdue_tasks} /><Metric label="Decisions" value={data.overview.decisions} /><Metric label="Follow-ups" value={data.overview.followups} /></div>
    <div className="analytics-grid">
      <BarChart title="Meeting frequency" description="Meetings by scheduled date, grouped into UTC calendar weeks." points={data.overview.meetings_per_week.map(({ week_start, count }) => ({ label: week_start, date: week_start, value: count }))} emptyMessage="No meeting activity in the returned weekly window." />
      <BarChart title="Decisions over time" description="Persisted decisions by creation date, grouped into UTC calendar weeks." points={data.trends.decision_trends.map(({ week_start, count }) => ({ label: week_start, date: week_start, value: count }))} emptyMessage="No decisions in the returned weekly window." />
      <BarChart title="Task completion over time"
        description="Weekly completions in UTC. Reopening keeps earlier completions. Completing again adds a new event."
        points={(data.taskCompletion.weeks ?? []).map(({ week_start, count }) => ({ label: week_start, date: week_start, value: count }))}
        emptyMessage={data.taskCompletion.available ? "No completions recorded in the last 12 weeks. Older tasks have no inferred completion date." : data.taskCompletion.reason ?? "Completion history is unavailable."} />
      <BarChart title="Current task status" description="A current snapshot. Open includes open and in-progress tasks; it is not a historical trend." points={[{ label: "Open", value: data.overview.open_tasks }, { label: "Completed", value: data.overview.completed_tasks }]} emptyMessage="No open or completed tasks are currently recorded." />
      <BarChart title="Recurring topics" description="Exact normalized topic strings summed across the returned weekly summaries; topics are not semantically clustered." points={topicPoints} emptyMessage="No persisted summary topics in the returned weekly window." />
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

function Metric({ label, value }: { label: string; value: number }) { return <div className="analytics-metric"><span>{label}</span><strong>{value.toLocaleString()}</strong></div>; }
