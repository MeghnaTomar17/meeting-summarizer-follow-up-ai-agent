import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import SettingsPage from "./index";
import { meetingApi } from "../../services/meetingApi";

const auth = vi.hoisted(() => ({ user: { id: "user-id", email: "owner@example.test", created_at: "2026-01-01T00:00:00Z" }, updateProfile: vi.fn(), logout: vi.fn() }));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => auth }));
vi.mock("../../services/meetingApi", async () => {
  const actual = await vi.importActual<typeof import("../../services/meetingApi")>("../../services/meetingApi");
  return { ...actual, meetingApi: { ...actual.meetingApi, getPersonalOrganization: vi.fn() } };
});

describe("SettingsPage", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    auth.user.email = "owner@example.test";
    vi.mocked(meetingApi.getPersonalOrganization).mockResolvedValue({ id: "internal-org-id", name: "Owner workspace", role: "owner", created_at: "2026-01-01T00:00:00Z" });
    auth.updateProfile.mockResolvedValue({ ...auth.user });
  });
  it("shows supported account and workspace data without displaying internal IDs", async () => {
    render(<SettingsPage />);
    expect(await screen.findByText("Owner workspace")).toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toHaveValue("owner@example.test");
    expect(screen.queryByText("internal-org-id")).not.toBeInTheDocument();
    expect(screen.getByText(/Preference controls are not available/)).toBeInTheDocument();
  });
  it("updates the supported profile field and reports success", async () => {
    render(<SettingsPage />);
    const input = screen.getByLabelText("Email address");
    fireEvent.change(input, { target: { value: "updated@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByText("Profile updated.")).toBeInTheDocument();
    expect(auth.updateProfile).toHaveBeenCalledWith({ email: "updated@example.test" });
  });
  it("validates profile email and reports API failures safely", async () => {
    render(<SettingsPage />);
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "bad" } });
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("valid email");
    expect(auth.updateProfile).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "valid@example.test" } });
    auth.updateProfile.mockRejectedValueOnce(new Error("private backend detail"));
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unable to update your profile");
    expect(screen.queryByText("private backend detail")).not.toBeInTheDocument();
  });
  it("keeps account settings usable when workspace lookup fails", async () => {
    vi.mocked(meetingApi.getPersonalOrganization).mockRejectedValueOnce(new Error("network"));
    render(<SettingsPage />);
    expect(await screen.findByText("Workspace unavailable")).toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toBeInTheDocument();
  });
});
