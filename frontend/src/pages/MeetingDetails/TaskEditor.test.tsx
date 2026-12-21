import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TaskEditor } from "./TaskEditor";
import { meetingApi, type ParticipantRecord, type TaskRecord } from "../../services/meetingApi";
import { ApiError } from "../../utils/apiClient";

vi.mock("../../services/meetingApi", () => ({ meetingApi: { listParticipants: vi.fn(), updateTask: vi.fn() } }));

const person = (id: string, name: string): ParticipantRecord => ({
  id, meeting_id: "m1", display_name: name, original_name: name, email: null, source: "meeting_form",
  identity_state: "unconfirmed", confirmed_at: null, name_corrected_at: null, aliases: [], version: 1,
  created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z",
});
const task: TaskRecord = {
  id: "t1", meeting_id: "m1", title: "Set up cost dashboard", description: null, assignee_id: null,
  suggested_assignee_name: "Ananya", assignee_participant_id: null, assignee_participant_name: null, version: 3,
  owner_edited_fields: [], due_at: "2026-12-27T18:29:59.999999Z", status: "open",
  created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:00:00Z",
};

function setup(overrides: Partial<TaskRecord> = {}, zone: string | null = "Asia/Kolkata") {
  const onSaved = vi.fn(); const onCancel = vi.fn(); const onReload = vi.fn();
  render(<TaskEditor task={{ ...task, ...overrides }} zone={zone} onSaved={onSaved} onCancel={onCancel} onReload={onReload} />);
  return { onSaved, onCancel, onReload };
}
const save = () => fireEvent.click(screen.getByRole("button", { name: "Save" }));

