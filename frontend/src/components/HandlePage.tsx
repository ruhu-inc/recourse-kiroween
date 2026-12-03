// The person's own handle (D54, identity Requirement 22). It is private: it is
// never shown to anyone else and nobody can look it up. Recourse gives every
// account one, and the person can change it; after a change they wait 30 days
// before the next one. Old handles stay theirs.
import { useState } from "react";
import { AtSign } from "lucide-react";
import { api, type AccountView } from "../lib/api";
import { friendlyError } from "../lib/errors";
import { normalizeHandle, renameDate } from "../lib/handles";
import { HandleField, type HandleStatus } from "./HandleField";
import { PageHeader } from "./PageHeader";
import { useToast } from "./Toast";

export function HandlePage({ account, loading, onChanged }: {
  account: AccountView | null;
  loading?: boolean;
  onChanged: (account: AccountView) => void;
}) {
  const notify = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [status, setStatus] = useState<HandleStatus>("idle");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const handle = account?.handle ?? null;
  const lockedUntil = renameDate(account?.handle_rename_after);
  const next = normalizeHandle(value);

  async function save() {
    setBusy(true); setError("");
    try {
      const updated = await api.setAccountHandle(next);
      onChanged(updated);
      setEditing(false);
      notify({ tone: "success", message: `Your handle is now @${updated.handle ?? next}.` });
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <PageHeader title="Your Handle" icon={<AtSign size={20} />}>
      Your account's own name on Recourse, so there is one way to refer to you. Only you can see it:
      nobody can search for it or find you by it, and it isn't shared with lawyers you contact.
      You'll find it again under Settings.
    </PageHeader>
    <section className="console-step handle-page" aria-label="Your handle">
      {!handle && (loading
        ? <p className="muted" role="status">Loading your handle…</p>
        : <p className="muted">Your handle couldn't be loaded. Reload the page to try again.</p>)}
      {handle && !editing && <>
        <p className="handle-page-current"><span className="agent-handle">@{handle}</span></p>
        <p className="muted small">
          {lockedUntil
            ? `You changed it recently. You can change it again on ${lockedUntil}.`
            : "You can change it. After a change, the next one has to wait 30 days."}
          {" "}Your old handles stay yours: nobody else can take them, and you can switch back.
        </p>
        {!lockedUntil && <div className="builder-actions">
          <button type="button" className="secondary" onClick={() => { setValue(handle); setError(""); setEditing(true); }}>
            Change handle
          </button>
        </div>}
      </>}
      {handle && editing && <form className="handle-edit" onSubmit={(e) => {
        e.preventDefault();
        if (status !== "unavailable" && status !== "checking" && next !== handle) void save();
      }}>
        <HandleField value={value} onChange={setValue} account current={handle} label="New handle"
          onStatus={setStatus} purpose="Letters, numbers and single hyphens. Only you see it." />
        <p className="muted small">Once you save, you can't change it again for 30 days.</p>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="builder-actions">
          <button className="primary" disabled={busy || status === "unavailable" || status === "checking" || next === handle}>
            {busy ? "Saving…" : "Save handle"}
          </button>
          <button type="button" className="secondary" onClick={() => { setEditing(false); setError(""); }}>Cancel</button>
        </div>
      </form>}
    </section>
  </>;
}
