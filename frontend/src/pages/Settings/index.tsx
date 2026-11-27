import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../utils/apiClient";
import { useAuth } from "../../context/AuthContext";
import { meetingApi, type PersonalOrganization } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";

function safeError(error: unknown) { return error instanceof ApiError ? error.message : "Unable to update your profile. Try again."; }

export default function SettingsPage() {
  const { user, updateProfile, logout } = useAuth();
  const [email, setEmail] = useState(user?.email ?? "");
  const [organization, setOrganization] = useState<PersonalOrganization | null>(null);
  const [organizationLoading, setOrganizationLoading] = useState(true);
  const [organizationError, setOrganizationError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let active = true;
    meetingApi.getPersonalOrganization().then((value) => { if (active) setOrganization(value); })
      .catch(() => { if (active) setOrganizationError(true); })
      .finally(() => { if (active) setOrganizationLoading(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => { setEmail(user?.email ?? ""); }, [user?.email]);

  async function submit(event: FormEvent) {
    event.preventDefault(); setError(null); setSaved(false);
    const normalized = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalized)) { setError("Enter a valid email address."); return; }
    setSaving(true);
    try { await updateProfile({ email: normalized }); setSaved(true); }
    catch (cause) { setError(safeError(cause)); }
    finally { setSaving(false); }
  }

  return <section className="settings-page" aria-labelledby="settings-title">
    <PageHeader eyebrow="Workspace" title="Settings" titleId="settings-title" description="Manage the account and workspace details supported by your current services." />
    <div className="settings-grid">
      <Panel id="settings-account" eyebrow="Account" title="Profile">
        <form className="settings-form" onSubmit={(event) => void submit(event)} noValidate aria-busy={saving}>
          <label htmlFor="settings-email">Email address<input id="settings-email" autoComplete="email" type="email" value={email} onChange={(event) => { setEmail(event.target.value); setError(null); setSaved(false); }} aria-invalid={Boolean(error)} aria-describedby={error ? "settings-email-error" : "settings-email-help"} /></label>
          {error && <p id="settings-email-error" className="form-message form-error" role="alert">{error}</p>}
          {saved && <p className="form-message form-success" role="status">Profile updated.</p>}
          {saving && <p className="sr-only" role="status">Saving profile</p>}
          <p id="settings-email-help" className="field-hint">This address is used for your account sign-in.</p>
          <div><Button variant="primary" type="submit" disabled={saving}>{saving ? "Saving…" : "Save profile"}</Button></div>
        </form>
        {user?.created_at && <dl className="settings-facts settings-account-facts"><div><dt>Account created</dt><dd><time dateTime={user.created_at}>{new Date(user.created_at).toLocaleDateString()}</time></dd></div></dl>}
      </Panel>
      <Panel id="settings-workspace" eyebrow="Workspace" title="Personal workspace">
        {organizationLoading ? <p role="status" aria-busy="true">Loading workspace…</p>
          : organizationError ? <StatePanel kind="error" title="Workspace unavailable" description="We could not load your personal workspace. Other settings remain available." />
            : organization ? <dl className="settings-facts"><div><dt>Name</dt><dd>{organization.name}</dd></div><div><dt>Access</dt><dd>Owner</dd></div></dl>
              : <p className="analytics-empty">No personal workspace was returned for this account.</p>}
        <p className="field-hint">Workspace identity and membership are managed by the service; there are no editable workspace controls here.</p>
      </Panel>
      <Panel id="settings-preferences" eyebrow="Preferences" title="Personalization">
        <p className="settings-unavailable">Preference controls are not available yet. The current API does not store theme, notification, or default-timezone preferences.</p>
      </Panel>
      <Panel id="settings-session" eyebrow="Session" title="Sign out">
        <p className="settings-unavailable">Sign out of this browser session. Session history and remote session revocation are not available in the current API.</p>
        <Button variant="secondary" type="button" onClick={() => void logout()}>Log out</Button>
      </Panel>
    </div>
  </section>;
}
