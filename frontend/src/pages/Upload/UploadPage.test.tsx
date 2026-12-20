import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import UploadPage from "./index";
import { meetingApi, type PersonalOrganization } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";

vi.mock("../../services/meetingApi", () => ({ meetingApi: { getPersonalOrganization: vi.fn(), submit: vi.fn() } }));
function Destination() { const location = useLocation(); return <><p>At {location.pathname}</p><p>{(location.state as { notice?: string } | null)?.notice}</p></>; }
function renderPage() { return render(<MemoryRouter initialEntries={["/upload"]}><Routes><Route path="/upload" element={<UploadPage />} /><Route path="/meetings/:meetingId" element={<Destination />} /></Routes></MemoryRouter>); }
async function fillRequiredFields() {
  await screen.findByText("Personal workspace");
  fireEvent.change(screen.getByLabelText("Meeting title"), { target: { value: "Planning" } });
  fireEvent.change(screen.getByLabelText("Transcript segments (JSON)"), { target: { value: '[{"index":0,"text":"Discuss launch"}]' } });
}
function receipt() { return { meeting_id: "meeting-1", transcript_id: "transcript-1", processing_status: "queued" as const }; }
const organization: PersonalOrganization = {
  id: "00000000-0000-4000-8000-000000000001",
  name: "Personal workspace",
  role: "owner",
  created_at: "2026-11-12T00:00:00Z",
};

