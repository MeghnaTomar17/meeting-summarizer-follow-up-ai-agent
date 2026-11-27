import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "../utils/apiClient";
import { meetingApi, type MeetingSubmissionInput } from "./meetingApi";

vi.mock("../utils/apiClient", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));

describe("meeting submission API contract", () => {
  beforeEach(() => vi.resetAllMocks());

  it("reads the authenticated user's personal organization through the existing Gateway contract", async () => {
    const organization = {
      id: "00000000-0000-4000-8000-000000000001",
      name: "Personal workspace",
      role: "owner" as const,
      created_at: "2026-11-12T00:00:00Z",
    };
    vi.mocked(apiClient.get).mockResolvedValue(organization);

    await expect(meetingApi.getPersonalOrganization()).resolves.toEqual(organization);
    expect(apiClient.get).toHaveBeenCalledWith("organizations/personal");
  });

  it("uses the existing authenticated atomic submit route and idempotency header", async () => {
    const input: MeetingSubmissionInput = {
      meeting: {
        organization_id: "00000000-0000-4000-8000-000000000001",
        title: "Planning", participants: [],
      },
      transcript: { language: "en", segments: [{ index: 0, speaker: null, text: "Plan launch", start_ms: null, end_ms: null }] },
      requested_operations: ["summary", "tasks", "decisions", "follow_ups", "insights"],
    };
    vi.mocked(apiClient.post).mockResolvedValue({
      meeting_id: "meeting-1", transcript_id: "transcript-1", processing_status: "queued",
    });

    await expect(meetingApi.submit(input, "retry-stable-key")).resolves.toMatchObject({ meeting_id: "meeting-1" });
    expect(apiClient.post).toHaveBeenCalledWith("meetings/submit", input, {
      headers: { "Idempotency-Key": "retry-stable-key" },
    });
  });
});
