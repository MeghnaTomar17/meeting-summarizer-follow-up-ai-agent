import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { AskMeetingPanel } from "./AskMeetingPanel";
import { crossMeetingApi, type CrossMeetingAnswer } from "../../services/crossMeetingApi";
import { ApiError } from "../../utils/apiClient";

vi.mock("../../services/crossMeetingApi", () => ({ crossMeetingApi: { answer: vi.fn() } }));

const MEETING = "11111111-1111-1111-1111-111111111111";
const OTHER = "22222222-2222-2222-2222-222222222222";
const supported: CrossMeetingAnswer = {
  answer: "Priya was asked to implement idempotency protection by December 22, 5 PM.", insufficient_evidence: false,
  citations: [
    { source_type: "transcript_chunk", record_id: "c1", meeting_id: MEETING, start_ms: 125000, end_ms: 130000 },
    { source_type: "task", record_id: "t1", meeting_id: MEETING, start_ms: null, end_ms: null },
  ],
};

function renderPanel(id = MEETING) {
  return render(<MemoryRouter><AskMeetingPanel key={id} meetingId={id} meetingTitle="Project Atlas" /></MemoryRouter>);
}
const ask = (text: string) => {
  fireEvent.change(screen.getByLabelText("Question about this meeting"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Ask this meeting" }));
};

describe("AskMeetingPanel", () => {
  beforeEach(() => { vi.resetAllMocks(); vi.stubEnv("VITE_LOCAL_ANSWERS", "1"); });
  afterEach(() => { vi.unstubAllEnvs(); });

  it("stays unavailable, without a form, unless answers are enabled", () => {
    vi.stubEnv("VITE_ANSWERS_ENABLED", "0");
    vi.stubEnv("VITE_LOCAL_ANSWERS", "0");
    renderPanel();
    expect(screen.getByText(/Answer generation remains unavailable/)).toBeInTheDocument();
    expect(screen.queryByRole("form")).toBeNull();
  });

  it("states the scope clearly and validates before any request", () => {
    vi.stubEnv("VITE_ANSWERS_ENABLED", "1");
    vi.stubEnv("VITE_LOCAL_ANSWERS", "0");
    renderPanel();
    expect(screen.getByText(/other meetings are never searched/i)).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Ask about Project Atlas" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ask this meeting" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter a question about this meeting.");
    expect(crossMeetingApi.answer).not.toHaveBeenCalled();
  });

  it("sends the meeting scope and shows a cited answer with sources in this meeting only", async () => {
    vi.mocked(crossMeetingApi.answer).mockResolvedValue(supported);
    renderPanel();
    ask("  Who owns the payment webhook fix?  ");
    expect(await screen.findByText(/Priya was asked to implement/)).toBeInTheDocument();
    expect(crossMeetingApi.answer).toHaveBeenCalledWith("Who owns the payment webhook fix?", MEETING, expect.any(AbortSignal));
    expect(screen.getByText(/1\. Transcript/)).toBeInTheDocument();
    expect(screen.getByText("at 2:05")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: "Open in this meeting" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([`/meetings/${MEETING}?tab=Transcript`, `/meetings/${MEETING}?tab=Tasks`]);
  });

  it("says plainly when the answer is not in this meeting and does not search others", async () => {
    vi.mocked(crossMeetingApi.answer).mockResolvedValue({ answer: "There is insufficient relevant evidence.", insufficient_evidence: true, citations: [] });
    renderPanel();
    ask("When is the onboarding pilot?");
    expect(await screen.findByText("Not found in this meeting")).toBeInTheDocument();
    expect(screen.getByText(/Other meetings were not searched/)).toBeInTheDocument();
    expect(screen.queryByText("Sources in this meeting")).toBeNull();
  });

  it("shows the processing and indexing notices as such, not as 'not found'", async () => {
    vi.mocked(crossMeetingApi.answer).mockResolvedValueOnce({ answer: "This meeting is still being processed. Ask again once processing and indexing have finished.", insufficient_evidence: true, citations: [] });
    renderPanel();
    ask("Anything?");
    expect(await screen.findByText("Still processing")).toBeInTheDocument();
    expect(screen.getByText(/Ask again once processing and indexing have finished/)).toBeInTheDocument();
    expect(screen.queryByText("Not found in this meeting")).toBeNull();
    vi.mocked(crossMeetingApi.answer).mockResolvedValueOnce({ answer: "This meeting's transcript could not be indexed, so it cannot be searched yet. Retry its processing from the meeting page, then ask again.", insufficient_evidence: true, citations: [] });
    fireEvent.click(screen.getByRole("button", { name: "Ask this meeting" }));
    expect(await screen.findByText("This meeting can’t be searched yet")).toBeInTheDocument();
    expect(screen.queryByText("Not found in this meeting")).toBeNull();
  });

  it("moves focus to the result, keeps the question box focusable while asking, and announces politely", async () => {
    let resolve!: (value: CrossMeetingAnswer) => void;
    vi.mocked(crossMeetingApi.answer).mockImplementation(() => new Promise((r) => { resolve = r; }));
    const { container } = renderPanel();
    ask("Who owns it?");
    const box = screen.getByLabelText("Question about this meeting");
    expect(box).toHaveAttribute("readonly");
    expect(box).not.toBeDisabled();
    resolve(supported);
    const heading = await screen.findByRole("heading", { name: "Answer" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(container.querySelector("[aria-live='polite']")).toContainElement(heading);
  });

  it("discards an answer that cites another meeting", async () => {
    vi.mocked(crossMeetingApi.answer).mockResolvedValue({
      ...supported, citations: [{ source_type: "task", record_id: "t9", meeting_id: OTHER, start_ms: null, end_ms: null }] });
    renderPanel();
    ask("Who owns it?");
    expect(await screen.findByRole("alert")).toHaveTextContent("failed validation");
    expect(screen.queryByText(/Priya was asked/)).toBeNull();
  });

  it("rejects a supported answer with no citations but accepts an exact no-match list", async () => {
    vi.mocked(crossMeetingApi.answer).mockResolvedValueOnce({ answer: "Looks fine.", insufficient_evidence: false, citations: [] });
    renderPanel();
    ask("Anything?");
    expect(await screen.findByRole("alert")).toHaveTextContent("failed validation");
    vi.mocked(crossMeetingApi.answer).mockResolvedValueOnce({ answer: "No tasks due on 30 Dec 2026 were found in this meeting.", insufficient_evidence: false, citations: [] });
    fireEvent.click(screen.getByRole("button", { name: "Ask this meeting" }));
    expect(await screen.findByText(/No tasks due on 30 Dec 2026 were found in this meeting/)).toBeInTheDocument();
  });

  it("maps failures to safe messages", async () => {
    vi.mocked(crossMeetingApi.answer).mockRejectedValueOnce(new ApiError("denied", 403, "FORBIDDEN"));
    renderPanel();
    ask("Q1");
    expect(await screen.findByRole("alert")).toHaveTextContent("Check your account and sign in again.");
    vi.mocked(crossMeetingApi.answer).mockRejectedValueOnce(new ApiError("gone", 404, "NOT_FOUND"));
    fireEvent.click(screen.getByRole("button", { name: "Ask this meeting" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("no longer available"));
    vi.mocked(crossMeetingApi.answer).mockRejectedValueOnce(new ApiError("SQL exploded: secret", 503, "ANSWER_UNKNOWN"));
    fireEvent.click(screen.getByRole("button", { name: "Ask this meeting" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Local inference is unavailable"));
    expect(screen.getByRole("alert")).not.toHaveTextContent("secret");
  });

  it("can be cancelled and then shows nothing from the cancelled request", async () => {
    let resolve!: (value: CrossMeetingAnswer) => void;
    vi.mocked(crossMeetingApi.answer).mockImplementation(() => new Promise((r) => { resolve = r; }));
    renderPanel();
    ask("Slow question");
    expect(await screen.findByRole("status")).toHaveTextContent("Generating an answer from this meeting");
    const signal = vi.mocked(crossMeetingApi.answer).mock.calls[0][2] as AbortSignal;
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(signal.aborted).toBe(true);
    resolve(supported);
    await waitFor(() => expect(screen.getByRole("button", { name: "Ask this meeting" })).toBeEnabled());
    expect(screen.queryByText(/Priya was asked/)).toBeNull();
  });

  it("clears the previous answer when the scope changes to another meeting", async () => {
    vi.mocked(crossMeetingApi.answer).mockResolvedValue(supported);
    const { rerender } = renderPanel();
    ask("Who owns it?");
    await screen.findByText(/Priya was asked/);
    rerender(<MemoryRouter><AskMeetingPanel key={OTHER} meetingId={OTHER} meetingTitle="Customer onboarding" /></MemoryRouter>);
    expect(screen.queryByText(/Priya was asked/)).toBeNull();
    expect(screen.getByText("Customer onboarding")).toBeInTheDocument();
    expect(screen.getByLabelText("Question about this meeting")).toHaveValue("");
  });
});
