import { friendlyError } from "../lib/errors";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Inbox,
  RefreshCw,
  Send,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import "../styles/ux-referrals.css";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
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
  listReferableMatters,
  listReferrals,
  parseFactKeysInput,
  referableMatterLabel,
  referralStatusMeta,
  shortHash,
  withdrawReferral,
  type ReferableMatter,
  type ReferralRecord,
} from "../lib/referralsApi";

function formatTimestamp(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function formatDay(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, { dateStyle: "medium" });
}

function statusPillClass(tone: string): string {
  return tone === "neutral" ? "pill" : `pill pill--${tone}`;
}

// Hashes, revisions and raw IDs stay available for audit, folded away so the
// card itself reads in plain words.
function ReferralTechDetails({ referral }: { referral: ReferralRecord }) {
  return (
    <details className="tech-details">
      <summary>Technical details</summary>
      <dl>
        <dt>Package</dt>
        <dd title={referral.package_hash}>{shortHash(referral.package_hash)}</dd>
        <dt>Package hash</dt>
        <dd>{referral.package_hash}</dd>
        <dt>Revision</dt>
        <dd>{referral.revision}</dd>
        <dt>Matter</dt>
        <dd>{referral.matter_id}</dd>
        <dt>Referral</dt>
        <dd>{referral.id}</dd>
      </dl>
    </details>
  );
}

function ReferralPackage({ referral }: { referral: ReferralRecord }) {
  return (
    <div className="rf-package">
      <div className="rf-body-block">
        <span className="rf-block-label">Reason</span>
        <p className="rf-summary-text">{referral.approved_payload.reason}</p>
      </div>
      <div className="rf-body-block">
        <span className="rf-block-label">Summary</span>
        <p className="rf-summary-text">{referral.approved_payload.summary}</p>
      </div>
      <DisclosedFactsBlock referral={referral} />
    </div>
  );
}

