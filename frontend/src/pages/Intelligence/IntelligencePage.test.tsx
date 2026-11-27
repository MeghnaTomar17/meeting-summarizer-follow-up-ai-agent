import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import IntelligencePage from "./index";
import { crossMeetingApi } from "../../services/crossMeetingApi";

vi.mock("../../services/crossMeetingApi", () => ({ crossMeetingApi: { retrieveEvidence: vi.fn() } }));

const page = <T,>(items: T[]) => ({ items, pagination: { page: 1, page_size: 25, total: items.length, total_pages: items.length ? 1 : 0 } });
const evidence = {
  structured: {
    meetings: page([{ id: "meeting-1", title: "Launch planning", description: null, scheduled_at: "2026-10-01T10:00:00Z", created_at: "2026-10-01T10:00:00Z" }]),
    tasks: page([{ id: "task-1", meeting_id: "meeting-1", title: "Confirm rollout", description: null, status: "open", due_at: null, created_at: "2026-10-01T10:00:00Z" }]),
    decisions: page([{ id: "decision-1", meeting_id: "meeting-1", statement: "Launch after review", context: null, participants: [], created_at: "2026-10-01T10:00:00Z" }]),
    insights: page([]),
  },
  semantic: { results: [{ meeting_id: "meeting-1", transcript_id: "transcript-1", chunk_id: "chunk-1", chunk_index: 0, text: "The launch depends on the final reliability review.", language: "en", source_segments: [{ index: 0, speaker: "Sam", start_ms: 12000, end_ms: 16000 }], start_ms: 12000, end_ms: 16000, score: 0.82 }] },
};
function submit(query: string) { fireEvent.change(screen.getByRole("searchbox", { name: "Question or topic" }), { target: { value: query } }); fireEvent.click(screen.getByRole("button", { name: "Explore evidence" })); }

describe("IntelligencePage", () => {
  beforeEach(() => vi.resetAllMocks());
  it("retrieves evidence and links transcript and structured sources to their meetings", async () => {
    vi.mocked(crossMeetingApi.retrieveEvidence).mockResolvedValue(evidence);
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>);
    expect(screen.getByText(/Answer generation remains unavailable/)).toBeInTheDocument();
    submit("launch readiness");
    expect(await screen.findByText("The launch depends on the final reliability review.")).toBeInTheDocument();
    expect(screen.getByText("Launch after review")).toBeInTheDocument();
    expect(screen.getByText("Confirm rollout")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Launch planning" }).every((link) => link.getAttribute("href") === "/meetings/meeting-1")).toBe(true);
    expect(screen.queryByText(/answer:/i)).not.toBeInTheDocument();
    expect(crossMeetingApi.retrieveEvidence).toHaveBeenCalledWith("launch readiness");
  });
  it("shows a meaningful empty evidence state", async () => {
    vi.mocked(crossMeetingApi.retrieveEvidence).mockResolvedValue({ structured: { meetings: page([]), tasks: page([]), decisions: page([]), insights: page([]) }, semantic: { results: [] } });
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>); submit("old topic");
    expect(await screen.findByText("No current evidence found")).toBeInTheDocument();
  });
  it("exposes loading and sanitized error with retry", async () => {
    vi.mocked(crossMeetingApi.retrieveEvidence).mockRejectedValueOnce(new Error("network")).mockResolvedValue(evidence);
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>); submit("risk");
    expect(screen.getByRole("status")).toHaveTextContent("Retrieving current evidence");
    fireEvent.click(await screen.findByRole("button", { name: "Retry retrieval" }));
    expect(await screen.findByText("The launch depends on the final reliability review.")).toBeInTheDocument();
    expect(crossMeetingApi.retrieveEvidence).toHaveBeenCalledTimes(2);
  });
  it("rejects blank input without a request", async () => {
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>); submit("  ");
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a question or topic");
    expect(crossMeetingApi.retrieveEvidence).not.toHaveBeenCalled();
  });
});
