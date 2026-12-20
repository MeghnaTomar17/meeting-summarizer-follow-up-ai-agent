import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import DashboardPage from "./index";
import { analyticsApi, type OverviewRecord } from "../../services/analyticsApi";
import { meetingApi } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";

vi.mock("../../services/analyticsApi", () => ({
  analyticsApi: { getOverview: vi.fn(), getAttentionFollowups: vi.fn(), getOverviewRecords: vi.fn() },
}));
vi.mock("../../services/meetingApi", () => ({
  meetingApi: { list: vi.fn() },
}));

const overview = { total_meetings: 12, meetings_per_week: [], open_tasks: 4, completed_tasks: 7, overdue_tasks: 1, decisions: 9, followups: 0, followup_status_counts: {}, meeting_status_counts: {}, processing_job_status_counts: {} };
const emptyFollowups = { items: [], pagination: { page: 1, page_size: 5, total: 0, total_pages: 0 } };
const emptyRecords: { items: OverviewRecord[]; pagination: { page: number; page_size: number; total: number; total_pages: number } } = { items: [], pagination: { page: 1, page_size: 10, total: 0, total_pages: 0 } };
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
    vi.mocked(analyticsApi.getAttentionFollowups).mockResolvedValue(emptyFollowups);
    vi.mocked(analyticsApi.getOverviewRecords).mockResolvedValue(emptyRecords);
    vi.mocked(meetingApi.list).mockResolvedValue(emptyMeetings);
  });

  it("renders persisted overview, recent meetings, and linked follow-ups", async () => {
    vi.mocked(analyticsApi.getAttentionFollowups).mockResolvedValue({
      items: [{ id: "f1", meeting_id: "m1", meeting_title: "Quarterly planning", subject: "Send notes", status: "draft", delivery_uncertain: false, recipients_confirmed: true }],
      pagination: { page: 1, page_size: 5, total: 1, total_pages: 1 },
    });
    vi.mocked(meetingApi.list).mockResolvedValue({ ...emptyMeetings, items: [recentMeeting] });
    renderDashboard();
    const planningLinks = await screen.findAllByRole("link", { name: /Quarterly planning/ });
    expect(planningLinks[0]).toHaveAttribute("href", "/meetings/m1");
    expect(planningLinks[1]).toHaveAttribute("href", "/meetings/m1?tab=Follow-up");
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("completed")).toBeInTheDocument();
    expect(screen.getByText("Approved draft · explicit sending required")).toBeInTheDocument();
    expect(meetingApi.list).toHaveBeenCalledWith(1, 5);
  });

  it("shows an accessible loading state while requests are pending", () => {
    vi.mocked(analyticsApi.getOverview).mockReturnValue(new Promise(() => undefined));
    vi.mocked(analyticsApi.getAttentionFollowups).mockReturnValue(new Promise(() => undefined));
    vi.mocked(meetingApi.list).mockReturnValue(new Promise(() => undefined));
    renderDashboard();
    expect(screen.getByRole("status")).toHaveTextContent("Loading dashboard");
    expect(screen.getByRole("region")).toHaveAttribute("aria-busy", "true");
  });

  it("shows a retry action when requests fail", async () => {
    vi.mocked(analyticsApi.getOverview).mockRejectedValueOnce(new Error("offline")).mockResolvedValue(overview);
    renderDashboard();
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn’t load totals");
    expect(screen.getByText("You're all caught up!")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(analyticsApi.getOverview).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole("heading", { name: "Open tasks" })).toBeInTheDocument();
  });

  it("supports honest empty states for meetings and follow-ups", async () => {
    renderDashboard();
    expect(await screen.findByText("Your meeting space starts here")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add transcript" })).toHaveAttribute("href", "/upload");
    expect(screen.getByText("You're all caught up!")).toBeInTheDocument();
  });

  it.each([
    ["Meetings", "meetings"], ["Open tasks", "open_tasks"], ["Completed tasks", "completed_tasks"], ["Decisions", "decisions"],
  ] as const)("opens the %s read-only record preview", async (label, category) => {
    vi.mocked(analyticsApi.getOverviewRecords).mockResolvedValue({
      items: [{ id: "r1", meeting_id: "m1", meeting_title: "Quarterly planning", title: "Review launch plan", description: "Detailed context", scheduled_at: "2026-11-01T10:00:00Z", processing_status: "completed", indexing_status: "completed", status: category.includes("tasks") ? "open" : null, assignee_id: null, assignee_email: null, suggested_assignee_name: "Nora", due_at: null, completed_at: null, context: "Evidence based", participants: [], created_at: null }],
      pagination: { page: 1, page_size: 10, total: 1, total_pages: 1 },
    });
    renderDashboard();
    const count = label === "Meetings" ? 12 : label === "Open tasks" ? 4 : label === "Completed tasks" ? 7 : 9;
    const trigger = await screen.findByRole("button", { name: `Preview ${label}: ${count}` });
    trigger.focus();
    fireEvent.click(trigger);
    expect(await screen.findByRole("dialog", { name: label })).toBeInTheDocument();
    expect(await screen.findByText("Review launch plan")).toBeInTheDocument();
    expect(analyticsApi.getOverviewRecords).toHaveBeenCalledWith(category, 1, 10);
    if (category === "open_tasks") expect(screen.getByText("Suggested assignee · Nora")).toBeInTheDocument();
    if (category === "decisions") expect(screen.getByRole("link", { name: /Decisions/ })).toHaveAttribute("href", "/meetings/m1?tab=Decisions");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: label })).not.toBeInTheDocument());
    expect(document.activeElement).toBe(trigger);
  });

  it("shows a safe HTTP status and error code when an Overview detail request fails", async () => {
    vi.mocked(analyticsApi.getOverviewRecords).mockRejectedValueOnce(new ApiError("Private server detail", 503, "SERVICE_UNAVAILABLE"));
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Open tasks: 4" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("HTTP 503 · SERVICE_UNAVAILABLE");
    expect(alert).not.toHaveTextContent("Private server detail");
    expect(screen.queryByRole("button", { name: "Show more records" })).not.toBeInTheDocument();
  });

  it("shows a true empty result and a separate error state in a drawer", async () => {
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Meetings: 12" }));
    expect(await screen.findByText("No meetings found.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    vi.mocked(analyticsApi.getOverviewRecords).mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("button", { name: "Preview Decisions: 9" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn’t load these records");
    expect(screen.getByText("9 decisions")).toBeInTheDocument();
    expect(screen.queryByText(/Showing 0 of 9 records/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more records" })).not.toBeInTheDocument();
    vi.mocked(analyticsApi.getOverviewRecords).mockResolvedValueOnce({ ...emptyRecords, items: [{ id: "d1", meeting_id: "m1", meeting_title: "Quarterly planning", title: "Approved timeline", description: null, scheduled_at: null, processing_status: null, indexing_status: null, status: null, assignee_id: null, assignee_email: null, suggested_assignee_name: null, due_at: null, completed_at: null, context: "Evidence recorded", participants: [], created_at: null }], pagination: { page: 1, page_size: 10, total: 1, total_pages: 1 } });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Approved timeline")).toBeInTheDocument();
  });

  it("does not claim a detail preview is empty when its total is nonzero but it returned no rows", async () => {
    vi.mocked(analyticsApi.getOverviewRecords).mockResolvedValueOnce({
      ...emptyRecords, pagination: { page: 1, page_size: 10, total: 2, total_pages: 1 },
    });
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Meetings: 12" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("reported records but returned none");
    expect(screen.getByText("2 meetings")).toBeInTheDocument();
    expect(screen.queryByText("No meetings found.")).not.toBeInTheDocument();
    expect(screen.queryByText("Showing 0 of 2 records.")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more records" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it.each([
    ["Open tasks", "open_tasks", 4, "4 open tasks"],
    ["Completed tasks", "completed_tasks", 7, "7 currently completed tasks"],
  ] as const)("keeps the Overview %s metric visible while its detail request fails", async (label, category, count, summary) => {
    vi.mocked(analyticsApi.getOverviewRecords).mockRejectedValueOnce(new Error("offline"));
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: `Preview ${label}: ${count}` }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn’t load these records");
    expect(screen.getByText(summary)).toBeInTheDocument();
    expect(screen.queryByText(`0 ${category === "open_tasks" ? "open tasks" : "currently completed tasks"}`)).not.toBeInTheDocument();
    expect(analyticsApi.getOverviewRecords).toHaveBeenCalledWith(category, 1, 10);
  });

  it("shows failed and uncertain follow-ups accurately and never renders a false empty state on failure", async () => {
    vi.mocked(analyticsApi.getAttentionFollowups).mockResolvedValueOnce({ items: [
      { id: "failed", meeting_id: "m1", meeting_title: "Cedar Launch", subject: "Launch recap", status: "failed", delivery_uncertain: false, recipients_confirmed: true },
      { id: "uncertain", meeting_id: "m2", meeting_title: "Cedar Pilot", subject: "Pilot notes", status: "draft", delivery_uncertain: true, recipients_confirmed: true },
    ], pagination: { page: 1, page_size: 5, total: 2, total_pages: 1 } });
    renderDashboard();
    expect(await screen.findByText("Delivery failed · review required")).toBeInTheDocument();
    expect(screen.getByText("Delivery status uncertain · review Gmail Sent before action")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cedar Pilot" })).toHaveAttribute("href", "/meetings/m2?tab=Follow-up");

    vi.mocked(analyticsApi.getAttentionFollowups).mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("follow-ups requiring attention");
    expect(screen.queryByText("You're all caught up!")).not.toBeInTheDocument();
  });

  it("loads more records without duplicating the first page", async () => {
    vi.mocked(analyticsApi.getOverviewRecords)
      .mockResolvedValueOnce({ items: [{ id: "r1", meeting_id: "m1", meeting_title: "One", title: "First", description: null, scheduled_at: null, processing_status: null, indexing_status: null, status: null, assignee_id: null, assignee_email: null, suggested_assignee_name: null, due_at: null, completed_at: null, context: null, participants: [], created_at: null }], pagination: { page: 1, page_size: 10, total: 2, total_pages: 1 } })
      .mockResolvedValueOnce({ items: [{ id: "r2", meeting_id: "m2", meeting_title: "Two", title: "Second", description: null, scheduled_at: null, processing_status: null, indexing_status: null, status: null, assignee_id: null, assignee_email: null, suggested_assignee_name: null, due_at: null, completed_at: null, context: null, participants: [], created_at: null }], pagination: { page: 2, page_size: 10, total: 2, total_pages: 1 } });
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Meetings: 12" }));
    fireEvent.click(await screen.findByRole("button", { name: "Show more records" }));
    expect(await screen.findByText("Second")).toBeInTheDocument();
    expect(analyticsApi.getOverviewRecords).toHaveBeenLastCalledWith("meetings", 2, 10);
  });

  it("dismisses the native modal drawer on Escape cancellation", async () => {
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Decisions: 9" }));
    const dialog = await screen.findByRole("dialog", { name: "Decisions" });
    fireEvent(dialog, new Event("cancel", { bubbles: true, cancelable: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Decisions" })).not.toBeInTheDocument());
  });

  it("ignores a stale preview response after switching drawers", async () => {
    let resolveMeetings!: (value: typeof emptyRecords) => void;
    vi.mocked(analyticsApi.getOverviewRecords).mockImplementation((category) => {
      if (category === "meetings") return new Promise((resolve) => { resolveMeetings = resolve; });
      return Promise.resolve({ ...emptyRecords, items: [{ id: "fresh", meeting_id: "m2", meeting_title: "Cedar Pilot", title: "Fresh task", description: null, scheduled_at: null, processing_status: null, indexing_status: null, status: "open", assignee_id: null, assignee_email: null, suggested_assignee_name: null, due_at: null, completed_at: null, context: null, participants: [], created_at: null }], pagination: { page: 1, page_size: 10, total: 1, total_pages: 1 } });
    });
    renderDashboard();
    fireEvent.click(await screen.findByRole("button", { name: "Preview Meetings: 12" }));
    fireEvent.click(await screen.findByRole("button", { name: "Close" }));
    fireEvent.click(screen.getByRole("button", { name: "Preview Open tasks: 4" }));
    expect(await screen.findByText("Fresh task")).toBeInTheDocument();
    resolveMeetings({ ...emptyRecords, items: [{ id: "stale", meeting_id: "m1", meeting_title: "Old", title: "Stale meeting", description: null, scheduled_at: null, processing_status: null, indexing_status: null, status: null, assignee_id: null, assignee_email: null, suggested_assignee_name: null, due_at: null, completed_at: null, context: null, participants: [], created_at: null }], pagination: { page: 1, page_size: 10, total: 1, total_pages: 1 } });
    await waitFor(() => expect(screen.queryByText("Stale meeting")).not.toBeInTheDocument());
    expect(screen.getByText("Fresh task")).toBeInTheDocument();
  });
});
