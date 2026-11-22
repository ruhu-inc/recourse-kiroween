import { friendlyError } from "../lib/errors";
import { useEffect, useState } from "react";
import { ApiError, api, type HeldDisclosure } from "../lib/api";
import {
  documentsExtendedApi,
  type DocumentsExtendedClient,
  type HeldRequestItem,
  type MatterMandateItem,
} from "../lib/documentsExtendedApi";

export { ScreeningInbox, type ScreeningInboxApi, type ScreeningInboxProps } from "./ScreeningInbox";

type Preview = Awaited<ReturnType<typeof api.previewScreening>>;

const TERMINAL_HELD_STATES = new Set(["withdrawn", "expired", "released", "cancelled"]);

function isMissingEndpointError(err: unknown): boolean {
  if (err instanceof ApiError) {
    return err.status === 404 || err.status === 405 || err.status === 501;
  }
  if (err && typeof err === "object" && "status" in err) {
    const status = (err as { status?: unknown }).status;
    return status === 404 || status === 405 || status === 501;
  }
  return false;
}

function errorText(err: unknown): string {
  return friendlyError(err);
}

// Server states and codes ("awaiting_conflict_screening") in plain sentence case.
function sentenceCase(code: string): string {
  const text = code.replaceAll("_", " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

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
    catch (e) { setError(friendlyError(e)); }
    finally { setBusy(false); }
  }
  const parties = [{ role: "client", name: client }, ...(other.trim() ? [{ role: "counterparty", name: other }] : [])];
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
    <button disabled={busy} onClick={() => refresh().catch(e => setError(friendlyError(e)))}>Refresh status</button>
    <button disabled={busy} onClick={() => act(() => api.revokeDisclosure(row.id))}>Discard private request</button>
    {error && <p role="alert">{error}</p>}
  </section>;
}

export type DisclosuresExtendedClient = Pick<
  DocumentsExtendedClient,
  "listHeldRequests" | "withdrawHeldRequest" | "listMandates" | "revokeMandate"
>;