function DisclosedFactsBlock({ referral }: { referral: ReferralRecord }) {
  const facts = referral.approved_payload.confirmed_facts ?? [];
  const keys = referral.approved_payload.confirmed_fact_keys ?? [];

  return (
    <div className="rf-body-block">
      <span className="rf-block-label">Facts shared</span>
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
        <ul className="rf-key-chips">
          {keys.map((key) => (
            <li className="rf-key-chip" key={key}>
              {factLabel(key)}
            </li>
          ))}
        </ul>
      ) : (
        <p className="rf-muted">No facts are shared in this referral.</p>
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
        err instanceof Error ? friendlyError(err) : "Could not load matter referrals.",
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
        err instanceof Error ? friendlyError(err) : "Could not approve referral.",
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
        err instanceof Error ? friendlyError(err) : "Could not decline referral.",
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
        err instanceof Error ? friendlyError(err) : "Could not withdraw referral.",
      );
      if (err instanceof ApiError && err.status === 409) {
        await load();
      }
    } finally {
      if (mountedRef.current) setBusyId(null);
    }
  }

  return (
    <section className="rf-panel rf-panel--client" aria-label="Matter referrals">
      <div className="rf-header">
        <div className="rf-title-wrap">
          <h3 className="rf-title">Referrals</h3>
          <p className="rf-subtitle">
            Your lawyer can suggest passing this matter to another lawyer. Nothing is shared
            until you approve it.
          </p>
        </div>
        <button
          type="button"
          className="icon-btn"
          aria-label="Refresh referrals"
          title="Refresh referrals"
          disabled={loading || busyId !== null}
          onClick={() => void load()}
        >
          <RefreshCw size={16} aria-hidden="true" />
        </button>
      </div>

      <div className="rf-guard" role="note">
        <ShieldCheck size={16} aria-hidden="true" />
        <p>
          Approving shares exactly what the card shows: the reason, summary and facts, and
          nothing else. If any of it changes, you will be asked again. Approving does not create
          a legal engagement with either lawyer.
        </p>
      </div>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {loading && referrals.length === 0 ? (
        <Skeleton label="Loading referrals" variant="cards" count={1} />
      ) : referrals.length === 0 ? (
        <EmptyState icon={<Send size={22} />} title="No referrals for this matter">
          If a lawyer suggests another lawyer, you will review it here first.
        </EmptyState>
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
                    <ArrowRight size={14} className="rf-route-arrow" aria-hidden="true" />
                    <span className="sr-only">to</span>
                    <span>{referral.receiving_display_name}</span>
                  </div>
                  <span className={statusPillClass(status.tone)}>{referral.state === "awaiting_client_approval"
                      ? "Awaiting your approval"
                      : status.label}</span>
                </div>

                <ReferralPackage referral={referral} />

                <div className="rf-meta-row">
                  <span>Proposed {formatDay(referral.created_at) ?? "—"}</span>
                  {referral.client_approved_at && (
                    <span>You approved {formatTimestamp(referral.client_approved_at)}</span>
                  )}
                  {referral.expires_at && !status.isTerminal && (
                    <span>Expires {formatTimestamp(referral.expires_at)}</span>
                  )}
                  {referral.decision_reason_code && (
                    <span>Outcome: {formatReasonCode(referral.decision_reason_code)}</span>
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
                        <CheckCircle2 size={16} aria-hidden="true" />
                        <span>{isBusy ? "Approving…" : "Approve exact package"}</span>
                      </button>
                    </div>

                    <div className="rf-decline-row">
                      <div className="rf-reason-control">
                        <label htmlFor={reasonSelectId}>Reason for declining (optional)</label>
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
                      <button
                        type="button"
                        className="secondary danger"
                        disabled={isBusy}
                        onClick={() => void handleDecline(referral)}
                      >
                        <XCircle size={16} aria-hidden="true" />
                        <span>Decline</span>
                      </button>
                    </div>
                  </div>
                )}

                {withdrawAllowed && (
                  <div className="rf-actions">
                    <p className="rf-muted">
                      Changed your mind? Withdrawing stops the referral before the lawyer
                      decides.
                    </p>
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
                    {referral.receiving_display_name} accepted this referral for review. This
                    does not create a legal engagement.
                  </p>
                )}

                <ReferralTechDetails referral={referral} />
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
  // Matters this profile may refer. null while loading; "unavailable" when the
  // server cannot list them (the form then falls back to a typed reference).
  const [referable, setReferable] = useState<ReferableMatter[] | null | "unavailable">(null);
  // True when the server refuses this practice's referrals to this account.
  const [noAccess, setNoAccess] = useState(false);
  const [checkedFactKeys, setCheckedFactKeys] = useState<string[]>([]);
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
      // Nothing to refer from yet: never leave the matter field "loading".
      setReferable([]);
      setNoAccess(false);
      setLoading(false);
      return;
    }

    const runId = ++runRef.current;
    setLoading(true);
    setError(null);
    setNoAccess(false);
    try {
      const [connRes, outRes, inRes, referableRes] = await Promise.all([
        api.connections(profileId),
        listReferrals({ role: "outgoing" }),
        listReferrals({ role: "incoming" }),
        // Optional: if the picker can't load, the form falls back to a typed reference.
        Promise.resolve()
          .then(() => listReferableMatters(profileId))
          .catch(() => null),
      ]);
      if (!mountedRef.current || runId !== runRef.current) return;

      const matters = Array.isArray(referableRes?.matters) ? referableRes.matters : null;
      setReferable(matters ?? "unavailable");
      if (matters) {
        setMatterIdInput((prev) =>
          matters.some((m) => m.matter_id === prev)
            ? prev
            : matters.length === 1 ? matters[0].matter_id : "",
        );
      }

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
      // Never leave the matter field saying "Loading…" after a failure.
      setReferable((prev) => (prev === null ? "unavailable" : prev));
      if (err instanceof ApiError && err.status === 404) {
        // The practice exists but this account may not refer for it (no
        // "Manage agent connections" permission on the team).
        setNoAccess(true);
      } else {
        setError(
          err instanceof Error ? friendlyError(err) : "Could not load referrals.",
        );
      }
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

  const picker = Array.isArray(referable) ? referable : null;
  const pickedMatter = picker?.find((m) => m.matter_id === matterIdInput.trim()) ?? null;
  const sharedKeys = pickedMatter?.shared_fact_keys ?? [];
  // Checked shared facts first, then any extra keys typed by name, without repeats.
  const parsedFactKeys = [
    ...checkedFactKeys.filter((k) => sharedKeys.includes(k)),
    ...parseFactKeysInput(factKeysRaw),
  ].filter((key, index, all) => all.indexOf(key) === index).slice(0, 50);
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
      setMatterIdInput(picker?.length === 1 ? picker[0].matter_id : "");
      setCheckedFactKeys([]);
      setReasonInput("");
      setSummaryInput("");
      setFactKeysRaw("");
      setSaveAsDraft(false);
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error ? friendlyError(err) : "Could not create referral.",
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
        err instanceof Error ? friendlyError(err) : "Could not withdraw referral.",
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

  const missing: string[] = [];
  if (!selectedConnection) missing.push("who to refer to");
  if (matterIdClean.length !== 32) missing.push(picker ? "a matter" : "the matter reference");
  if (!reasonInput.trim()) missing.push("a reason");
  if (!summaryInput.trim()) missing.push("a summary");
  const missingText =
    missing.length > 1
      ? `${missing.slice(0, -1).join(", ")} and ${missing[missing.length - 1]}`
      : missing[0];

  return (
    <section className="rf-panel" aria-label="Professional matter referrals" aria-busy={loading}>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {loading && referable === null && (
        <Skeleton label="Loading referrals" variant="cards" count={1} />
      )}
      {noAccess && (
        <p className="rf-field-hint" role="status">
          You can&apos;t refer matters for this practice yet. Ask a team admin to give you
          &ldquo;Manage agent connections&rdquo; in Team.
        </p>
      )}

      <section className="console-step rf-step" aria-labelledby={`${draftCheckId}-title`}>
        <div className="console-step-head">
          <h2 id={`${draftCheckId}-title`}>Refer a matter</h2>
        </div>
        <p className="muted">
          Suggest another professional you are connected with. The client reviews exactly what
          will be shared before the other lawyer sees anything.
        </p>

        <div className="rf-guard" role="note">
          <ShieldCheck size={16} aria-hidden="true" />
          <p>
            A connection never shares client records on its own. The receiving lawyer only sees
            a referral after the client approves the exact package. Accepting a referral does not
            create a legal engagement.
          </p>
        </div>

        <form className="rf-form" onSubmit={handleDraftSubmit}>
          <div className="rf-form-grid">
            <div className="rf-field">
              <label htmlFor={connSelectId}>Refer to</label>
              {connections.length === 0 ? (
                <p className="rf-field-hint" role="status">
                  {loading
                    ? "Loading your connections…"
                    : "You have no accepted connections yet. Connect with another verified professional first."}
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
              <label htmlFor={matterInputId}>{picker ? "Matter" : "Matter reference"}</label>
              {referable === null ? (
                <p className="rf-field-hint" role="status">Loading the matters you can refer…</p>
              ) : picker && picker.length === 0 ? (
                <p className="rf-field-hint" role="status" id={matterInputId}>
                  No matters to refer yet. A matter appears here once a client has contacted you
                  about it.
                </p>
              ) : picker ? (
                <>
                  <select
                    id={matterInputId}
                    value={matterIdInput}
                    disabled={busyKey !== null}
                    aria-describedby={`${matterInputId}-hint`}
                    onChange={(e) => {
                      setMatterIdInput(e.target.value);
                      setCheckedFactKeys([]);
                    }}
                  >
                    {picker.length > 1 && <option value="">Choose a matter…</option>}
                    {picker.map((m) => (
                      <option key={m.matter_id} value={m.matter_id}>
                        {referableMatterLabel(m)}
                      </option>
                    ))}
                  </select>
                  <span className="rf-field-hint" id={`${matterInputId}-hint`}>
                    Matters a client contacted you about, or that were referred to you. Only
                    what was already shared with you is shown.
                  </span>
                </>
              ) : (
                <>
                  <input
                    id={matterInputId}
                    type="text"
                    maxLength={32}
                    value={matterIdInput}
                    disabled={busyKey !== null}
                    placeholder="32 letters and numbers"
                    autoComplete="off"
                    spellCheck={false}
                    aria-describedby={`${matterInputId}-hint`}
                    onChange={(e) => setMatterIdInput(e.target.value)}
                  />
                  <span className="rf-field-hint" id={`${matterInputId}-hint`}>
                    {matterIdClean.length > 0 && matterIdClean.length < 32
                      ? `${matterIdClean.length} of 32 characters so far.`
                      : "Copy it from the matter's technical details. It must be an active matter you act on."}
                  </span>
                </>
              )}
            </div>
          </div>

          <div className="rf-field">
            <label htmlFor={reasonInputId}>Reason for the referral</label>
            <input
              id={reasonInputId}
              type="text"
              maxLength={256}
              value={reasonInput}
              disabled={busyKey !== null}
              placeholder="e.g. Needs a Lagos commercial property specialist"
              onChange={(e) => setReasonInput(e.target.value)}
            />
          </div>

          <div className="rf-field">
            <label htmlFor={summaryInputId}>Summary</label>
            <textarea
              id={summaryInputId}
              rows={3}
              maxLength={2000}
              value={summaryInput}
              disabled={busyKey !== null}
              placeholder="What the matter is about and what help is needed. The client reads this before approving."
              aria-describedby={`${summaryInputId}-hint`}
              onChange={(e) => setSummaryInput(e.target.value)}
            />
            <span className="rf-field-hint" id={`${summaryInputId}-hint`}>
              The client approves this text, and the receiving lawyer uses it to check for
              conflicts.
            </span>
          </div>

          {picker ? (
            <fieldset className="rf-field rf-facts" disabled={busyKey !== null || !pickedMatter}>
              <legend>Facts to share (optional)</legend>
              {!pickedMatter ? (
                <span className="rf-field-hint">Choose a matter to see the facts you can include.</span>
              ) : sharedKeys.length === 0 ? (
                <span className="rf-field-hint">
                  The client hasn't shared any facts with you on this matter. You can still name
                  one below; the client decides whether to include it.
                </span>
              ) : (
                <>
                  <span className="rf-field-hint">
                    Facts this client already shared with you. Tick only what the other lawyer
                    needs; the client sees the current values and approves them first.
                  </span>
                  <ul className="rf-fact-options">
                    {sharedKeys.map((key) => (
                      <li key={key}>
                        <label className="rf-checkbox-row">
                          <input
                            type="checkbox"
                            checked={checkedFactKeys.includes(key)}
                            onChange={(e) =>
                              setCheckedFactKeys((prev) =>
                                e.target.checked
                                  ? [...prev, key]
                                  : prev.filter((k) => k !== key),
                              )
                            }
                          />
                          <span>{factLabel(key)}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {pickedMatter && (
                <details className="tech-details rf-fact-extra">
                  <summary>Add another fact by name</summary>
                  <input
                    id={factKeysInputId}
                    type="text"
                    value={factKeysRaw}
                    placeholder="e.g. termination_date, unpaid_wages"
                    autoComplete="off"
                    spellCheck={false}
                    aria-label="Other facts to request, by name"
                    aria-describedby={`${factKeysInputId}-hint`}
                    onChange={(e) => setFactKeysRaw(e.target.value)}
                  />
                  <span className="rf-field-hint" id={`${factKeysInputId}-hint`}>
                    Separate names with commas. Only facts the client has confirmed are included.
                  </span>
                </details>
              )}
              {parsedFactKeys.length > 0 && (
                <ul className="rf-key-chips" aria-label="Facts that will be shared">
                  {parsedFactKeys.map((key) => (
                    <li className="rf-key-chip" key={key}>
                      {factLabel(key)}
                    </li>
                  ))}
                </ul>
              )}
            </fieldset>
          ) : (
            <div className="rf-field">
              <label htmlFor={factKeysInputId}>Facts to share (optional)</label>
              <input
                id={factKeysInputId}
                type="text"
                value={factKeysRaw}
                disabled={busyKey !== null}
                placeholder="e.g. jurisdiction, termination_date, unpaid_wages"
                autoComplete="off"
                spellCheck={false}
                aria-describedby={`${factKeysInputId}-hint`}
                onChange={(e) => setFactKeysRaw(e.target.value)}
              />
              <span className="rf-field-hint" id={`${factKeysInputId}-hint`}>
                Name the facts as they appear on the matter, separated by commas. Only facts the
                client has confirmed are shared; unconfirmed or deleted facts never are.
              </span>
              {parsedFactKeys.length > 0 && (
                <ul className="rf-key-chips" aria-label="Facts that will be shared">
                  {parsedFactKeys.map((key) => (
                    <li className="rf-key-chip" key={key}>
                      {factLabel(key)}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <label className="rf-checkbox-row" htmlFor={draftCheckId}>
            <input
              id={draftCheckId}
              type="checkbox"
              checked={saveAsDraft}
              disabled={busyKey !== null}
              onChange={(e) => setSaveAsDraft(e.target.checked)}
            />
            <span>Save as a private draft. The client is not told yet.</span>
          </label>

          <div className="rf-submit-row">
            <button type="submit" className="primary" disabled={!canSubmitDraft}>
              <Send size={16} aria-hidden="true" />
              <span>
                {busyKey === "create"
                  ? "Submitting…"
                  : saveAsDraft
                    ? "Save referral draft"
                    : "Send for client approval"}
              </span>
            </button>
            {!canSubmitDraft && busyKey === null && missingText && (
              <span className="rf-field-hint">To continue, add {missingText}.</span>
            )}
          </div>
        </form>
      </section>

      <section className="console-step rf-step" aria-labelledby={`${draftCheckId}-incoming`}>
        <div className="console-step-head">
          <h2 id={`${draftCheckId}-incoming`}>
            Incoming referrals
            {incoming.length > 0 && <span className="rf-count num">{incoming.length}</span>}
          </h2>
          <button
            type="button"
            className="icon-btn"
            aria-label="Refresh referrals"
            title="Refresh referrals"
            disabled={loading || busyKey !== null}
            onClick={() => void loadAll()}
          >
            <RefreshCw size={16} aria-hidden="true" />
          </button>
        </div>
        <p className="muted">Referrals other professionals sent you, after the client approved them.</p>

        {loading && incoming.length === 0 ? (
          <Skeleton label="Loading incoming referrals" variant="cards" count={1} />
        ) : incoming.length === 0 ? (
          <EmptyState icon={<Inbox size={22} />} title="No incoming referrals">
            When a connected professional refers a matter to you and the client approves, it
            appears here.
          </EmptyState>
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
                    <span className={statusPillClass(status.tone)}>{status.label}</span>
                  </div>

                  <ReferralPackage referral={referral} />

                  <div className="rf-meta-row">
                    <span>
                      Client approved {formatTimestamp(referral.client_approved_at) ?? "—"}
                    </span>
                    {referral.decision_reason_code && (
                      <span>Decision: {formatReasonCode(referral.decision_reason_code)}</span>
                    )}
                  </div>

                  {decideAllowed && (
                    <div className="rf-actions">
                      <div className="rf-form-grid">
                        <div className="rf-reason-control">
                          <label htmlFor={acceptSelectId}>If you accept</label>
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
                          <label htmlFor={declineSelectId}>If you decline</label>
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
                          <CheckCircle2 size={16} aria-hidden="true" />
                          <span>Accept referral</span>
                        </button>
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={isBusy}
                          onClick={() => void handleDecide(referral, "decline")}
                        >
                          <XCircle size={16} aria-hidden="true" />
                          <span>Decline referral</span>
                        </button>
                      </div>
                      <p className="rf-non-engagement">
                        Accepting means you will review the matter. It does not create a legal
                        engagement with the client.
                      </p>
                    </div>
                  )}

                  <ReferralTechDetails referral={referral} />
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="console-step rf-step" aria-labelledby={`${draftCheckId}-outgoing`}>
        <div className="console-step-head">
          <h2 id={`${draftCheckId}-outgoing`}>
            Referrals you sent
            {outgoing.length > 0 && <span className="rf-count num">{outgoing.length}</span>}
          </h2>
        </div>
        <p className="muted">Track where each referral stands with the client and the other lawyer.</p>

        {loading && outgoing.length === 0 ? (
          <Skeleton label="Loading sent referrals" variant="cards" count={1} />
        ) : outgoing.length === 0 ? (
          <EmptyState icon={<Send size={22} />} title="No referrals sent yet">
            Referrals you create above appear here, with their status.
          </EmptyState>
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
                    <span className={statusPillClass(status.tone)}>{status.label}</span>
                  </div>

                  <ReferralPackage referral={referral} />

                  <div className="rf-meta-row">
                    <span>Created {formatTimestamp(referral.created_at) ?? "—"}</span>
                    {referral.decision_reason_code && (
                      <span>Outcome: {formatReasonCode(referral.decision_reason_code)}</span>
                    )}
                  </div>

                  {withdrawAllowed && (
                    <div className="rf-actions">
                      <div className="rf-decline-row">
                        <div className="rf-reason-control">
                          <label htmlFor={withdrawSelectId}>Reason for withdrawing</label>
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

                  <ReferralTechDetails referral={referral} />
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </section>
  );
}
