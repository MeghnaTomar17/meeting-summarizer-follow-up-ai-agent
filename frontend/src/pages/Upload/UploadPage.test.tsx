import { beforeEach, describe, expect, it, vi } from "vitest";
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
    vi.mocked(meetingApi.getPersonalOrganization).mockResolvedValue(organization);
    vi.mocked(meetingApi.submit).mockResolvedValue(receipt());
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
    expect(screen.getByRole("button", { name: "Create meeting and submit transcript" })).toBeDisabled();
    await act(async () => resolveOrganization(organization));
    expect(await screen.findByText("Personal workspace")).toBeInTheDocument();
  });

  it("explains an expired authentication session and prevents submission", async () => {
    vi.mocked(meetingApi.getPersonalOrganization).mockRejectedValue(new ApiError("Unauthorized", 401, "UNAUTHORIZED"));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Your session has expired");
    expect(screen.getByRole("button", { name: "Create meeting and submit transcript" })).toBeDisabled();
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
    expect(screen.getByRole("button", { name: "Create meeting and submit transcript" })).toBeDisabled();
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("validates manual JSON segments before submitting", async () => {
    renderPage(); await fillRequiredFields();
    fireEvent.change(screen.getByLabelText("Transcript segments (JSON)"), { target: { value: "not json" } });
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("JSON");
    expect(meetingApi.submit).not.toHaveBeenCalled();
  });

  it("submits manual JSON through the atomic endpoint without client-supplied owner identity", async () => {
    renderPage(); await fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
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
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
    await screen.findByText("At /meetings/meeting-1");
    expect(vi.mocked(meetingApi.submit).mock.calls[0][0].transcript.segments[0]).toMatchObject({ text: "A decision.", start_ms: 1000, end_ms: 2000 });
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
    const button = screen.getByRole("button", { name: "Create meeting and submit transcript" });
    fireEvent.click(button); fireEvent.click(button);
    expect(meetingApi.submit).toHaveBeenCalledTimes(1);
    resolve(receipt());
    expect(await screen.findByText("At /meetings/meeting-1")).toBeInTheDocument();
  });

  it("reuses its idempotency key after an ambiguous network failure", async () => {
    vi.mocked(meetingApi.submit).mockRejectedValueOnce(new Error("offline"));
    renderPage(); await fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("reuse the same submission key");
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
    await screen.findByText("At /meetings/meeting-1");
    expect(meetingApi.submit).toHaveBeenCalledTimes(2);
    expect(vi.mocked(meetingApi.submit).mock.calls[0][1]).toBe(vi.mocked(meetingApi.submit).mock.calls[1][1]);
  });

  it("reuses a payload's key if the user edits and restores the same content", async () => {
    vi.mocked(meetingApi.submit).mockRejectedValueOnce(new Error("offline"));
    renderPage(); await fillRequiredFields();
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    const title = screen.getByLabelText("Meeting title");
    fireEvent.change(title, { target: { value: "Other title" } });
    fireEvent.change(title, { target: { value: "Planning" } });
    fireEvent.click(screen.getByRole("button", { name: "Create meeting and submit transcript" }));
    await screen.findByText("At /meetings/meeting-1");
    expect(vi.mocked(meetingApi.submit).mock.calls[0][1]).toBe(vi.mocked(meetingApi.submit).mock.calls[1][1]);
  });
});
