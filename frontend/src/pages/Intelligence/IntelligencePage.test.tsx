import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ApiError } from "../../utils/apiClient";
import IntelligencePage from "./index";
import { crossMeetingApi } from "../../services/crossMeetingApi";

vi.mock("../../services/crossMeetingApi", () => ({ crossMeetingApi: { retrieveEvidence: vi.fn(), answer: vi.fn() } }));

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
  it("keeps Cedar citations in server order and preserves missing-part text", async () => {
    vi.stubEnv("VITE_LOCAL_ANSWERS", "1");
    const launch = { ...evidence.structured.meetings.items[0], title: "Cedar Launch" };
    const pilot = { ...launch, id: "meeting-2", title: "Cedar Pilot" };
    vi.mocked(crossMeetingApi.retrieveEvidence).mockResolvedValue({
      ...evidence, structured: { ...evidence.structured, meetings: page([launch, pilot]) },
    });
    vi.mocked(crossMeetingApi.answer).mockResolvedValue({
      answer: "Pilot added a session [2]. Launch required a guide [1]. Budget unknown.",
      insufficient_evidence: false,
      citations: [launch, pilot].map(item => ({
        source_type: "meeting", meeting_id: item.id, record_id: item.id, start_ms: null, end_ms: null,
      })),
    });
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>);
    submit("What changed between Launch and Pilot?");
    fireEvent.click(await screen.findByText("Generate answer"));
    const answer = await screen.findByRole("region", { name: "Answer" });
    expect(answer).toHaveTextContent("Pilot added a session [2]. Launch required a guide [1]. Budget unknown.");
    expect(answer.querySelector('a[href="#source-2"]')).toHaveTextContent("[2]");
    expect(answer.querySelector("#source-1 a")).toHaveTextContent("Cedar Launch");
    expect(answer.querySelector("#source-2 a")).toHaveTextContent("Cedar Pilot");
  });

  it("keeps candidates separate when a catering question is unsupported", async () => {
    vi.stubEnv("VITE_LOCAL_ANSWERS", "1");
    vi.mocked(crossMeetingApi.retrieveEvidence).mockResolvedValue(evidence);
    vi.mocked(crossMeetingApi.answer).mockResolvedValue({ answer: "", insufficient_evidence: true, citations: [] });
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>);
    submit("Who ordered catering?");
    fireEvent.click(await screen.findByText("Generate answer"));
    expect(await screen.findByText(/isn’t enough relevant evidence/)).toBeInTheDocument();
    expect(screen.getByText("Retrieved candidates")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "[1]" })).toBeNull();
  });

  beforeEach(() => { vi.resetAllMocks(); vi.unstubAllEnvs(); });
  it.each([
    ["ANSWER_TOKEN_BUDGET_EXCEEDED","verified context"],
    ["ANSWER_MALFORMED_OUTPUT","citations failed validation"],
    ["ANSWER_PROVIDER_TIMEOUT","timed out"],
  ])("preserves evidence on %s and waits for explicit retry", async (code, expected) => {
    vi.stubEnv("VITE_LOCAL_ANSWERS", "1");
    vi.mocked(crossMeetingApi.retrieveEvidence).mockResolvedValue(evidence);
    vi.mocked(crossMeetingApi.answer).mockRejectedValue(new ApiError("private",503,code));
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>); submit("Question?");
    fireEvent.click(await screen.findByText("Generate answer"));
    expect(await screen.findByRole("alert")).toHaveTextContent(expected);
    expect(screen.getByText(evidence.semantic.results[0].text)).toBeInTheDocument();
    expect(crossMeetingApi.answer).toHaveBeenCalledOnce();
  });
  it("generates only on request and links the cited meeting", async () => {
    vi.stubEnv("VITE_ANSWERS_ENABLED", "1");
    vi.stubEnv("VITE_LOCAL_ANSWERS", "0");
    vi.mocked(crossMeetingApi.retrieveEvidence).mockResolvedValue(evidence);
    vi.mocked(crossMeetingApi.answer).mockResolvedValue({ answer: "Review comes first.", insufficient_evidence: false,
      citations: [{ source_type: "decision", record_id: "decision-1", meeting_id: "meeting-1", start_ms: null, end_ms: null }] });
    render(<MemoryRouter><IntelligencePage /></MemoryRouter>); submit("What comes first?");
    const generate = await screen.findByRole("button", { name: "Generate answer" });
    expect(crossMeetingApi.answer).not.toHaveBeenCalled();
    fireEvent.click(generate);
    expect(await screen.findByText("Review comes first.")).toBeInTheDocument();
    expect(crossMeetingApi.answer).toHaveBeenCalledWith("What comes first?");
    expect(screen.getByRole("region", { name: "Answer" }).querySelector("a")).toHaveAttribute("href", "/meetings/meeting-1");
  });
  it("retrieves evidence and links transcript and structured sources to their meetings", async () => {
    vi.stubEnv("VITE_ANSWERS_ENABLED", "0");
    vi.stubEnv("VITE_LOCAL_ANSWERS", "0");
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
    expect(screen.getByRole("status")).toHaveTextContent("Finding evidence");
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
