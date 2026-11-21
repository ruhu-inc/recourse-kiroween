import { useEffect, useState } from "react";
import { api, type HeldDisclosure } from "../lib/api";

type Preview = Awaited<ReturnType<typeof api.previewScreening>>;
type Screening = Awaited<ReturnType<typeof api.screeningDetail>>;

function PrivateRequest({ matter, row, refresh }: {
  matter: string; row: HeldDisclosure; refresh: () => Promise<void>;
}) {
  const [client, setClient] = useState("");
  const [other, setOther] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [scope, setScope] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function act(action: () => Promise<unknown>) {
    setBusy(true); setError("");
    try { await action(); await refresh(); }
    catch (e) { setError(String(e)); }
    finally { setBusy(false); }
  }
  const parties = [{ role: "client", name: client }, ...(other.trim() ? [{role: "counterparty", name: other}] : [])];
  if (row.sent) return <section className="disclosure" aria-label="Disclosure permission">
    <p>You shared this request with {row.recipient_name}.</p>
    <button disabled={busy} onClick={() => act(() => api.revokeDisclosure(row.id))}>
      Withdraw permission for further access
    </button>
    {error && <p role="alert">{error}</p>}
  </section>;
  return <section className="disclosure" aria-label="Private request">
    <h3>Private request for {row.recipient_name}</h3>
    {row.status === "cleared" ? <>
      <p>{row.package.purpose}</p><p>{row.package.content.question}</p>
      <dl>{Object.entries(row.package.content.facts).map(([key, value]) =>
        <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
      <label>Permitted reply <select value={scope} onChange={e => setScope(e.target.value)}>
        <option value="">Service information only</option><option value="legal_advice">Legal advice</option>
        <option value="legal_opinion">Legal opinion</option><option value="document_review">Document review</option>
      </select></label>
      <button disabled={busy} onClick={() => act(() => api.approveDisclosure(row, scope))}>Approve disclosure and send</button>
    </> : ["not_started", "expired", "withdrawn", "needs_information"].includes(row.status) ? <>
      <p>Share party names for a conflict check. Your question and facts stay private.</p>
      {preview ? <>
        <p>{preview.shared.purpose}</p>
        <ul>{preview.shared.parties.map(p => <li key={p.role + p.name}>{p.role} · {p.name}</li>)}</ul>
        <button disabled={busy} onClick={() => act(() => api.requestScreening(matter, row.recipient_agent_id, preview))}>Send screening request</button>
        <button disabled={busy} onClick={() => setPreview(null)}>Edit names</button>
      </> : <>
        <label>Client name <input value={client} onChange={e => setClient(e.target.value)} /></label>
        <label>Other party <input value={other} onChange={e => setOther(e.target.value)} /></label>
        <button disabled={busy || !client.trim()} onClick={() => act(async () =>
          setPreview(await api.previewScreening(matter, row.recipient_agent_id, parties)))}>Preview conflict check</button>
      </>}
    </> : <p role="status">Conflict check · {row.status.replaceAll("_", " ")}</p>}
    <button disabled={busy} onClick={() => refresh().catch(e => setError(String(e)))}>Refresh status</button>
    <button disabled={busy} onClick={() => act(() => api.revokeDisclosure(row.id))}>Discard private request</button>
    {error && <p role="alert">{error}</p>}
  </section>;
}

export function ClientDisclosures({ matter, version, onSent }: {
  matter: string; version: number; onSent: () => Promise<void>;
}) {
  const [rows, setRows] = useState<HeldDisclosure[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.disclosures(matter).then(result => { if (active) { setRows(result.disclosures); setError(""); } })
      .catch(e => { if (active) setError(String(e)); });
    return () => { active = false; };
  }, [matter, version]);
  async function refresh() { setRows((await api.disclosures(matter)).disclosures); await onSent(); }
  return <>
    {error && <p role="alert">{error}</p>}
    {!error && rows.length === 0 && (
      <p className="inspector-empty">No active disclosures or pending private requests on this matter yet.</p>
    )}
    {rows.map(row => <PrivateRequest key={row.id} matter={matter} row={row} refresh={refresh} />)}
  </>;
}

export function ScreeningInbox({ version }: { version: number }) {
  const [entries, setEntries] = useState<Awaited<ReturnType<typeof api.screeningInbox>>["screenings"]>([]);
  const [detail, setDetail] = useState<Screening | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function refresh() { setEntries((await api.screeningInbox()).screenings); }
  useEffect(() => {
    let active = true;
    api.screeningInbox().then(result => { if (active) { setEntries(result.screenings); setError(""); } })
      .catch(e => { if (active) setError(String(e)); });
    return () => { active = false; };
  }, [version]);
  async function act(action: () => Promise<void>) {
    setBusy(true); setError("");
    try { await action(); } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  async function decide(decision: string, reason?: string) {
    if (!detail) return;
    await api.decideScreening(detail, decision, reason);
    setDetail(decision === "start_review" ? await api.screeningDetail(detail.id) : null);
    await refresh();
  }
  if (!entries.length && !detail && !error) return null;
  return <section className="console-step">
    <h2>Conflict checks</h2>
    <button className="link-btn" disabled={busy} onClick={() => act(refresh)}>Refresh conflict checks</button>
    {entries.map(row => <button key={row.id} disabled={busy} onClick={() => act(async () =>
      setDetail(await api.screeningDetail(row.id)))}>Open conflict check · {row.state.replaceAll("_", " ")}</button>)}
    {detail && <div className="review-card"><p>{detail.package.purpose}</p>
      <ul>{detail.package.parties.map(([role, name]) => <li key={role + name}>{role} · {name}</li>)}</ul>
      {detail.state === "requested" && <button disabled={busy} onClick={() => act(() => decide("start_review"))}>Start conflict review</button>}
      {detail.state === "in_review" && <>
        <button disabled={busy} onClick={() => act(() => decide("clear", "no_conflict_found"))}>Clear for 30 days</button>
        <button disabled={busy} onClick={() => act(() => decide("conflict", "cannot_act"))}>Unable to act</button>
      </>}
    </div>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
