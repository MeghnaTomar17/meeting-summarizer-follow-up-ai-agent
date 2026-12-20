import { createContext, useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { Brand } from "../components/ui/Brand";
import { Icon, type IconName } from "../components/ui/Icon";
import { Dialog } from "../components/ui/Dialog";

export const MeetingTitle = createContext<(title: string) => void>(() => {});
type Destination = { path: string; label: string; icon: IconName };
const destinations: Destination[] = [
  { path: "/dashboard", icon: "grid", label: "Overview" },
  { path: "/meetings", icon: "calendar", label: "Meetings" },
  { path: "/search", icon: "search", label: "Search" },
  { path: "/intelligence", icon: "branch", label: "Intelligence" },
  { path: "/analytics", icon: "chart", label: "Analytics" },
  { path: "/upload", icon: "plus", label: "Add transcript" },
  { path: "/settings", icon: "settings", label: "Settings" },
];

function Palette({ close }: { close: () => void }) {
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const matches = destinations.filter(item => item.label.toLowerCase().includes(query.trim().toLowerCase()));
  const navigate = useNavigate();
  function choose(item: Destination) {
    close();
    navigate(item.path);
    requestAnimationFrame(() => document.getElementById("main-content")?.focus());
  }
  useEffect(() => {
    document.getElementById(`destination-${index}`)?.scrollIntoView?.({ block: "nearest" });
  }, [index]);
  return <Dialog title="Quick navigation" variant="palette" onDismiss={close}>
    <input role="combobox" aria-label="Filter destinations" aria-expanded="true" aria-controls="destinations"
      aria-activedescendant={matches.length ? `destination-${index}` : undefined}
      placeholder="Go to a page…" value={query} onChange={e => {setQuery(e.target.value); setIndex(0);}}
      onKeyDown={e => {
        if (!matches.length || e.nativeEvent.isComposing) return;
        if (e.key === "Enter") { e.preventDefault(); choose(matches[index]); }
        if (["ArrowDown","ArrowUp"].includes(e.key)) {
          e.preventDefault();
          setIndex((index + (e.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length);
        }
      }} />
    <ul id="destinations" role="listbox" aria-label="Pages">
      {matches.map((item, i) => <li key={item.path} role="option" id={`destination-${i}`}
        aria-selected={index === i} onClick={() => choose(item)}>
        <Icon name={item.icon} />{item.label}{index === i && <Icon name="arrow" />}
      </li>)}
    </ul>
    {!matches.length && <p role="status">No matching pages. Try another name.</p>}
    <small>↑ ↓ Move · Enter to open · Esc to close</small>
  </Dialog>;
}

function Account() {
  const { user, logout } = useAuth();
  const menu = useRef<HTMLDetailsElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    function outside(e: Event) {
      if (menu.current && !menu.current.contains(e.target as Node)) menu.current.open = false;
    }
    if (menu.current) menu.current.open = false;
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
    };
  }, [pathname]);
  return <div className="account-menu">
    <details ref={menu} onKeyDown={e => {
      if (e.key === "Escape" && e.currentTarget.open) {
        e.preventDefault();
        e.currentTarget.open = false;
        e.currentTarget.querySelector("summary")?.focus();
      }
    }}>
      <summary aria-label="Account options" title={user?.email} aria-describedby="account-email">
        <span className="avatar">{user?.email?.[0]?.toUpperCase() || <Icon name="account" />}</span>
        <span id="account-email">{user?.email}</span><span aria-hidden="true">···</span>
      </summary>
      <div className="account-popover"><strong>{user?.email}</strong>
        <Link to="/settings" aria-label="Account settings">Settings</Link>
        <button type="button" onClick={() => void logout()}>Log out</button>
      </div>
    </details>
  </div>;
}

function useMedia(query: string) {
  const [matches, set] = useState(() => !!window.matchMedia?.(query).matches);
  useEffect(() => {
    const media = window.matchMedia?.(query);
    const change = () => set(media.matches);
    media?.addEventListener("change", change);
    return () => media?.removeEventListener("change", change);
  }, [query]);
  return matches;
}

export function Navigation({ title, meeting }: { title: string; meeting: string }) {
  const { pathname } = useLocation();
  const [modal, show] = useState<"drawer" | "palette" | null>(null);
  const narrow = useMedia("(max-width: 768px)");
  const tablet = useMedia("(max-width: 1140px)");
  const [wideTablet, expand] = useState(false);
  const [preference, save] = useState(() => {
    try { return localStorage.getItem("converra.compact") === "true"; } catch { return false; }
  });
  const compact = !narrow && (tablet ? !wideTablet : preference);
  const label = compact ? "Expand sidebar" : "Collapse sidebar";
  useEffect(() => { show(null); }, [pathname, narrow]);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k"
        || event.altKey || event.shiftKey || event.repeat || document.querySelector("dialog[open]")
        || (event.target instanceof Element && event.target.closest("input,textarea,select,[contenteditable]"))) return;
      event.preventDefault();
      show("palette");
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  const link = (item: Destination) => <NavLink key={item.path} to={item.path} title={item.label}
    className={item.path === "/upload" ? "rail-add" : "rail-link"} aria-label={item.label}>
    <Icon name={item.icon} /><span>{item.label}</span>
  </NavLink>;
  const rail = <nav aria-label="Main navigation" className="rail" data-compact={compact}
    onClick={event => {
      if ((event.target as Element).closest("a") && modal === "drawer") {
        show(null);
        requestAnimationFrame(() => document.getElementById("main-content")?.focus());
      }
    }}>
    {!narrow && <div className="rail-brand"><Brand to="/dashboard" />
      <button className="symbol" title={label} aria-label={label} onClick={() => {
        if (tablet) expand(!wideTablet);
        else {
          save(!compact);
          try { localStorage.setItem("converra.compact", String(!compact)); } catch { /* Optional preference */ }
        }
      }}><Icon name="rail" /></button>
    </div>}
    {link(destinations[5])}
    <div className="rail-middle">
      <h2>Workspace</h2>{destinations.slice(0,2).map(link)}
      <h2>Knowledge</h2>{destinations.slice(2,5).map(link)}
    </div>
    {link(destinations[6])}<Account />
  </nav>;
  return <>
    {!narrow && rail}
    <header className="context-bar">
      <button className="symbol mobile-trigger" data-cancel aria-label="Menu" aria-expanded={modal === "drawer"} onClick={() => show("drawer")}><Icon name="menu" /></button>
      <div className="crumb">
        {(title === "Meeting" || pathname === "/upload") && <><Link to="/meetings">Meetings</Link><Icon name="chevron" size={14} /></>}
        <span title={meeting || title}>{meeting || title}</span>
      </div>
      <button aria-label="Quick navigation" className="go" onClick={() => show("palette")}>
        <Icon name="search" size={16} /><span>Quick navigation</span><kbd>{/Mac/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd>
      </button>
    </header>
    {modal === "palette" && <Palette close={() => show(null)} />}
    {modal === "drawer" && <Dialog variant="drawer" title="Converra" onDismiss={() => show(null)}>{rail}</Dialog>}
  </>;
}
