import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import MeetingsPage from "./index";
import { meetingApi, type MeetingListResponse } from "../../services/meetingApi";

vi.mock("../../services/meetingApi", () => ({ meetingApi: { list: vi.fn() } }));

const emptyPage = {
  items: [],
  pagination: { page: 1, page_size: 20, total: 0, total_pages: 0 },
};
const meeting = {
  id: "m1",
  title: "Quarterly Planning",
  scheduled_at: "2026-11-03T09:30:00Z",
  status: "ready" as const,
  processing_status: "completed" as const,
  created_at: "2026-10-20T10:00:00Z",
  updated_at: "2026-10-20T10:30:00Z",
};

describe("MeetingsPage", () => {
  beforeEach(() => vi.resetAllMocks());

  it("renders meeting fields and both lifecycle statuses", async () => {
    vi.mocked(meetingApi.list).mockResolvedValue({
      items: [meeting], pagination: { page: 1, page_size: 20, total: 1, total_pages: 1 },
    });
    const { container } = render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    expect(await screen.findByText("Quarterly Planning")).toBeInTheDocument();
    expect(screen.getByText("1", { selector: "strong" })).toBeInTheDocument();
    expect(container.querySelector(".meeting-library-count")).toHaveTextContent("1 meeting in your library");
    expect(screen.getByText("ready")).toBeInTheDocument();
    expect(screen.getByText("AI completed")).toBeInTheDocument();
    expect(screen.getByRole("time")).toHaveAttribute("datetime", "2026-11-03T09:30:00Z");
    expect(screen.getByRole("link", { name: "Open Quarterly Planning" })).toHaveAttribute("href", "/meetings/m1");
  });

  it("shows a loading state while the request is pending", () => {
    vi.mocked(meetingApi.list).mockReturnValue(new Promise(() => undefined));
    const { container } = render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading meetings");
    expect(screen.getByRole("heading", { name: "Meetings" })).toBeInTheDocument();
    expect(screen.getByText("A searchable record of your conversations and the work they set in motion.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeDisabled();
    expect(screen.getByRole("searchbox", { name: "Search meeting titles on this page" })).toBeDisabled();
    expect(screen.getByLabelText("Processing")).toBeDisabled();
    expect(container.querySelectorAll(".meeting-library-skeleton-row")).toHaveLength(3);
    expect(container.querySelector(".meeting-action-skeleton")).toBeInTheDocument();
    expect(container.querySelector(".meeting-library-count")).not.toBeInTheDocument();
  });

  it("shows an error and retries the request", async () => {
    vi.mocked(meetingApi.list).mockRejectedValueOnce(new Error("offline")).mockResolvedValue({
      items: [meeting], pagination: { page: 1, page_size: 20, total: 1, total_pages: 1 },
    });
    render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Quarterly Planning")).toBeInTheDocument();
    expect(meetingApi.list).toHaveBeenCalledTimes(2);
  });

  it("shows an empty collection state", async () => {
    vi.mocked(meetingApi.list).mockResolvedValue(emptyPage);
    render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    expect(await screen.findByText("Your library is ready")).toBeInTheDocument();
  });

  it("requests the next page when pagination is used", async () => {
    vi.mocked(meetingApi.list)
      .mockResolvedValueOnce({ items: [meeting], pagination: { page: 1, page_size: 20, total: 21, total_pages: 2 } })
      .mockResolvedValueOnce({ items: [{ ...meeting, id: "m2", title: "Retrospective" }], pagination: { page: 2, page_size: 20, total: 21, total_pages: 2 } });
    render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "Next" }));
    expect(await screen.findByText("Retrospective")).toBeInTheDocument();
    expect(meetingApi.list).toHaveBeenNthCalledWith(2, 2, 20);
  });

  it("searches titles and filters processing status only within the loaded page", async () => {
    vi.mocked(meetingApi.list).mockResolvedValue({
      items: [meeting, { ...meeting, id: "m2", title: "Design review", processing_status: "running" }],
      pagination: { page: 1, page_size: 20, total: 21, total_pages: 2 },
    });
    render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    expect(await screen.findByText("Quarterly Planning")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search meeting titles on this page" }), { target: { value: "design" } });
    expect(screen.queryByText("Quarterly Planning")).not.toBeInTheDocument();
    expect(screen.getByText("Design review")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Processing"), { target: { value: "running" } });
    expect(screen.getByText("Design review")).toBeInTheDocument();
    expect(screen.getByText(/Filters apply to this page/)).toBeInTheDocument();
  });

  it("does not let an older page response replace the page currently selected", async () => {
    let resolveSecondPage!: (value: MeetingListResponse) => void;
    vi.mocked(meetingApi.list)
      .mockResolvedValueOnce({ items: [meeting], pagination: { page: 1, page_size: 20, total: 21, total_pages: 2 } })
      .mockImplementationOnce(() => new Promise((resolve) => { resolveSecondPage = resolve; }))
      .mockResolvedValueOnce({ items: [{ ...meeting, title: "Page one current" }], pagination: { page: 1, page_size: 20, total: 21, total_pages: 2 } });
    render(<MemoryRouter><MeetingsPage /></MemoryRouter>);
    expect(await screen.findByText("Quarterly Planning")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.click(await screen.findByRole("button", { name: "Previous" }));
    expect(await screen.findByText("Page one current")).toBeInTheDocument();
    await act(async () => { resolveSecondPage({ items: [{ ...meeting, title: "Stale page two" }], pagination: { page: 2, page_size: 20, total: 21, total_pages: 2 } }); });
    await waitFor(() => expect(screen.queryByText("Stale page two")).not.toBeInTheDocument());
    expect(screen.getByText("Page one current")).toBeInTheDocument();
  });
});
