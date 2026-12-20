import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import AnalyticsPage from "./index";
import { analyticsApi } from "../../services/analyticsApi";

vi.mock("../../services/analyticsApi", () => ({
  analyticsApi: {
    getOverview: vi.fn(),
    getTrends: vi.fn(),
    getTaskCompletionTrends: vi.fn(),
    getRecurringBlockers: vi.fn(),
    getSpeakerParticipation: vi.fn(),
  },
}));

const overview = {
  total_meetings: 4,
  meetings_per_week: [
    { week_start: "2026-10-05", count: 2 },
    { week_start: "2026-10-12", count: 0 },
    { week_start: "2026-10-19", count: 1 },
  ],
  open_tasks: 3,
  completed_tasks: 5,
  overdue_tasks: 1,
  decisions: 6,
  followups: 0,
  followup_status_counts: {},
  meeting_status_counts: {},
  processing_job_status_counts: {},
};
const trends = {
  decision_trends: [
    { week_start: "2026-10-05", count: 1 },
    { week_start: "2026-10-12", count: 3 },
    { week_start: "2026-10-19", count: 0 },
  ],
  meeting_frequency: overview.meetings_per_week,
  topic_trends: [
    { week_start: "2026-10-05", topics: [{ topic: "Hiring", count: 2 }, { topic: "Budget", count: 1 }] },
    { week_start: "2026-10-12", topics: [{ topic: "Hiring", count: 1 }] },
    { week_start: "2026-10-19", topics: [] },
  ],
};
const taskCompletion = { available: false as const, reason: "No completion timestamp or status-transition history is recorded." };
const blockers = { recurring_blockers: [{ group_id: "a".repeat(64), description: "Approval delays", meeting_count: 2, evidence_count: 2, evidence_truncated: false, evidence: [{ meeting_id: "meeting-1", insight_id: "insight-1", title: "Planning", description: "Approval waiting", insight_created_at: "2026-10-11T00:00:00Z" }] }] };
const speakers = { total_transcripts: 1, truncated: false, meetings: [{ meeting_id: "meeting-1", transcript_id: "transcript-1", segment_count: 8, unknown_speaker_segment_count: 1, speakers: [{ speaker: "Sam", segment_count: 4 }, { speaker: "Riya", segment_count: 3 }], speakers_truncated: false }] };

function resolveAnalytics() {
  vi.mocked(analyticsApi.getOverview).mockResolvedValue(overview);
  vi.mocked(analyticsApi.getTrends).mockResolvedValue(trends);
  vi.mocked(analyticsApi.getTaskCompletionTrends).mockResolvedValue(taskCompletion);
  vi.mocked(analyticsApi.getRecurringBlockers).mockResolvedValue(blockers);
  vi.mocked(analyticsApi.getSpeakerParticipation).mockResolvedValue(speakers);
}

