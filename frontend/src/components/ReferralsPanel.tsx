import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  CheckCircle2,
  FileKey2,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import "../styles/ux-referrals.css";
import { api, ApiError, type ProfessionalConnection } from "../lib/api";
import { factLabel } from "../lib/factLabels";
import {
  REFERRAL_ACCEPT_REASONS,
  REFERRAL_CLIENT_DECLINE_REASONS,
  REFERRAL_DECLINE_REASONS,
  REFERRAL_WITHDRAW_REASONS,
  canClientApprove,
  canReceivingDecide,
  canWithdrawReferral,
  clientApproveReferral,
  clientDeclineReferral,
  createReferral,
  decideReferral,
  formatReasonCode,
  listReferrals,
  parseFactKeysInput,
  referralStatusMeta,
  shortHash,
  withdrawReferral,
  type ReferralRecord,
} from "../lib/referralsApi";

function formatTimestamp(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function PackageHashBlock({ referral }: { referral: ReferralRecord }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rf-hash-box">
      <div className="rf-hash-row">
        <span className="rf-hash-label">
          <FileKey2 size={12} aria-hidden="true" />
          <span>Exact package hash (rev {referral.revision})</span>
        </span>
        <button
          type="button"
          className="link-btn"
          onClick={() => setExpanded((prev) => !prev)}
        >
          {expanded ? "Hide full hash" : "Show full SHA-256"}
        </button>
      </div>
      <code className="rf-hash-code" title={referral.package_hash}>
        {expanded ? referral.package_hash : shortHash(referral.package_hash)}
      </code>
    </div>
  );
}

function DisclosedFactsBlock({ referral }: { referral: ReferralRecord }) {
  const facts = referral.approved_payload.confirmed_facts ?? [];
  const keys = referral.approved_payload.confirmed_fact_keys ?? [];

  return (
    <div className="rf-body-block">
      <span className="rf-block-label">Disclosed confirmed facts</span>
      {facts.length > 0 ? (
        <dl className="rf-facts-dl">
          {facts.map((fact) => (
            <div className="rf-fact-row" key={`${fact.key}:${fact.value}`}>
              <dt>{factLabel(fact.key)}</dt>
              <dd>{fact.value}</dd>
            </div>
          ))}
        </dl>
      ) : keys.length > 0 ? (
        <div className="rf-key-chips">
          {keys.map((key) => (
            <span className="rf-key-chip" key={key}>
              {factLabel(key)} ({key})
            </span>
          ))}
        </div>
      ) : (
        <p className="rf-subtitle">No confirmed facts attached to this package.</p>
      )}
    </div>
  );
}

/* ============================================================================
   ClientReferralsPanel — client review, hash-bound exact approval, or decline
   ============================================================================ */

export interface ClientReferralsPanelProps {
  matterId: string;
}

