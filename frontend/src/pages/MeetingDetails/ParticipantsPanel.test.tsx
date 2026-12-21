import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ParticipantsPanel } from "./ParticipantsPanel";
import { meetingApi, type ParticipantRecord } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";

vi.mock("../../services/meetingApi", () => ({
  meetingApi: {
    addParticipant: vi.fn(), updateParticipant: vi.fn(), participantImpact: vi.fn(),
    mergeParticipant: vi.fn(), removeParticipant: vi.fn(),
  },
}));

function person(overrides: Partial<ParticipantRecord> = {}): ParticipantRecord {
  return {
    id: "p1", meeting_id: "m1", display_name: "Priya", original_name: "Priya", email: null, source: "meeting_form",
    identity_state: "unconfirmed", confirmed_at: null, name_corrected_at: null, aliases: [], version: 1,
    created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z", ...overrides,
  };
}
const priya = person();
const aarav = person({ id: "p2", display_name: "Aarav", original_name: "Aarav", email: "aarav@example.com", identity_state: "confirmed", confirmed_at: "2026-12-20T11:00:00Z" });

function renderPanel(items = [priya, aarav], onReload = vi.fn()) {
  render(<ParticipantsPanel meetingId="m1" initial={items} onReload={onReload} />);
  return onReload;
}
const row = (name: string) => screen.getByText(name, { selector: "strong" }).closest("li") as HTMLElement;

