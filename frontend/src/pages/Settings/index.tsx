import { useEffect, useState } from "react";
import { authApi } from "../../services/authApi";
import { useAuth } from "../../context/AuthContext";
import { meetingApi, type PersonalOrganization } from "../../services/meetingApi";
import { Button } from "../../components/ui/Button";
import { PageHeader } from "../../components/ui/PageHeader";
import { Panel } from "../../components/ui/Panel";
import { StatePanel } from "../../components/ui/StatePanel";

export default function SettingsPage() {
  const { user, logout } = useAuth();
  const [connected, setConnected] = useState<boolean>();
  const [busy, setBusy] = useState(false);
  const [gmailError, setGmailError] = useState("");
  useEffect(() => {
    let active = true;
    authApi.connection().then(result => { if (active) setConnected(result.connected); })
      .catch(() => { if (active) setGmailError("Unable to check Gmail. Reopen Settings."); });
    return () => { active = false; };
  }, []);
  async function changeConnection() {
    setBusy(true);
    setGmailError("");
    try {
      const result = await (connected ? authApi.disconnect() : authApi.gmail());
      setConnected(result.connected);
      if (result.revoked === false) setGmailError("Disconnected locally. Remove MannerAI access in your Google Account to finish revocation.");
    } catch { setGmailError("Gmail connection change failed. Check your signed-in account and permissions."); }
    finally { setBusy(false); }
  }
  const [organization, setOrganization] = useState<PersonalOrganization | null>(null);
  const [organizationLoading, setOrganizationLoading] = useState(true);
  const [organizationError, setOrganizationError] = useState(false);
  useEffect(() => {
    let active = true;
    meetingApi.getPersonalOrganization().then((value) => { if (active) setOrganization(value); })
      .catch(() => { if (active) setOrganizationError(true); })
      .finally(() => { if (active) setOrganizationLoading(false); });
    return () => { active = false; };
  }, []);
  return <section className="settings-page" aria-labelledby="settings-title">
    <PageHeader eyebrow="Workspace" title="Settings" titleId="settings-title" description="Manage your profile, workspace and sign-in session." />
    <div className="settings-grid">
      <Panel id="settings-account" eyebrow="Account" title="Profile">
        <label>Email address<input type="email" value={user?.email ?? ""} readOnly /></label>
        <p>Google manages your sign-in email. Gmail permission is separate from sign-in.</p>
        {user?.created_at && <dl className="settings-facts settings-account-facts"><div><dt>Account created</dt><dd><time dateTime={user.created_at}>{new Date(user.created_at).toLocaleDateString()}</time></dd></div></dl>}
      </Panel>
      <Panel id="settings-workspace" eyebrow="Workspace" title="Personal workspace">
        {organizationLoading ? <p role="status" aria-busy="true">Loading workspace…</p>
          : organizationError ? <StatePanel kind="error" title="Workspace unavailable" description="We could not load your personal workspace. Other settings remain available." />
            : organization ? <dl className="settings-facts"><div><dt>Name</dt><dd>{organization.name}</dd></div><div><dt>Access</dt><dd>Owner</dd></div></dl>
              : <p className="analytics-empty">No personal workspace was returned for this account.</p>}
        <p className="field-hint">Workspace identity and membership are managed by the service; there are no editable workspace controls here.</p>
      </Panel>
      <Panel id="settings-gmail" eyebrow="Email" title="Gmail">
        <p role="status">{connected === undefined ? "Checking Gmail connection…" : connected ? "Connected as " + user?.email : "Gmail disconnected"}</p>
        <p>Send permission only. Every message requires review and approval.</p>
        {gmailError && <p role="alert">{gmailError}</p>}
        <Button type="button" disabled={busy || connected === undefined} onClick={() => void changeConnection()}>
          {busy ? "Waiting…" : connected ? "Disconnect Gmail" : "Connect Gmail"}
        </Button>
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