export function ClientDisclosures({
  matter,
  version,
  onSent,
  extendedClient = documentsExtendedApi,
}: {
  matter: string;
  version: number;
  onSent: () => Promise<void>;
  extendedClient?: DisclosuresExtendedClient;
}) {
  const [rows, setRows] = useState<HeldDisclosure[]>([]);
  const [heldRequests, setHeldRequests] = useState<HeldRequestItem[]>([]);
  const [mandates, setMandates] = useState<MatterMandateItem[]>([]);
  const [error, setError] = useState("");
  const [heldError, setHeldError] = useState("");
  const [mandateError, setMandateError] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api.disclosures(matter)
      .then((result) => {
        if (active) {
          setRows(result.disclosures);
          setError("");
        }
      })
      .catch((e) => {
        if (active) setError(errorText(e));
      });

    extendedClient
      .listHeldRequests(matter)
      .then((result) => {
        if (active) {
          setHeldRequests(result.held_requests ?? []);
          setHeldError("");
        }
      })
      .catch((e) => {
        if (!active) return;
        if (isMissingEndpointError(e)) {
          setHeldRequests([]);
          setHeldError("");
        } else {
          setHeldError(errorText(e));
        }
      });

    extendedClient
      .listMandates(matter)
      .then((result) => {
        if (active) {
          setMandates(result.mandates ?? []);
          setMandateError("");
        }
      })
      .catch((e) => {
        if (!active) return;
        if (isMissingEndpointError(e)) {
          setMandates([]);
          setMandateError("");
        } else {
          setMandateError(errorText(e));
        }
      });

    return () => {
      active = false;
    };
  }, [matter, version, extendedClient]);

  async function refresh() {
    setRows((await api.disclosures(matter)).disclosures);
    try {
      const heldRes = await extendedClient.listHeldRequests(matter);
      setHeldRequests(heldRes.held_requests ?? []);
      setHeldError("");
    } catch (e) {
      if (!isMissingEndpointError(e)) setHeldError(errorText(e));
    }
    try {
      const mandateRes = await extendedClient.listMandates(matter);
      setMandates(mandateRes.mandates ?? []);
      setMandateError("");
    } catch (e) {
      if (!isMissingEndpointError(e)) setMandateError(errorText(e));
    }
    await onSent();
  }

  async function handleWithdrawHeldRequest(item: HeldRequestItem) {
    setBusyId(`held:${item.id}`);
    setHeldError("");
    try {
      const updated = await extendedClient.withdrawHeldRequest(item.id);
      setHeldRequests((prev) =>
        prev.map((row) =>
          row.id === updated.id
            ? { ...row, state: updated.state, revision: updated.revision }
            : row,
        ),
      );
      await onSent();
    } catch (e) {
      setHeldError(errorText(e));
    } finally {
      setBusyId(null);
    }
  }

  async function handleRevokeMandate(mandate: MatterMandateItem) {
    setBusyId(`mandate:${mandate.id}`);
    setMandateError("");
    try {
      const updated = await extendedClient.revokeMandate(mandate.id);
      setMandates((prev) =>
        prev.map((row) => (row.id === updated.id ? { ...row, ...updated } : row)),
      );
      await onSent();
    } catch (e) {
      setMandateError(errorText(e));
    } finally {
      setBusyId(null);
    }
  }

  const hasNothing =
    !error && rows.length === 0 && heldRequests.length === 0 && mandates.length === 0;

  return <>
    {error && <p role="alert">{error}</p>}
    {hasNothing && (
      <p className="inspector-empty">No active disclosures or pending private requests on this matter yet.</p>
    )}
    {rows.map(row => <PrivateRequest key={row.id} matter={matter} row={row} refresh={refresh} />)}

    {(heldRequests.length > 0 || heldError) && (
      <section className="disclosure sharing-group" aria-label="Held requests" data-testid="held-requests-section">
        <h3>Held requests</h3>
        {heldError && <p className="error" role="alert">{heldError}</p>}
        <ul>
          {heldRequests.map((item) => {
            const isTerminal = TERMINAL_HELD_STATES.has(item.state);
            const isBusy = busyId === `held:${item.id}`;
            return (
              <li key={item.id} data-testid={`held-request-${item.id}`}>
                <div className="sharing-item-head">
                  <strong>{item.recipient_name ?? item.recipient_agent_id ?? item.id}</strong>
                  <span className={isTerminal ? "pill" : "pill pill--warning"}>{sentenceCase(item.state)}</span>
                </div>
                {(item.purpose || item.reason) && (
                  <p className="sharing-item-meta">
                    {item.purpose ? sentenceCase(item.purpose) : ""}
                    {item.purpose && item.reason ? " · " : ""}
                    {item.reason ? sentenceCase(item.reason) : ""}
                  </p>
                )}
                {!isTerminal && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={isBusy}
                    onClick={() => void handleWithdrawHeldRequest(item)}
                  >
                    {isBusy ? "Withdrawing…" : "Withdraw"}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      </section>
    )}

    {(mandates.length > 0 || mandateError) && (
      <section className="disclosure sharing-group" aria-label="Active mandates" data-testid="active-mandates-section">
        <h3>Active mandates</h3>
        {mandateError && <p className="error" role="alert">{mandateError}</p>}
        <ul>
          {mandates.map((mandate) => {
            const isRevoked = mandate.state === "revoked";
            const isBusy = busyId === `mandate:${mandate.id}`;
            return (
              <li key={mandate.id} data-testid={`mandate-${mandate.id}`}>
                <div className="sharing-item-head">
                  <strong>{mandate.goal}</strong>
                  <span className={isRevoked ? "pill" : "pill pill--success"}>{sentenceCase(mandate.state)}</span>
                </div>
                <p className="sharing-item-meta">
                  {mandate.allowed_recipient_agent_ids.length} recipient
                  {mandate.allowed_recipient_agent_ids.length === 1 ? "" : "s"} · max{" "}
                  {mandate.max_messages} messages
                </p>
                {!isRevoked && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={isBusy}
                    onClick={() => void handleRevokeMandate(mandate)}
                  >
                    {isBusy ? "Revoking…" : "Revoke mandate"}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      </section>
    )}
  </>;
}
