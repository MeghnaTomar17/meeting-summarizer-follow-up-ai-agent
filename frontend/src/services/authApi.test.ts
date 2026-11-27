import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "../utils/apiClient";
import { authApi } from "./authApi";

vi.mock("../utils/apiClient", () => ({ apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } }));

describe("authApi profile contract", () => {
  beforeEach(() => vi.resetAllMocks());
  it("updates only the authenticated user's supported email field", async () => {
    const updated = { id: "user-1", email: "new@example.test", created_at: "2026-01-01T00:00:00Z" };
    vi.mocked(apiClient.patch).mockResolvedValue(updated);
    await expect(authApi.updateProfile({ email: updated.email })).resolves.toEqual(updated);
    expect(apiClient.patch).toHaveBeenCalledWith("/users/me", { email: updated.email });
  });
});