describe("AnalyticsPage", () => {
  beforeEach(() => vi.resetAllMocks());

  it("distinguishes completion events from current totals", async () => {
    resolveAnalytics();
    vi.mocked(analyticsApi.getTaskCompletionTrends).mockResolvedValue({ available: true, weeks: [{week_start:"2026-12-14",count:2}] });
    render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);
    expect(await screen.findByRole("img", { name: "Task completion over time. 2026-12-14: 2" })).toBeInTheDocument();
  });

  it("exposes a zero bucket and keyboard feedback for exact UTC counts", async () => {
    resolveAnalytics();
    vi.mocked(analyticsApi.getTaskCompletionTrends).mockResolvedValue({available:true,weeks:[
      {week_start:"2026-12-07",count:0}, {week_start:"2026-12-14",count:42},
    ]});
    render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);
    const datum = await screen.findByRole("button", {name:"Week starting 2026-12-14, 42"});
    expect(screen.getByRole("button",{name:"Week starting 2026-12-07, 0"})).toBeInTheDocument();
    fireEvent.focus(datum);
    expect(screen.getByText("2026-12-14 · 42 events")).toBeInTheDocument();
    fireEvent.keyDown(datum, {key:"Escape"});
    expect(screen.queryByText("2026-12-14 · 42")).toBeNull();
  });

  it("maps weekly meetings, decisions, current task counts, unavailable history, and exact topic totals", async () => {
    resolveAnalytics();
    render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);

    expect(await screen.findByRole("img", { name: /Meeting frequency\. 2026-10-05: 2, 2026-10-12: 0, 2026-10-19: 1/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Decisions over time\. 2026-10-05: 1, 2026-10-12: 3, 2026-10-19: 0/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Current task status\. Open: 3, Completed: 5/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Task completion over time" })).toBeInTheDocument();

    expect(screen.getByText(/No completion timestamp or status-transition history/)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Recurring topics\. Hiring: 3, Budget: 1/ })).toBeInTheDocument();
    expect(screen.getByText(/Counts group matching topic labels/)).toBeInTheDocument();
    expect(screen.getByText("Approval delays")).toBeInTheDocument();
    expect(screen.getByText("Sam")).toBeInTheDocument();
    expect(screen.getByText("8 segments · 1 without a speaker label")).toBeInTheDocument();
    expect(analyticsApi.getOverview).toHaveBeenCalledTimes(1);
    expect(analyticsApi.getTrends).toHaveBeenCalledTimes(1);
    expect(analyticsApi.getTaskCompletionTrends).toHaveBeenCalledTimes(1);
    expect(analyticsApi.getRecurringBlockers).toHaveBeenCalledTimes(1);
    expect(analyticsApi.getSpeakerParticipation).toHaveBeenCalledTimes(1);
  });

  it("shows loading, then a readable empty-data state", async () => {
    vi.mocked(analyticsApi.getOverview).mockReturnValue(new Promise(() => undefined));
    vi.mocked(analyticsApi.getTrends).mockReturnValue(new Promise(() => undefined));
    vi.mocked(analyticsApi.getTaskCompletionTrends).mockReturnValue(new Promise(() => undefined));
    vi.mocked(analyticsApi.getRecurringBlockers).mockReturnValue(new Promise(() => undefined));
    vi.mocked(analyticsApi.getSpeakerParticipation).mockReturnValue(new Promise(() => undefined));
    const view = render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading analytics");
    view.unmount();

    vi.mocked(analyticsApi.getOverview).mockResolvedValue({ ...overview, meetings_per_week: [], open_tasks: 0, completed_tasks: 0 });
    vi.mocked(analyticsApi.getTrends).mockResolvedValue({
      decision_trends: [], meeting_frequency: [], topic_trends: [],
    });
    vi.mocked(analyticsApi.getTaskCompletionTrends).mockResolvedValue(taskCompletion);
    vi.mocked(analyticsApi.getRecurringBlockers).mockResolvedValue({ recurring_blockers: [] });
    vi.mocked(analyticsApi.getSpeakerParticipation).mockResolvedValue({ total_transcripts: 0, truncated: false, meetings: [] });
    render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);
    expect(await screen.findByText("No meeting activity in the returned weekly window.")).toBeInTheDocument();
    expect(screen.getByText("No open or completed tasks are currently recorded.")).toBeInTheDocument();
    expect(screen.getByText("No decisions in the returned weekly window.")).toBeInTheDocument();
    expect(screen.getByText("No persisted summary topics in the returned weekly window.")).toBeInTheDocument();
  });

  it("shows an API error and retries", async () => {
    vi.mocked(analyticsApi.getOverview).mockRejectedValueOnce(new Error("offline")).mockResolvedValue(overview);
    vi.mocked(analyticsApi.getTrends).mockResolvedValue(trends);
    vi.mocked(analyticsApi.getTaskCompletionTrends).mockResolvedValue(taskCompletion);
    vi.mocked(analyticsApi.getRecurringBlockers).mockResolvedValue(blockers);
    vi.mocked(analyticsApi.getSpeakerParticipation).mockResolvedValue(speakers);
    render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: "Meeting frequency" })).toBeInTheDocument();
    expect(analyticsApi.getOverview).toHaveBeenCalledTimes(2);
  });

  it("refreshes all analytics endpoints", async () => {
    resolveAnalytics();
    render(<MemoryRouter><AnalyticsPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Refresh" }));
    expect(analyticsApi.getOverview).toHaveBeenCalledTimes(2);
    expect(analyticsApi.getTrends).toHaveBeenCalledTimes(2);
    expect(analyticsApi.getTaskCompletionTrends).toHaveBeenCalledTimes(2);
    expect(analyticsApi.getRecurringBlockers).toHaveBeenCalledTimes(2);
    expect(analyticsApi.getSpeakerParticipation).toHaveBeenCalledTimes(2);
  });
});
