// A firm's own handle and the website domains it has shown it controls
// (professional-presence Requirements 34 to 37). Members see both; only those
// who manage the team can change them, and the server checks that again.
import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { Copy, Globe, RefreshCw, Trash2 } from "lucide-react";
import { api, type Firm, type FirmDomain } from "../lib/api";
import { handleSaveError, nextRenameDay, normalizeHandle, profileLink } from "../lib/handles";
import { AgentHandle, HandleField, type HandleStatus } from "./HandleField";
import { useToast } from "./Toast";

function day(iso?: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" }) : null;
}

async function copy(text: string, what: string, notify: ReturnType<typeof useToast>) {
  try {
    await navigator.clipboard.writeText(text);
    notify({ tone: "success", message: `Copied ${what}.` });
  } catch {
    notify({ tone: "error", message: `Couldn't copy ${what}. Select it and copy it yourself.` });
  }
}

export function FirmPresence({ firm, onChanged }: { firm: Firm; onChanged: () => Promise<void> }) {
  const manager = firm.permissions.includes("manage_team");
  return <section className="firm-presence" aria-label={`${firm.name} handle and website`}>
    <FirmHandle firm={firm} manager={manager} onChanged={onChanged} />
    <FirmDomains firm={firm} manager={manager} />
  </section>;
}