describe("UploadPage", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-20T00:30:00Z"));
    vi.mocked(meetingApi.getPersonalOrganization).mockResolvedValue(organization);
    vi.mocked(meetingApi.submit).mockResolvedValue(receipt());
  });

  afterEach(() => { vi.useRealTimers(); });

  it("keeps independent sources and submits only the selected draft with its language code", async () => {
    renderPage();
    await fillRequiredFields();
    fireEvent.click(screen.getByText("Paste text"));
    const language = screen.getByLabelText("Transcript language");
    expect(language).toHaveValue("English");
    fireEvent.change(language, { target: { value: "French" } });
    fireEvent.change(screen.getByLabelText("Paste transcript"), {target:{value:"Mira: Bonjour"}});
    fireEvent.click(screen.getByText("Upload file"));
    expect(screen.getByLabelText("Transcript segments (JSON)")).toHaveValue('[{"index":0,"text":"Discuss launch"}]');
    fireEvent.click(screen.getByText("Paste text"));
    expect(screen.getByLabelText("Paste transcript")).toHaveValue("Mira: Bonjour");
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    await waitFor(() => expect(meetingApi.submit).toHaveBeenCalledOnce());
    expect(vi.mocked(meetingApi.submit).mock.calls[0][0].transcript).toMatchObject({
      language: "fr", segments: [{text:"Bonjour"}],
    });
  });

  it("updates picker bounds, inline validation and submission on timezone changes", async () => {
    renderPage();
    await fillRequiredFields();
    const date = screen.getByLabelText("Date");
    const time = screen.getByLabelText("Time");
    const zone = screen.getByLabelText("Meeting timezone (IANA, optional)");
    const button = screen.getByRole("button", { name: "Create meeting" });
    const message = "Meeting date and time cannot be in the future.";
    fireEvent.change(zone, { target: { value: "UTC" } });
    expect(date).toHaveAttribute("max", "2026-12-20");
    fireEvent.change(date, { target: { value: "2026-12-21" } });
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    fireEvent.change(date, { target: { value: "2026-12-20" } });
    fireEvent.change(time, { target: { value: "00:31" } });
    expect(time).toHaveAttribute("max", "00:30");
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(button).toBeDisabled();
    fireEvent.submit(button.closest("form")!);
    expect(meetingApi.submit).not.toHaveBeenCalled();
    fireEvent.change(zone, { target: { value: "Asia/Kolkata" } });
    expect(time).toHaveAttribute("max", "06:00");
    expect(button).toBeEnabled();
    expect(screen.queryByText(message)).toBeNull();
    fireEvent.change(zone, { target: { value: "America/Los_Angeles" } });
    expect(date).toHaveAttribute("max", "2026-12-19");
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    fireEvent.change(date, { target: { value: "2026-12-18" } });
    expect(time).not.toHaveAttribute("max");
    expect(button).toBeEnabled();
  });

  it("checks the actual clock again at submission and refreshes bounds on return", async () => {
    renderPage();
    await fillRequiredFields();
    const date = screen.getByLabelText("Date");
    fireEvent.change(screen.getByLabelText("Meeting timezone (IANA, optional)"), { target: { value: "UTC" } });
    fireEvent.change(date, { target: { value: "2026-12-20" } });
    fireEvent.change(screen.getByLabelText("Time"), { target: { value: "00:30" } });
    const button = screen.getByRole("button", { name: "Create meeting" });
    expect(button).toBeEnabled();
    vi.setSystemTime(new Date("2026-12-20T00:29:59Z"));
    fireEvent.submit(button.closest("form")!);
    expect(meetingApi.submit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Meeting date and time cannot be in the future.");
    vi.setSystemTime(new Date("2026-12-21T00:00:00Z"));
    fireEvent.focus(window);
    expect(date).toHaveAttribute("max", "2026-12-21");
    expect(button).toBeEnabled();
  });

  it("updates the current minute and midnight without a new edit", async () => {
    vi.useRealTimers();
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-20T23:58:59Z"));
    await act(async () => { renderPage(); });
    const date = screen.getByLabelText("Date");
    const time = screen.getByLabelText("Time");
    fireEvent.change(screen.getByLabelText("Meeting timezone (IANA, optional)"), { target: { value: "UTC" } });
    fireEvent.change(date, { target: { value: "2026-12-20" } });
    fireEvent.change(time, { target: { value: "23:59" } });
    expect(screen.getByRole("alert")).toHaveTextContent("Meeting date and time cannot be in the future.");
    act(() => { vi.advanceTimersByTime(1000); });
    expect(time).toHaveAttribute("max", "23:59");
    expect(screen.queryByRole("alert")).toBeNull();
    act(() => { vi.advanceTimersByTime(60000); });
    expect(date).toHaveAttribute("max", "2026-12-21");
    expect(time).not.toHaveAttribute("max");
  });

  it("loads and displays the personal workspace without exposing its ID", async () => {
    renderPage();
    expect(await screen.findByText("Personal workspace")).toBeInTheDocument();
    expect(meetingApi.getPersonalOrganization).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText("Organization ID")).not.toBeInTheDocument();
    expect(screen.queryByText(organization.id)).not.toBeInTheDocument();
  });

  it("shows workspace loading and prevents submission until context is available", async () => {
    let resolveOrganization!: (value: PersonalOrganization) => void;
    vi.mocked(meetingApi.getPersonalOrganization).mockReturnValue(new Promise((resolve) => { resolveOrganization = resolve; }));
    renderPage();
    expect(screen.getByRole("status")).toHaveTextContent("Loading your personal workspace");
    expect(screen.getByRole("button", { name: "Create meeting" })).toBeDisabled();
    await act(async () => resolveOrganization(organization));
    expect(await screen.findByText("Personal workspace")).toBeInTheDocument();
  });

  it("previews dropped content and submits in the selected wall clock zone", async () => {
    renderPage();
    await screen.findByText("Personal workspace");
    fireEvent.change(screen.getByLabelText("Meeting title"), {target:{value:"Workshop"}});
    fireEvent.change(screen.getByLabelText("Date"), {target:{value:"2026-12-19"}});
    fireEvent.change(screen.getByLabelText("Time"), {target:{value:"10:00"}});
    fireEvent.change(screen.getByLabelText("Meeting timezone (IANA, optional)"), {target:{value:"Asia/Kolkata"}});
    fireEvent.drop(screen.getByText("Choose a file or drop it here"), {dataTransfer:{files:[new File(["Discuss budget"],"note.txt")]}});
    expect(await screen.findByText("Discuss budget")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", {name:"Create meeting"}));
    expect(vi.mocked(meetingApi.submit).mock.calls[0][0].meeting.scheduled_at).toBe("2026-12-19T04:30:00.000Z");
  });

  it("accepts speaker-labelled plain text", async () => {
    renderPage();
    await screen.findByText("Personal workspace");
    fireEvent.change(screen.getByLabelText("Meeting title"), {target:{value:"Workshop"}});
    fireEvent.click(screen.getByRole("button", {name:"Paste text"}));
    fireEvent.change(screen.getByLabelText("Paste transcript"), {target:{value:"Mira: Review notes"}});
    fireEvent.click(screen.getByRole("button", {name:"Create meeting"}));
    expect(vi.mocked(meetingApi.submit).mock.calls[0][0].transcript.segments[0]).toMatchObject({speaker:"Mira",text:"Review notes"});
  });

  it("explains an expired authentication session and prevents submission", async () => {
    vi.mocked(meetingApi.getPersonalOrganization).mockRejectedValue(new ApiError("Unauthorized", 401, "UNAUTHORIZED"));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Your session has expired");
    expect(screen.getByRole("button", { name: "Create meeting" })).toBeDisabled();
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("allows retry when personal workspace retrieval fails", async () => {
    vi.mocked(meetingApi.getPersonalOrganization)
      .mockRejectedValueOnce(new ApiError("Unavailable", 503, "DOWNSTREAM_UNAVAILABLE"))
      .mockResolvedValueOnce(organization);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to load your personal workspace");
    fireEvent.click(screen.getByRole("button", { name: "Retry workspace" }));
    expect(await screen.findByText("Personal workspace")).toBeInTheDocument();
    expect(meetingApi.getPersonalOrganization).toHaveBeenCalledTimes(2);
  });

  it("fails closed when the personal organization response is missing or malformed", async () => {
    vi.mocked(meetingApi.getPersonalOrganization).mockResolvedValue(null as unknown as PersonalOrganization);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("No valid personal workspace was returned");
    expect(screen.getByRole("button", { name: "Create meeting" })).toBeDisabled();
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("validates manual JSON segments before submitting", async () => {
    renderPage(); await fillRequiredFields();
    fireEvent.change(screen.getByLabelText("Transcript segments (JSON)"), { target: { value: "not json" } });
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("JSON");
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("submits manual JSON through the atomic endpoint without client-supplied owner identity", async () => {
    renderPage(); await fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    expect(await screen.findByText("At /meetings/meeting-1")).toBeInTheDocument();
    expect(screen.getByText(/Processing status: queued/)).toBeInTheDocument();
    const [input, key] = vi.mocked(meetingApi.submit).mock.calls[0];
    expect(input.transcript).toEqual({ language: "en", segments: [{ index: 0, speaker: null, text: "Discuss launch", start_ms: null, end_ms: null }] });
    expect(input.requested_operations).toEqual(["summary", "tasks", "decisions", "follow_ups", "insights"]);
    expect(input.meeting.organization_id).toBe(organization.id);
    expect(screen.queryByText(organization.id)).not.toBeInTheDocument();
    expect(input.meeting).not.toHaveProperty("owner_id");
    expect(key).toBeTruthy();
  });

  it("imports a VTT file locally and submits its parsed cues using the atomic contract", async () => {
    renderPage(); await fillRequiredFields();
    const vtt = new File(["WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nA decision."], "meeting.vtt", { type: "text/vtt" });
    fireEvent.change(screen.getByLabelText("Transcript file (.txt, .vtt, .srt, .json)"), { target: { files: [vtt] } });
    expect(await screen.findByText("Selected file: meeting.vtt")).toBeInTheDocument();
    await waitFor(() => expect((screen.getByLabelText("Transcript segments (JSON)") as HTMLTextAreaElement).value).toContain("A decision."));
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    await screen.findByText("At /meetings/meeting-1");
    expect(vi.mocked(meetingApi.submit).mock.calls[0][0].transcript.segments[0]).toMatchObject({ text: "A decision.", start_ms: 1000, end_ms: 2000 });
  });

  it("keeps the original preview identified and blocks submission after an invalid replacement", async () => {
    renderPage(); await fillRequiredFields();
    const input = screen.getByLabelText("Transcript file (.txt, .vtt, .srt, .json)");
    fireEvent.change(input, { target: { files: [new File(["First"], "first.txt")] } });
    await screen.findByText("Selected file: first.txt");
    fireEvent.change(input, { target: { files: [new File(["bad"], "second.docx")] } });
    await screen.findByRole("alert");
    expect(screen.getByText("Selected file: first.txt")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create meeting" })).toBeDisabled();
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("shows unsupported file errors without submitting", async () => {
    renderPage(); await fillRequiredFields();
    fireEvent.change(screen.getByLabelText("Transcript file (.txt, .vtt, .srt, .json)"), { target: { files: [new File(["x"], "notes.docx")] } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose a .txt, .vtt, .srt, or .json");
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("prevents duplicate submission while a request is pending", async () => {
    let resolve!: (value: ReturnType<typeof receipt>) => void;
    vi.mocked(meetingApi.submit).mockReturnValue(new Promise((done) => { resolve = done; }));
    renderPage(); await fillRequiredFields();
    const button = screen.getByRole("button", { name: "Create meeting" });
    fireEvent.click(button); fireEvent.click(button);
    expect(meetingApi.submit).toHaveBeenCalledTimes(1);
    resolve(receipt());
    expect(await screen.findByText("At /meetings/meeting-1")).toBeInTheDocument();
  });

  it("reuses its idempotency key after an ambiguous network failure", async () => {
    vi.mocked(meetingApi.submit).mockRejectedValueOnce(new Error("offline"));
    renderPage(); await fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("reuse the same submission key");
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    await screen.findByText("At /meetings/meeting-1");
    expect(meetingApi.submit).toHaveBeenCalledTimes(2);
    expect(vi.mocked(meetingApi.submit).mock.calls[0][1]).toBe(vi.mocked(meetingApi.submit).mock.calls[1][1]);
  });

  it("reuses a payload's key if the user edits and restores the same content", async () => {
    vi.mocked(meetingApi.submit).mockRejectedValueOnce(new Error("offline"));
    renderPage(); await fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    const title = screen.getByLabelText("Meeting title");
    fireEvent.change(title, { target: { value: "Other title" } });
    fireEvent.change(title, { target: { value: "Planning" } });
    fireEvent.click(screen.getByRole("button", { name: "Create meeting" }));
    await screen.findByText("At /meetings/meeting-1");
    expect(vi.mocked(meetingApi.submit).mock.calls[0][1]).toBe(vi.mocked(meetingApi.submit).mock.calls[1][1]);
  });
});
