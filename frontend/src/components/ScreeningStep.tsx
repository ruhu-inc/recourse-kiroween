import { useState } from "react";
import {
  api,
  type ClientScreeningView,
  type ScreeningCreateRequest,
  type ScreeningParty,
  type ScreeningPartyRole,
  type ScreeningPreviewRequest,
  type ScreeningPreviewResponse,
  type SubstantiveConsentCreateRequest,
  type SubstantiveConsentPreviewRequest,
  type SubstantiveConsentPreviewResponse,
  type SubstantiveConsentRecord,
} from "../lib/api";

export interface ScreeningStepApi {
  previewConflictScreening: (matterId: string, body: ScreeningPreviewRequest) => Promise<ScreeningPreviewResponse>;
  createConflictScreening: (matterId: string, body: ScreeningCreateRequest) => Promise<ClientScreeningView>;
  withdrawScreening: (screeningId: string, operationId: string) => Promise<ClientScreeningView>;
  previewSubstantiveConsent: (
    matterId: string,
    body: SubstantiveConsentPreviewRequest,
  ) => Promise<SubstantiveConsentPreviewResponse>;
  createSubstantiveConsent: (
    matterId: string,
    body: SubstantiveConsentCreateRequest,
  ) => Promise<SubstantiveConsentRecord>;
  revokeSubstantiveConsent: (consentId: string) => Promise<{ id: string; revoked_at: string }>;
}

export interface ScreeningStepProps {
  matterId: string;
  recipientAgentId: string;
  recipientDisplayName: string;
  initialScreening?: ClientScreeningView | null;
  initialConsent?: SubstantiveConsentRecord | null;
  client?: ScreeningStepApi;
  onUpdated?: (screening: ClientScreeningView | null, consent: SubstantiveConsentRecord | null) => void;
}

function makeId(prefix: string): string {
  const rand = Math.random().toString(36).slice(2, 10);
  return `${prefix}-${Date.now().toString(36)}-${rand}`;
}

