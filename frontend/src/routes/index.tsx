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
import { Brand } from "../components/ui/Brand";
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
  const menu = useRef<HTMLDetailsElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    const close = () => { if (menu.current) menu.current.open = false; };
    close();
    function outside(e: Event) { if (!menu.current?.contains(e.target as Node)) close(); }
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [pathname]);
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return (
    <div className="app-shell">
      <RouteAnnouncer />
      <a className="skip-link" href="#main-content">Skip to content</a>
      <header className="topbar">
        <nav className="topbar-inner" aria-label="Main navigation">
        <Brand to="/dashboard" />
        <NavLink className="button button-primary nav-add-transcript" to="/upload"><Icon name="plus" /><span>Add transcript</span></NavLink>
        <div className="workspace-nav">
          <NavLink to="/dashboard" end><Icon name="grid" /><span>Overview</span></NavLink>
          <NavLink to="/meetings"><Icon name="calendar" /><span>Meetings</span></NavLink>
          <NavLink to="/search"><Icon name="search" /><span>Search</span></NavLink>
          <NavLink to="/analytics"><Icon name="chart" /><span>Analytics</span></NavLink>
          <NavLink to="/intelligence"><Icon name="sparkles" /><span>Intelligence</span></NavLink>
        </div>
        <div className="account-menu">
          <NavLink className="account-settings" to="/settings" aria-label="Settings"><Icon name="settings" /><span className="account-settings-label">Settings</span></NavLink>
          <details ref={menu} onKeyDown={e => {
            if (e.key === "Escape") {
              e.currentTarget.open = false;
              e.currentTarget.querySelector("summary")?.focus();
            }
          }}>
            <summary aria-label="Account options"><span className="avatar">{user?.email?.[0]?.toUpperCase() || <Icon name="account" />}</span>
              <span className="account-email">{user?.email}</span></summary>
            <div className="account-popover"><strong>{user?.email}</strong>
              <Button variant="quiet" onClick={() => void logout()} type="button">Log out</Button>
            </div>
          </details>
        </div>
        </nav>
      </header>
      <main className="page-container" id="main-content" tabIndex={-1}><Outlet /></main>
    </div>
  );
}

function Landing() {
  const { isAuthenticated } = useAuth();
  if (isAuthenticated) return <Navigate to="/dashboard" replace />;
  return <main className="landing">
    <header><Brand /><Link className="button button-quiet" to="/login">Sign in <Icon name="arrow" /></Link></header>
    <section className="intro">
      <p className="eyebrow"><Icon name="sparkles" /> Meeting intelligence</p>
      <h1>From conversation<br />to <em>clear next steps.</em></h1>
      <p>Turn a transcript into a summary, decisions and tasks. Review follow-up drafts and trace answers back to the original conversation.</p>
      <Link className="button button-primary" to="/signup">Create your workspace <Icon name="arrow" /></Link>
    </section>
    <section className="benefits" aria-label="How it works">
      <article><Icon name="upload" /><h2>Bring your transcript</h2><p>Paste notes or import TXT, VTT, SRT or JSON. Preview the conversation before saving.</p></article>
      <article><Icon name="check" /><h2>Review commitments</h2><p>Check suggested owners, track completed tasks and review drafts before sharing.</p></article>
      <article><Icon name="search" /><h2>Find the source</h2><p>Search across meetings and open the transcript behind a decision or an unresolved question.</p></article>
    </section>
  </main>;
}

export const router = createBrowserRouter([
  { path: "/", element: <Landing /> },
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
  { path: "*", element: <main className="auth-page"><section className="auth-card"><Brand /><h1>Page not found</h1><Link to="/">Return home</Link></section></main> },
]);