describe("TaskEditor", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(meetingApi.listParticipants).mockResolvedValue({ items: [person("p1", "Ananya"), person("p2", "Dev")] });
  });

  it("offers only this meeting's participants and frames the AI suggestion as unverified", async () => {
    setup();
    const select = await screen.findByLabelText("Assignee");
    await waitFor(() => expect(select).toBeEnabled());
    expect(Array.from((select as HTMLSelectElement).options).map((option) => option.text)).toEqual(
      ["Unassigned", "Ananya (matches the AI suggestion)", "Dev"]);
    expect(select).toHaveValue("");  // nothing is pre-confirmed from the suggestion
    expect(screen.getByText(/The AI suggested “Ananya”/)).toHaveTextContent("Choosing a participant is your confirmation");
    expect(meetingApi.listParticipants).toHaveBeenCalledWith("m1");
  });

  it("sends only the changed field with the version the form was opened on", async () => {
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...task, version: 4, assignee_participant_id: "p2", assignee_participant_name: "Dev" });
    const { onSaved } = setup();
    await waitFor(() => expect(screen.getByLabelText("Assignee")).toBeEnabled());
    fireEvent.change(screen.getByLabelText("Assignee"), { target: { value: "p2" } });
    save();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(meetingApi.updateTask).toHaveBeenCalledWith("m1", "t1", { expected_version: 3, assignee_participant_id: "p2" });
  });

  it("can unassign an assigned task", async () => {
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...task, version: 4 });
    setup({ assignee_participant_id: "p2", assignee_participant_name: "Dev" });
    await waitFor(() => expect(screen.getByLabelText("Assignee")).toHaveValue("p2"));
    fireEvent.change(screen.getByLabelText("Assignee"), { target: { value: "" } });
    save();
    await waitFor(() => expect(meetingApi.updateTask).toHaveBeenCalled());
    expect(meetingApi.updateTask).toHaveBeenCalledWith("m1", "t1", { expected_version: 3, assignee_participant_id: null });
  });

  it("lets the owner reject an AI suggestion with an explicit unassignment", async () => {
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...task, version: 4, suggested_assignee_name: null });
    setup({ assignee_participant_id: null, suggested_assignee_name: "Ananya" });
    await waitFor(() => expect(screen.getByLabelText("Assignee")).toBeEnabled());
    save();
    expect(screen.getByRole("alert")).toHaveTextContent("No changes to save.");  // nothing decided yet
    fireEvent.click(screen.getByLabelText(/Leave unassigned/));
    save();
    await waitFor(() => expect(meetingApi.updateTask).toHaveBeenCalled());
    expect(meetingApi.updateTask).toHaveBeenCalledWith("m1", "t1", { expected_version: 3, assignee_participant_id: null });
  });

  it("prefills the deadline in the meeting zone, keeps date-only date-only and sends nothing unchanged", () => {
    setup();
    expect(screen.getByLabelText("Date")).toHaveValue("2026-12-27");
    expect(screen.getByLabelText("Time (optional)")).toHaveValue("");
    save();
    expect(screen.getByRole("alert")).toHaveTextContent("No changes to save.");
    expect(meetingApi.updateTask).not.toHaveBeenCalled();
  });

  it("prefills an explicit clock time and sends a structured deadline when edited", async () => {
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...task, version: 4 });
    setup({ due_at: "2026-12-22T11:30:00Z" });
    expect(screen.getByLabelText("Date")).toHaveValue("2026-12-22");
    expect(screen.getByLabelText("Time (optional)")).toHaveValue("17:00");
    fireEvent.change(screen.getByLabelText("Time (optional)"), { target: { value: "09:30" } });
    save();
    await waitFor(() => expect(meetingApi.updateTask).toHaveBeenCalled());
    expect(meetingApi.updateTask).toHaveBeenCalledWith("m1", "t1", { expected_version: 3, due: { day: "2026-12-22", at: "09:30" } });
  });

  it("clears a deadline explicitly and sends a date-only deadline without a time", async () => {
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...task, version: 4 });
    setup({ due_at: "2026-12-22T11:30:00Z" });
    fireEvent.click(screen.getByRole("button", { name: "Clear deadline" }));
    save();
    await waitFor(() => expect(meetingApi.updateTask).toHaveBeenCalledTimes(1));
    expect(meetingApi.updateTask).toHaveBeenLastCalledWith("m1", "t1", { expected_version: 3, due: null });
  });

  it("refuses a time without a date and a blank title before any request", () => {
    setup({ due_at: null });
    fireEvent.change(screen.getByLabelText("Time (optional)"), { target: { value: "17:00" } });
    save();
    expect(screen.getByRole("alert")).toHaveTextContent("Choose a date for the time");
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "  " } });
    save();
    expect(screen.getByRole("alert")).toHaveTextContent("Enter a task title.");
    expect(meetingApi.updateTask).not.toHaveBeenCalled();
  });

  it("locks the deadline when the meeting has no timezone instead of guessing one", () => {
    setup({}, null);
    expect(screen.getByLabelText("Date")).toBeDisabled();
    expect(screen.getByText("Set a timezone for this meeting before editing deadlines.")).toBeInTheDocument();
  });

  it("explains a stale save and offers a reload without losing the typed text", async () => {
    vi.mocked(meetingApi.updateTask).mockRejectedValue(new ApiError("This task was changed elsewhere. Reload and try again.", 409, "CONFLICT"));
    const { onReload } = setup();
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Renamed" } });
    save();
    expect(await screen.findByRole("alert")).toHaveTextContent("changed elsewhere");
    expect(screen.getByLabelText("Title")).toHaveValue("Renamed");
    fireEvent.click(screen.getByRole("button", { name: "Reload tasks" }));
    expect(onReload).toHaveBeenCalledOnce();
  });

  it("shows a generic message for unexpected failures without leaking details", async () => {
    vi.mocked(meetingApi.updateTask).mockRejectedValue(new ApiError("SQL exploded: secret", 500, "INTERNAL"));
    setup();
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Renamed" } });
    save();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn’t save this task");
    expect(alert).not.toHaveTextContent("secret");
  });

  it("still allows other edits when participants cannot be loaded, and can be cancelled", async () => {
    vi.mocked(meetingApi.listParticipants).mockRejectedValue(new Error("offline"));
    const { onCancel } = setup();
    expect(await screen.findByText(/Participants couldn’t be loaded/)).toBeInTheDocument();
    expect(screen.getByLabelText("Assignee")).toBeDisabled();
    expect(screen.getByLabelText("Title")).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it("points to the Participants tab when the meeting has none", async () => {
    vi.mocked(meetingApi.listParticipants).mockResolvedValue({ items: [] });
    setup();
    expect(await screen.findByText(/no participants yet/)).toBeInTheDocument();
  });

  it("is fully keyboard operable: logical tab order and Enter saves", async () => {
    vi.mocked(meetingApi.updateTask).mockResolvedValue({ ...task, version: 4, title: "Renamed" });
    const user = userEvent.setup({ delay: null });
    const { onSaved } = setup();
    await waitFor(() => expect(screen.getByLabelText("Assignee")).toBeEnabled());
    const order = ["Title", "Description (optional)", "Assignee", /Leave unassigned/, "Date", "Time (optional)"];
    await user.click(screen.getByLabelText("Title"));
    for (const [index, label] of order.entries()) {
      expect(screen.getByLabelText(label as string)).toHaveFocus();
      if (index < order.length - 1) await user.tab();
    }
    await user.tab();
    expect(screen.getByRole("button", { name: "Clear deadline" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Save" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();
    await user.click(screen.getByLabelText("Title"));
    await user.clear(screen.getByLabelText("Title"));
    await user.type(screen.getByLabelText("Title"), "Renamed{Enter}");
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(meetingApi.updateTask).toHaveBeenCalledWith("m1", "t1", { expected_version: 3, title: "Renamed" });
  }, 20000);

  it("focuses the title on open and saves against the version it was opened on", async () => {
    vi.mocked(meetingApi.updateTask).mockRejectedValue(new ApiError("This task was changed elsewhere. Reload and try again.", 409, "CONFLICT"));
    const onReload = vi.fn();
    const { rerender } = render(<TaskEditor task={task} zone="Asia/Kolkata" onSaved={vi.fn()} onCancel={vi.fn()} onReload={onReload} />);
    expect(screen.getByLabelText("Title")).toHaveFocus();
    // The task is changed elsewhere while the form is open (new version, new title).
    rerender(<TaskEditor task={{ ...task, version: 9, title: "Changed in another tab" }} zone="Asia/Kolkata" onSaved={vi.fn()} onCancel={vi.fn()} onReload={onReload} />);
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Mine" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByRole("alert");
    // It still saved against the version it was opened on, so the server can refuse it.
    expect(meetingApi.updateTask).toHaveBeenCalledWith("m1", "t1", { expected_version: 3, title: "Mine" });
  });

  it("announces problems through alert regions tied to the form and exposes it as a named form", () => {
    setup();
    expect(screen.getByRole("form", { name: "Edit task Set up cost dashboard" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Enter a task title.");
    expect(screen.getByLabelText("Title")).toHaveAttribute("aria-invalid", "true");
  });
});
