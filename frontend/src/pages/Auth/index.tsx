import { Brand } from "../../components/ui/Brand";
import { useState } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";

export default function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const { isAuthenticated, login } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  if (isAuthenticated) return <Navigate to="/dashboard" replace />;
  return <main className="auth-page">
    <section className="auth-card" aria-labelledby="auth-title">
      <Brand className="auth-brand" />
      <h1 id="auth-title">{mode === "signup" ? "Create your workspace" : "Welcome back"}</h1>
      <p className="auth-description">Use Google to access your workspace. Gmail access is requested separately when you review a draft.</p>
      <button className="button button-primary" type="button" disabled={busy} onClick={async () => {
        setBusy(true);
        setError(false);
        try { await login(); } catch { setError(true); } finally { setBusy(false); }
      }}>{busy ? "Waiting for Google…" : "Continue with Google"}</button>
      {error && <p className="form-error" role="alert">Google sign-in did not complete. Allow pop-ups and check your approved account.</p>}
    </section>
  </main>;
}
