import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../../context/AuthContext";
import { authApi } from "../../services/authApi";
import AuthPage from "./index";
import { ProtectedLayout } from "../../routes";
import { clearAuthTokens } from "../../utils/apiClient";

vi.mock("../../services/authApi", () => ({
  authApi: {
    login: vi.fn(),
    me: vi.fn(),
    logout: vi.fn(),
  },
}));

const mockedAuthApi = vi.mocked(authApi);
const userProfile = { id: "user-1", email: "person@example.com", created_at: "2026-01-01T00:00:00Z" };

function renderAt(path: string) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/login" element={<AuthPage mode="login" />} />
          <Route path="/signup" element={<AuthPage mode="signup" />} />
          <Route element={<ProtectedLayout />}>
            <Route path="/dashboard" element={<h1>Protected dashboard</h1>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  clearAuthTokens();
});

describe("authentication pages and routing", () => {
  it.each(["/login", "/signup"])("only offers Google on %s", async path => {
    renderAt(path);
    expect(screen.queryByLabelText(/password/i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", {name:"Continue with Google"})).toBeEnabled();
  });

  it("loads the protected workspace only after profile verification", async () => {
    mockedAuthApi.login.mockResolvedValue({access_token:"access",refresh_token:"refresh",token_type:"bearer"});
    mockedAuthApi.me.mockResolvedValue(userProfile);
    renderAt("/login");
    await userEvent.click(screen.getByRole("button"));
    expect(await screen.findByText("Protected dashboard")).toBeInTheDocument();
    expect(mockedAuthApi.me).toHaveBeenCalledOnce();
  });

  it("fails safely and allows a new attempt", async () => {
    mockedAuthApi.login.mockRejectedValue(new Error("secret"));
    renderAt("/login");
    await userEvent.click(screen.getByRole("button"));
    expect(await screen.findByRole("alert")).not.toHaveTextContent("secret");
    await waitFor(() => expect(screen.getByRole("button")).toBeEnabled());
    expect(mockedAuthApi.me).not.toHaveBeenCalled();
  });
});
