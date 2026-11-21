import { useEffect, useState } from "react";
import {
  api,
  type ScreenerInboxItem,
  type ScreenerScreeningDetail,
  type ScreeningDecisionRequest,
  type ScreeningDecisionResponse,
} from "../lib/api";

export interface ScreeningInboxApi {
  listConflictScreeningInbox: (limit?: number) => Promise<{ screenings: ScreenerInboxItem[] }>;
  getScreening: (screeningId: string) => Promise<ScreenerScreeningDetail>;
  recordScreeningDecision: (
    screeningId: string,
    body: ScreeningDecisionRequest,
  ) => Promise<ScreeningDecisionResponse>;
}

export interface ScreeningInboxProps {
  initialItems?: ScreenerInboxItem[];
  version?: number;
  client?: ScreeningInboxApi;
  onDecided?: (response: ScreeningDecisionResponse) => void;
}

function makeOpId(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `${prefix}-${Date.now().toString(36)}-${rand}`;
}

const REASON_OPTIONS: Record<ScreeningDecisionRequest["decision"], string[]> = {
  start_review: [],
  clear: ["no_conflict_found"],
  conflict: ["conflict_identified", "cannot_act"],
  needs_information: [
    "need_party_identifiers",
    "need_entity_relationships",
    "need_role_clarification",
  ],
};

export function ScreeningInbox({
  initialItems,
  version,
  client = api as unknown as ScreeningInboxApi,
  onDecided,
}: ScreeningInboxProps) {
  const hasSeedItems = initialItems !== undefined && initialItems.length > 0;
  const [items, setItems] = useState<ScreenerInboxItem[]>(initialItems ?? []);
  const [selected, setSelected] = useState<ScreenerScreeningDetail | null>(null);
  const [decision, setDecision] = useState<ScreeningDecisionRequest["decision"]>("clear");
  const [reasonCode, setReasonCode] = useState<string>("no_conflict_found");
  const [validDays, setValidDays] = useState<number>(30);
  const [permittedPurpose, setPermittedPurpose] = useState<string>("consultation_request");
  const [filesAllowed, setFilesAllowed] = useState<boolean>(false);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (hasSeedItems && version === undefined) return;
    let active = true;
    setError(null);
    setBusy(true);
    client
      .listConflictScreeningInbox(50)
      .then((res) => {
        if (active) setItems(res.screenings);
      })
      .catch(() => {
        if (active) setError("Could not load conflict screening inbox.");
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, [client, version, hasSeedItems]);

  async function refreshInbox() {
    setError(null);
    setBusy(true);
    try {
      const res = await client.listConflictScreeningInbox(50);
      setItems(res.screenings);
    } catch {
      setError("Could not load conflict screening inbox.");
    } finally {
      setBusy(false);
    }
  }

  async function openScreening(screeningId: string) {
    setError(null);
    setBusy(true);
    try {
      const detail = await client.getScreening(screeningId);
      setSelected(detail);
    } catch {
      setError("Could not open screening package.");
    } finally {
      setBusy(false);
    }
  }

  function handleDecisionChange(next: ScreeningDecisionRequest["decision"]) {
    setDecision(next);
    const options = REASON_OPTIONS[next];
    setReasonCode(options.length > 0 ? options[0] : "");
  }

  async function submitDecision() {
    if (!selected) return;
    setError(null);
    setBusy(true);
    try {
      const payload: ScreeningDecisionRequest = {
        operation_id: makeOpId("dec"),
        expected_revision: selected.revision,
        decision,
        reason_code: decision === "start_review" ? null : reasonCode,
        valid_days: decision === "clear" ? validDays : null,
        permitted_purpose:
          decision === "clear" && permittedPurpose.trim() ? permittedPurpose.trim() : null,
        files_allowed: decision === "clear" ? filesAllowed : null,
      };
      const res = await client.recordScreeningDecision(selected.id, payload);
      setSelected({
        ...selected,
        state: res.state,
        effective_state: res.state,
        revision: res.revision,
        expires_at: res.expires_at,
      });
      onDecided?.(res);
    } catch {
      setError("Could not record screening decision. Reload to check the current revision.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-label="Conflict screening inbox">
      <div className="header-row">
        <h3>Conflict screening inbox</h3>
        <button type="button" disabled={busy} onClick={refreshInbox}>
          Refresh inbox
        </button>
      </div>
      <p className="muted">
        Inbox entries show counts and status only. Open a screening package to inspect submitted
        party names (every read is audited).
      </p>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {items.length === 0 ? (
        <p className="muted">No open conflict screenings.</p>
      ) : (
        <ul className="screening-inbox-list">
          {items.map((item) => (
            <li key={item.id}>
              <span>
                Screening {item.id} · {item.state} · {item.party_count} parties · rev{" "}
                {item.revision}
              </span>
              {item.expires_at && <span className="muted"> · expires {item.expires_at}</span>}
              <button
                type="button"
                disabled={busy}
                onClick={() => openScreening(item.id)}
              >
                Open package
              </button>
            </li>
          ))}
        </ul>
      )}

      {selected && (
        <div className="screening-detail">
          <h4>Screening package {selected.id}</h4>
          <p className="muted">
            State: {selected.effective_state} · Revision: {selected.revision}
            {selected.expires_at ? ` · Expires: ${selected.expires_at}` : ""}
          </p>
          <ul>
            {selected.package.parties.map((p, idx) => (
              <li key={idx}>
                {p.role}: {p.name}
              </li>
            ))}
          </ul>

          <div className="decision-form">
            <label>
              Decision
              <select
                aria-label="Screening decision"
                value={decision}
                onChange={(e) =>
                  handleDecisionChange(e.target.value as ScreeningDecisionRequest["decision"])
                }
              >
                <option value="clear">Clear</option>
                <option value="conflict">Conflict</option>
                <option value="needs_information">Needs information</option>
                <option value="start_review">Start review</option>
              </select>
            </label>

            {REASON_OPTIONS[decision].length > 0 && (
              <label>
                Reason code
                <select
                  aria-label="Reason code"
                  value={reasonCode}
                  onChange={(e) => setReasonCode(e.target.value)}
                >
                  {REASON_OPTIONS[decision].map((rc) => (
                    <option key={rc} value={rc}>
                      {rc}
                    </option>
                  ))}
                </select>
              </label>
            )}

            {decision === "clear" && (
              <>
                <label>
                  Valid days
                  <input
                    type="number"
                    aria-label="Valid days"
                    min={1}
                    max={180}
                    value={validDays}
                    onChange={(e) => setValidDays(Number(e.target.value) || 30)}
                  />
                </label>
                <label>
                  Permitted intake purpose
                  <input
                    type="text"
                    aria-label="Permitted intake purpose"
                    value={permittedPurpose}
                    onChange={(e) => setPermittedPurpose(e.target.value)}
                  />
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={filesAllowed}
                    onChange={(e) => setFilesAllowed(e.target.checked)}
                  />
                  Allow file/excerpt disclosure under this clearance
                </label>
              </>
            )}

            <button type="button" disabled={busy} onClick={submitDecision}>
              Record decision
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
