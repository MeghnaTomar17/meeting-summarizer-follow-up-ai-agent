import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import DashboardPage from "./index";
import { analyticsApi } from "../../services/analyticsApi";
import { meetingApi } from "../../services/meetingApi";

vi.mock("../../services/analyticsApi", () => ({
  analyticsApi: { getOverview: vi.fn(), getUpcomingFollowups: vi.fn() },
}));
vi.mock("../../services/meetingApi", () => ({
  meetingApi: { list: vi.fn() },
}));

const overview = { total_meetings: 12, meetings_per_week: [], open_tasks: 4, completed_tasks: 7, overdue_tasks: 1, decisions: 9, followups: 0, followup_status_counts: {}, meeting_status_counts: {}, processing_job_status_counts: {} };
const emptyFollowups = { items: [], pagination: { page: 1, page_size: 5, total: 0, total_pages: 0 } };
const emptyMeetings = { items: [], pagination: { page: 1, page_size: 5, total: 0, total_pages: 0 } };
const recentMeeting = {
  id: "m1", title: "Quarterly planning", scheduled_at: "2026-11-01T10:00:00Z", status: "ready" as const,
  processing_status: "completed" as const, created_at: "2026-10-20T10:00:00Z", updated_at: "2026-11-01T10:10:00Z",
};

function renderDashboard() {
  return render(<MemoryRouter><DashboardPage /></MemoryRouter>);
}

describe("DashboardPage", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(analyticsApi.getOverview).mockResolvedValue(overview);
    vi.mocked(analyticsApi.getUpcomingFollowups).mockResolvedValue(emptyFollowups);
    vi.mocked(meetingApi.list).mockResolvedValue(emptyMeetings);
  });

  it("renders persisted overview, recent meetings, and linked follow-ups", async () => {
    vi.mocked(analyticsApi.getUpcomingFollowups).mockResolvedValue({
      items: [{ id: "f1", meeting_id: "m1", subject: "Send notes", scheduled_at: "2026-11-05T10:00:00Z", status: "scheduled" }],
      pagination: { page: 1, page_size: 5, total: 1, total_pages: 1 },
    });
    vi.mocked(meetingApi.list).mockResolvedValue({ ...emptyMeetings, items: [recentMeeting] });
    renderDashboard();
    expect(await screen.findByRole("link", { name: /Quarterly planning/ })).toHaveAttribute("href", "/meetings/m1");
    expect(screen.getByRole("link", { name: "Send notes" })).toHaveAttribute("href", "/meetings/m1");
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
    expect(screen.getByRole("time")).toHaveAttribute("datetime", "2026-11-05T10:00:00Z");
    expect(meetingApi.list).toHaveBeenCalledWith(1, 5);
  });

  it("shows an accessible loading state while requests are pending", () => {
    vi.mocked(analyticsApi.getOverview).mockReturnValue(new Promise(() => undefined));
    vi.mocked(analyticsApi.getUpcomingFollowups).mockReturnValue(new Promise(() => undefined));
    vi.mocked(meetingApi.list).mockReturnValue(new Promise(() => undefined));
    renderDashboard();
    expect(screen.getByRole("status")).toHaveTextContent("Loading dashboard");
    expect(screen.getByRole("region")).toHaveAttribute("aria-busy", "true");
  });

  it("shows a retry action when requests fail", async () => {
    vi.mocked(analyticsApi.getOverview).mockRejectedValueOnce(new Error("offline")).mockResolvedValue(overview);
    renderDashboard();
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn’t load totals");
    expect(screen.getByText("No follow-ups are scheduled yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(analyticsApi.getOverview).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole("heading", { name: "Open tasks" })).toBeInTheDocument();
  });

  it("supports honest empty states for meetings and follow-ups", async () => {
    renderDashboard();
    expect(await screen.findByText("Your meeting space starts here")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add transcript" })).toHaveAttribute("href", "/upload");
    expect(screen.getByText("No follow-ups are scheduled yet.")).toBeInTheDocument();
  });
});
