import { useEffect, useRef } from "react";
import { Link, NavLink, Navigate, Outlet, createBrowserRouter, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import AuthPage from "../pages/Auth";
import AnalyticsPage from "../pages/Analytics";
import DashboardPage from "../pages/Dashboard";
import MeetingsPage from "../pages/Meetings";
import SearchPage from "../pages/Search";
import MeetingDetailsPage from "../pages/MeetingDetails";
import UploadPage from "../pages/Upload";
import IntelligencePage from "../pages/Intelligence";
import SettingsPage from "../pages/Settings";
import { Button } from "../components/ui/Button";
import { Icon } from "../components/ui/Icon";

const ROUTE_TITLES: Array<[string, string]> = [
  ["/meetings/upload", "Upload transcript"], ["/upload", "Upload transcript"], ["/meetings", "Meetings"],
  ["/search", "Search"], ["/intelligence", "Intelligence"], ["/analytics", "Analytics"],
  ["/settings", "Settings"], ["/dashboard", "Dashboard"],
];

/** Keeps the tab title current and moves focus to the page content after in-app navigation. */
function RouteAnnouncer() {
  const { pathname } = useLocation();
  const first = useRef(true);
  useEffect(() => {
    const match = ROUTE_TITLES.find(([prefix]) => pathname === prefix || pathname.startsWith(`${prefix}/`));
    document.title = `${match ? match[1] : "Workspace"} · MannerAI Meetings`;
    if (first.current) { first.current = false; return; }
    document.getElementById("main-content")?.focus({ preventScroll: false });
  }, [pathname]);
  return null;
}

export function ProtectedLayout() {
  const { user, isAuthenticated, logout } = useAuth();
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return (
    <div className="app-shell">
      <RouteAnnouncer />
      <a className="skip-link" href="#main-content">Skip to content</a>
      <header className="topbar">
        <div className="topbar-inner">
        <Link className="brand" to="/dashboard" aria-label="MannerAI home"><span className="brand-mark" aria-hidden="true">m</span><span>Manner<span className="brand-light">AI</span></span></Link>
        <nav className="workspace-nav" aria-label="Main navigation">
          <NavLink to="/dashboard" end><Icon name="grid" /><span>Overview</span></NavLink>
          <NavLink to="/meetings"><Icon name="calendar" /><span>Meetings</span></NavLink>
          <NavLink to="/search"><Icon name="search" /><span>Search</span></NavLink>
          <NavLink to="/analytics"><Icon name="chart" /><span>Analytics</span></NavLink>
          <NavLink to="/intelligence"><Icon name="sparkles" /><span>Intelligence</span></NavLink>
          <NavLink className="button button-primary nav-add-transcript" to="/upload"><Icon name="plus" /><span>Add transcript</span></NavLink>
        </nav>
        <div className="account-menu" aria-label="Account">
          <span className="account-email">{user?.email}</span>
          <NavLink className="account-settings" to="/settings" aria-label="Settings"><Icon name="settings" /><span className="account-settings-label">Settings</span></NavLink>
          <Button variant="quiet" onClick={() => void logout()} type="button">Log out</Button>
        </div>
        </div>
      </header>
      <main className="page-container" id="main-content" tabIndex={-1}><Outlet /></main>
    </div>
  );
}

function Placeholder({ title, description }: { title: string; description: string }) {
  return (
    <section className="placeholder-card" aria-labelledby="placeholder-title">
      <p className="eyebrow">Phase 14</p>
      <h1 id="placeholder-title">{title}</h1>
      <p>{description}</p>
      <p className="muted">This page will be implemented in a later Phase 14 block.</p>
    </section>
  );
}

export const router = createBrowserRouter([
  { path: "/", element: <Navigate to="/dashboard" replace /> },
  { path: "/login", element: <AuthPage mode="login" /> },
  { path: "/signup", element: <AuthPage mode="signup" /> },
  {
    element: <ProtectedLayout />,
    children: [
      { path: "/dashboard", element: <DashboardPage /> },
      { path: "/meetings", element: <MeetingsPage /> },
      { path: "/meetings/:meetingId", element: <MeetingDetailsPage /> },
      { path: "/upload", element: <UploadPage /> },
      { path: "/search", element: <SearchPage /> },
      { path: "/analytics", element: <AnalyticsPage /> },
      { path: "/intelligence", element: <IntelligencePage /> },
      { path: "/settings", element: <SettingsPage /> },
    ],
  },
  { path: "*", element: <Placeholder title="Page not found" description="The requested page does not exist." /> },
]);