export function ScreeningStep({
  matterId,
  recipientAgentId,
  recipientDisplayName,
  initialScreening = null,
  initialConsent = null,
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
  const [consentPurpose, setConsentPurpose] = useState<string>("consultation_request");
  const [consentFields, setConsentFields] = useState<string>("facts,summary");
  const [consentPreview, setConsentPreview] = useState<SubstantiveConsentPreviewResponse | null>(null);
  const [consent, setConsent] = useState<SubstantiveConsentRecord | null>(initialConsent);
  const [busy, setBusy] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const isCleared = screening?.state === "cleared";
  const isUnavailable = screening?.state === "unavailable" || screening?.state === "conflict";
  const isActiveScreening =
    screening !== null &&
    ["requested", "in_review", "needs_information", "cleared"].includes(screening.state);
  const gateOpen = isCleared && consent !== null && consent.revoked_at === null;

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
        parties: preview.package.parties,
        client_request_id: clientRequestId,
        package_hash: preview.package_hash,
      });
      setScreening(res);
      setPreview(null);
      onUpdated?.(res, consent);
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
      setConsent(null);
      setConsentPreview(null);
      onUpdated?.(res, null);
    } catch {
      setError("Could not withdraw screening request.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePreviewConsent() {
    if (!isCleared) return;
    setError(null);
    setBusy(true);
    try {
      const fieldsList = consentFields
        .split(",")
        .map((f) => f.trim())
        .filter((f) => f.length > 0);
      const res = await client.previewSubstantiveConsent(matterId, {
        recipient_agent_id: recipientAgentId,
        purpose: consentPurpose.trim(),
        permitted_fields: fieldsList,
      });
      setConsentPreview(res);
    } catch {
      setError("Access needs fresh screening or consent.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApproveConsent() {
    if (!consentPreview) return;
    setError(null);
    setBusy(true);
    try {
      const res = await client.createSubstantiveConsent(matterId, {
        recipient_agent_id: recipientAgentId,
        screening_id: consentPreview.screening_id,
        screening_revision: consentPreview.screening_revision,
        purpose: consentPreview.purpose,
        permitted_fields: consentPreview.permitted_fields,
        fact_keys: consentPreview.fact_keys,
        file_ids: consentPreview.file_ids,
        excerpt_ids: consentPreview.excerpt_ids,
        package_revision: consentPreview.package_revision,
        package_hash: consentPreview.package_hash,
        reply_scope: consentPreview.reply_scope,
        valid_days: consentPreview.valid_days,
      });
      setConsent(res);
      setConsentPreview(null);
      onUpdated?.(screening, res);
    } catch {
      setError("Access needs fresh screening or consent.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeConsent() {
    if (!consent) return;
    setError(null);
    setBusy(true);
    try {
      const res = await client.revokeSubstantiveConsent(consent.id);
      const updated: SubstantiveConsentRecord = { ...consent, revoked_at: res.revoked_at };
      setConsent(updated);
      onUpdated?.(screening, updated);
    } catch {
      setError("Could not revoke substantive consent.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-label="Conflict screening and disclosure consent">
      <h3>Conflict screening for {recipientDisplayName}</h3>
      <p className="muted">
        Conflict screening shares only party names and roles for conflict checking. It is not a
        legal engagement, retainer, or consultation booking.
      </p>

      {!gateOpen && error !== "Access needs fresh screening or consent." && (
        <p className="muted" role="status">
          Access needs fresh screening or consent.
        </p>
      )}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {screening && (
        <div className="screening-status" data-state={screening.state}>
          <strong>
            Screening status:{" "}
            {isUnavailable ? "Unavailable" : screening.state.replaceAll("_", " ")}
          </strong>
          {isUnavailable && (
            <p className="muted">
              This professional is unavailable for this matter. No further details are disclosed.
            </p>
          )}
          {screening.expires_at && !isUnavailable && (
            <span className="muted"> · Expires {screening.expires_at}</span>
          )}
          {isActiveScreening && (
            <div>
              <button type="button" disabled={busy} onClick={handleWithdrawScreening}>
                Withdraw screening
              </button>
            </div>
          )}
        </div>
      )}

      {(!screening || !isActiveScreening) && (
        <div className="screening-form">
          <h4>Party names for conflict screening</h4>
          {parties.map((party, idx) => (
            <div key={idx} className="party-row">
              <input
                type="text"
                aria-label={`Party ${idx + 1} name`}
                value={party.name}
                placeholder="Party name"
                onChange={(e) => updateParty(idx, { name: e.target.value })}
              />
              <select
                aria-label={`Party ${idx + 1} role`}
                value={party.role}
                onChange={(e) =>
                  updateParty(idx, { role: e.target.value as ScreeningPartyRole })
                }
              >
                <option value="client">Client</option>
                <option value="counterparty">Counterparty</option>
                <option value="related_entity">Related entity</option>
              </select>
            </div>
          ))}
          <div className="actions">
            <button type="button" disabled={busy} onClick={addParty}>
              Add party
            </button>
            <button type="button" disabled={busy} onClick={handlePreviewScreening}>
              Preview screening package
            </button>
          </div>

          {preview && (
            <div className="screening-preview">
              <p>
                <strong>Exact screening package</strong> (purpose: {preview.purpose})
              </p>
              <p className="muted">
                This exact package is what the firm receives. Nothing else is shared for the
                conflict check.
              </p>
              <ul>
                {preview.package.parties.map((p, i) => (
                  <li key={i}>
                    {p.role}: {p.name}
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

      {isCleared && (
        <div className="substantive-consent-step">
          <h4>Post-clearance substantive disclosure consent</h4>
          <p className="muted">
            Clearance alone does not share matter facts. Approve an exact disclosure consent for
            this recipient when you are ready.
          </p>

          {consent && consent.revoked_at === null ? (
            <div className="consent-active">
              <p>
                Active consent for <strong>{consent.purpose}</strong> (expires {consent.expires_at})
              </p>
              <button type="button" disabled={busy} onClick={handleRevokeConsent}>
                Revoke substantive consent
              </button>
            </div>
          ) : (
            <div className="consent-form">
              <label>
                Purpose
                <input
                  type="text"
                  value={consentPurpose}
                  onChange={(e) => {
                    setConsentPurpose(e.target.value);
                    setConsentPreview(null);
                  }}
                />
              </label>
              <label>
                Permitted fields (comma-separated)
                <input
                  type="text"
                  value={consentFields}
                  onChange={(e) => {
                    setConsentFields(e.target.value);
                    setConsentPreview(null);
                  }}
                />
              </label>
              <button type="button" disabled={busy} onClick={handlePreviewConsent}>
                Preview substantive consent
              </button>

              {consentPreview && (
                <div className="consent-preview">
                  <p className="muted">
                    This exact consent is what the firm receives. Approving it shares only the
                    fields you listed, for this purpose.
                  </p>
                  <details className="tech-details">
                    <summary>Technical details</summary>
                    <dl>
                      <dt>Consent hash</dt>
                      <dd>{consentPreview.package_hash}</dd>
                    </dl>
                  </details>
                  <button type="button" disabled={busy} onClick={handleApproveConsent}>
                    Approve substantive consent
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
