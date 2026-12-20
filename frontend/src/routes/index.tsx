import { useEffect, useRef, useState } from "react";
import { Link, Navigate, Outlet, createBrowserRouter, useLocation } from "react-router-dom";
import { AUTH_SESSION_EXPIRED_EVENT } from "../utils/apiClient";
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
import { Navigation, MeetingTitle } from "./Navigation";
import Landing from "../pages/Landing";

const ROUTE_TITLES: Array<[string, string]> = [
  ["/meetings/upload", "Add transcript"], ["/upload", "Add transcript"], ["/meetings", "Meetings"],
  ["/search", "Search"], ["/intelligence", "Intelligence"], ["/analytics", "Analytics"],
  ["/settings", "Settings"], ["/dashboard", "Overview"],
];

function pageName(pathname: string) {
  if (/^\/meetings\/[^/]+$/.test(pathname)) return "Meeting";
  return ROUTE_TITLES.find(([prefix]) => pathname === prefix)?.[1] ?? "Workspace";
}

/** Keeps the tab title current and moves focus to the page content after in-app navigation. */
function RouteAnnouncer() {
  const { pathname } = useLocation();
  const first = useRef(true);
  useEffect(() => {
    document.title = `${pageName(pathname)} · Converra`;
    if (first.current) { first.current = false; return; }
    document.getElementById("main-content")?.focus({ preventScroll: false });
  }, [pathname]);
  return null;
}

export function ProtectedLayout() {
  const { isAuthenticated } = useAuth();
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    const expire = () => setExpired(true);
    window.addEventListener(AUTH_SESSION_EXPIRED_EVENT, expire);
    return () => window.removeEventListener(AUTH_SESSION_EXPIRED_EVENT, expire);
  }, []);
  const [meeting, setMeeting] = useState("");
  const { pathname } = useLocation();
  if (!isAuthenticated) return <Navigate to="/login" replace state={{ expired }} />;
  return <div className="app-shell">
    <RouteAnnouncer />
    <a className="skip-link" href="#main-content">Skip to content</a>
    <Navigation title={pageName(pathname)} meeting={pageName(pathname) === "Meeting" ? meeting : ""} />
    <main className="page-container" id="main-content" tabIndex={-1}>
      <MeetingTitle.Provider value={setMeeting}><Outlet /></MeetingTitle.Provider>
    </main>
  </div>;
}

function RouteError() {
  return <main className="auth-page"><section className="auth-card"><Brand />
    <h1>We couldn’t display this page</h1><p>Refresh the page or return home to try again.</p>
    <a href="/">Return home</a>
  </section></main>;
}

function RouteFrame() {
  const { pathname } = useLocation();
  useEffect(() => {
    if (pathname === "/") document.title = "Converra — AI Meeting Intelligence";
    else if (pathname === "/login" || pathname === "/signup") document.title = "Sign in · Converra";
    else if (pageName(pathname) === "Workspace") document.title = "Page not found · Converra";
  }, [pathname]);
  return <Outlet />;
}

export const router = createBrowserRouter([{ element: <RouteFrame />, errorElement: <RouteError />, children: [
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
  { path: "*", element: <main className="auth-page"><section className="auth-card"><Brand /><h1>Page not found</h1><p>Check the address or return to your workspace.</p><Link to="/">Return home</Link></section></main> },
]}]);
