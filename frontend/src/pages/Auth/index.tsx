import { Brand } from "../../components/ui/Brand";
import { useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";

export default function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const { state } = useLocation();
  const { isAuthenticated, login } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  if (isAuthenticated) return <Navigate to="/dashboard" replace />;
  return <main className="auth-page">
    <section className="auth-card" aria-labelledby="auth-title">
      <Brand className="auth-brand" />
      <h1 id="auth-title">Welcome to Converra</h1>
      <p className="auth-description">Sign in to your meeting workspace.</p>
      {state?.expired === true && <p role="status">Your session expired. Sign in again to continue.</p>}
      <button className="button button-secondary provider" type="button" disabled={busy} onClick={async () => {
        setBusy(true);
        setError(false);
        try { await login(); } catch { setError(true); } finally { setBusy(false); }
      }}>{busy ? "Waiting for Google…" : "Continue with Google"}</button>
      <p>{mode === "signup" ? "Your first sign-in creates your workspace." : "New here? Your first sign-in creates your workspace."} Gmail access is separate and optional.</p>
      <Link to="/">Return home</Link>
      {error && <p className="form-error" role="alert">Google sign-in did not complete. Allow pop-ups and check your approved account.</p>}
    </section>
  </main>;
}
