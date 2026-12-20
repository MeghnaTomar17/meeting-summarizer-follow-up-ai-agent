import { Dialog } from "../../components/ui/Dialog";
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
  const [confirming, setConfirming] = useState(false);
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
    setConfirming(false);
    setBusy(true);
    setGmailError("");
    try {
      const result = await (connected ? authApi.disconnect() : authApi.gmail());
      setConnected(result.connected);
      if (result.revoked === false) setGmailError("Disconnected locally. Remove the app’s access in your Google Account to finish revocation.");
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
      <Panel id="settings-account" eyebrow="Account" title="Account">
        <dl className="identity"><dt>Email address</dt><dd aria-label="Email address">{user?.email}</dd></dl>
        <p>Google manages your sign-in email. Gmail permission is separate from sign-in.</p>
        {user?.created_at && <dl className="settings-facts settings-account-facts"><div><dt>Account created</dt><dd><time dateTime={user.created_at}>{new Date(user.created_at).toLocaleDateString()}</time></dd></div></dl>}
      </Panel>
      <Panel id="settings-workspace" eyebrow="Workspace" title="Personal workspace">
        {organizationLoading ? <p role="status" aria-busy="true">Loading workspace…</p>
          : organizationError ? <StatePanel kind="error" title="Workspace unavailable" description="We could not load your personal workspace. Other settings remain available." />
            : organization ? <dl className="settings-facts"><div><dt>Name</dt><dd>{organization.name}</dd></div><div><dt>Access</dt><dd>Owner</dd></div></dl>
              : <p className="analytics-empty">No personal workspace was returned for this account.</p>}
      </Panel>
      <Panel id="settings-gmail" eyebrow="Email" title="Integrations">
        <h3>Gmail</h3>
        <p role="status">{connected === undefined ? "Checking Gmail connection…" : connected ? "Connected as " + user?.email : "Gmail disconnected"}</p>
        <p>Send permission only. Every message requires review and approval.</p>
        {gmailError && <p role="alert">{gmailError}</p>}
        <Button type="button" disabled={busy || connected === undefined} onClick={() => connected ? setConfirming(true) : void changeConnection()}>
          {busy ? "Waiting…" : connected ? "Disconnect Gmail" : "Connect Gmail"}
        </Button>
      </Panel>
      {confirming && <Dialog title="Disconnect Gmail?" onDismiss={() => setConfirming(false)}>
        <p>You won’t be able to send follow-ups until you reconnect. Your Google sign-in stays active.</p>
        <footer>
          <button type="button" data-cancel className="button button-secondary" onClick={() => setConfirming(false)}>Cancel</button>
          <button type="button" className="button danger" onClick={() => void changeConnection()}>Disconnect</button>
        </footer>
      </Dialog>}
      <Panel id="settings-session" eyebrow="Session" title="Sign out">
        <p>End your session in this browser.</p>
        <Button variant="secondary" type="button" onClick={() => void logout()}>Log out</Button>
      </Panel>
    </div>
  </section>;
}
