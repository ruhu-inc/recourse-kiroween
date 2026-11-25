// Invitations to join a firm, addressed to this account's verified email.
// Opening the emailed link (`?invite=…`) puts that invitation first; one that
// can't be used with this account says why, without saying who it was for.
import { useEffect, useState } from "react";
import { Users } from "lucide-react";
import { api, type ReceivedInvitation } from "../lib/api";
import { friendlyError } from "../lib/errors";

export interface InvitationApi {
  myInvitations: typeof api.myInvitations;
  acceptInvitation: typeof api.acceptInvitation;
}

export function InvitationPrompt({ linkedId = null, onJoined, client = api }: {
  linkedId?: string | null;
  onJoined: (firmName: string | null) => void;
  client?: InvitationApi;
}) {
  const [invites, setInvites] = useState<ReceivedInvitation[] | null>(null);
  const [verified, setVerified] = useState(true);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    client.myInvitations()
      .then((r) => { if (live) { setInvites(r.invitations); setVerified(r.email_verified); } })
      .catch(() => { if (live) setInvites([]); });
    return () => { live = false; };
  }, []);

  if (invites === null) return null;
  const ordered = [...invites].sort((a, b) => Number(b.id === linkedId) - Number(a.id === linkedId))
    .filter((i) => !hidden.has(i.id));
  const linkedMissing = Boolean(linkedId) && !invites.some((i) => i.id === linkedId) && !hidden.has(linkedId!);
  if (ordered.length === 0 && !linkedMissing) return null;

  async function accept(inv: ReceivedInvitation) {
    setBusy(inv.id); setError("");
    try {
      const joined = await client.acceptInvitation(inv.id);
      setHidden((h) => new Set(h).add(inv.id));
      onJoined(joined.firm_name ?? inv.firm_name);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="invitation-prompt" aria-label="Firm invitations">
      {error && <p className="error small" role="alert">{error}</p>}
      {linkedMissing && (
        <div className="invitation-card invitation-card--problem">
          <Users size={18} aria-hidden="true" />
          <div className="invitation-text">
            <p><strong>This invitation can't be accepted with this account.</strong></p>
            <p className="muted small">{verified
              ? "Sign in with the email address it was sent to. It may also have expired or been withdrawn; ask whoever invited you to send it again."
              : "Your account doesn't have a verified email address yet. Verify it, or sign in with the email the invitation was sent to."}</p>
          </div>
          <div className="invitation-actions">
            <button type="button" className="secondary" onClick={() => setHidden((h) => new Set(h).add(linkedId!))}>Dismiss</button>
          </div>
        </div>
      )}
      {ordered.map((inv) => (
        <div key={inv.id} className="invitation-card">
          <Users size={18} aria-hidden="true" />
          <div className="invitation-text">
            <p><strong>{inv.invited_by ?? "A colleague"} invited you to join {inv.firm_name}</strong> as a {inv.role}.</p>
            <p className="muted small">Joining gives no access to anyone's matters.</p>
          </div>
          <div className="invitation-actions">
            <button type="button" className="primary" disabled={busy !== null} onClick={() => void accept(inv)}>
              {busy === inv.id ? "Joining…" : "Accept Invitation"}
            </button>
            <button type="button" className="secondary" disabled={busy !== null}
              onClick={() => setHidden((h) => new Set(h).add(inv.id))}>Not now</button>
          </div>
        </div>
      ))}
    </section>
  );
}
