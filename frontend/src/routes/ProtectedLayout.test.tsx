import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { ProtectedLayout, router } from "./index";

const auth = vi.hoisted(() => ({ isAuthenticated: true, user: { email: "owner@example.test" }, logout: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => auth }));

afterEach(() => { cleanup(); auth.isAuthenticated = true; });

describe("intelligence navigation access", () => {
  it("shows intelligence as an active protected workspace destination", () => {
    render(<MemoryRouter initialEntries={["/intelligence"]}><Routes><Route element={<ProtectedLayout />}><Route path="/intelligence" element={<h1>Evidence workspace</h1>} /></Route></Routes></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Evidence workspace" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Intelligence" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
  });
  it("closes the compact menu on Escape and returns focus", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ProtectedLayout /></MemoryRouter>);
    const button = screen.getByRole("button", { name: "Menu" });
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    await user.tab();
    await user.keyboard("{Escape}");
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(button).toHaveFocus();
  });

  it("filters actual navigation commands, including no matches, and activates the highlighted route", async () => {
    const user = userEvent.setup();
    render(<MemoryRouter initialEntries={["/dashboard"]}><Routes><Route element={<ProtectedLayout />}>
      <Route path="/dashboard" element={<h1>Home</h1>} />
      <Route path="/meetings" element={<h1>Library</h1>} />
      <Route path="/analytics" element={<h1>Charts</h1>} />
    </Route></Routes></MemoryRouter>);
    await user.keyboard("{Control>}k{/Control}");
    const input = screen.getByRole("combobox");
    expect(input).toHaveFocus();
    await user.type(input,"zzzz");
    expect(screen.getByRole("status")).toHaveTextContent("No matching pages");
    await user.clear(input);
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("option",{selected:true})).toHaveTextContent("Meetings");
    await user.keyboard("{Enter}");
    expect(screen.getByText("Library")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button",{name:"Quick navigation"}));
    await user.click(screen.getByRole("option",{name:"Analytics"}));
    expect(screen.getByText("Charts")).toBeInTheDocument();
  });

  it("redirects an unauthenticated visitor out of the intelligence route", () => {
    auth.isAuthenticated = false;
    render(<MemoryRouter initialEntries={["/intelligence"]}><Routes><Route element={<ProtectedLayout />}><Route path="/intelligence" element={<h1>Evidence workspace</h1>} /></Route><Route path="/login" element={<h1>Sign in</h1>} /></Routes></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Evidence workspace" })).not.toBeInTheDocument();
  });
  it("registers Settings under the authenticated workspace route", () => {
    const workspace = router.routes[0].children?.find((route) =>
      "children" in route && route.children?.some((child) => "path" in child && child.path === "/settings"),
    );
    expect(workspace).toBeDefined();
    expect(workspace && "element" in workspace && workspace.element).toBeTruthy();
    expect(workspace && "children" in workspace && workspace.children?.some((child) =>
      "path" in child && child.path === "/settings" && "element" in child && child.element != null,
    )).toBe(true);
  });
  it("updates the page title and focuses main content after in-app navigation", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Routes>
          <Route element={<ProtectedLayout />}>
            <Route path="/dashboard" element={<h1>Dashboard</h1>} />
            <Route path="/intelligence" element={<h1>Evidence workspace</h1>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );

    await user.click(screen.getByRole("link", { name: "Intelligence" }));

    const main = screen.getByRole("main");
    await waitFor(() => expect(document.activeElement).toBe(main));
    expect(document.title).toBe("Intelligence · Converra");
  });
});