function FirmHandle({ firm, manager, onChanged }: { firm: Firm; manager: boolean; onChanged: () => Promise<void> }) {
  const notify = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(firm.handle ?? "");
  const [status, setStatus] = useState<HandleStatus>("idle");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const active = firm.handle_state === "active";
  const locked = active && firm.handle_rename_after && new Date(firm.handle_rename_after) > new Date();
  async function save() {
    setBusy(true); setError("");
    try {
      await api.claimFirmHandle(firm.id, normalizeHandle(value), firm.handle_revision ?? 0);
      await onChanged();
      setEditing(false);
    } catch (e) { setError(handleSaveError(e, firm.handle_rename_after)); }
    finally { setBusy(false); }
  }
  return <div className="firm-presence-part">
    <h3>Firm handle</h3>
    <p className="muted small">
      Your firm's own name on Recourse, such as @{firm.handle ?? "hale-okafor"}. Once one of your agents is
      published, only your firm's agents can use handles that start with @{firm.handle ?? "hale-okafor"}-.
    </p>
    {!editing && <p className="agent-builder-handle">
      {firm.handle ? <AgentHandle handle={firm.handle} /> : <span className="muted">No firm handle yet</span>}
      {firm.handle_state === "pending" && <span className="muted small">
        · held until {day(firm.handle_expires_at)}; it becomes public when one of your firm's agents is published
      </span>}
      {active && <span className="muted small">· public</span>}
      {active && firm.handle && <button type="button" className="link-btn"
        onClick={() => void copy(profileLink(firm.handle!), "the firm's link", notify)}>
        <Copy size={14} aria-hidden="true" /> Copy link
      </button>}
      {manager && (locked
        ? <span className="muted small">· can change after {day(firm.handle_rename_after)}</span>
        : <button type="button" className="link-btn" onClick={() => { setValue(firm.handle ?? ""); setEditing(true); }}>
            {firm.handle ? "Change" : "Choose a firm handle"}</button>)}
    </p>}
    {editing && <form className="handle-edit" onSubmit={e => { e.preventDefault(); if (status !== "unavailable") void save(); }}>
      <HandleField value={value} onChange={setValue} organisationId={firm.id} current={firm.handle}
        label={firm.handle ? "New firm handle" : "Firm handle"} onStatus={setStatus}
        purpose="Letters, numbers and single hyphens. People use it to find your firm and its agents." />
      {active && <p className="muted small">Links to @{firm.handle} will lead here. You can change it again after {nextRenameDay()}.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="builder-actions">
        <button className="primary" disabled={busy || status === "unavailable" || status === "checking"
          || !normalizeHandle(value) || normalizeHandle(value) === firm.handle}>
          {busy ? "Saving…" : "Save firm handle"}</button>
        <button type="button" className="secondary" onClick={() => { setEditing(false); setError(""); }}>Cancel</button>
      </div>
    </form>}
  </div>;
}

const STATE: Record<FirmDomain["state"], { label: string; tone: string }> = {
  pending: { label: "Waiting for the DNS record", tone: "neutral" },
  verified: { label: "Verified", tone: "verified" },
  lapsed: { label: "No longer found", tone: "badge-danger" },
  removed: { label: "Removed", tone: "neutral" },
};

function FirmDomains({ firm, manager }: { firm: Firm; manager: boolean }) {
  const notify = useToast();
  const [domains, setDomains] = useState<FirmDomain[] | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    api.firmDomains(firm.id).then(r => live.current && setDomains(r.domains))
      .catch(e => live.current && setError(friendlyError(e)));
    return () => { live.current = false; };
  }, [firm.id]);
  async function act(key: string, run: () => Promise<unknown>) {
    setBusy(key); setError("");
    try {
      await run();
      const r = await api.firmDomains(firm.id);
      if (live.current) setDomains(r.domains);
    } catch (e) {
      if (live.current) {
        setError(friendlyError(e));
        const r = await api.firmDomains(firm.id).catch(() => null);
        if (r && live.current) setDomains(r.domains);
      }
    } finally { if (live.current) setBusy(null); }
  }
  const full = (domains?.length ?? 0) >= 3;
  return <div className="firm-presence-part">
    <h3>Website domains</h3>
    <p className="muted small">
      Show people your agents are really yours. Add your firm's website domain and publish one DNS record to prove
      you control it. Verified domains appear beside your agents' handles, and @domain finds your firm.
    </p>
    {error && <p className="error" role="alert">{error}</p>}
    {domains === null && !error && <p className="muted small">Loading…</p>}
    {domains && domains.length > 0 && <ul className="domain-list">
      {domains.map(d => <li key={d.id} className="domain-item">
        <div className="domain-head">
          <Globe size={16} aria-hidden="true" />
          <span className="domain-name">{d.domain}</span>
          <span className={`badge ${STATE[d.state].tone}`}>{STATE[d.state].label}</span>
        </div>
        {d.message && d.state !== "verified" && <p className="muted small" role="status">{d.message}</p>}
        {d.state !== "verified" && <div className="dns-record">
          <p className="small">Add this TXT record where you manage DNS for {d.domain}:</p>
          <dl>
            <dt>Type</dt><dd><code>TXT</code></dd>
            <dt>Name</dt><dd><code>{d.record_name}</code>
              <button type="button" className="icon-btn" aria-label={`Copy the record name for ${d.domain}`}
                onClick={() => void copy(d.record_name, "the record name", notify)}><Copy size={14} aria-hidden="true" /></button></dd>
            <dt>Value</dt><dd><code>{d.record_value}</code>
              <button type="button" className="icon-btn" aria-label={`Copy the record value for ${d.domain}`}
                onClick={() => void copy(d.record_value, "the record value", notify)}><Copy size={14} aria-hidden="true" /></button></dd>
          </dl>
        </div>}
        {manager && <div className="builder-actions">
          {d.state !== "verified" && <button type="button" className="secondary" disabled={busy !== null}
            onClick={() => void act(d.id, () => api.checkFirmDomain(firm.id, d.id))}>
            <RefreshCw size={14} aria-hidden="true" /> {busy === d.id ? "Checking…" : "Check now"}</button>}
          <button type="button" className="link-btn" disabled={busy !== null}
            onClick={() => void act(`remove-${d.id}`, () => api.removeFirmDomain(firm.id, d.id))}>
            <Trash2 size={14} aria-hidden="true" /> Remove</button>
        </div>}
      </li>)}
    </ul>}
    {manager && !full && <form className="domain-add" onSubmit={e => {
      e.preventDefault();
      if (draft.trim()) void act("add", async () => { await api.addFirmDomain(firm.id, draft.trim()); setDraft(""); });
    }}>
      <label className="field-label">Domain
        <input value={draft} maxLength={253} placeholder="e.g. okafor.law" autoCapitalize="none" spellCheck={false}
          onChange={e => setDraft(e.target.value)} />
      </label>
      <button className="primary" disabled={busy !== null || !draft.trim()}>{busy === "add" ? "Adding…" : "Add domain"}</button>
    </form>}
    {manager && full && <p className="muted small">A firm can add up to three domains. Remove one to add another.</p>}
  </div>;
}
