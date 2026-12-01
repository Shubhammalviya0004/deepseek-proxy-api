import { useState } from "react";
import { NavLink, Navigate, Outlet } from "react-router-dom";
import {
  Activity,
  BookOpen,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  ShieldCheck,
  Waves,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { API_BASE } from "../services/api";

export function Brand() {
  return (
    <span className="brand">
      <span className="brand-symbol">
        <Waves size={23} />
      </span>
      <span>
        deepseek<span className="brand-light"> / console</span>
      </span>
    </span>
  );
}

export default function Layout() {
  const { session, logout } = useAuth();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (!session) return <Navigate to="/login" replace />;
  async function leave() {
    setBusy(true);
    setError("");
    try {
      await logout();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <Brand />
        <div className="workspace-label">PERSONAL WORKSPACE</div>
        <nav aria-label="Main navigation">
          <NavLink to="/dashboard">
            <LayoutDashboard size={19} /> Overview
          </NavLink>
          <NavLink to="/chat">
            <MessageSquare size={19} /> Playground
          </NavLink>
          <NavLink to="/api-documentation">
            <BookOpen size={19} /> API documentation
          </NavLink>
          <a href={`${API_BASE}/docs`} target="_blank" rel="noreferrer">
            <BookOpen size={19} /> API reference
          </a>
        </nav>
        <div className="sidebar-note">
          <ShieldCheck size={23} />
          <strong>Private by design</strong>
          <p>
            Your company credentials stay on the server. Your conversations stay
            in this session.
          </p>
        </div>
        <div className="sidebar-bottom">
          <div className="account">
            <span className="avatar">
              {session.user.username[0].toUpperCase()}
            </span>
            <div>
              <strong>{session.user.username}</strong>
              <small>Developer workspace</small>
            </div>
          </div>
          {error && (
            <p role="alert" className="error">
              {error}
            </p>
          )}
          <button className="logout-button" onClick={leave} disabled={busy}>
            <LogOut size={17} />
            {busy ? "Signing out…" : "Sign out"}
          </button>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <span>
            Workspace <span className="breadcrumb">/</span> Developer console
          </span>
          <span className="security-label">
            <ShieldCheck size={15} /> Secure proxy access
          </span>
        </header>
        <main>
          <Outlet />
        </main>
        <footer>
          <span>DeepSeek Proxy Console</span>
          <span>
            <Activity size={13} /> Local development workspace
          </span>
        </footer>
      </div>
    </div>
  );
}
