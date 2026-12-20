import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RecipientHelper } from "./RecipientHelper";
import { appendAddress, resolveSuggestion } from "./recipientResolution";
import { meetingApi, type ParticipantRecord } from "../../services/meetingApi";

vi.mock("../../services/meetingApi", () => ({ meetingApi: { listParticipants: vi.fn() } }));

const person = (name: string, extra: Partial<ParticipantRecord> = {}): ParticipantRecord => ({
  id: name, meeting_id: "m1", display_name: name, original_name: name, email: null, source: "meeting_form",
  identity_state: "unconfirmed", confirmed_at: null, name_corrected_at: null, aliases: [], version: 1,
  created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z", ...extra,
});
const confirmed = (name: string, email: string) => person(name, { email, identity_state: "confirmed", confirmed_at: "2026-12-20T11:00:00Z" });

describe("resolveSuggestion", () => {
  it("offers an address only when the transcript stated it or the owner confirmed it on a participant", () => {
    expect(resolveSuggestion({ name: "Rohan", email: "rohan@x.com" }, [])).toMatchObject({ kind: "address", email: "rohan@x.com" });
    expect(resolveSuggestion({ name: "priya mehta" }, [confirmed("Priya Mehta", "priya@x.com")]))
      .toMatchObject({ kind: "participant", email: "priya@x.com", participant: "Priya Mehta" });
  });
  it("never turns a name into an address", () => {
    for (const people of [[], [person("Priya")], [person("Priya", { email: "priya@x.com" })]]) {
      const result = resolveSuggestion({ name: "Priya" }, people);
      expect("email" in result).toBe(false);
    }
  });
  it("explains why each unresolved case is unresolved", () => {
    expect(resolveSuggestion({ name: "Priya" }, [person("Priya")]).kind).toBe("participant-no-email");
    expect(resolveSuggestion({ name: "Priya" }, [person("Priya", { email: "p@x.com" })]).kind).toBe("participant-unconfirmed");
    expect(resolveSuggestion({ name: "Priya" }, [person("Priya"), person("PRIYA ")]).kind).toBe("ambiguous");
    expect(resolveSuggestion({ name: "Neha" }, [person("Priya")]).kind).toBe("unresolved");
    expect(resolveSuggestion({}, []).kind).toBe("unresolved");
  });
  it("matches on a merged alias or the original name too", () => {
    expect(resolveSuggestion({ name: "P. Mehta" }, [confirmed("Priya Mehta", "p@x.com", )].map((p) => ({ ...p, aliases: ["P. Mehta"] }))).kind).toBe("participant");
    expect(resolveSuggestion({ name: "Priya M" }, [{ ...confirmed("Priya Mehta", "p@x.com"), original_name: "Priya M" }]).kind).toBe("participant");
  });
  it("appends without duplicates, ignoring case", () => {
    expect(appendAddress("", "a@x.com")).toBe("a@x.com");
    expect(appendAddress("a@x.com", "B@x.com")).toBe("a@x.com, B@x.com");
    expect(appendAddress("a@x.com, b@x.com", "A@X.com")).toBe("a@x.com, b@x.com");
  });
});

describe("RecipientHelper", () => {
  beforeEach(() => { vi.resetAllMocks(); });

  it("fills the recipient field only when the owner clicks, using confirmed addresses", async () => {
    vi.mocked(meetingApi.listParticipants).mockResolvedValue({ items: [confirmed("Priya Mehta", "priya@x.com"), person("Rohan")] });
    const onChange = vi.fn();
    render(<RecipientHelper meetingId="m1" suggestions={[{ name: "Priya Mehta" }, { name: "Rohan" }, { name: "Neha" }]} value="" onChange={onChange} />);
    await screen.findByText("Confirmed address of participant Priya Mehta.");
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText(/Rohan is a participant but has no email/)).toBeInTheDocument();
    expect(screen.getByText(/No address known for Neha/)).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Add priya@x.com to recipients" }));
    expect(onChange).toHaveBeenCalledWith("priya@x.com");
  });

  it("still offers transcript addresses when participants cannot load", async () => {
    vi.mocked(meetingApi.listParticipants).mockRejectedValue(new Error("offline"));
    render(<RecipientHelper meetingId="m1" suggestions={[{ name: "Rohan", email: "rohan@x.com" }]} value="" onChange={() => {}} />);
    expect(await screen.findByText(/Participants couldn’t be loaded/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Add rohan@x.com to recipients" })).toBeInTheDocument());
  });

  it("explains an unresolved draft that has no suggestions at all", () => {
    vi.mocked(meetingApi.listParticipants).mockResolvedValue({ items: [] });
    render(<RecipientHelper meetingId="m1" suggestions={[]} value="" onChange={() => {}} />);
    expect(screen.getByText(/no suggested recipient/)).toBeInTheDocument();
  });
});
