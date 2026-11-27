import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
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
  it("redirects an unauthenticated visitor out of the intelligence route", () => {
    auth.isAuthenticated = false;
    render(<MemoryRouter initialEntries={["/intelligence"]}><Routes><Route element={<ProtectedLayout />}><Route path="/intelligence" element={<h1>Evidence workspace</h1>} /></Route><Route path="/login" element={<h1>Sign in</h1>} /></Routes></MemoryRouter>);
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Evidence workspace" })).not.toBeInTheDocument();
  });
  it("registers Settings under the authenticated workspace route", () => {
    const workspace = router.routes.find((route) =>
      "children" in route && route.children?.some((child) => "path" in child && child.path === "/settings"),
    );
    expect(workspace).toBeDefined();
    expect(workspace && "element" in workspace && workspace.element).toBeTruthy();
    expect(workspace && "children" in workspace && workspace.children?.some((child) =>
      "path" in child && child.path === "/settings" && "element" in child && child.element != null,
    )).toBe(true);
  });
});
