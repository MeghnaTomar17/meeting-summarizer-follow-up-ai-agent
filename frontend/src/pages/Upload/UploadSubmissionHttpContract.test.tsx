import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import UploadPage from "./index";
import { clearAuthTokens, setAuthTokens } from "../../utils/apiClient";

describe("offline transcript import HTTP contract", () => {
  beforeEach(() => {
    clearAuthTokens();
    setAuthTokens({ access_token: "unit-test-access-token", refresh_token: "unit-test-refresh-token", token_type: "bearer" });
  });
  afterEach(() => {
    clearAuthTokens();
    vi.unstubAllGlobals();
  });

  it("parses a local VTT and sends authenticated atomic JSON through the actual API client", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({
        id: "00000000-0000-4000-8000-000000000001",
        name: "Personal workspace",
        role: "owner",
        created_at: "2026-11-12T00:00:00Z",
      }), { status: 200, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        meeting_id: "meeting-42", transcript_id: "transcript-42", processing_status: "queued",
      }), { status: 201, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    render(<MemoryRouter initialEntries={["/upload"]}><Routes>
      <Route path="/upload" element={<UploadPage />} />
      <Route path="/meetings/:meetingId" element={<p>Submitted meeting</p>} />
    </Routes></MemoryRouter>);

    fireEvent.change(screen.getByLabelText("Meeting title"), { target: { value: "Contract test" } });
    fireEvent.change(screen.getByLabelText("Meeting timezone (IANA, optional)"), { target: { value: "Asia/Kolkata" } });
    fireEvent.change(screen.getByLabelText("Transcript file (.txt, .vtt, .srt, .json)"), {
      target: { files: [new File(["WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nFinalize launch."], "launch.vtt")] },
    });
    const submitButton = await screen.findByRole("button", { name: "Create meeting and submit transcript" });
    await vi.waitFor(() => expect(submitButton).toBeEnabled());
    fireEvent.click(submitButton);
    expect(await screen.findByText("Submitted meeting")).toBeInTheDocument();

    expect(fetchMock).toHaveBeenCalledTimes(2);
    const [organizationUrl, organizationRequest] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(organizationUrl).toBe("/api/v1/organizations/personal");
    expect(organizationRequest.method).toBe("GET");
    expect(new Headers(organizationRequest.headers).get("Authorization")).toBe("Bearer unit-test-access-token");
    const [url, request] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(url).toBe("/api/v1/meetings/submit");
    expect(request.method).toBe("POST");
    const headers = new Headers(request.headers);
    expect(headers.get("Authorization")).toBe("Bearer unit-test-access-token");
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("Idempotency-Key")).toBeTruthy();
    const body = JSON.parse(String(request.body)) as Record<string, unknown>;
    expect(body).toMatchObject({
      meeting: { organization_id: "00000000-0000-4000-8000-000000000001", title: "Contract test", timezone_name: "Asia/Kolkata" },
      transcript: { language: "en", segments: [{ index: 0, speaker: null, text: "Finalize launch.", start_ms: 1000, end_ms: 2000 }] },
      requested_operations: ["summary", "tasks", "decisions", "follow_ups", "insights"],
    });
    expect(body).not.toHaveProperty("owner_id");
  });
});
