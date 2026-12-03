import { useState } from "react";
import {
  api,
  type ClientScreeningView,
  type ScreeningCreateRequest,
  type ScreeningParty,
  type ScreeningPartyRole,
  type ScreeningPreviewRequest,
  type ScreeningPreviewResponse,
} from "../lib/api";
import { dayLabel, purposeLabel } from "../lib/purposes";
import { titleCase } from "../lib/titleCase";

export interface ScreeningStepApi {
  previewConflictScreening: (matterId: string, body: ScreeningPreviewRequest) => Promise<ScreeningPreviewResponse>;
  createConflictScreening: (matterId: string, body: ScreeningCreateRequest) => Promise<ClientScreeningView>;
  withdrawScreening: (screeningId: string, operationId: string) => Promise<ClientScreeningView>;
}

export interface ScreeningStepProps {
  matterId: string;
  recipientAgentId: string;
  recipientDisplayName: string;
  initialScreening?: ClientScreeningView | null;
  client?: ScreeningStepApi;
  onUpdated?: (screening: ClientScreeningView | null) => void;
}

function makeId(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `${prefix}-${Date.now().toString(36)}-${rand}`;
}

// The person's view of a check, in plain words.
export function screeningStatusText(status: string, firm: string): string {
  switch (status) {
    case "requested": return `Waiting for ${firm}`;
    case "in_review": return `${firm} is checking`;
    case "needs_information": return `${firm} needs more information`;
    case "cleared": return "Cleared";
    case "unavailable": return "Unavailable";
    case "expired": return "Expired";
    case "withdrawn": return "Withdrawn";
    default: return titleCase(status.replaceAll("_", " "));
  }
}

// The conflict check with one lawyer: only party names and roles are shared.
// Once it clears, each later step (files, a direct chat, a consultation) asks
// for permission for exactly what it shares, where the person chooses it.
export function ScreeningStep({
  matterId,
  recipientAgentId,
  recipientDisplayName,
  initialScreening = null,
  client = api,
  onUpdated,
}: ScreeningStepProps) {
  const [parties, setParties] = useState<ScreeningParty[]>([
    { name: "", role: "client" },
    { name: "", role: "counterparty" },
  ]);
  const [preview, setPreview] = useState<ScreeningPreviewResponse | null>(null);
  const [screening, setScreening] = useState<ClientScreeningView | null>(initialScreening);
  const [clientRequestId, setClientRequestId] = useState<string>(() => makeId("scr"));
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const isCleared = screening?.status === "cleared";
  const isUnavailable = screening?.status === "unavailable";
  const isActiveScreening =
    screening !== null &&
    ["requested", "in_review", "needs_information", "cleared"].includes(screening.status);

  function updateParty(index: number, patch: Partial<ScreeningParty>) {
    setParties((prev) => prev.map((p, i) => (i === index ? { ...p, ...patch } : p)));
    setPreview(null);
  }

  function addParty() {
    setParties((prev) => [...prev, { name: "", role: "related_entity" }]);
    setPreview(null);
  }

  async function handlePreviewScreening() {
    setError(null);
    setBusy(true);
    try {
      const cleaned = parties
        .map((p) => ({ name: p.name.trim(), role: p.role }))
        .filter((p) => p.name.length > 0);
      const res = await client.previewConflictScreening(matterId, {
        recipient_agent_id: recipientAgentId,
        parties: cleaned,
      });
      setPreview(res);
      setClientRequestId(makeId("scr"));
    } catch {
      setError("Could not preview screening package. Check party names and roles.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApproveScreening() {
    if (!preview) return;
    setError(null);
    setBusy(true);
    try {
      const res = await client.createConflictScreening(matterId, {
        recipient_agent_id: recipientAgentId,
        parties: preview.shared.parties,
        client_request_id: clientRequestId,
        package_hash: preview.package_hash,
      });
      setScreening(res);
      setPreview(null);
      onUpdated?.(res);
    } catch {
      setError("Could not submit screening request. Preview again and retry.");
    } finally {
      setBusy(false);
    }
  }

  async function handleWithdrawScreening() {
    if (!screening) return;
    setError(null);
    setBusy(true);
    try {
      const res = await client.withdrawScreening(screening.id, makeId("wd"));
      setScreening(res);
      onUpdated?.(res);
    } catch {
      setError("Could not withdraw screening request.");
    } finally {
      setBusy(false);
    }
  }


  return (
    <section className="card" aria-label="Conflict check">
      <h3>Conflict check with {recipientDisplayName}</h3>
      <p className="muted">
        Only the names and roles below go to {recipientDisplayName}, so they can check they don't already act
        for the other side. It isn't a booking and doesn't make them your lawyer.
      </p>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {screening && (
        <div className="screening-status" data-state={screening.status}>
          <strong>{screeningStatusText(screening.status, recipientDisplayName)}</strong>
          {isUnavailable && (
            <p className="muted">
              This professional is unavailable for this matter. No further details are disclosed.
            </p>
          )}
          {screening.expires_at && !isUnavailable && (
            <span className="muted">
              {" "}· {isCleared ? "Valid until" : "They have until"} {dayLabel(screening.expires_at)}
            </span>
          )}
          {isCleared && (
            <p className="muted small">
              Cleared for: {purposeLabel(screening.permitted_purpose)}
              {screening.files_allowed === false ? " · files not allowed" : ""}. Next, share files, open a direct
              chat or ask about a consultation below. Each one shows exactly what goes before you allow it.
            </p>
          )}
          {isActiveScreening && (
            <div>
              <button type="button" disabled={busy} onClick={handleWithdrawScreening}>
                Withdraw Check
              </button>
            </div>
          )}
        </div>
      )}

      {(!screening || !isActiveScreening) && (
        <div className="screening-form">
          <h4>Who Is Involved</h4>
          {parties.map((party, idx) => (
            <div key={idx} className="party-row">
              <input
                type="text"
                aria-label={`Party ${idx + 1} name`}
                value={party.name}
                placeholder="Full name"
                onChange={(e) => updateParty(idx, { name: e.target.value })}
              />
              <select
                aria-label={`Party ${idx + 1} role`}
                value={party.role}
                onChange={(e) =>
                  updateParty(idx, { role: e.target.value as ScreeningPartyRole })
                }
              >
                <option value="client">You</option>
                <option value="counterparty">The other side</option>
                <option value="related_entity">Someone else involved</option>
              </select>
            </div>
          ))}
          <div className="actions">
            <button type="button" disabled={busy} onClick={addParty}>
              Add Someone
            </button>
            <button type="button" disabled={busy} onClick={handlePreviewScreening}>
              Preview screening package
            </button>
          </div>

          {preview && (
            <div className="screening-preview">
              <p>
                <strong>Exactly what {recipientDisplayName} receives</strong>
              </p>
              <p className="muted">
                This exact package is what the firm receives. Nothing else is shared for the
                conflict check.
              </p>
              <ul>
                {preview.shared.parties.map((p, i) => (
                  <li key={i}>
                    {ROLE_WORDS[p.role] ?? titleCase(p.role.replace(/_/g, " "))}: {p.name}
                  </li>
                ))}
              </ul>
              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Package hash</dt>
                  <dd>{preview.package_hash}</dd>
                </dl>
              </details>
              <button type="button" disabled={busy} onClick={handleApproveScreening}>
                Approve screening package
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

const ROLE_WORDS: Record<string, string> = {
  client: "You", counterparty: "The other side", related_entity: "Someone else involved",
};