export function ClientReferralsPanel({ matterId }: ClientReferralsPanelProps) {
  const [referrals, setReferrals] = useState<ReferralRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [declineReasons, setDeclineReasons] = useState<Record<string, string>>(
    {},
  );
  const runRef = useRef(0);
  const mountedRef = useRef(true);

  const load = useCallback(async () => {
    const runId = ++runRef.current;
    setLoading(true);
    setError(null);
    try {
      const res = await listReferrals({ role: "client" });
      if (!mountedRef.current || runId !== runRef.current) return;
      const scoped = res.client_referrals.filter(
        (item) => item.matter_id === matterId,
      );
      setReferrals(scoped);
    } catch (err) {
      if (!mountedRef.current || runId !== runRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not load matter referrals.",
      );
    } finally {
      if (mountedRef.current && runId === runRef.current) {
        setLoading(false);
      }
    }
  }, [matterId]);

  useEffect(() => {
    mountedRef.current = true;
    void load();
    return () => {
      mountedRef.current = false;
      runRef.current++;
    };
  }, [load]);

  async function handleApprove(referral: ReferralRecord) {
    if (busyId) return;
    setBusyId(referral.id);
    setError(null);
    try {
      const updated = await clientApproveReferral(
        referral.id,
        referral.package_hash,
        referral.revision,
      );
      if (!mountedRef.current) return;
      setReferrals((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not approve referral.",
      );
      if (err instanceof ApiError && err.status === 409) {
        await load();
      }
    } finally {
      if (mountedRef.current) setBusyId(null);
    }
  }

  async function handleDecline(referral: ReferralRecord) {
    if (busyId) return;
    setBusyId(referral.id);
    setError(null);
    const reasonCode = declineReasons[referral.id] ?? "client_declined";
    try {
      const updated = await clientDeclineReferral(
        referral.id,
        reasonCode,
        referral.revision,
      );
      if (!mountedRef.current) return;
      setReferrals((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not decline referral.",
      );
      if (err instanceof ApiError && err.status === 409) {
        await load();
      }
    } finally {
      if (mountedRef.current) setBusyId(null);
    }
  }

  async function handleWithdraw(referral: ReferralRecord) {
    if (busyId) return;
    setBusyId(referral.id);
    setError(null);
    try {
      const updated = await withdrawReferral(
        referral.id,
        "withdrawn",
        referral.revision,
      );
      if (!mountedRef.current) return;
      setReferrals((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not withdraw referral.",
      );
      if (err instanceof ApiError && err.status === 409) {
        await load();
      }
    } finally {
      if (mountedRef.current) setBusyId(null);
    }
  }

  return (
    <section className="rf-panel" aria-label="Matter referrals">
      <div className="rf-header">
        <div className="rf-title-wrap">
          <h3 className="rf-title">
            <ShieldCheck size={16} aria-hidden="true" />
            <span>Matter Referrals</span>
          </h3>
          <p className="rf-subtitle">
            Review lawyer-to-lawyer referral proposals before any facts are
            delivered.
          </p>
        </div>
        <button
          type="button"
          className="link-btn"
          disabled={loading || busyId !== null}
          onClick={() => void load()}
        >
          <RefreshCw size={13} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>

      <div className="rf-guard" role="note">
        <ShieldAlert size={14} aria-hidden="true" />
        <p>
          Approving a referral binds your consent to the exact SHA-256 package
          hash shown below. Referral approval never creates an automatic legal
          engagement.
        </p>
      </div>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {loading && referrals.length === 0 ? (
        <p className="rf-subtitle" role="status">
          Loading referrals…
        </p>
      ) : referrals.length === 0 ? (
        <p className="rf-empty">
          No lawyer-to-lawyer referrals have been proposed for this matter yet.
        </p>
      ) : (
        <ul className="rf-list">
          {referrals.map((referral) => {
            const status = referralStatusMeta(referral.state);
            const isBusy = busyId === referral.id;
            const approveAllowed = canClientApprove(referral);
            const withdrawAllowed =
              referral.state === "sent" && canWithdrawReferral(referral);
            const reasonSelectId = `client-decline-reason-${referral.id}`;

            return (
              <li className="rf-card" key={referral.id}>
                <div className="rf-card-head">
                  <div className="rf-route">
                    <span>{referral.referring_display_name}</span>
                    <ArrowRight
                      size={14}
                      className="rf-route-arrow"
                      aria-hidden="true"
                    />
                    <span>{referral.receiving_display_name}</span>
                  </div>
                  <span className={`rf-status rf-status--${status.tone}`}>
                    {status.label}
                  </span>
                </div>

                <PackageHashBlock referral={referral} />

                <div className="rf-body-block">
                  <span className="rf-block-label">Referral reason</span>
                  <p className="rf-summary-text">
                    {referral.approved_payload.reason}
                  </p>
                </div>

                <div className="rf-body-block">
                  <span className="rf-block-label">Referral summary</span>
                  <p className="rf-summary-text">
                    {referral.approved_payload.summary}
                  </p>
                </div>

                <DisclosedFactsBlock referral={referral} />

                <div className="rf-meta-row">
                  <span>
                    Created: {formatTimestamp(referral.created_at) ?? "—"}
                  </span>
                  {referral.client_approved_at && (
                    <span>
                      Approved: {formatTimestamp(referral.client_approved_at)}
                    </span>
                  )}
                  {referral.expires_at && !status.isTerminal && (
                    <span>Expires: {formatTimestamp(referral.expires_at)}</span>
                  )}
                  {referral.decision_reason_code && (
                    <span>
                      Outcome reason:{" "}
                      {formatReasonCode(referral.decision_reason_code)}
                    </span>
                  )}
                </div>

                {approveAllowed && (
                  <div className="rf-actions">
                    <div className="rf-action-buttons">
                      <button
                        type="button"
                        className="primary"
                        disabled={isBusy}
                        onClick={() => void handleApprove(referral)}
                      >
                        <CheckCircle2 size={15} aria-hidden="true" />
                        <span>
                          {isBusy ? "Approving…" : "Approve exact package"}
                        </span>
                      </button>
                    </div>

                    <div className="rf-reason-control">
                      <label htmlFor={reasonSelectId}>
                        Decline reason (optional)
                      </label>
                      <select
                        id={reasonSelectId}
                        value={declineReasons[referral.id] ?? "client_declined"}
                        disabled={isBusy}
                        onChange={(e) =>
                          setDeclineReasons((prev) => ({
                            ...prev,
                            [referral.id]: e.target.value,
                          }))
                        }
                      >
                        {REFERRAL_CLIENT_DECLINE_REASONS.map((opt) => (
                          <option key={opt.code} value={opt.code}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="rf-action-buttons">
                      <button
                        type="button"
                        className="secondary danger"
                        disabled={isBusy}
                        onClick={() => void handleDecline(referral)}
                      >
                        <XCircle size={15} aria-hidden="true" />
                        <span>Decline</span>
                      </button>
                    </div>
                  </div>
                )}

                {withdrawAllowed && (
                  <div className="rf-actions">
                    <div className="rf-action-buttons">
                      <button
                        type="button"
                        className="secondary danger"
                        disabled={isBusy}
                        onClick={() => void handleWithdraw(referral)}
                      >
                        <span>Withdraw referral</span>
                      </button>
                    </div>
                  </div>
                )}

                {referral.state === "accepted" && (
                  <p className="rf-non-engagement">
                    Accepted for review by {referral.receiving_display_name}. No
                    automatic legal engagement has been formed.
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/* ============================================================================
   ProfessionalReferralsPanel — draft outgoing, withdraw, and decide incoming
   ============================================================================ */

export interface ProfessionalReferralsPanelProps {
  profileId: string;
}

export function ProfessionalReferralsPanel({
  profileId,
}: ProfessionalReferralsPanelProps) {
  const connSelectId = useId();
  const matterInputId = useId();
  const reasonInputId = useId();
  const summaryInputId = useId();
  const factKeysInputId = useId();
  const draftCheckId = useId();

  const [connections, setConnections] = useState<ProfessionalConnection[]>([]);
  const [outgoing, setOutgoing] = useState<ReferralRecord[]>([]);
  const [incoming, setIncoming] = useState<ReferralRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  // Draft form state
  const [selectedConnectionId, setSelectedConnectionId] = useState("");
  const [matterIdInput, setMatterIdInput] = useState("");
  const [reasonInput, setReasonInput] = useState("");
  const [summaryInput, setSummaryInput] = useState("");
  const [factKeysRaw, setFactKeysRaw] = useState("");
  const [saveAsDraft, setSaveAsDraft] = useState(false);

  // Per-card reason codes
  const [decisionReasons, setDecisionReasons] = useState<
    Record<string, { accept: string; decline: string }>
  >({});
  const [withdrawReasons, setWithdrawReasons] = useState<
    Record<string, string>
  >({});

  const runRef = useRef(0);
  const mountedRef = useRef(true);

  const loadAll = useCallback(async () => {
    if (!profileId) {
      setConnections([]);
      setOutgoing([]);
      setIncoming([]);
      setLoading(false);
      return;
    }

    const runId = ++runRef.current;
    setLoading(true);
    setError(null);
    try {
      const [connRes, outRes, inRes] = await Promise.all([
        api.connections(profileId),
        listReferrals({ role: "outgoing" }),
        listReferrals({ role: "incoming" }),
      ]);
      if (!mountedRef.current || runId !== runRef.current) return;

      const accepted = connRes.connections.filter(
        (c) => c.state === "accepted" && !c.blocked_by_you,
      );
      setConnections(accepted);
      setSelectedConnectionId((prev) =>
        accepted.some((c) => c.id === prev) ? prev : (accepted[0]?.id ?? ""),
      );

      setOutgoing(
        outRes.outgoing_referrals.filter(
          (r) => r.referring_profile_id === profileId,
        ),
      );
      setIncoming(
        inRes.incoming_referrals.filter(
          (r) => r.receiving_profile_id === profileId,
        ),
      );
    } catch (err) {
      if (!mountedRef.current || runId !== runRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not load referrals.",
      );
    } finally {
      if (mountedRef.current && runId === runRef.current) {
        setLoading(false);
      }
    }
  }, [profileId]);

  useEffect(() => {
    mountedRef.current = true;
    void loadAll();
    return () => {
      mountedRef.current = false;
      runRef.current++;
    };
  }, [loadAll]);

  const parsedFactKeys = parseFactKeysInput(factKeysRaw);
  const selectedConnection = connections.find(
    (c) => c.id === selectedConnectionId,
  );
  const matterIdClean = matterIdInput.trim();
  const canSubmitDraft =
    Boolean(profileId) &&
    Boolean(selectedConnection) &&
    matterIdClean.length === 32 &&
    summaryInput.trim().length > 0 &&
    reasonInput.trim().length > 0 &&
    busyKey === null;

  async function handleDraftSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmitDraft || !selectedConnection) return;

    setBusyKey("create");
    setError(null);
    try {
      const created = await createReferral({
        referring_profile_id: profileId,
        receiving_profile_id: selectedConnection.peer_profile_id,
        matter_id: matterIdClean,
        fact_keys: parsedFactKeys,
        summary: summaryInput.trim(),
        reason: reasonInput.trim(),
        save_as_draft: saveAsDraft,
      });
      if (!mountedRef.current) return;
      setOutgoing((prev) => [
        created,
        ...prev.filter((item) => item.id !== created.id),
      ]);
      setMatterIdInput("");
      setReasonInput("");
      setSummaryInput("");
      setFactKeysRaw("");
      setSaveAsDraft(false);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not create referral.",
      );
    } finally {
      if (mountedRef.current) setBusyKey(null);
    }
  }

  async function handleWithdraw(referral: ReferralRecord) {
    if (busyKey) return;
    setBusyKey(referral.id);
    setError(null);
    const reasonCode = withdrawReasons[referral.id] ?? "withdrawn";
    try {
      const updated = await withdrawReferral(
        referral.id,
        reasonCode,
        referral.revision,
      );
      if (!mountedRef.current) return;
      setOutgoing((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? err.message : "Could not withdraw referral.",
      );
      if (err instanceof ApiError && err.status === 409) {
        await loadAll();
      }
    } finally {
      if (mountedRef.current) setBusyKey(null);
    }
  }

  async function handleDecide(
    referral: ReferralRecord,
    decision: "accept" | "decline",
  ) {
    if (busyKey) return;
    setBusyKey(referral.id);
    setError(null);
    const picked = decisionReasons[referral.id];
    const reasonCode =
      decision === "accept"
        ? (picked?.accept ?? "accepted_for_review")
        : (picked?.decline ?? "conflict_of_interest");
    try {
      const updated = await decideReferral(referral.id, decision, {
        expectedRevision: referral.revision,
        expectedHash: referral.package_hash,
        reasonCode,
      });
      if (!mountedRef.current) return;
      setIncoming((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error
          ? err.message
          : "Could not record referral decision.",
      );
      if (err instanceof ApiError && err.status === 409) {
        await loadAll();
      }
    } finally {
      if (mountedRef.current) setBusyKey(null);
    }
  }

  return (
    <section className="rf-panel" aria-label="Professional matter referrals">
      <div className="rf-header">
        <div className="rf-title-wrap">
          <h2 className="rf-title">
            <Send size={16} aria-hidden="true" />
            <span>Matter Referrals</span>
          </h2>
          <p className="rf-subtitle">
            Refer active matters across accepted professional connections with
            exact client approval, and review incoming client-approved
            referrals.
          </p>
        </div>
        <button
          type="button"
          className="link-btn"
          disabled={loading || busyKey !== null}
          onClick={() => void loadAll()}
        >
          <RefreshCw size={13} aria-hidden="true" />
          <span>Refresh referrals</span>
        </button>
      </div>

      <div className="rf-guard" role="note">
        <ShieldAlert size={14} aria-hidden="true" />
        <p>
          An accepted connection never shares client records on its own.
          Receiving lawyers cannot see a referral until the client approves the
          exact package hash. Accepting a referral does not form an automatic
          legal engagement.
        </p>
      </div>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {/* Draft new referral */}
      <div className="rf-section">
        <div className="rf-section-head">
          <h3 className="rf-section-title">Draft a new referral</h3>
        </div>

        <form className="rf-form" onSubmit={handleDraftSubmit}>
          <div className="rf-form-grid">
            <div className="rf-field">
              <label htmlFor={connSelectId}>Accepted connection</label>
              {connections.length === 0 ? (
                <p className="rf-field-hint" role="status">
                  No accepted professional connections yet. Connect with another
                  verified professional first.
                </p>
              ) : (
                <select
                  id={connSelectId}
                  value={selectedConnectionId}
                  disabled={busyKey !== null}
                  onChange={(e) => setSelectedConnectionId(e.target.value)}
                >
                  {connections.map((conn) => (
                    <option key={conn.id} value={conn.id}>
                      {conn.peer_display_name}
                    </option>
                  ))}
                </select>
              )}
            </div>

            <div className="rf-field">
              <label htmlFor={matterInputId}>Matter ID</label>
              <input
                id={matterInputId}
                type="text"
                maxLength={32}
                value={matterIdInput}
                disabled={busyKey !== null}
                placeholder="32-character matter ID"
                onChange={(e) => setMatterIdInput(e.target.value)}
              />
              <span className="rf-field-hint">
                Must be an active matter you have an authorized relationship
                with (32 characters).
              </span>
            </div>
          </div>

          <div className="rf-field">
            <label htmlFor={reasonInputId}>Referral reason / note</label>
            <input
              id={reasonInputId}
              type="text"
              maxLength={256}
              value={reasonInput}
              disabled={busyKey !== null}
              placeholder="e.g., Specialized California employment litigation counsel requested"
              onChange={(e) => setReasonInput(e.target.value)}
            />
          </div>

          <div className="rf-field">
            <label htmlFor={summaryInputId}>Referral summary</label>
            <textarea
              id={summaryInputId}
              rows={3}
              maxLength={2000}
              value={summaryInput}
              disabled={busyKey !== null}
              placeholder="Summarize the legal scope for client approval and receiving lawyer screening…"
              onChange={(e) => setSummaryInput(e.target.value)}
            />
          </div>

          <div className="rf-field">
            <label htmlFor={factKeysInputId}>
              Confirmed fact keys to disclose (optional)
            </label>
            <input
              id={factKeysInputId}
              type="text"
              value={factKeysRaw}
              disabled={busyKey !== null}
              placeholder="e.g., jurisdiction, termination_date, unpaid_wages"
              onChange={(e) => setFactKeysRaw(e.target.value)}
            />
            <span className="rf-field-hint">
              Comma-separated keys. Only client-confirmed facts are resolved and
              bound into the package hash; candidate or deleted facts are never
              included.
            </span>
            {parsedFactKeys.length > 0 && (
              <div className="rf-key-chips">
                {parsedFactKeys.map((key) => (
                  <span className="rf-key-chip" key={key}>
                    {key}
                  </span>
                ))}
              </div>
            )}
          </div>

          <label className="rf-checkbox-row" htmlFor={draftCheckId}>
            <input
              id={draftCheckId}
              type="checkbox"
              checked={saveAsDraft}
              disabled={busyKey !== null}
              onChange={(e) => setSaveAsDraft(e.target.checked)}
            />
            <span>Save as private draft (do not notify client yet)</span>
          </label>

          <div className="rf-action-buttons">
            <button
              type="submit"
              className="primary"
              disabled={!canSubmitDraft}
            >
              <Send size={15} aria-hidden="true" />
              <span>
                {busyKey === "create"
                  ? "Submitting…"
                  : saveAsDraft
                    ? "Save referral draft"
                    : "Send for client approval"}
              </span>
            </button>
          </div>
        </form>
      </div>

      {/* Incoming client-approved referrals */}
      <div className="rf-section">
        <div className="rf-section-head">
          <h3 className="rf-section-title">
            Incoming referrals ({incoming.length})
          </h3>
        </div>

        {loading && incoming.length === 0 ? (
          <p className="rf-subtitle" role="status">
            Loading incoming referrals…
          </p>
        ) : incoming.length === 0 ? (
          <p className="rf-empty">
            No client-approved incoming referrals for this profile.
          </p>
        ) : (
          <ul className="rf-list">
            {incoming.map((referral) => {
              const status = referralStatusMeta(referral.state);
              const isBusy = busyKey === referral.id;
              const decideAllowed = canReceivingDecide(referral);
              const acceptSelectId = `accept-reason-${referral.id}`;
              const declineSelectId = `decline-reason-${referral.id}`;
              const picked = decisionReasons[referral.id] ?? {
                accept: "accepted_for_review",
                decline: "conflict_of_interest",
              };

              return (
                <li className="rf-card" key={referral.id}>
                  <div className="rf-card-head">
                    <div className="rf-route">
                      <span>From {referral.referring_display_name}</span>
                    </div>
                    <span className={`rf-status rf-status--${status.tone}`}>
                      {status.label}
                    </span>
                  </div>

                  <PackageHashBlock referral={referral} />

                  <div className="rf-body-block">
                    <span className="rf-block-label">Referral reason</span>
                    <p className="rf-summary-text">
                      {referral.approved_payload.reason}
                    </p>
                  </div>

                  <div className="rf-body-block">
                    <span className="rf-block-label">Referral summary</span>
                    <p className="rf-summary-text">
                      {referral.approved_payload.summary}
                    </p>
                  </div>

                  <DisclosedFactsBlock referral={referral} />

                  <div className="rf-meta-row">
                    <span>
                      Client approved:{" "}
                      {formatTimestamp(referral.client_approved_at) ?? "—"}
                    </span>
                    {referral.decision_reason_code && (
                      <span>
                        Decision reason:{" "}
                        {formatReasonCode(referral.decision_reason_code)}
                      </span>
                    )}
                  </div>

                  {decideAllowed && (
                    <div className="rf-actions">
                      <div className="rf-form-grid">
                        <div className="rf-reason-control">
                          <label htmlFor={acceptSelectId}>Accept reason</label>
                          <select
                            id={acceptSelectId}
                            value={picked.accept}
                            disabled={isBusy}
                            onChange={(e) =>
                              setDecisionReasons((prev) => ({
                                ...prev,
                                [referral.id]: {
                                  ...picked,
                                  accept: e.target.value,
                                },
                              }))
                            }
                          >
                            {REFERRAL_ACCEPT_REASONS.map((opt) => (
                              <option key={opt.code} value={opt.code}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="rf-reason-control">
                          <label htmlFor={declineSelectId}>Decline reason</label>
                          <select
                            id={declineSelectId}
                            value={picked.decline}
                            disabled={isBusy}
                            onChange={(e) =>
                              setDecisionReasons((prev) => ({
                                ...prev,
                                [referral.id]: {
                                  ...picked,
                                  decline: e.target.value,
                                },
                              }))
                            }
                          >
                            {REFERRAL_DECLINE_REASONS.map((opt) => (
                              <option key={opt.code} value={opt.code}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="rf-action-buttons">
                        <button
                          type="button"
                          className="primary"
                          disabled={isBusy}
                          onClick={() => void handleDecide(referral, "accept")}
                        >
                          <CheckCircle2 size={15} aria-hidden="true" />
                          <span>Accept referral</span>
                        </button>
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={isBusy}
                          onClick={() => void handleDecide(referral, "decline")}
                        >
                          <XCircle size={15} aria-hidden="true" />
                          <span>Decline referral</span>
                        </button>
                      </div>
                      <p className="rf-non-engagement">
                        Accepting a referral does not establish an automatic
                        attorney-client engagement.
                      </p>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Outgoing referrals */}
      <div className="rf-section">
        <div className="rf-section-head">
          <h3 className="rf-section-title">
            Outgoing referrals ({outgoing.length})
          </h3>
        </div>

        {loading && outgoing.length === 0 ? (
          <p className="rf-subtitle" role="status">
            Loading outgoing referrals…
          </p>
        ) : outgoing.length === 0 ? (
          <p className="rf-empty">
            No outgoing referrals created for this profile yet.
          </p>
        ) : (
          <ul className="rf-list">
            {outgoing.map((referral) => {
              const status = referralStatusMeta(referral.state);
              const isBusy = busyKey === referral.id;
              const withdrawAllowed = canWithdrawReferral(referral);
              const withdrawSelectId = `withdraw-reason-${referral.id}`;

              return (
                <li className="rf-card" key={referral.id}>
                  <div className="rf-card-head">
                    <div className="rf-route">
                      <span>To {referral.receiving_display_name}</span>
                    </div>
                    <span className={`rf-status rf-status--${status.tone}`}>
                      {status.label}
                    </span>
                  </div>

                  <PackageHashBlock referral={referral} />

                  <div className="rf-body-block">
                    <span className="rf-block-label">Referral reason</span>
                    <p className="rf-summary-text">
                      {referral.approved_payload.reason}
                    </p>
                  </div>

                  <div className="rf-body-block">
                    <span className="rf-block-label">Referral summary</span>
                    <p className="rf-summary-text">
                      {referral.approved_payload.summary}
                    </p>
                  </div>

                  <DisclosedFactsBlock referral={referral} />

                  <div className="rf-meta-row">
                    <span>Matter: {shortHash(referral.matter_id, 6, 6)}</span>
                    <span>
                      Created: {formatTimestamp(referral.created_at) ?? "—"}
                    </span>
                    {referral.decision_reason_code && (
                      <span>
                        Outcome reason:{" "}
                        {formatReasonCode(referral.decision_reason_code)}
                      </span>
                    )}
                  </div>

                  {withdrawAllowed && (
                    <div className="rf-actions">
                      <div className="rf-reason-control">
                        <label htmlFor={withdrawSelectId}>
                          Withdrawal reason
                        </label>
                        <select
                          id={withdrawSelectId}
                          value={withdrawReasons[referral.id] ?? "withdrawn"}
                          disabled={isBusy}
                          onChange={(e) =>
                            setWithdrawReasons((prev) => ({
                              ...prev,
                              [referral.id]: e.target.value,
                            }))
                          }
                        >
                          {REFERRAL_WITHDRAW_REASONS.map((opt) => (
                            <option key={opt.code} value={opt.code}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="rf-action-buttons">
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={isBusy}
                          onClick={() => void handleWithdraw(referral)}
                        >
                          <span>{isBusy ? "Withdrawing…" : "Withdraw"}</span>
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