describe("ParticipantsPanel", () => {
  beforeEach(() => { vi.resetAllMocks(); });

  it("shows identity state, email, provenance and never invents an address", () => {
    renderPanel([priya, person({ id: "p3", display_name: "Priya Mehta", original_name: "Priya M", aliases: ["P. Mehta"], source: "owner_added" }), aarav]);
    expect(within(row("Priya")).getByText("Unconfirmed")).toBeInTheDocument();
    expect(within(row("Priya")).getByText("No email address")).toBeInTheDocument();
    expect(within(row("Aarav")).getByText("Confirmed")).toBeInTheDocument();
    expect(within(row("Aarav")).getByText("aarav@example.com")).toBeInTheDocument();
    expect(within(row("Priya Mehta")).getByText("Originally listed as “Priya M”")).toBeInTheDocument();
    expect(within(row("Priya Mehta")).getByText("Also known as: P. Mehta")).toBeInTheDocument();
    expect(within(row("Priya Mehta")).getByText("Added by you")).toBeInTheDocument();
  });

  it("shows an empty state that still lets the owner add someone", () => {
    renderPanel([]);
    expect(screen.getByText("No participants listed yet.")).toBeInTheDocument();
    expect(screen.getByRole("form", { name: "Add participant" })).toBeInTheDocument();
  });

  it("validates, adds and clears the add form", async () => {
    vi.mocked(meetingApi.addParticipant).mockResolvedValue(person({ id: "p9", display_name: "Neha Verma", original_name: "Neha Verma", email: "neha@example.com", source: "owner_added" }));
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Add participant" }));
    expect(await screen.findByText("Enter the participant’s name.")).toBeInTheDocument();
    expect(meetingApi.addParticipant).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: " Neha Verma " } });
    fireEvent.change(screen.getByLabelText("Email (optional)"), { target: { value: "neha@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Add participant" }));
    expect(await screen.findByText("Neha added.".replace("Neha", "Neha Verma"))).toBeInTheDocument();
    expect(meetingApi.addParticipant).toHaveBeenCalledWith("m1", { display_name: "Neha Verma", email: "neha@example.com" });
    expect(screen.getByLabelText("Name")).toHaveValue("");
  });

  it("sends only what changed with the version, and withdraws confirmation when the email changes", async () => {
    vi.mocked(meetingApi.updateParticipant).mockResolvedValue({ ...aarav, email: "aarav@new.example", identity_state: "unconfirmed", confirmed_at: null, version: 2 });
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Edit Aarav" }));
    const form = within(screen.getByRole("form", { name: "Edit Aarav" }));
    const box = form.getByLabelText("I confirm this person and email are correct");
    expect(box).toBeChecked();  // confirmed for the current address
    fireEvent.change(form.getByLabelText("Email (optional)"), { target: { value: "aarav@new.example" } });
    // Changing the address withdraws the confirmation by default; it is never carried over silently.
    expect(box).not.toBeChecked();
    expect(form.getByText(/Tick the box to confirm the new address/)).toBeInTheDocument();
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Aarav saved.")).toBeInTheDocument();
    expect(meetingApi.updateParticipant).toHaveBeenCalledWith("m1", "p2", { expected_version: 1, email: "aarav@new.example", confirmed: false });
    expect(within(row("Aarav")).getByText("Unconfirmed")).toBeInTheDocument();
  });

  it("confirms a changed address only when the owner ticks the box again", async () => {
    vi.mocked(meetingApi.updateParticipant).mockResolvedValue({ ...aarav, email: "aarav@new.example", version: 2 });
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Edit Aarav" }));
    const form = within(screen.getByRole("form", { name: "Edit Aarav" }));
    fireEvent.change(form.getByLabelText("Email (optional)"), { target: { value: "aarav@new.example" } });
    fireEvent.click(form.getByLabelText("I confirm this person and email are correct"));
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    await screen.findByText("Aarav saved.");
    expect(meetingApi.updateParticipant).toHaveBeenCalledWith("m1", "p2", { expected_version: 1, email: "aarav@new.example", confirmed: true });
  });

  it("moves focus into the editor and back to its trigger", async () => {
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Edit Priya" }));
    const form = within(screen.getByRole("form", { name: "Edit Priya" }));
    await waitFor(() => expect(form.getByLabelText("Name")).toHaveFocus());
    fireEvent.click(form.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Edit Priya" })).toHaveFocus());
  });

  it("refuses an empty edit locally and can be cancelled", () => {
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Edit Priya" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByText("No changes to save.")).toBeInTheDocument();
    expect(meetingApi.updateParticipant).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("form", { name: "Edit Priya" })).toBeNull();
  });

  it("confirms an identity explicitly", async () => {
    vi.mocked(meetingApi.updateParticipant).mockResolvedValue({ ...priya, identity_state: "confirmed", confirmed_at: "2026-12-20T12:00:00Z", version: 2 });
    renderPanel();
    expect(screen.queryByRole("button", { name: "Confirm identity of Aarav" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Confirm identity of Priya" }));
    expect(await screen.findByText("Priya confirmed.")).toBeInTheDocument();
    expect(meetingApi.updateParticipant).toHaveBeenCalledWith("m1", "p1", { expected_version: 1, confirmed: true });
    expect(within(row("Priya")).getByText("Confirmed")).toBeInTheDocument();
  });

  it("explains a stale edit, keeps the user's place and offers a reload", async () => {
    vi.mocked(meetingApi.updateParticipant).mockRejectedValue(new ApiError("This participant was changed elsewhere. Reload and try again.", 409, "CONFLICT"));
    const onReload = renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Edit Priya" }));
    const form = within(screen.getByRole("form", { name: "Edit Priya" }));
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "Priya M" } });
    fireEvent.click(form.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed elsewhere");
    expect(form.getByLabelText("Name")).toHaveValue("Priya M");
    fireEvent.click(screen.getByRole("button", { name: "Reload participants" }));
    expect(onReload).toHaveBeenCalledOnce();
  });

  it("shows a generic message for unexpected failures without leaking details", async () => {
    vi.mocked(meetingApi.updateParticipant).mockRejectedValue(new ApiError("SQL exploded: secret", 500, "INTERNAL"));
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Confirm identity of Priya" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn’t confirm this participant");
    expect(alert).not.toHaveTextContent("secret");
  });

  it("shows the task impact before removing and unassigns only on confirmation", async () => {
    vi.mocked(meetingApi.participantImpact).mockResolvedValue({ participant_id: "p1", assigned_tasks: 2 });
    vi.mocked(meetingApi.removeParticipant).mockResolvedValue({ removed_participant_id: "p1", unassigned_tasks: 2 });
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Remove Priya" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("2 tasks are assigned to this participant");
    expect(dialog).toHaveTextContent("original AI suggestion stays visible");
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove participant" }));
    await waitFor(() => expect(screen.queryByText("Priya", { selector: "strong" })).toBeNull());
    expect(meetingApi.removeParticipant).toHaveBeenCalledWith("m1", "p1", true, 1);
    expect(screen.getByText("Priya removed.")).toBeInTheDocument();
  });

  it("removes an unreferenced participant without an unassign acknowledgement, and Cancel changes nothing", async () => {
    vi.mocked(meetingApi.participantImpact).mockResolvedValue({ participant_id: "p2", assigned_tasks: 0 });
    vi.mocked(meetingApi.removeParticipant).mockResolvedValue({ removed_participant_id: "p2", unassigned_tasks: 0 });
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Remove Aarav" }));
    let dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("No tasks are assigned");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(meetingApi.removeParticipant).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove Aarav" }));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove participant" }));
    await waitFor(() => expect(meetingApi.removeParticipant).toHaveBeenCalledWith("m1", "p2", false, 1));
  });

  it("merges only after an explicit choice and passes both versions", async () => {
    vi.mocked(meetingApi.mergeParticipant).mockResolvedValue({ participant: { ...aarav, aliases: ["Priya"], version: 2 }, merged_participant_id: "p1", reassigned_tasks: 1 });
    renderPanel();
    fireEvent.click(screen.getByRole("button", { name: "Merge Priya into another participant" }));
    const submit = screen.getByRole("button", { name: "Merge" });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Merge into"), { target: { value: "p2" } });
    expect(screen.getByText(/kept as an alias of “Aarav”/)).toBeInTheDocument();
    fireEvent.click(submit);
    expect(await screen.findByText("Merged into Aarav; 1 task(s) moved.")).toBeInTheDocument();
    expect(meetingApi.mergeParticipant).toHaveBeenCalledWith("m1", "p1", { into_participant_id: "p2", expected_version: 1, target_expected_version: 1 });
    expect(screen.queryByText("Priya", { selector: "strong" })).toBeNull();
    expect(within(row("Aarav")).getByText("Also known as: Priya")).toBeInTheDocument();
  });

  it("offers no merge when there is only one participant", () => {
    renderPanel([priya]);
    expect(screen.queryByRole("button", { name: /Merge Priya/ })).toBeNull();
  });

  it("adds a participant from the keyboard and closes the remove dialog with Escape", async () => {
    vi.mocked(meetingApi.addParticipant).mockResolvedValue(person({ id: "p9", display_name: "Neha Verma", original_name: "Neha Verma", source: "owner_added" }));
    vi.mocked(meetingApi.participantImpact).mockResolvedValue({ participant_id: "p1", assigned_tasks: 0 });
    const user = userEvent.setup({ delay: null });
    renderPanel();
    await user.click(screen.getByLabelText("Name"));
    await user.type(screen.getByLabelText("Name"), "Neha Verma{Enter}");
    expect(await screen.findByText("Neha Verma added.")).toBeInTheDocument();
    expect(meetingApi.addParticipant).toHaveBeenCalledWith("m1", { display_name: "Neha Verma" });
    await user.click(screen.getByRole("button", { name: "Remove Priya" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(meetingApi.removeParticipant).not.toHaveBeenCalled();
  });
});
