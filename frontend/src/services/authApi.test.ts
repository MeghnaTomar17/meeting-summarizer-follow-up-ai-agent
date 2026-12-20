import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient } from "../utils/apiClient";
import { authApi } from "./authApi";

vi.mock("../utils/apiClient", () => ({ apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } }));

describe("authApi profile contract", () => {
  beforeEach(() => vi.resetAllMocks());
  it("rejects an unexpected OAuth server before navigating", async () => {
    const replace = vi.fn();
    const popup = vi.spyOn(window,"open").mockReturnValue({location:{replace}, close:vi.fn()} as unknown as Window);
    vi.mocked(apiClient.post).mockResolvedValue({url:"https://untrusted.invalid/"});
    await expect(authApi.login()).rejects.toThrow("Invalid authorization origin");
    expect(replace).not.toHaveBeenCalled();
    popup.mockRestore();
  });
});
