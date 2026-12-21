import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import MeetingDetailsPage from "./index";
import { meetingApi } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";
import MeetingsPage from "../Meetings";

vi.mock("../../services/authApi", () => ({ authApi: { connection: async () => ({ connected: true }) } }));
vi.mock("../../services/meetingApi", () => ({
  meetingApi: {
    recover: vi.fn(), send: vi.fn(), list: vi.fn(), getById: vi.fn(), getTranscript: vi.fn(), getSummary: vi.fn(), listTasks: vi.fn(), setTaskStatus: vi.fn(),
    listDecisions: vi.fn(), listInsights: vi.fn(), listFollowups: vi.fn(), getProcessingStatus: vi.fn(), listParticipants: vi.fn(), updateTask: vi.fn(),
  },
}));

const meeting = { id: "meeting-1", title: "Planning", description: null, scheduled_at: null, participants: [], status: "ready" as const, created_at: "2026-10-20T10:00:00Z", updated_at: "2026-10-20T10:00:00Z" };
const page = { items: [], pagination: { page: 1, page_size: 20, total: 0, total_pages: 0 } };
function renderPage(path = "/meetings/meeting-1") { return render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/meetings/:meetingId" element={<MeetingDetailsPage />} /></Routes></MemoryRouter>); }

describe("MeetingDetailsPage", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(meetingApi.getById).mockResolvedValue(meeting);
    vi.mocked(meetingApi.getTranscript).mockResolvedValue({ id: "t1", meeting_id: "meeting-1", segments: [{ index: 0, speaker: "Sam", text: "Launch is next week.", start_ms: 1000, end_ms: 2000 }], language: "en", created_at: "2026-10-20T10:00:00Z", updated_at: "2026-10-20T10:00:00Z" });
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue({ meeting_id: "meeting-1", status: null, updated_at: null, completed_at: null, indexing_status: null, indexing_updated_at: null, indexing_completed_at: null });
    vi.mocked(meetingApi.getSummary).mockRejectedValue(new ApiError("not found", 404));
    vi.mocked(meetingApi.listTasks).mockResolvedValue(page);
    vi.mocked(meetingApi.listDecisions).mockResolvedValue(page);
    vi.mocked(meetingApi.listInsights).mockResolvedValue(page);
    vi.mocked(meetingApi.listFollowups).mockResolvedValue(page);
    vi.mocked(meetingApi.listParticipants).mockResolvedValue({ items: [] });
  });

  it("persists completion and reopening through the meeting-scoped API", async () => {
    const task = { id:"t", meeting_id:meeting.id, title:"Share brief", status:"open" as const, description:null,
      assignee_id:null, due_at:null, created_at:meeting.created_at, updated_at:meeting.updated_at };
    vi.mocked(meetingApi.listTasks).mockResolvedValue({ ...page, items:[task] });
    vi.mocked(meetingApi.setTaskStatus).mockResolvedValueOnce({ ...task, status:"done" }).mockResolvedValueOnce(task);
    renderPage();
    fireEvent.click(await screen.findByRole("tab", {name:"Tasks"}));
    fireEvent.click(await screen.findByRole("button", {name:"Mark done"}));
    fireEvent.click(await screen.findByRole("button", {name:"Reopen"}));
    expect(await screen.findByRole("button", {name:"Mark done"})).toBeEnabled();
    expect(vi.mocked(meetingApi.setTaskStatus).mock.calls).toEqual([[meeting.id,"t","done"],[meeting.id,"t","open"]]);
  });

  it("opens on the AI summary, renders meeting metadata, and navigates between sections", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { name: "Planning" })).toBeInTheDocument();
    expect(await screen.findByText("No summary available.")).toBeInTheDocument();
    expect(screen.getByText("AI processing")).toBeInTheDocument();
    expect(screen.getByText("Transcript indexing")).toBeInTheDocument();
    expect(screen.getByText("Participants", { selector: "dt" }).parentElement).toHaveTextContent("None listed");
    expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Summary" })).toHaveAttribute("aria-controls", "meeting-tabpanel");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "meeting-tab-summary");
    fireEvent.click(screen.getByRole("tab", { name: "Transcript" }));
    expect(await screen.findByText("Launch is next week.")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    expect(await screen.findByText("No tasks available.")).toBeInTheDocument();
    expect(meetingApi.listTasks).toHaveBeenCalledWith("meeting-1");
  });

  it("supports arrow and Home/End keyboard behavior for the section tabs", async () => {
    renderPage();
    const summaryTab = await screen.findByRole("tab", { name: "Summary" });
    fireEvent.keyDown(summaryTab, { key: "ArrowRight" });
    const tasksTab = screen.getByRole("tab", { name: "Tasks" });
    expect(tasksTab).toHaveFocus();
    expect(tasksTab).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(tasksTab, { key: "End" });
    const followupTab = screen.getByRole("tab", { name: "Follow-up" });
    expect(followupTab).toHaveFocus();
    expect(followupTab).toHaveAttribute("aria-selected", "true");
    fireEvent.keyDown(followupTab, { key: "Home" });
    expect(summaryTab).toHaveFocus();
    expect(summaryTab).toHaveAttribute("aria-selected", "true");
  });

  it("returns to the meeting-library page the user came from", async () => {
    vi.mocked(meetingApi.list).mockResolvedValue({ items: [{
      id: "m2", title: "Planning follow-up", scheduled_at: null, status: "ready", processing_status: "running",
      created_at: "2026-10-20T10:00:00Z", updated_at: "2026-10-20T10:00:00Z",
    }], pagination: { page: 2, page_size: 20, total: 21, total_pages: 2 } });
    render(<MemoryRouter initialEntries={[{ pathname: "/meetings/meeting-1", state: { fromMeetingLibrary: { page: 2, query: "planning", processingFilter: "running" } } }]}>
      <Routes>
        <Route path="/meetings/:meetingId" element={<MeetingDetailsPage />} />
        <Route path="/meetings" element={<MeetingsPage />} />
      </Routes>
    </MemoryRouter>);
    expect(await screen.findByRole("heading", { name: "Planning" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Meeting library" }));
    expect(await screen.findByText("Planning follow-up")).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "Search meeting titles on this page" })).toHaveValue("planning");
    expect(screen.getByLabelText("Processing")).toHaveValue("running");
    expect(meetingApi.list).toHaveBeenCalledWith(2, 20);
  });

  it("preserves transcript segment text while improving speaker and timestamp hierarchy", async () => {
    const exactText = "First line, unchanged.\n  Continuation & punctuation!";
    vi.mocked(meetingApi.getTranscript).mockResolvedValue({
      id: "t1", meeting_id: "meeting-1", segments: [{ index: 0, speaker: "Sam", text: exactText, start_ms: 3_661_000, end_ms: 3_665_000 }],
      language: "en", created_at: "2026-10-20T10:00:00Z", updated_at: "2026-10-20T10:00:00Z",
    });
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Transcript" }));
    const transcriptText = await screen.findByText((_, element) => element?.classList.contains("transcript-text") ?? false);
    expect(transcriptText.textContent).toBe(exactText);
    expect(screen.getByText("Sam")).toBeInTheDocument();
    expect(screen.getByText("1:01:01–1:01:05")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Transcript segments" })).toBeInTheDocument();
  });

  it("shows a graceful empty state for a missing optional summary", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Summary" }));
    expect(await screen.findByText("No summary available.")).toBeInTheDocument();
  });

  it("offers only the server-selected recovery job", async () => {
    const partial = {meeting_id: meeting.id, status:"partial" as const, recovery_job_id:"source", failed_operations:["follow_ups"],
      updated_at:null, completed_at:null, indexing_status:null, indexing_updated_at:null, indexing_completed_at:null};
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValueOnce(partial);
    vi.mocked(meetingApi.recover).mockResolvedValue({...partial,status:"queued",recovery_job_id:null});
    renderPage();
    fireEvent.click(await screen.findByText("Retry failed operations"));
    expect(meetingApi.recover).toHaveBeenCalledWith(meeting.id, "source");
    await screen.findByText("No job");
  });

  it("requires explicit approval and blocks a second attempt when delivery is uncertain", async () => {
    vi.mocked(meetingApi.listFollowups).mockResolvedValue({...page,items:[{
      id:"draft",meeting_id:meeting.id,subject:"Review",body_html:"<p>Notes</p>",recipients:[],
      suggested_recipients:[{name:"Alex",email:"alex@example.com"}],status:"draft",scheduled_at:null,sent_at:null,created_at:meeting.created_at,
    }]});
    vi.mocked(meetingApi.send).mockRejectedValue(new Error("timeout"));
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name:"Follow-up" }));
    fireEvent.click(await screen.findByText("Review for Gmail"));
    expect(screen.getByLabelText("Recipient emails (comma-separated)")).toHaveValue("");
    fireEvent.change(screen.getByLabelText("Recipient emails (comma-separated)"), {target:{value:"test@example.com"}});
    const send = await screen.findByText("Send via Gmail");
    expect(send).toBeDisabled();
    expect(meetingApi.send).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.change(screen.getByLabelText("Subject"), {target:{value:"New subject"}});
    expect(send).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    await screen.findByText(/Gmail connected/);
    fireEvent.click(send);
    const modal = screen.getByRole("dialog");
    expect(modal).toHaveTextContent("test@example.com");
    expect(modal).toHaveTextContent("New subject");
    fireEvent.click(screen.getByText("Cancel send"));
    expect(meetingApi.send).not.toHaveBeenCalled();
    fireEvent.click(send);
    fireEvent.click(screen.getByText("Send email"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Delivery unconfirmed");
    expect(meetingApi.send).toHaveBeenCalledOnce();
    expect(screen.queryByText("Send via Gmail")).not.toBeInTheDocument();
  });

  it("shows follow-up draft text safely and requires recipient confirmation", async () => {
    vi.mocked(meetingApi.listFollowups).mockResolvedValue({
      items: [{
        id: "followup-1", meeting_id: "meeting-1", subject: "Launch follow-up",
        body_html: "<p>Hello <strong>team</strong> &amp; partners.</p><script>doNotRun()</script><img src=x onerror=alert(1)>",
        recipients: ["suggested@example.test"], status: "draft", scheduled_at: null,
        sent_at: null, created_at: "2026-10-20T10:00:00Z",
      }],
      pagination: { page: 1, page_size: 20, total: 1, total_pages: 1 },
    });

    const { container } = renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Follow-up" }));

    expect(await screen.findByText("Launch follow-up")).toBeInTheDocument();
    expect(screen.getByRole("note", { name: "Draft message" })).toHaveTextContent("Hello team & partners.");
    expect(screen.getByText("Unconfirmed recipients — review before any use:")).toBeInTheDocument();
    expect(screen.getByText("suggested@example.test")).toBeInTheDocument();
    expect(screen.getByText("None suggested")).toBeInTheDocument();
    expect(container.querySelector("script, img")).toBeNull();
    expect(screen.getByRole("note", { name: "Draft message" })).not.toHaveTextContent("doNotRun");
    expect(screen.getByText("Draft message")).toBeInTheDocument();
  });

  it("separates model-suggested recipients from owner-confirmed recipients", async () => {
    vi.mocked(meetingApi.listFollowups).mockResolvedValue({
      items: [
        {
          id: "followup-ai", meeting_id: "meeting-1", subject: "AI draft", body_html: "<p>Hi</p>",
          recipients: [], suggested_recipients: [{ name: "Ravi", email: "ravi@example.com" }, { name: "Partner team", email: null }],
          recipients_confirmed_at: null, status: "draft", scheduled_at: null, sent_at: null, created_at: "2026-10-20T10:00:00Z",
        },
        {
          id: "followup-confirmed", meeting_id: "meeting-1", subject: "Confirmed draft", body_html: "<p>Hi</p>",
          recipients: ["asha@example.com"], suggested_recipients: [], recipients_confirmed_at: "2026-10-21T10:00:00Z",
          status: "draft", scheduled_at: null, sent_at: null, created_at: "2026-10-20T10:00:00Z",
        },
      ],
      pagination: { page: 1, page_size: 20, total: 2, total_pages: 1 },
    });
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Follow-up" }));
    expect(await screen.findByText("AI draft")).toBeInTheDocument();
    expect(screen.getByText("Ravi <ravi@example.com>, Partner team")).toBeInTheDocument();
    expect(screen.getByText("Confirmed recipients:")).toBeInTheDocument();
    expect(screen.getByText("asha@example.com")).toBeInTheDocument();
    expect(screen.queryByText("Unconfirmed recipients — review before any use:")).toBeNull();
  });

  it("labels an AI assignee name as an unverified suggestion, not a linked user", async () => {
    vi.mocked(meetingApi.listTasks).mockResolvedValue({
      items: [
        { id: "task-1", meeting_id: "meeting-1", title: "Send plan", description: null, assignee_id: null,
          suggested_assignee_name: "Ravi", due_at: null, status: "open", created_at: "2026-10-20T10:00:00Z", updated_at: "2026-10-20T10:00:00Z" },
        { id: "task-2", meeting_id: "meeting-1", title: "Book room", description: null, assignee_id: "user-2",
          suggested_assignee_name: "Asha", due_at: null, status: "open", created_at: "2026-10-20T10:00:00Z", updated_at: "2026-10-20T10:00:00Z" },
      ],
      pagination: { page: 1, page_size: 20, total: 2, total_pages: 1 },
    });
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    expect(await screen.findByText("Suggested assignee (unverified): Ravi")).toBeInTheDocument();
    expect(screen.getByText("Confirmed member linked")).toBeInTheDocument();
    expect(screen.queryByText("Suggested assignee (unverified): Asha")).toBeNull();
  });

  it("shows date-only deadlines as the meeting-zone date and timed deadlines with their time", async () => {
    vi.mocked(meetingApi.getById).mockResolvedValue({ ...meeting, timezone_name: "Asia/Kolkata" });
    vi.mocked(meetingApi.listTasks).mockResolvedValue({
      items: [
        { id: "d", meeting_id: "meeting-1", title: "Cost dashboard", description: null, assignee_id: null,
          due_at: "2026-12-27T18:29:59.999999Z", status: "open", created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z" },
        { id: "t", meeting_id: "meeting-1", title: "Fix webhooks", description: null, assignee_id: null,
          due_at: "2026-12-22T11:30:00Z", status: "open", created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z" },
      ],
      pagination: { page: 1, page_size: 20, total: 2, total_pages: 1 },
    });
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    const dateOnly = (await screen.findByText("Cost dashboard")).closest("li") as HTMLElement;
    expect(dateOnly).toHaveTextContent(/27.*2026|2026.*27/);
    expect(dateOnly).not.toHaveTextContent(/11:59|23:59|PM/);
    const timed = screen.getByText("Fix webhooks").closest("li") as HTMLElement;
    expect(timed).toHaveTextContent(/5:00\s?PM/i);
  });

  it("loads the owner-managed Participants tab and keeps the add form when none exist", async () => {
    vi.mocked(meetingApi.listParticipants).mockResolvedValueOnce({ items: [] }).mockResolvedValue({ items: [
      { id: "p1", meeting_id: "meeting-1", display_name: "Priya", original_name: "Priya", email: null, source: "meeting_form",
        identity_state: "unconfirmed", confirmed_at: null, name_corrected_at: null, aliases: [], version: 1,
        created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z" }] });
    renderPage("/meetings/meeting-1?tab=Participants");
    expect(await screen.findByRole("form", { name: "Add participant" })).toBeInTheDocument();
    expect(screen.getByText("No participants listed yet.")).toBeInTheDocument();
    expect(screen.queryByText("No participants available.")).toBeNull();
    expect(meetingApi.listParticipants).toHaveBeenCalledWith("meeting-1");
  });

  it("shows who a task is assigned to, edits it in place and keeps the AI suggestion out of the way", async () => {
    const base = { meeting_id: "meeting-1", description: null, assignee_id: null, due_at: null, status: "open" as const,
      created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z", version: 1, owner_edited_fields: [] as string[] };
    const assigned = { ...base, id: "a", title: "Cost dashboard", suggested_assignee_name: "Ananya", assignee_participant_id: "p2", assignee_participant_name: "Dev", version: 2, owner_edited_fields: ["assignee", "title"] };
    const none = { ...base, id: "b", title: "Help center update", suggested_assignee_name: null, assignee_participant_id: null, assignee_participant_name: null };
    vi.mocked(meetingApi.listTasks).mockResolvedValue({ items: [assigned, none], pagination: { page: 1, page_size: 20, total: 2, total_pages: 1 } });
    vi.mocked(meetingApi.listParticipants).mockResolvedValue({ items: [] });
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...none, title: "Help center refresh", version: 2, owner_edited_fields: ["title"] });
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    const first = (await screen.findByText("Cost dashboard")).closest("li") as HTMLElement;
    expect(first).toHaveTextContent("Assigned to Dev (set by you)");
    expect(first).toHaveTextContent("Edited by you");
    expect(first).not.toHaveTextContent("Suggested assignee (unverified)");
    const second = screen.getByText("Help center update").closest("li") as HTMLElement;
    expect(second).toHaveTextContent("Unassigned");
    fireEvent.click(screen.getByRole("button", { name: "Edit task Help center update" }));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Help center refresh" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Task saved.")).toBeInTheDocument();
    expect(meetingApi.updateTask).toHaveBeenCalledWith("meeting-1", "b", { expected_version: 1, title: "Help center refresh" });
    const refreshed = screen.getByText("Help center refresh").closest("li") as HTMLElement;
    expect(refreshed).toHaveTextContent("Edited by you");
  });

  describe("summary requests follow the durable processing status (IMP-06)", () => {
    const status = (overrides: Record<string, unknown>) => ({ meeting_id: "meeting-1", status: null, updated_at: null, completed_at: null,
      indexing_status: null, indexing_updated_at: null, indexing_completed_at: null, ...overrides });

    it("does not request a summary that cannot exist yet, and says it is being generated", async () => {
      vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue(status({ status: "running", operation_statuses: { summary: "running" } }) as never);
      renderPage();
      expect(await screen.findByText(/The summary is being generated/)).toBeInTheDocument();
      expect(meetingApi.getSummary).not.toHaveBeenCalled();
      expect(screen.queryByText("No summary available.")).toBeNull();
    });

    it("requests the summary once, after the first status is known, when nothing is running", async () => {
      vi.mocked(meetingApi.getSummary).mockResolvedValue({ id: "s1", meeting_id: "meeting-1", content: "Launch is on track.", key_topics: [], model_provider: null, model_name: null, version: 1, created_at: "2026-12-20T10:00:00Z" });
      vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue(status({ status: "completed", operation_statuses: { summary: "completed" } }) as never);
      renderPage();
      expect(await screen.findByText("Launch is on track.")).toBeInTheDocument();
      expect(meetingApi.getSummary).toHaveBeenCalledTimes(1);
    });

    it("still shows an existing summary while a retry of another operation is running", async () => {
      vi.mocked(meetingApi.getSummary).mockResolvedValue({ id: "s1", meeting_id: "meeting-1", content: "Existing summary.", key_topics: [], model_provider: null, model_name: null, version: 1, created_at: "2026-12-20T10:00:00Z" });
      vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue(status({ status: "running", operation_statuses: { summary: "completed", follow_ups: "running" } }) as never);
      renderPage();
      expect(await screen.findByText("Existing summary.")).toBeInTheDocument();
    });

    it("a status poll never hides or reloads a summary that is already shown (audit G1: not reproducible)", async () => {
      vi.useFakeTimers();
      const running = status({ status: "running", operation_statuses: { summary: "completed", follow_ups: "running" } }) as never;
      vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue(running);
      vi.mocked(meetingApi.getSummary).mockResolvedValue({ id: "s1", meeting_id: "meeting-1", content: "Stays visible.", key_topics: [], model_provider: null, model_name: null, version: 1, created_at: "2026-12-20T10:00:00Z" });
      renderPage();
      await act(async () => { await Promise.resolve(); await Promise.resolve(); await Promise.resolve(); });
      expect(screen.getByText("Stays visible.")).toBeInTheDocument();
      await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
      expect(vi.mocked(meetingApi.getProcessingStatus).mock.calls.length).toBeGreaterThanOrEqual(2);
      expect(screen.getByText("Stays visible.")).toBeInTheDocument();
      expect(screen.queryByText(/The summary is being generated/)).toBeNull();
      expect(meetingApi.getSummary).toHaveBeenCalledTimes(1);
      vi.useRealTimers();
    });

    it("keeps real not-found, server and authorization errors distinct once processing is finished", async () => {
      vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue(status({ status: "completed", operation_statuses: { summary: "failed" } }) as never);
      vi.mocked(meetingApi.getSummary).mockRejectedValueOnce(new ApiError("not found", 404));
      const first = renderPage();
      expect(await screen.findByText("No summary available.")).toBeInTheDocument();
      first.unmount();
      vi.mocked(meetingApi.getSummary).mockRejectedValueOnce(new ApiError("forbidden", 403));
      const second = renderPage();
      expect(await screen.findByText(/Summary couldn’t load/)).toBeInTheDocument();
      second.unmount();
      vi.mocked(meetingApi.getSummary).mockRejectedValueOnce(new ApiError("boom", 500));
      renderPage();
      expect(await screen.findByText(/Summary couldn’t load/)).toBeInTheDocument();
    });

    it("loads the summary when a running job finishes, without a stale flash in between", async () => {
      vi.mocked(meetingApi.getProcessingStatus)
        .mockResolvedValueOnce(status({ status: "running", operation_statuses: { summary: "running" } }) as never)
        .mockResolvedValue(status({ status: "completed", operation_statuses: { summary: "completed" } }) as never);
      vi.mocked(meetingApi.getSummary).mockResolvedValue({ id: "s1", meeting_id: "meeting-1", content: "Done now.", key_topics: [], model_provider: null, model_name: null, version: 1, created_at: "2026-12-20T10:00:00Z" });
      renderPage();
      expect(await screen.findByText(/The summary is being generated/)).toBeInTheDocument();
      expect(meetingApi.getSummary).not.toHaveBeenCalled();
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 5200)); });
      expect(await screen.findByText("Done now.")).toBeInTheDocument();
      expect(meetingApi.getSummary).toHaveBeenCalledTimes(1);
    }, 15000);
  });

  it("shows loading and retries section failures", async () => {
    vi.mocked(meetingApi.listTasks).mockRejectedValueOnce(new Error("offline")).mockResolvedValue(page);
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to load this section");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No tasks available.")).toBeInTheDocument();
  });

  it("exposes the section loading state", async () => {
    vi.mocked(meetingApi.listTasks).mockReturnValue(new Promise(() => undefined));
    renderPage();
    fireEvent.click(await screen.findByRole("tab", { name: "Tasks" }));
    expect(screen.getByRole("status")).toHaveTextContent("Loading tasks");
  });

  it("shows a meeting-shaped page skeleton while loading a linked meeting task tab", () => {
    vi.mocked(meetingApi.getById).mockReturnValue(new Promise(() => undefined));
    const { container } = renderPage("/meetings/meeting-1?tab=Tasks");
    expect(screen.getByRole("status")).toHaveTextContent("Loading meeting and tasks");
    expect(screen.getByRole("heading", { name: "Loading meeting" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Meeting library" })).toHaveAttribute("href", "/meetings");
    expect(container.querySelector(".meeting-detail-loading-header")).toBeInTheDocument();
    expect(container.querySelector(".meeting-detail-meta-loading")).toBeInTheDocument();
    expect(container.querySelectorAll(".meeting-detail-tab-skeleton")).toHaveLength(8);
    expect(container.querySelector(".meeting-detail-panel-loading")).toBeInTheDocument();
    expect(container.querySelector(".skeleton-panel")).not.toBeInTheDocument();
  });

  it("shows and conservatively polls an actual running job status", async () => {
    vi.useFakeTimers();
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue({ meeting_id: "meeting-1", status: "running", updated_at: "2026-10-20T10:00:00Z", completed_at: null, indexing_status: null, indexing_updated_at: null, indexing_completed_at: null });
    renderPage();
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(screen.getByText("running")).toBeInTheDocument();
    expect(meetingApi.getProcessingStatus).toHaveBeenCalledTimes(1);
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue({ meeting_id: "meeting-1", status: "completed", updated_at: null, completed_at: null, indexing_status: null, indexing_updated_at: null, indexing_completed_at: null });
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(meetingApi.getProcessingStatus).toHaveBeenCalledTimes(2);
    // Not requested while the job ran (it could only 404); requested once when it completed.
    expect(meetingApi.getSummary).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("shows the persisted current-transcript indexing state and polls while it is running", async () => {
    vi.useFakeTimers();
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue({
      meeting_id: "meeting-1", status: "completed", updated_at: null, completed_at: null,
      indexing_status: "running", indexing_updated_at: "2026-10-20T10:01:00Z", indexing_completed_at: null,
    });
    renderPage();
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(screen.getByText("running")).toBeInTheDocument();
    expect(screen.getAllByText("Transcript indexing")[0].closest(".processing-indicator")).toHaveTextContent("running");
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(meetingApi.getProcessingStatus).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  it.each(["failed", "superseded"] as const)("displays terminal indexing state %s without polling", async (indexingStatus) => {
    vi.useFakeTimers();
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue({
      meeting_id: "meeting-1", status: "completed", updated_at: null, completed_at: null,
      indexing_status: indexingStatus, indexing_updated_at: null, indexing_completed_at: "2026-10-20T10:01:00Z",
    });
    renderPage();
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(screen.getAllByText("Transcript indexing")[0].closest(".processing-indicator")).toHaveTextContent(indexingStatus);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(meetingApi.getProcessingStatus).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("shows terminal AI failure and stops status polling", async () => {
    vi.useFakeTimers();
    vi.mocked(meetingApi.getProcessingStatus).mockResolvedValue({
      meeting_id: "meeting-1", status: "failed", updated_at: "2026-10-20T10:00:00Z", completed_at: "2026-10-20T10:02:00Z",
      indexing_status: "completed", indexing_updated_at: null, indexing_completed_at: "2026-10-20T10:02:00Z",
    });
    const { container } = renderPage();
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(screen.getAllByText("AI processing")[0].closest(".processing-indicator")).toHaveTextContent("failed");
    expect(screen.getAllByText("Transcript indexing")[0].closest(".processing-indicator")).toHaveTextContent("completed");
    expect(container).not.toHaveTextContent(/\d+%/);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(meetingApi.getProcessingStatus).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });
});
