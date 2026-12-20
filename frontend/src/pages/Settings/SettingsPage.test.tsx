import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { authApi } from "../../services/authApi";
vi.mock("../../services/authApi", () => ({ authApi: {connection:vi.fn(), gmail:vi.fn(), disconnect:vi.fn()} }));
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
    vi.mocked(authApi.connection).mockResolvedValue({connected:false});
    auth.user.email = "owner@example.test";
    vi.mocked(meetingApi.getPersonalOrganization).mockResolvedValue({ id: "internal-org-id", name: "Owner workspace", role: "owner", created_at: "2026-01-01T00:00:00Z" });
    auth.updateProfile.mockResolvedValue({ ...auth.user });
  });
  it("connects and disconnects Gmail independently", async () => {
    vi.mocked(authApi.gmail).mockResolvedValue({connected:true});
    vi.mocked(authApi.disconnect).mockResolvedValue({connected:false,revoked:true});
    render(<SettingsPage />);
    await screen.findByText("Gmail disconnected");
    fireEvent.click(screen.getByText("Connect Gmail"));
    fireEvent.click(await screen.findByText("Disconnect Gmail"));
    fireEvent.click(screen.getByText("Cancel"));
    expect(authApi.disconnect).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Disconnect Gmail"));
    fireEvent.click(screen.getByText("Disconnect"));
    await screen.findByText("Gmail disconnected");
    expect(auth.logout).not.toHaveBeenCalled();
  });
  it("shows supported account and workspace data without displaying internal IDs", async () => {
    render(<SettingsPage />);
    expect(await screen.findByText("Owner workspace")).toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toHaveTextContent("owner@example.test");
    expect(screen.queryByText("internal-org-id")).not.toBeInTheDocument();
    expect(screen.queryByText(/Preference controls/)).toBeNull();
  });
  it("does not let profile edits rebind the verified identity", async () => {
    render(<SettingsPage />);
    await screen.findByText("Owner workspace");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText("Save profile")).not.toBeInTheDocument();
  });
  it("keeps account settings usable when workspace lookup fails", async () => {
    vi.mocked(meetingApi.getPersonalOrganization).mockRejectedValueOnce(new Error("network"));
    render(<SettingsPage />);
    expect(await screen.findByText("Workspace unavailable")).toBeInTheDocument();
    expect(screen.getByLabelText("Email address")).toBeInTheDocument();
  });
});
