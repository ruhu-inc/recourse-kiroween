import { friendlyError } from "../lib/errors";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Activity,
  AlertTriangle,
  Cpu,
  FileCheck2,
  RefreshCw,
  Shield,
  ShieldCheck,
  ShieldOff,
} from "lucide-react";
import { Tabs, type TabSpec } from "./Tabs";
import { PageHeader } from "./PageHeader";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import "../styles/ux-operator.css";
import {
  formatCallCount,
  formatInteger,
  formatMessageCount,
  formatTokenCount,
  formatUsdNanos,
  parseNonNegativeInt,
} from "../lib/budgetsApi";
import {
  ADVISORY_STATES,
  ApiError,
  LEGAL_AGENT_TASK_TYPES,
  classifyCapabilityState,
  isValidBudgetScopeKey,
  isValidHistoricalProfessionalScope,
  isValidIsoDate,
  isValidSha256Hex,
  operatorApi,
  redactPotentialPii,
  type AccountingRepairPreview,
  type AccountingRepairRecord,
  type AdviceAdmissionDecisionView,
  type AdvisoryCategoryDetail,
  type AdvisoryCategorySummary,
  type CapabilitySuspensionSummary,
  type LegalAgentTaskType,
  type ModelAllocationInspection,
  type ModelAllocationReconstructionRecord,
  type ModelUsageDetail,
  type ModelUsageObservation,
  type ModelUsageReceipt,
  type ModelUsageResolutionRecord,
  type OperatorCapabilitiesReport,
  type OperatorProfileRecord,
  type PendingVerification,
  type UsageDisputeDecision,
  type UsageDisputeInspection,
  type UsageDisputeReviewResponse,
  type VerificationDecisionRecord,
} from "../lib/operatorApi";

export type OperatorTabId =
  | "capabilities"
  | "verifications"
  | "advisory"
  | "model-usage"
  | "legal-agents";

export interface OperatorConsoleProps {
  initialTab?: OperatorTabId;
}

function makeOpId(prefix: string): string {
  const suffix =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
  return `${prefix}-${suffix}`;
}

function shortHash(value: string | null | undefined): string {
  if (!value) return "—";
  return value.length > 16 ? `${value.slice(0, 16)}…` : value;
}

function splitCsv(raw: string): string[] {
  return raw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

type PillTone = "success" | "warning" | "danger" | "info" | "neutral";

// Status pills are chosen by what an operator needs to notice: failures are red,
// anything gated or missing is amber, configured-but-unverified is quiet
// (the banner already says configured is not live), verified live is green.
function capabilityTone(state: string | null | undefined, liveAccess?: string | null): PillTone {
  const info = classifyCapabilityState(state, liveAccess);
  if (info.tone === "danger") return "danger";
  if (info.tone === "warn") return "warning";
  if (info.tone === "info") {
    return liveAccess && liveAccess !== "not_verified" ? "success" : "neutral";
  }
  return "neutral";
}

const TONE_RANK: Record<PillTone, number> = {
  danger: 0,
  warning: 1,
  info: 2,
  neutral: 3,
  success: 4,
};

function CapabilityBadge({
  state,
  liveAccess,
}: {
  state: string | null | undefined;
  liveAccess?: string | null;
}) {
  const info = classifyCapabilityState(state, liveAccess);
  return <span className={`pill pill--${capabilityTone(state, liveAccess)}`}>{info.label}</span>;
}

// "approved_for_pilot" -> "Approved for pilot". Raw values stay in technical details.
function humanize(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value.replace(/[_.-]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function advisoryStateTone(state: string): PillTone {
  if (state === "active") return "success";
  if (state === "suspended") return "danger";
  if (state === "approved_for_pilot") return "info";
  return "neutral";
}

function StatePill({ tone, children }: { tone: PillTone; children: ReactNode }) {
  return <span className={`pill pill--${tone}`}>{children}</span>;
}

function SectionHead({
  title,
  actions,
  level = 2,
}: {
  title: string;
  actions?: ReactNode;
  level?: 2 | 3;
}) {
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <div className="console-step-head op-section-head">
      <Heading>{title}</Heading>
      {actions && <div className="op-actions">{actions}</div>}
    </div>
  );
}

/* ============================================================================
   Tab 1: Capabilities
   ============================================================================ */

function CapabilitiesTab() {
  const [report, setReport] = useState<OperatorCapabilitiesReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mountedRef = useRef(true);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    setUnavailable(false);
    try {
      const data = await operatorApi.getCapabilities(signal);
      if (!mountedRef.current || signal?.aborted) return;
      setReport(data);
    } catch (err) {
      if (!mountedRef.current || signal?.aborted) return;
      if (err instanceof ApiError && err.status === 404) {
        setUnavailable(true);
      } else {
        setError(err instanceof Error ? friendlyError(err) : "Could not load capabilities report.");
      }
    } finally {
      if (mountedRef.current && !signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    void load(controller.signal);
    return () => {
      mountedRef.current = false;
      controller.abort();
    };
  }, [load]);

  if (unavailable) {
    return (
      <section className="console-step" role="status">
        <EmptyState icon={<ShieldOff size={22} />} title="Operator workspace unavailable">
          This account does not have operator access to platform capability diagnostics.
        </EmptyState>
      </section>
    );
  }

  const capabilityCards = report
    ? (
        [
          ["auth.firebase", "Sign-in (Firebase Auth)", report.capabilities["auth.firebase"]],
          ["database", "Database", report.capabilities.database],
          ["worker.dispatch", "Worker dispatch", report.capabilities["worker.dispatch"]],
          ["worker.oidc", "Worker authentication (OIDC)", report.capabilities["worker.oidc"]],
          [
            "professional.substantive_responses",
            "Substantive responses",
            report.capabilities["professional.substantive_responses"],
          ],
          ["documents", "Private documents", report.capabilities.documents],
          [
            "notifications.in_app",
            "In-app notifications",
            report.capabilities["notifications.in_app"],
          ],
          [
            "notifications.email",
            "Email notifications",
            report.capabilities["notifications.email"],
          ],
          ["consultations", "Consultations", report.capabilities.consultations],
        ] as const
      )
        .map(([key, label, cap], index) => ({
          key,
          label,
          cap,
          index,
          tone: capabilityTone(cap?.state, cap?.live_access),
        }))
        // Problems first, so a blocked or missing capability is the first thing seen.
        .sort((x, y) => TONE_RANK[x.tone] - TONE_RANK[y.tone] || x.index - y.index)
    : [];

  const models = report?.capabilities.models;
  const modelsTone = models
    ? capabilityTone(models.task_budget.state, models.task_budget.live_access)
    : "neutral";
  const counts = capabilityCards.reduce(
    (acc, card) => {
      acc[card.tone] += 1;
      return acc;
    },
    { danger: 0, warning: 0, info: 0, neutral: 0, success: 0 } as Record<PillTone, number>,
  );
  if (models) counts[modelsTone] += 1;

  return (
    <>
      <section className="console-step" aria-label="Platform capabilities">
        <SectionHead
          title="Platform capabilities"
          actions={
            <button
              type="button"
              className="secondary"
              disabled={loading}
              onClick={() => void load()}
            >
              <RefreshCw size={14} aria-hidden="true" />
              <span>Refresh</span>
            </button>
          }
        />
        <p className="muted op-lede">
          What each part of the platform is set up to do. Secret values are never shown.
        </p>

        {error && (
          <div className="error" role="alert">
            {error}
          </div>
        )}
        {loading && <Skeleton label="Loading capability report…" variant="cards" count={3} />}

        {!loading && report && models && (
          <div className="op-stack">
            <div className="op-banner" role="note">
              <AlertTriangle size={16} aria-hidden="true" />
              <div>
                <strong>Configured is not live</strong>
                <p>{report.note}</p>
              </div>
            </div>

            <div className="op-summary-row">
              <dl className="op-facts">
                <div>
                  <dt>Environment</dt>
                  <dd>{report.environment}</dd>
                </div>
                <div>
                  <dt>Region</dt>
                  <dd>{report.gcp_region}</dd>
                </div>
                <div>
                  <dt>Step budget</dt>
                  <dd className="num">{formatInteger(report.limits.step_budget_seconds)} s</dd>
                </div>
                <div>
                  <dt>Worker lease</dt>
                  <dd className="num">{formatInteger(report.limits.lease_seconds)} s</dd>
                </div>
              </dl>
              <p className="op-counts" aria-label="Capability summary">
                {counts.danger > 0 && (
                  <StatePill tone="danger">{counts.danger} failing</StatePill>
                )}
                {counts.warning > 0 && (
                  <StatePill tone="warning">{counts.warning} need attention</StatePill>
                )}
                {counts.neutral > 0 && (
                  <StatePill tone="neutral">{counts.neutral} not verified live</StatePill>
                )}
                {counts.success > 0 && (
                  <StatePill tone="success">{counts.success} verified live</StatePill>
                )}
              </p>
            </div>

            <div className="op-cap-grid">
              {capabilityCards.map(({ key, label, cap, tone }) => (
                <article key={key} className={`op-cap op-cap--${tone}`}>
                  <div className="op-cap-head">
                    <h3 className="op-cap-title">{label}</h3>
                    <CapabilityBadge state={cap?.state} liveAccess={cap?.live_access} />
                  </div>
                  {cap?.detail && <p className="op-cap-detail">{String(cap.detail)}</p>}
                  {Array.isArray(cap?.missing) && cap.missing.length > 0 && (
                    <p className="op-cap-missing">Missing settings: {cap.missing.join(", ")}</p>
                  )}
                  <dl className="op-cap-meta">
                    {cap?.mode && (
                      <div>
                        <dt>Mode</dt>
                        <dd>{cap.mode}</dd>
                      </div>
                    )}
                    <div>
                      <dt>Key</dt>
                      <dd>{key}</dd>
                    </div>
                  </dl>
                </article>
              ))}

              <article className={`op-cap op-cap--${modelsTone} op-cap--wide`}>
                <div className="op-cap-head">
                  <h3 className="op-cap-title">AI models</h3>
                  <CapabilityBadge
                    state={models.task_budget.state}
                    liveAccess={models.task_budget.live_access}
                  />
                </div>
                {models.detail && <p className="op-cap-detail">{models.detail}</p>}
                <ul className="op-model-list">
                  {(["primary", "bulk", "fallback"] as const).map((role) => {
                    const m = models[role];
                    return (
                      <li key={role} className="op-model-row">
                        <span className="op-model-role">{humanize(role)}</span>
                        <code className="op-model-id">{m.model_id || "None"}</code>
                        <CapabilityBadge state={m.state} liveAccess={m.live_access} />
                      </li>
                    );
                  })}
                </ul>
                <p className="op-cap-detail">
                  {models.task_budget.counting}. {models.task_budget.cost_accounting}.
                </p>
                <dl className="op-cap-meta">
                  <div>
                    <dt>Provider</dt>
                    <dd>{models.provider}</dd>
                  </div>
                  <div>
                    <dt>Key</dt>
                    <dd>models</dd>
                  </div>
                </dl>
              </article>
            </div>
          </div>
        )}
      </section>

      {!loading && report && (
        <section className="console-step" aria-label="Daily limits">
          <SectionHead title="Daily limits" />
          <p className="muted op-lede">
            The most each scope can use in a UTC day. Owners can set lower limits, never higher.
          </p>
          <div className="op-table-wrap">
            <table className="op-table">
              <thead>
                <tr>
                  <th scope="col">Scope</th>
                  <th scope="col" className="op-num-col">Tokens</th>
                  <th scope="col" className="op-num-col">Cost</th>
                  <th scope="col" className="op-num-col">Model calls</th>
                  <th scope="col" className="op-num-col">Messages</th>
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["platform", "Whole platform"],
                    ["user", "Each person"],
                    ["organisation", "Each organisation"],
                  ] as const
                ).map(([scopeName, scopeLabel]) => {
                  const m = report.limits.model_daily[scopeName];
                  const msgMax = report.limits.message_daily[scopeName];
                  return (
                    <tr key={scopeName}>
                      <th scope="row">{scopeLabel}</th>
                      <td className="op-num-col num">{formatTokenCount(m.max_tokens)}</td>
                      <td className="op-num-col num">{formatUsdNanos(m.max_cost_usd_nanos)}</td>
                      <td className="op-num-col num">{formatCallCount(m.max_model_calls)}</td>
                      <td className="op-num-col num">{formatMessageCount(msgMax)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

/* ============================================================================
   Tab 2: Verifications & Profile Suspensions
   ============================================================================ */

// Pending checks to decide, with the practice's name, its evidence and when it
// came in, so an operator never needs a record ID from the database (manual
// test O1). An operator's own firm is listed but left to another operator.
function PendingVerificationsList() {
  const [rows, setRows] = useState<PendingVerification[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const reasonId = useId();

  const load = useCallback(async () => {
    setError(null);
    try {
      const list = await operatorApi.pendingVerifications();
      setRows(Array.isArray(list) ? list : []);
    } catch (err) {
      setRows([]);
      setError(err instanceof Error ? friendlyError(err) : "Could not load pending verifications.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function decide(row: PendingVerification, approve: boolean) {
    const cleanReason = reason.trim();
    if (!approve && !cleanReason) { setError("Give a reason for rejecting this verification."); return; }
    setBusyId(row.id); setError(null); setDone(null);
    try {
      const record = await operatorApi.decideVerification(row.id, approve ? { approve: true } : { approve: false, reason: cleanReason });
      setDone(approve
        ? `${row.display_name} is verified${record.expires_at ? ` until ${formatDay(record.expires_at)}` : ""}.`
        : `${row.display_name} was not verified. They can send new evidence.`);
      setRejecting(null); setReason("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? friendlyError(err) : "Could not record the decision.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section className="console-step" aria-label="Pending verifications">
      <SectionHead title="Waiting for Verification" actions={
        <button type="button" className="secondary" disabled={busyId !== null} onClick={() => void load()}>
          <RefreshCw size={14} aria-hidden="true" /> Refresh
        </button>} />
      <p className="muted op-lede">
        Check the evidence against the regulator's register, then approve or reject. Approval lasts one year.
      </p>
      {error && <div className="error" role="alert">{error}</div>}
      {done && <p className="op-result-title" role="status">{done}</p>}
      {rows === null ? <Skeleton label="Loading pending verifications" variant="lines" />
        : rows.length === 0 ? <p className="muted">Nothing is waiting for verification.</p>
        : <ul className="op-pending-list">
          {rows.map((row) => (
            <li key={row.id} className="op-pending">
              <div className="op-pending-text">
                <strong>{row.display_name}</strong>
                {row.organisation_name && row.organisation_name !== row.display_name &&
                  <span className="muted"> · {row.organisation_name}</span>}
                <span className="op-pending-meta">
                  Evidence: {row.evidence_reference ? redactPotentialPii(row.evidence_reference) : "None given"}
                  {row.jurisdictions.length > 0 && ` · ${row.jurisdictions.join(", ")}`}
                  {row.submitted_at && ` · Sent ${formatDay(row.submitted_at)}`}
                </span>
                {row.own && <span className="op-pending-meta">Your own firm. Another operator decides this one.</span>}
              </div>
              {!row.own && rejecting !== row.id && <div className="op-actions">
                <button type="button" className="primary" disabled={busyId !== null}
                  onClick={() => void decide(row, true)}>{busyId === row.id ? "Saving…" : "Approve"}</button>
                <button type="button" className="secondary danger" disabled={busyId !== null}
                  onClick={() => { setRejecting(row.id); setReason(""); setError(null); }}>Reject…</button>
              </div>}
              {!row.own && rejecting === row.id && <div className="op-confirm-box" role="alert">
                <label htmlFor={reasonId}>Reason for rejection (kept in the verification history)</label>
                <input id={reasonId} type="text" maxLength={500} value={reason}
                  onChange={(e) => setReason(e.target.value)} disabled={busyId !== null} />
                <div className="op-actions">
                  <button type="button" className="secondary danger" disabled={busyId !== null || !reason.trim()}
                    onClick={() => void decide(row, false)}>{busyId === row.id ? "Saving…" : "Confirm rejection"}</button>
                  <button type="button" className="secondary" disabled={busyId !== null}
                    onClick={() => setRejecting(null)}>Cancel</button>
                </div>
              </div>}
            </li>
          ))}
        </ul>}
    </section>
  );
}

function formatDay(iso: string): string {
  const at = new Date(iso);
  return Number.isNaN(at.getTime()) ? iso
    : at.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function VerificationsSuspensionsTab() {
  const verIdInput = useId();
  const verExpiryInput = useId();
  const profIdInput = useId();
  const profReasonInput = useId();

  // Verification decision state
  const [verificationId, setVerificationId] = useState("");
  const [approveDecision, setApproveDecision] = useState(true);
  const [expiresAt, setExpiresAt] = useState("");
  const [verReason, setVerReason] = useState("");
  const [confirmReject, setConfirmReject] = useState(false);
  const [verBusy, setVerBusy] = useState(false);
  const [verError, setVerError] = useState<string | null>(null);
  const [verResult, setVerResult] = useState<VerificationDecisionRecord | null>(null);

  // Profile suspension / lift state
  const [profileId, setProfileId] = useState("");
  const [profileAction, setProfileAction] = useState<"suspend" | "lift">("suspend");
  const [profileReason, setProfileReason] = useState("");
  const [confirmSuspend, setConfirmSuspend] = useState(false);
  const [profBusy, setProfBusy] = useState(false);
  const [profError, setProfError] = useState<string | null>(null);
  const [profResult, setProfResult] = useState<OperatorProfileRecord | null>(null);

  async function submitVerificationDecision() {
    setVerError(null);
    const id = verificationId.trim();
    if (!id) {
      setVerError("Enter a verification record ID.");
      return;
    }
    const cleanExpiry = expiresAt.trim();
    if (cleanExpiry && !isValidIsoDate(cleanExpiry)) {
      setVerError("Verification expiry must use YYYY-MM-DD.");
      return;
    }
    const cleanReason = verReason.trim();
    if (!approveDecision && !cleanReason) {
      setVerError("Give a reason for rejecting this verification.");
      return;
    }
    setVerBusy(true);
    try {
      const record = await operatorApi.decideVerification(id, {
        approve: approveDecision,
        ...(cleanExpiry ? { expires_at: cleanExpiry } : {}),
        ...(cleanReason ? { reason: cleanReason } : {}),
      });
      setVerResult(record);
      setConfirmReject(false);
    } catch (err) {
      setVerError(err instanceof Error ? friendlyError(err) : "Could not record verification decision.");
    } finally {
      setVerBusy(false);
    }
  }

  function handleVerificationFormSubmit(event: FormEvent) {
    event.preventDefault();
    setVerError(null);
    if (!verificationId.trim()) {
      setVerError("Enter a verification record ID.");
      return;
    }
    if (!approveDecision && !confirmReject) {
      setConfirmReject(true);
      return;
    }
    void submitVerificationDecision();
  }

  async function submitProfileModeration() {
    setProfError(null);
    const id = profileId.trim();
    const reason = profileReason.trim();
    if (!id) {
      setProfError("Enter a profile ID.");
      return;
    }
    if (!reason) {
      setProfError("A documented moderation reason is required.");
      return;
    }
    setProfBusy(true);
    try {
      const updated =
        profileAction === "suspend"
          ? await operatorApi.suspendProfile(id, reason)
          : await operatorApi.liftProfileSuspension(id, reason);
      setProfResult(updated);
      setConfirmSuspend(false);
    } catch (err) {
      setProfError(err instanceof Error ? friendlyError(err) : "Profile moderation action failed.");
    } finally {
      setProfBusy(false);
    }
  }

  function handleProfileFormSubmit(event: FormEvent) {
    event.preventDefault();
    setProfError(null);
    if (!profileId.trim()) {
      setProfError("Enter a profile ID.");
      return;
    }
    if (!profileReason.trim()) {
      setProfError("A documented moderation reason is required.");
      return;
    }
    if (profileAction === "suspend" && !confirmSuspend) {
      setConfirmSuspend(true);
      return;
    }
    void submitProfileModeration();
  }

  return (
    <>
      <p className="op-note" role="note">
        <ShieldCheck size={16} aria-hidden="true" />
        <span>
          Verification shows a practice's public name and the evidence it sent. No client content
          is shown here.
        </span>
      </p>

        <PendingVerificationsList />

        {/* Verification decision by record ID (a fallback; the list above is the usual way) */}
        <section className="console-step" aria-label="Decide a professional verification">
          <SectionHead title="Decide by Record ID" />
          <p className="muted op-lede">
            Only needed for a check that isn't listed above. Rejecting blocks publication until new
            evidence is verified.
          </p>

          <form className="op-form" onSubmit={handleVerificationFormSubmit}>
            <div className="op-field">
              <label htmlFor={verIdInput}>Verification record ID</label>
              <input
                id={verIdInput}
                type="text"
                placeholder="Opaque verification ID"
                value={verificationId}
                onChange={(e) => {
                  setVerificationId(e.target.value);
                  setConfirmReject(false);
                }}
                disabled={verBusy}
              />
            </div>

            <div className="op-field-row">
              <div className="op-field">
                <label htmlFor={`${verIdInput}-outcome`}>Decision</label>
                <select
                  id={`${verIdInput}-outcome`}
                  value={approveDecision ? "approve" : "reject"}
                  onChange={(e) => {
                    setApproveDecision(e.target.value === "approve");
                    setConfirmReject(false);
                  }}
                  disabled={verBusy}
                >
                  <option value="approve">Approve verification</option>
                  <option value="reject">Reject verification</option>
                </select>
              </div>

              <div className="op-field">
                <label htmlFor={verExpiryInput}>Expiry date (optional, YYYY-MM-DD; default one year)</label>
                <input
                  id={verExpiryInput}
                  type="text"
                  placeholder="2027-12-31"
                  value={expiresAt}
                  onChange={(e) => setExpiresAt(e.target.value)}
                  disabled={verBusy || !approveDecision}
                />
              </div>
            </div>

            <div className="op-field">
              <label htmlFor={`${verIdInput}-reason`}>
                {approveDecision ? "Note (optional)" : "Reason for rejection"}
              </label>
              <input
                id={`${verIdInput}-reason`}
                type="text"
                maxLength={500}
                value={verReason}
                onChange={(e) => setVerReason(e.target.value)}
                disabled={verBusy}
              />
            </div>

            {verError && (
              <div className="error" role="alert">
                {verError}
              </div>
            )}

            {confirmReject && !approveDecision && (
              <div className="op-confirm-box" role="alert">
                <strong>Confirm verification rejection</strong>
                <p>
                  Rejecting verification <code>{verificationId.trim()}</code> marks the check as
                  rejected and blocks publication until new evidence is verified.
                </p>
                <div className="op-actions">
                  <button
                    type="button"
                    className="secondary danger"
                    disabled={verBusy}
                    onClick={() => void submitVerificationDecision()}
                  >
                    {verBusy ? "Submitting…" : "Confirm rejection"}
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    disabled={verBusy}
                    onClick={() => setConfirmReject(false)}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {!confirmReject && (
              <div className="op-actions">
                <button
                  type="submit"
                  className={approveDecision ? "primary" : "secondary danger"}
                  disabled={verBusy}
                >
                  {verBusy
                    ? "Submitting…"
                    : approveDecision
                      ? "Approve verification"
                      : "Reject verification…"}
                </button>
              </div>
            )}
          </form>

          {verResult && (
            <div className="op-result" role="status">
              <p className="op-result-title">Decision recorded</p>
              <dl className="op-kv-list">
                <div className="op-kv">
                  <dt>Verification ID</dt>
                  <dd>{verResult.id}</dd>
                </div>
                <div className="op-kv">
                  <dt>Profile ID</dt>
                  <dd>{verResult.profile_id}</dd>
                </div>
                <div className="op-kv">
                  <dt>Check type</dt>
                  <dd>{humanize(verResult.check_type)}</dd>
                </div>
                <div className="op-kv">
                  <dt>State</dt>
                  <dd>{humanize(verResult.state)}</dd>
                </div>
                <div className="op-kv">
                  <dt>Expires</dt>
                  <dd>{verResult.expires_at ?? "Not set"}</dd>
                </div>
              </dl>
            </div>
          )}
        </section>

        {/* Profile suspension / lift */}
        <section className="console-step" aria-label="Suspend or lift a professional profile">
          <SectionHead title="Suspend or lift a professional profile" />
          <p className="muted op-lede">
            Suspending removes a profile from routing at once, and its owner cannot resume it until
            an operator lifts the suspension.
          </p>

          <form className="op-form" onSubmit={handleProfileFormSubmit}>
            <div className="op-field-row">
              <div className="op-field">
                <label htmlFor={profIdInput}>Profile ID</label>
                <input
                  id={profIdInput}
                  type="text"
                  placeholder="Opaque profile ID"
                  value={profileId}
                  onChange={(e) => {
                    setProfileId(e.target.value);
                    setConfirmSuspend(false);
                  }}
                  disabled={profBusy}
                />
              </div>

              <div className="op-field">
                <label htmlFor={`${profIdInput}-action`}>Action</label>
                <select
                  id={`${profIdInput}-action`}
                  value={profileAction}
                  onChange={(e) => {
                    setProfileAction(e.target.value as "suspend" | "lift");
                    setConfirmSuspend(false);
                  }}
                  disabled={profBusy}
                >
                  <option value="suspend">Suspend profile</option>
                  <option value="lift">Lift suspension</option>
                </select>
              </div>
            </div>

            <div className="op-field">
              <label htmlFor={profReasonInput}>Moderation reason</label>
              <textarea
                id={profReasonInput}
                rows={2}
                placeholder="Documented reason (1–500 chars)"
                value={profileReason}
                onChange={(e) => {
                  setProfileReason(e.target.value);
                  setConfirmSuspend(false);
                }}
                disabled={profBusy}
              />
            </div>

            {profError && (
              <div className="error" role="alert">
                {profError}
              </div>
            )}

            {confirmSuspend && profileAction === "suspend" && (
              <div className="op-confirm-box" role="alert">
                <strong>Confirm profile suspension</strong>
                <p>
                  Suspending profile <code>{profileId.trim()}</code> immediately removes it from
                  active routing and blocks the owner from resuming until an operator lifts the
                  suspension.
                </p>
                <div className="op-actions">
                  <button
                    type="button"
                    className="secondary danger"
                    disabled={profBusy}
                    onClick={() => void submitProfileModeration()}
                  >
                    {profBusy ? "Suspending…" : "Confirm profile suspension"}
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    disabled={profBusy}
                    onClick={() => setConfirmSuspend(false)}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}

            {!confirmSuspend && (
              <div className="op-actions">
                <button
                  type="submit"
                  className={profileAction === "suspend" ? "secondary danger" : "primary"}
                  disabled={profBusy}
                >
                  {profBusy
                    ? "Submitting…"
                    : profileAction === "suspend"
                      ? "Suspend profile…"
                      : "Lift suspension"}
                </button>
              </div>
            )}
          </form>

          {profResult && (
            <div className="op-result" role="status">
              <p className="op-result-title">
                {profResult.publication_state === "suspended"
                  ? "Profile suspended"
                  : "Profile updated"}
              </p>
              <dl className="op-kv-list">
                <div className="op-kv">
                  <dt>Profile ID</dt>
                  <dd>{profResult.id}</dd>
                </div>
                <div className="op-kv">
                  <dt>Agent ID</dt>
                  <dd>{profResult.agent_id}</dd>
                </div>
                <div className="op-kv">
                  <dt>Publication state</dt>
                  <dd>{profResult.publication_state}</dd>
                </div>
                <div className="op-kv">
                  <dt>Verified</dt>
                  <dd>{profResult.verified ? "yes" : "no"}</dd>
                </div>
                <div className="op-kv op-kv--wide">
                  <dt>Suspension reason</dt>
                  <dd>{redactPotentialPii(profResult.suspension_reason) || "None"}</dd>
                </div>
              </dl>
            </div>
          )}
        </section>
    </>
  );
}

/* ============================================================================
   Tab 3: Advisory Categories
   ============================================================================ */

function AdvisoryCategoriesTab() {
  const [stateFilter, setStateFilter] = useState<string>("all");
  const [categories, setCategories] = useState<AdvisoryCategorySummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<AdvisoryCategoryDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  // New draft form
  const [newKey, setNewKey] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newJurisdictions, setNewJurisdictions] = useState("");
  const [newTopics, setNewTopics] = useState("");
  const [creating, setCreating] = useState(false);

  // Approval form
  const [approvalKind, setApprovalKind] = useState<"pilot_entry" | "activation">("pilot_entry");
  const [approvalStatement, setApprovalStatement] = useState("");
  const [approvalRefs, setApprovalRefs] = useState("");
  const [approving, setApproving] = useState(false);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Transition form
  const [targetState, setTargetState] = useState<
    "approved_for_pilot" | "active" | "suspended" | "retired"
  >("approved_for_pilot");
  const [transitionReason, setTransitionReason] = useState("");
  const [roadmapIds, setRoadmapIds] = useState("");
  const [confirmTransition, setConfirmTransition] = useState(false);
  const [transitioning, setTransitioning] = useState(false);

  // Admission lookup
  const [admissionId, setAdmissionId] = useState("");
  const [admission, setAdmission] = useState<AdviceAdmissionDecisionView | null>(null);
  const [admissionBusy, setAdmissionBusy] = useState(false);

  const mountedRef = useRef(true);

  const loadList = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      try {
        const res = await operatorApi.listAdvisoryCategories(stateFilter, signal);
        if (!mountedRef.current || signal?.aborted) return;
        setCategories(res.categories);
      } catch (err) {
        if (!mountedRef.current || signal?.aborted) return;
        setError(err instanceof Error ? friendlyError(err) : "Could not load advisory categories.");
      } finally {
        if (mountedRef.current && !signal?.aborted) setLoading(false);
      }
    },
    [stateFilter],
  );

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    void loadList(controller.signal);
    return () => {
      mountedRef.current = false;
      controller.abort();
    };
  }, [loadList]);

  async function selectCategory(id: string) {
    setSelectedId(id);
    setDetailLoading(true);
    setError(null);
    setActionNotice(null);
    setConfirmTransition(false);
    try {
      const data = await operatorApi.getAdvisoryCategory(id);
      if (mountedRef.current) setDetail(data);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not load category detail.");
      }
    } finally {
      if (mountedRef.current) setDetailLoading(false);
    }
  }

  async function handleLoadTemplate() {
    setCreating(true);
    setError(null);
    setActionNotice(null);
    try {
      const created = await operatorApi.createNoticeOptionsTemplateDraft();
      if (!mountedRef.current) return;
      setDetail(created);
      setSelectedId(created.id);
      setActionNotice(
        `Created editable draft template ${created.category_key} v${created.version} (unactivated).`,
      );
      await loadList();
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not load notice-options template.");
      }
    } finally {
      if (mountedRef.current) setCreating(false);
    }
  }

  async function handleCreateDraft(event: FormEvent) {
    event.preventDefault();
    if (!newKey.trim() || !newTitle.trim()) {
      setError("Provide both category_key and title to create a draft.");
      return;
    }
    setCreating(true);
    setError(null);
    setActionNotice(null);
    try {
      const created = await operatorApi.createAdvisoryCategory({
        category_key: newKey.trim(),
        title: newTitle.trim(),
        scope: {
          jurisdictions: splitCsv(newJurisdictions),
          topic_families: splitCsv(newTopics),
        },
      });
      if (!mountedRef.current) return;
      setDetail(created);
      setSelectedId(created.id);
      setNewKey("");
      setNewTitle("");
      setNewJurisdictions("");
      setNewTopics("");
      setActionNotice(`Created draft ${created.category_key} v${created.version}.`);
      await loadList();
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not create draft category.");
      }
    } finally {
      if (mountedRef.current) setCreating(false);
    }
  }

  async function handleRecordApproval(event: FormEvent) {
    event.preventDefault();
    if (!detail) return;
    setApproving(true);
    setError(null);
    setActionNotice(null);
    try {
      const res = await operatorApi.recordCategoryApproval(detail.id, {
        kind: approvalKind,
        statement: approvalStatement.trim(),
        evidence_refs: splitCsv(approvalRefs),
      });
      if (!mountedRef.current) return;
      setActionNotice(
        `Recorded ${res.kind} approval ${res.id} (state_changed=${String(res.state_changed)}).`,
      );
      setApprovalStatement("");
      setApprovalRefs("");
      await selectCategory(detail.id);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not record qualified approval.");
      }
    } finally {
      if (mountedRef.current) setApproving(false);
    }
  }

  async function executeTransition() {
    if (!detail) return;
    setTransitioning(true);
    setError(null);
    setActionNotice(null);
    try {
      const updated = await operatorApi.transitionAdvisoryCategory(detail.id, {
        target: targetState,
        reason: transitionReason.trim(),
        roadmap_approval_record_ids: splitCsv(roadmapIds),
      });
      if (!mountedRef.current) return;
      setDetail(updated);
      setConfirmTransition(false);
      setTransitionReason("");
      setRoadmapIds("");
      setActionNotice(`Transitioned ${updated.category_key} to ${updated.state}.`);
      await loadList();
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not transition advisory category.");
      }
    } finally {
      if (mountedRef.current) setTransitioning(false);
    }
  }

  function handleTransitionSubmit(event: FormEvent) {
    event.preventDefault();
    if (!detail) return;
    const isDestructive = targetState === "suspended" || targetState === "retired";
    if (isDestructive && !confirmTransition) {
      setConfirmTransition(true);
      return;
    }
    void executeTransition();
  }

  async function handleLookupAdmission(event: FormEvent) {
    event.preventDefault();
    if (!admissionId.trim()) return;
    setAdmissionBusy(true);
    setError(null);
    try {
      const res = await operatorApi.getAdviceAdmissionDecision(admissionId.trim());
      if (mountedRef.current) setAdmission(res);
    } catch (err) {
      if (mountedRef.current) {
        setAdmission(null);
        setError(err instanceof Error ? friendlyError(err) : "Could not load admission decision.");
      }
    } finally {
      if (mountedRef.current) setAdmissionBusy(false);
    }
  }

  return (
    <section className="console-step" aria-label="Advisory categories">
      <SectionHead
        title="Advisory categories"
        actions={
          <>
            <select
              className="op-filter"
              aria-label="Filter categories by state"
              value={stateFilter}
              onChange={(e) => setStateFilter(e.target.value)}
            >
              <option value="all">All states</option>
              {ADVISORY_STATES.map((st) => (
                <option key={st} value={st}>
                  {humanize(st)}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="secondary"
              disabled={creating}
              onClick={() => void handleLoadTemplate()}
            >
              Load notice-options template
            </button>
          </>
        }
      />
      <p className="muted op-lede">
        Categories never start active or move on by themselves. Approvals need distinct verified
        professionals, and every state change writes a receipt.
      </p>

      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {actionNotice && (
        <div className="op-success-box" role="status">
          {actionNotice}
        </div>
      )}

      <div className="op-split">
        <div className="op-section">
          <div className="op-card">
            <h3 className="op-card-title">
              Category versions <span className="op-count num">{categories.length}</span>
            </h3>
            {loading ? (
              <Skeleton label="Loading categories…" variant="lines" count={3} />
            ) : categories.length === 0 ? (
              <p className="op-empty">No advisory categories found for this filter.</p>
            ) : (
              <ul className="op-list">
                {categories.map((cat) => (
                  <li key={cat.id}>
                    <button
                      type="button"
                      className="op-list-btn"
                      aria-current={selectedId === cat.id ? "true" : undefined}
                      onClick={() => void selectCategory(cat.id)}
                    >
                      <div className="op-list-row">
                        <strong className="op-list-title">{cat.title}</strong>
                        <StatePill tone={advisoryStateTone(cat.state)}>
                          {humanize(cat.state)}
                        </StatePill>
                      </div>
                      <span className="op-list-meta">
                        <code>
                          {cat.category_key} v{cat.version}
                        </code>
                        <span className={cat.activation_blockers.length > 0 ? "op-warn-text" : ""}>
                          {cat.activation_blockers.length === 0
                            ? "No blockers"
                            : `${cat.activation_blockers.length} blocker${
                                cat.activation_blockers.length === 1 ? "" : "s"
                              }`}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <form className="op-card op-form" onSubmit={handleCreateDraft}>
            <h3 className="op-card-title">New draft category</h3>
            <div className="op-field">
              <label htmlFor="op-cat-key">Category key</label>
              <input
                id="op-cat-key"
                type="text"
                placeholder="e.g. lease_notice_v1"
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                disabled={creating}
              />
            </div>
            <div className="op-field">
              <label htmlFor="op-cat-title">Title</label>
              <input
                id="op-cat-title"
                type="text"
                placeholder="Human-readable draft title"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                disabled={creating}
              />
            </div>
            <div className="op-field">
              <label htmlFor="op-cat-j">Jurisdictions (comma-separated)</label>
              <input
                id="op-cat-j"
                type="text"
                placeholder="uk-ew, us-ny"
                value={newJurisdictions}
                onChange={(e) => setNewJurisdictions(e.target.value)}
                disabled={creating}
              />
            </div>
            <div className="op-field">
              <label htmlFor="op-cat-t">Topic families (comma-separated)</label>
              <input
                id="op-cat-t"
                type="text"
                placeholder="services_contract"
                value={newTopics}
                onChange={(e) => setNewTopics(e.target.value)}
                disabled={creating}
              />
            </div>
            <div className="op-actions">
              <button type="submit" className="secondary" disabled={creating}>
                {creating ? "Creating…" : "Create draft"}
              </button>
            </div>
          </form>
        </div>

        <div className="op-section">
          {detailLoading && <Skeleton label="Loading category detail…" variant="cards" count={2} />}
          {!detailLoading && !detail && (
            <div className="op-empty">
              <EmptyState icon={<FileCheck2 size={22} />} title="No category selected">
                Choose a category version to see its blockers, approvals and receipts.
              </EmptyState>
            </div>
          )}
          {!detailLoading && detail && (
            <article className="op-card">
              <div className="op-card-head">
                <div>
                  <h3 className="op-card-title">{detail.title}</h3>
                  <p className="op-list-meta">
                    <code>
                      {detail.category_key} v{detail.version}
                    </code>
                  </p>
                </div>
                <StatePill tone={advisoryStateTone(detail.state)}>{humanize(detail.state)}</StatePill>
              </div>

              <dl className="op-kv-list">
                <div className="op-kv">
                  <dt>Jurisdictions</dt>
                  <dd>{detail.scope.jurisdictions.join(", ") || "None"}</dd>
                </div>
                <div className="op-kv">
                  <dt>Topic families</dt>
                  <dd>{detail.scope.topic_families.join(", ") || "None"}</dd>
                </div>
              </dl>

              <details className="tech-details">
                <summary>Technical details</summary>
                <dl>
                  <dt>Revision</dt>
                  <dd>{detail.revision}</dd>
                  <dt>Content hash</dt>
                  <dd>{shortHash(detail.content_hash)}</dd>
                  <dt>Evaluation hash</dt>
                  <dd>{shortHash(detail.evaluation_evidence_hash)}</dd>
                  <dt>State</dt>
                  <dd>{detail.state}</dd>
                </dl>
              </details>

              <div className="op-block">
                <h4 className="op-block-title">
                  Activation blockers{" "}
                  <span className="op-count num">{detail.activation_blockers.length}</span>
                </h4>
                {detail.activation_blockers.length === 0 ? (
                  <p className="op-quiet">No activation blockers.</p>
                ) : (
                  <ul className="op-bullets">
                    {detail.activation_blockers.map((blocker) => (
                      <li key={blocker}>{blocker}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="op-block">
                <h4 className="op-block-title">
                  Qualified approvals{" "}
                  <span className="op-count num">{detail.approvals.length}</span>
                </h4>
                {detail.approvals.length === 0 ? (
                  <p className="op-quiet">No qualified approvals recorded yet.</p>
                ) : (
                  <ul className="op-list">
                    {detail.approvals.map((app) => (
                      <li key={app.id} className="op-row-card">
                        <div className="op-list-row">
                          <span>
                            {humanize(app.kind)} ·{" "}
                            <code className="op-inline-id">{app.approver_user_id}</code>
                          </span>
                          <StatePill tone={app.current ? "success" : "warning"}>
                            {app.current ? "Current" : "Stale: content changed"}
                          </StatePill>
                        </div>
                        {app.statement && (
                          <span className="op-quiet">{redactPotentialPii(app.statement)}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <form className="op-card op-card--sunken op-form" onSubmit={handleRecordApproval}>
                <div>
                  <h4 className="op-card-title">Record a qualified approval</h4>
                  <p className="op-quiet">Recording an approval never changes the state.</p>
                </div>
                <div className="op-field-row">
                  <div className="op-field">
                    <label htmlFor="op-app-kind">Approval kind</label>
                    <select
                      id="op-app-kind"
                      value={approvalKind}
                      onChange={(e) =>
                        setApprovalKind(e.target.value as "pilot_entry" | "activation")
                      }
                    >
                      <option value="pilot_entry">Pilot entry</option>
                      <option value="activation">Activation</option>
                    </select>
                  </div>
                  <div className="op-field">
                    <label htmlFor="op-app-refs">Evidence references (comma-separated)</label>
                    <input
                      id="op-app-refs"
                      type="text"
                      value={approvalRefs}
                      onChange={(e) => setApprovalRefs(e.target.value)}
                    />
                  </div>
                </div>
                <div className="op-field">
                  <label htmlFor="op-app-stmt">Statement</label>
                  <input
                    id="op-app-stmt"
                    type="text"
                    value={approvalStatement}
                    onChange={(e) => setApprovalStatement(e.target.value)}
                  />
                </div>
                <div className="op-actions">
                  <button type="submit" className="secondary" disabled={approving}>
                    {approving ? "Recording…" : "Record approval"}
                  </button>
                </div>
              </form>

              <form className="op-card op-card--sunken op-form" onSubmit={handleTransitionSubmit}>
                <h4 className="op-card-title">Change state</h4>
                <div className="op-field-row">
                  <div className="op-field">
                    <label htmlFor="op-trans-target">Target state</label>
                    <select
                      id="op-trans-target"
                      value={targetState}
                      onChange={(e) => {
                        setTargetState(
                          e.target.value as
                            | "approved_for_pilot"
                            | "active"
                            | "suspended"
                            | "retired",
                        );
                        setConfirmTransition(false);
                      }}
                    >
                      <option value="approved_for_pilot">Approved for pilot</option>
                      <option value="active">Active</option>
                      <option value="suspended">Suspended</option>
                      <option value="retired">Retired (permanent)</option>
                    </select>
                  </div>
                  <div className="op-field">
                    <label htmlFor="op-trans-roadmap">Roadmap approval record IDs</label>
                    <input
                      id="op-trans-roadmap"
                      type="text"
                      placeholder="comma-separated IDs"
                      value={roadmapIds}
                      onChange={(e) => setRoadmapIds(e.target.value)}
                    />
                  </div>
                </div>
                <div className="op-field">
                  <label htmlFor="op-trans-reason">Reason</label>
                  <input
                    id="op-trans-reason"
                    type="text"
                    placeholder="Required for suspension"
                    value={transitionReason}
                    onChange={(e) => setTransitionReason(e.target.value)}
                  />
                </div>

                {confirmTransition && (
                  <div className="op-confirm-box" role="alert">
                    <strong>Confirm change to “{humanize(targetState)}”</strong>
                    <p>
                      This writes an immutable transition receipt for{" "}
                      <code>{detail.category_key}</code>. Suspending halts activation immediately;
                      retiring is permanent.
                    </p>
                    <div className="op-actions">
                      <button
                        type="button"
                        className="secondary danger"
                        disabled={transitioning}
                        onClick={() => void executeTransition()}
                      >
                        {transitioning ? "Changing…" : `Confirm ${humanize(targetState).toLowerCase()}`}
                      </button>
                      <button
                        type="button"
                        className="secondary"
                        disabled={transitioning}
                        onClick={() => setConfirmTransition(false)}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )}

                {!confirmTransition && (
                  <div className="op-actions">
                    <button
                      type="submit"
                      className={
                        targetState === "suspended" || targetState === "retired"
                          ? "secondary danger"
                          : "primary"
                      }
                      disabled={transitioning}
                    >
                      {transitioning
                        ? "Changing…"
                        : `Change to ${humanize(targetState).toLowerCase()}${
                            targetState === "suspended" || targetState === "retired" ? "…" : ""
                          }`}
                    </button>
                  </div>
                )}
              </form>

              <div className="op-block">
                <h4 className="op-block-title">
                  State changes{" "}
                  <span className="op-count num">{detail.transition_receipts.length}</span>
                </h4>
                {detail.transition_receipts.length === 0 ? (
                  <p className="op-quiet">No state changes recorded yet.</p>
                ) : (
                  <ul className="op-list">
                    {detail.transition_receipts.map((rcpt) => (
                      <li key={rcpt.id} className="op-row-card">
                        <div className="op-list-row">
                          <span>
                            {humanize(rcpt.prior_state)} → {humanize(rcpt.resulting_state)}
                          </span>
                          <code className="op-inline-id" title="Receipt hash">
                            {shortHash(rcpt.receipt_hash)}
                          </code>
                        </div>
                        {rcpt.reason && (
                          <span className="op-quiet">{redactPotentialPii(rcpt.reason)}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </article>
          )}

          <form className="op-card op-form" onSubmit={handleLookupAdmission}>
            <h3 className="op-card-title">Look up an advice admission decision</h3>
            <div className="op-field-row">
              <div className="op-field">
                <label htmlFor="op-adm-id">Admission decision ID</label>
                <input
                  id="op-adm-id"
                  type="text"
                  placeholder="Opaque decision ID"
                  value={admissionId}
                  onChange={(e) => setAdmissionId(e.target.value)}
                />
              </div>
            </div>
            <div className="op-actions">
              <button type="submit" className="secondary" disabled={admissionBusy}>
                {admissionBusy ? "Looking up…" : "Look up decision"}
              </button>
            </div>
            {admission && (
              <dl className="op-kv-list">
                <div className="op-kv">
                  <dt>Decision</dt>
                  <dd>{admission.decision}</dd>
                </div>
                <div className="op-kv">
                  <dt>Kind</dt>
                  <dd>{admission.kind}</dd>
                </div>
                <div className="op-kv">
                  <dt>Category</dt>
                  <dd>
                    {admission.category_key
                      ? `${admission.category_key} v${admission.category_version ?? "?"}`
                      : "None"}
                  </dd>
                </div>
                <div className="op-kv">
                  <dt>Autonomous release</dt>
                  <dd>{admission.autonomous_release_enabled ? "enabled" : "disabled"}</dd>
                </div>
              </dl>
            )}
          </form>
        </div>
      </div>
    </section>
  );
}

/* ============================================================================
   Tab 4: Model Usage Reconciliation, Allocation, Repairs & Disputes
   ============================================================================ */

function ModelUsageTab() {
  const [receipts, setReceipts] = useState<ModelUsageReceipt[]>([]);
  const [nextAfterId, setNextAfterId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [lookupCallId, setLookupCallId] = useState("");
  const [selectedCall, setSelectedCall] = useState<ModelUsageDetail | null>(null);
  const [observations, setObservations] = useState<ModelUsageObservation[]>([]);
  const [allocationInfo, setAllocationInfo] = useState<ModelAllocationInspection | null>(null);
  const [repairPreview, setRepairPreview] = useState<AccountingRepairPreview | null>(null);
  const [repairs, setRepairs] = useState<AccountingRepairRecord[]>([]);
  const [disputeInfo, setDisputeInfo] = useState<UsageDisputeInspection | null>(null);
  const [disputeHistory, setDisputeHistory] = useState<UsageDisputeDecision[]>([]);
  const [detailLoading, setDetailLoading] = useState(false);

  // Resolve form
  const [resolveOutcome, setResolveOutcome] = useState<
    "reported_usage" | "no_execution" | "retain_ceiling"
  >("retain_ceiling");
  const [resolveRef, setResolveRef] = useState("");
  const [resolveSha, setResolveSha] = useState("");
  const [resolveInTokens, setResolveInTokens] = useState("");
  const [resolveOutTokens, setResolveOutTokens] = useState("");
  const [confirmResolve, setConfirmResolve] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [lastResolution, setLastResolution] = useState<ModelUsageResolutionRecord | null>(null);

  // Allocation reconstruct form
  const [allocRef, setAllocRef] = useState("");
  const [allocSha, setAllocSha] = useState("");
  const [allocHistScope, setAllocHistScope] = useState("");
  const [confirmAlloc, setConfirmAlloc] = useState(false);
  const [lastAlloc, setLastAlloc] = useState<ModelAllocationReconstructionRecord | null>(null);

  // Repair preview & apply form
  const [repairScopesInput, setRepairScopesInput] = useState("");
  const [repairRef, setRepairRef] = useState("");
  const [repairSha, setRepairSha] = useState("");
  const [confirmRepair, setConfirmRepair] = useState(false);

  // Dispute review form
  const [disputeOutcome, setDisputeOutcome] = useState<"reported_usage" | "retain_ceiling">(
    "retain_ceiling",
  );
  const [disputeRef, setDisputeRef] = useState("");
  const [disputeSha, setDisputeSha] = useState("");
  const [disputeInTokens, setDisputeInTokens] = useState("");
  const [disputeOutTokens, setDisputeOutTokens] = useState("");
  const [confirmDispute, setConfirmDispute] = useState(false);
  const [lastDisputeRes, setLastDisputeRes] = useState<UsageDisputeReviewResponse | null>(null);

  const mountedRef = useRef(true);

  const loadPending = useCallback(async (afterId?: string, signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    try {
      const res = await operatorApi.listPendingModelUsage({ limit: 50, after_id: afterId }, signal);
      if (!mountedRef.current || signal?.aborted) return;
      setReceipts((prev) => (afterId ? [...prev, ...res.receipts] : res.receipts));
      setNextAfterId(res.next_after_id);
    } catch (err) {
      if (!mountedRef.current || signal?.aborted) return;
      setError(err instanceof Error ? friendlyError(err) : "Could not load pending model usage.");
    } finally {
      if (mountedRef.current && !signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    void loadPending(undefined, controller.signal);
    return () => {
      mountedRef.current = false;
      controller.abort();
    };
  }, [loadPending]);

  async function inspectCall(callId: string) {
    setDetailLoading(true);
    setError(null);
    setNotice(null);
    setConfirmResolve(false);
    setConfirmAlloc(false);
    setConfirmRepair(false);
    setConfirmDispute(false);
    setRepairPreview(null);
    setDisputeInfo(null);
    setAllocationInfo(null);
    try {
      const [detail, obs, repairHist, dispHist] = await Promise.all([
        operatorApi.getModelUsageRecord(callId),
        operatorApi.listModelUsageObservations(callId, { limit: 25 }),
        operatorApi.listAccountingRepairs(callId, { limit: 25 }),
        operatorApi.listUsageDisputeHistory(callId, { limit: 25 }),
      ]);
      if (!mountedRef.current) return;
      setSelectedCall(detail);
      setObservations(obs.observations);
      setRepairs(repairHist.repairs);
      setDisputeHistory(dispHist.decisions);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not inspect model call record.");
      }
    } finally {
      if (mountedRef.current) setDetailLoading(false);
    }
  }

  async function handleLookupSubmit(event: FormEvent) {
    event.preventDefault();
    if (!lookupCallId.trim()) return;
    await inspectCall(lookupCallId.trim());
  }

  async function executeResolve() {
    if (!selectedCall) return;
    setError(null);
    setNotice(null);
    if (!resolveRef.trim() || !isValidSha256Hex(resolveSha)) {
      setError("Provide an evidence reference and a 64-character lowercase hex SHA-256.");
      return;
    }
    let inputTokens: number | undefined;
    let outputTokens: number | undefined;
    if (resolveOutcome === "reported_usage") {
      const inTok = parseNonNegativeInt(resolveInTokens, 1_000_000_000);
      const outTok = parseNonNegativeInt(resolveOutTokens, 1_000_000_000);
      if (inTok === null || inTok < 1 || outTok === null) {
        setError("Reported usage requires integer input_tokens >= 1 and output_tokens >= 0.");
        return;
      }
      inputTokens = inTok;
      outputTokens = outTok;
    }
    setActionBusy(true);
    try {
      const res = await operatorApi.resolveModelUsage(selectedCall.id, {
        expected_snapshot: selectedCall.snapshot,
        outcome: resolveOutcome,
        evidence_reference: resolveRef.trim(),
        evidence_sha256: resolveSha.trim(),
        ...(resolveOutcome === "reported_usage"
          ? { input_tokens: inputTokens, output_tokens: outputTokens }
          : {}),
      });
      if (!mountedRef.current) return;
      setLastResolution(res);
      setConfirmResolve(false);
      setNotice(`Recorded immutable usage resolution ${res.id} (${res.outcome}).`);
      await inspectCall(selectedCall.id);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not reconcile model usage.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  async function handleInspectAllocation() {
    if (!selectedCall) return;
    setActionBusy(true);
    setError(null);
    try {
      const info = await operatorApi.inspectModelAllocation(selectedCall.id);
      if (mountedRef.current) setAllocationInfo(info);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not inspect allocation.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  async function executeReconstructAllocation() {
    if (!selectedCall || !allocationInfo) return;
    setError(null);
    if (!allocRef.trim() || !isValidSha256Hex(allocSha)) {
      setError("Provide an evidence reference and 64-character lowercase hex SHA-256.");
      return;
    }
    const histScope = allocHistScope.trim();
    if (histScope && !isValidHistoricalProfessionalScope(histScope)) {
      setError("Historical professional scope must match user:<32-hex> or organisation:<32-hex>.");
      return;
    }
    setActionBusy(true);
    try {
      const record = await operatorApi.reconstructModelAllocation(selectedCall.id, {
        expected_snapshot: allocationInfo.snapshot,
        evidence_reference: allocRef.trim(),
        evidence_sha256: allocSha.trim(),
        ...(histScope ? { historical_professional_scope: histScope } : {}),
      });
      if (!mountedRef.current) return;
      setLastAlloc(record);
      setConfirmAlloc(false);
      setNotice(`Reconstructed historical allocation ${record.id}.`);
      await inspectCall(selectedCall.id);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not reconstruct allocation.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  async function handlePreviewRepair(event: FormEvent) {
    event.preventDefault();
    if (!selectedCall) return;
    setError(null);
    const scopes = splitCsv(repairScopesInput);
    if (scopes.length < 2 || scopes.length > 3 || !scopes.every(isValidBudgetScopeKey)) {
      setError(
        "Provide 2–3 comma-separated scopes matching platform, user:<32-hex>, or organisation:<32-hex>.",
      );
      return;
    }
    setActionBusy(true);
    try {
      const preview = await operatorApi.previewAccountingRepair(selectedCall.id, scopes);
      if (mountedRef.current) setRepairPreview(preview);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not preview accounting repair.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  async function executeRepair() {
    if (!selectedCall || !repairPreview) return;
    setError(null);
    const scopes = splitCsv(repairScopesInput);
    if (!repairRef.trim() || !isValidSha256Hex(repairSha)) {
      setError("Provide an evidence reference and 64-character lowercase hex SHA-256.");
      return;
    }
    setActionBusy(true);
    try {
      const rec = await operatorApi.applyAccountingRepair(selectedCall.id, {
        original_scopes: scopes,
        client_operation_id: makeOpId("repair"),
        expected_snapshot: repairPreview.snapshot,
        evidence_reference: repairRef.trim(),
        evidence_sha256: repairSha.trim(),
      });
      if (!mountedRef.current) return;
      setConfirmRepair(false);
      setNotice(`Applied accounting repair ${rec.id}.`);
      await inspectCall(selectedCall.id);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not apply accounting repair.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  async function handleInspectDispute() {
    if (!selectedCall) return;
    setActionBusy(true);
    setError(null);
    try {
      const info = await operatorApi.inspectUsageDispute(selectedCall.id);
      if (mountedRef.current) setDisputeInfo(info);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not inspect usage dispute.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  async function executeDisputeReview() {
    if (!selectedCall || !disputeInfo) return;
    setError(null);
    if (!disputeRef.trim() || !isValidSha256Hex(disputeSha)) {
      setError("Provide an evidence reference and 64-character lowercase hex SHA-256.");
      return;
    }
    let inTok: number | undefined;
    let outTok: number | undefined;
    if (disputeOutcome === "reported_usage") {
      const parsedIn = parseNonNegativeInt(disputeInTokens, 1_000_000_000);
      const parsedOut = parseNonNegativeInt(disputeOutTokens, 1_000_000_000);
      if (parsedIn === null || parsedIn < 1 || parsedOut === null) {
        setError("Reported usage requires integer input_tokens >= 1 and output_tokens >= 0.");
        return;
      }
      inTok = parsedIn;
      outTok = parsedOut;
    }
    setActionBusy(true);
    try {
      const res = await operatorApi.reviewUsageDispute(selectedCall.id, {
        client_operation_id: makeOpId("dispute"),
        expected_snapshot: disputeInfo.snapshot,
        evidence_reference: disputeRef.trim(),
        evidence_sha256: disputeSha.trim(),
        outcome: disputeOutcome,
        ...(disputeOutcome === "reported_usage"
          ? { input_tokens: inTok, output_tokens: outTok }
          : {}),
      });
      if (!mountedRef.current) return;
      setLastDisputeRes(res);
      setConfirmDispute(false);
      setNotice(
        `Recorded dispute review rev ${res.decision.revision} (state=${res.current_state}).`,
      );
      await inspectCall(selectedCall.id);
    } catch (err) {
      if (mountedRef.current) {
        setError(err instanceof Error ? friendlyError(err) : "Could not submit dispute review.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  return (
    <section className="console-step" aria-label="Model usage and repairs">
      <SectionHead title="Model usage and repairs" />
      <p className="muted op-lede">
        Settle model calls whose usage is unknown, rebuild missing allowances, repair the ledger
        and review disputes.
      </p>
      <p className="op-note" role="note">
        <ShieldCheck size={16} aria-hidden="true" />
        <span>
          Only numbers and hashes are shown. Prompts, documents and cached model answers are never
          shown or released here.
        </span>
      </p>

      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="op-success-box" role="status">
          {notice}
        </div>
      )}

      <div className="op-split">
        <div className="op-section">
          <form className="op-card op-form" onSubmit={handleLookupSubmit}>
            <h3 className="op-card-title">Look up a call</h3>
            <div className="op-field">
              <label htmlFor="op-usage-call-id">Model call ID</label>
              <input
                id="op-usage-call-id"
                type="text"
                placeholder="Opaque call ID"
                value={lookupCallId}
                onChange={(e) => setLookupCallId(e.target.value)}
              />
            </div>
            <div className="op-actions">
              <button type="submit" className="secondary" disabled={detailLoading}>
                Inspect call
              </button>
            </div>
          </form>

          <div className="op-card">
            <div className="op-card-head">
              <h3 className="op-card-title">
                Needs settling <span className="op-count num">{receipts.length}</span>
              </h3>
              <button
                type="button"
                className="link-btn"
                disabled={loading}
                onClick={() => void loadPending()}
              >
                <RefreshCw size={13} aria-hidden="true" />
                Refresh
              </button>
            </div>
            {loading && receipts.length === 0 ? (
              <Skeleton label="Loading pending usage receipts…" variant="lines" count={3} />
            ) : receipts.length === 0 ? (
              <p className="op-empty">No unresolved or unbound model usage receipts.</p>
            ) : (
              <ul className="op-list">
                {receipts.map((row) => (
                  <li key={row.id}>
                    <button
                      type="button"
                      className="op-list-btn"
                      aria-current={selectedCall?.id === row.id ? "true" : undefined}
                      onClick={() => void inspectCall(row.id)}
                    >
                      <div className="op-list-row">
                        <code className="op-list-title">{row.id}</code>
                        <StatePill tone={row.state === "usage_disputed" ? "danger" : "warning"}>
                          {humanize(row.state)}
                        </StatePill>
                      </div>
                      <span className="op-list-meta">
                        <span>{row.model}</span>
                        <span>Allowance: {humanize(row.allowance_status).toLowerCase()}</span>
                      </span>
                      <span className="op-list-meta num">
                        Reserved {formatTokenCount(row.reserved_tokens)} ·{" "}
                        {formatUsdNanos(row.reserved_cost_usd_nanos)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {nextAfterId && (
              <button
                type="button"
                className="link-btn"
                disabled={loading}
                onClick={() => void loadPending(nextAfterId)}
              >
                Load more
              </button>
            )}
          </div>
        </div>

        <div className="op-section">
          {detailLoading && (
            <Skeleton label="Loading model call accounting metadata…" variant="cards" count={2} />
          )}
          {!detailLoading && !selectedCall && (
            <div className="op-empty">
              <EmptyState icon={<Cpu size={22} />} title="No call selected">
                Choose a call that needs settling, or look one up by ID, to reconcile usage, rebuild
                its allowance, repair the ledger or review a dispute.
              </EmptyState>
            </div>
          )}
          {!detailLoading && selectedCall && (
            <div className="op-section">
              <article className="op-card">
                <div className="op-card-head">
                  <div>
                    <h3 className="op-card-title">
                      Call <code>{selectedCall.id}</code>
                    </h3>
                    <p className="op-list-meta">
                      {selectedCall.model} · {selectedCall.location}
                    </p>
                  </div>
                  <div className="op-badge-row">
                    <StatePill tone="warning">{humanize(selectedCall.state)}</StatePill>
                    <StatePill tone="neutral">
                      Allowance: {humanize(selectedCall.allowance_status).toLowerCase()}
                    </StatePill>
                  </div>
                </div>

                <dl className="op-kv-list">
                  <div className="op-kv">
                    <dt>Reserved tokens</dt>
                    <dd>{formatTokenCount(selectedCall.reserved_tokens)}</dd>
                  </div>
                  <div className="op-kv">
                    <dt>Reserved cost</dt>
                    <dd>{formatUsdNanos(selectedCall.reserved_cost_usd_nanos)}</dd>
                  </div>
                  <div className="op-kv">
                    <dt>Settled tokens</dt>
                    <dd>
                      {selectedCall.accounted_tokens !== null
                        ? formatTokenCount(selectedCall.accounted_tokens)
                        : "Unsettled"}
                    </dd>
                  </div>
                  <div className="op-kv">
                    <dt>Settled cost</dt>
                    <dd>
                      {selectedCall.accounted_cost_usd_nanos !== null
                        ? formatUsdNanos(selectedCall.accounted_cost_usd_nanos)
                        : "Unsettled"}
                    </dd>
                  </div>
                  <div className="op-kv">
                    <dt>Worker state</dt>
                    <dd>{humanize(selectedCall.worker?.state ?? "none")}</dd>
                  </div>
                </dl>

                <details className="tech-details">
                  <summary>Technical details</summary>
                  <dl>
                    <dt>Snapshot SHA-256</dt>
                    <dd>{selectedCall.snapshot}</dd>
                    <dt>State</dt>
                    <dd>{selectedCall.state}</dd>
                    <dt>Allowance status</dt>
                    <dd>{selectedCall.allowance_status}</dd>
                  </dl>
                </details>

                {/* Reconcile usage */}
                <div className="op-card op-card--sunken op-form">
                  <div>
                    <h4 className="op-card-title">Settle unknown usage</h4>
                    <p className="op-quiet">
                      Records a permanent outcome for this call. Cached model output is never
                      released.
                    </p>
                  </div>
                  <div className="op-field-row">
                    <div className="op-field">
                      <label htmlFor="op-res-outcome">Outcome</label>
                      <select
                        id="op-res-outcome"
                        value={resolveOutcome}
                        onChange={(e) => {
                          setResolveOutcome(
                            e.target.value as
                              | "reported_usage"
                              | "no_execution"
                              | "retain_ceiling",
                          );
                          setConfirmResolve(false);
                        }}
                      >
                        <option value="retain_ceiling">Keep the reserved ceiling</option>
                        <option value="reported_usage">Use reported usage</option>
                        <option value="no_execution">Model did not run</option>
                      </select>
                    </div>
                    <div className="op-field">
                      <label htmlFor="op-res-ref">Evidence reference</label>
                      <input
                        id="op-res-ref"
                        type="text"
                        value={resolveRef}
                        onChange={(e) => setResolveRef(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="op-field">
                    <label htmlFor="op-res-sha">Evidence SHA-256 (64 hex chars)</label>
                    <input
                      id="op-res-sha"
                      type="text"
                      value={resolveSha}
                      onChange={(e) => setResolveSha(e.target.value)}
                    />
                  </div>
                  {resolveOutcome === "reported_usage" && (
                    <div className="op-field-row">
                      <div className="op-field">
                        <label htmlFor="op-res-in">Input tokens</label>
                        <input
                          id="op-res-in"
                          type="text"
                          inputMode="numeric"
                          value={resolveInTokens}
                          onChange={(e) => setResolveInTokens(e.target.value)}
                        />
                      </div>
                      <div className="op-field">
                        <label htmlFor="op-res-out">Output tokens</label>
                        <input
                          id="op-res-out"
                          type="text"
                          inputMode="numeric"
                          value={resolveOutTokens}
                          onChange={(e) => setResolveOutTokens(e.target.value)}
                        />
                      </div>
                    </div>
                  )}
                  {confirmResolve ? (
                    <div className="op-confirm-box" role="alert">
                      <strong>Confirm immutable usage resolution</strong>
                      <p>
                        This permanently records “{humanize(resolveOutcome).toLowerCase()}” for call{" "}
                        <code>{selectedCall.id}</code> and never releases cached model output.
                      </p>
                      <div className="op-actions">
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={actionBusy}
                          onClick={() => void executeResolve()}
                        >
                          Confirm resolution
                        </button>
                        <button
                          type="button"
                          className="secondary"
                          onClick={() => setConfirmResolve(false)}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="op-actions">
                      <button
                        type="button"
                        className="secondary danger"
                        disabled={actionBusy}
                        onClick={() => setConfirmResolve(true)}
                      >
                        Settle usage…
                      </button>
                    </div>
                  )}
                  {lastResolution && (
                    <p className="op-quiet num">
                      Last settled: {humanize(lastResolution.outcome)} ·{" "}
                      {formatTokenCount(lastResolution.tokens_accounted)} ·{" "}
                      <code className="op-inline-id">{lastResolution.id}</code>
                    </p>
                  )}
                </div>

                {/* Allocation reconstruction */}
                <div className="op-card op-card--sunken op-form">
                  <div className="op-card-head">
                    <h4 className="op-card-title">Allowance bindings</h4>
                    <button
                      type="button"
                      className="secondary"
                      disabled={actionBusy}
                      onClick={() => void handleInspectAllocation()}
                    >
                      Inspect allocation
                    </button>
                  </div>
                  {allocationInfo && (
                    <>
                      <p className="op-quiet num">
                        {allocationInfo.bindings.length} binding
                        {allocationInfo.bindings.length === 1 ? "" : "s"} ·{" "}
                        <code className="op-inline-id" title="Snapshot">
                          {shortHash(allocationInfo.snapshot)}
                        </code>
                      </p>
                      <div className="op-field-row">
                        <div className="op-field">
                          <label htmlFor="op-alloc-ref">Evidence reference</label>
                          <input
                            id="op-alloc-ref"
                            type="text"
                            value={allocRef}
                            onChange={(e) => setAllocRef(e.target.value)}
                          />
                        </div>
                        <div className="op-field">
                          <label htmlFor="op-alloc-scope">
                            Historical professional scope (optional)
                          </label>
                          <input
                            id="op-alloc-scope"
                            type="text"
                            placeholder="organisation:<32-hex>"
                            value={allocHistScope}
                            onChange={(e) => setAllocHistScope(e.target.value)}
                          />
                        </div>
                      </div>
                      <div className="op-field">
                        <label htmlFor="op-alloc-sha">Evidence SHA-256</label>
                        <input
                          id="op-alloc-sha"
                          type="text"
                          value={allocSha}
                          onChange={(e) => setAllocSha(e.target.value)}
                        />
                      </div>
                      {confirmAlloc ? (
                        <div className="op-confirm-box" role="alert">
                          <strong>Confirm rebuilding the allowance bindings</strong>
                          <p>
                            Adds missing quota bindings for call <code>{selectedCall.id}</code> and
                            fences any active job without releasing output.
                          </p>
                          <div className="op-actions">
                            <button
                              type="button"
                              className="secondary danger"
                              disabled={actionBusy}
                              onClick={() => void executeReconstructAllocation()}
                            >
                              Confirm reconstruction
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => setConfirmAlloc(false)}
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="op-actions">
                          <button
                            type="button"
                            className="secondary danger"
                            disabled={actionBusy}
                            onClick={() => setConfirmAlloc(true)}
                          >
                            Rebuild bindings…
                          </button>
                        </div>
                      )}
                      {lastAlloc && (
                        <p className="op-quiet">
                          Rebuilt: <code className="op-inline-id">{lastAlloc.id}</code>
                        </p>
                      )}
                    </>
                  )}
                </div>

                {/* Accounting repair preview & apply */}
                <div className="op-card op-card--sunken op-form">
                  <h4 className="op-card-title">Ledger repair</h4>
                  <form className="op-form" onSubmit={handlePreviewRepair}>
                    <div className="op-field">
                      <label htmlFor="op-repair-scopes">
                        Original scopes (2–3 comma-separated)
                      </label>
                      <input
                        id="op-repair-scopes"
                        type="text"
                        placeholder="platform, user:<32-hex>"
                        value={repairScopesInput}
                        onChange={(e) => setRepairScopesInput(e.target.value)}
                      />
                    </div>
                    <div className="op-actions">
                      <button type="submit" className="secondary" disabled={actionBusy}>
                        Preview repair
                      </button>
                    </div>
                  </form>
                  {repairPreview && (
                    <div className="op-form">
                      <p className="op-quiet num">
                        Preview: {repairPreview.tasks.length} task
                        {repairPreview.tasks.length === 1 ? "" : "s"},{" "}
                        {repairPreview.allowances.length} allowance
                        {repairPreview.allowances.length === 1 ? "" : "s"} ·{" "}
                        <code className="op-inline-id" title="Snapshot">
                          {shortHash(repairPreview.snapshot)}
                        </code>
                      </p>
                      <div className="op-field-row">
                        <div className="op-field">
                          <label htmlFor="op-rep-ref">Evidence reference</label>
                          <input
                            id="op-rep-ref"
                            type="text"
                            value={repairRef}
                            onChange={(e) => setRepairRef(e.target.value)}
                          />
                        </div>
                        <div className="op-field">
                          <label htmlFor="op-rep-sha">Evidence SHA-256</label>
                          <input
                            id="op-rep-sha"
                            type="text"
                            value={repairSha}
                            onChange={(e) => setRepairSha(e.target.value)}
                          />
                        </div>
                      </div>
                      {confirmRepair ? (
                        <div className="op-confirm-box" role="alert">
                          <strong>Confirm accounting repair</strong>
                          <p>
                            Applies minimum ledger balance floor updates for call{" "}
                            <code>{selectedCall.id}</code>. Never refunds higher counters or
                            releases answers.
                          </p>
                          <div className="op-actions">
                            <button
                              type="button"
                              className="secondary danger"
                              disabled={actionBusy}
                              onClick={() => void executeRepair()}
                            >
                              Confirm repair
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => setConfirmRepair(false)}
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="op-actions">
                          <button
                            type="button"
                            className="secondary danger"
                            disabled={actionBusy}
                            onClick={() => setConfirmRepair(true)}
                          >
                            Apply repair…
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                  <p className="op-quiet num">
                    Repairs recorded: {repairs.length} · Late usage reports: {observations.length}
                  </p>
                </div>

                {/* Usage dispute inspect & review */}
                <div className="op-card op-card--sunken op-form">
                  <div className="op-card-head">
                    <h4 className="op-card-title">Late-usage dispute</h4>
                    <button
                      type="button"
                      className="secondary"
                      disabled={actionBusy}
                      onClick={() => void handleInspectDispute()}
                    >
                      Inspect dispute
                    </button>
                  </div>
                  {disputeInfo && (
                    <>
                      <p className="op-quiet num">
                        {disputeInfo.observations.count} late usage report
                        {disputeInfo.observations.count === 1 ? "" : "s"} ·{" "}
                        <code className="op-inline-id" title="Snapshot">
                          {shortHash(disputeInfo.snapshot)}
                        </code>
                      </p>
                      <div className="op-field-row">
                        <div className="op-field">
                          <label htmlFor="op-disp-outcome">Dispute outcome</label>
                          <select
                            id="op-disp-outcome"
                            value={disputeOutcome}
                            onChange={(e) =>
                              setDisputeOutcome(
                                e.target.value as "reported_usage" | "retain_ceiling",
                              )
                            }
                          >
                            <option value="retain_ceiling">Keep the reserved ceiling</option>
                            <option value="reported_usage">Use reported usage</option>
                          </select>
                        </div>
                        <div className="op-field">
                          <label htmlFor="op-disp-ref">Evidence reference</label>
                          <input
                            id="op-disp-ref"
                            type="text"
                            value={disputeRef}
                            onChange={(e) => setDisputeRef(e.target.value)}
                          />
                        </div>
                      </div>
                      <div className="op-field">
                        <label htmlFor="op-disp-sha">Evidence SHA-256</label>
                        <input
                          id="op-disp-sha"
                          type="text"
                          value={disputeSha}
                          onChange={(e) => setDisputeSha(e.target.value)}
                        />
                      </div>
                      {disputeOutcome === "reported_usage" && (
                        <div className="op-field-row">
                          <div className="op-field">
                            <label htmlFor="op-disp-in">Input tokens</label>
                            <input
                              id="op-disp-in"
                              type="text"
                              inputMode="numeric"
                              value={disputeInTokens}
                              onChange={(e) => setDisputeInTokens(e.target.value)}
                            />
                          </div>
                          <div className="op-field">
                            <label htmlFor="op-disp-out">Output tokens</label>
                            <input
                              id="op-disp-out"
                              type="text"
                              inputMode="numeric"
                              value={disputeOutTokens}
                              onChange={(e) => setDisputeOutTokens(e.target.value)}
                            />
                          </div>
                        </div>
                      )}
                      {confirmDispute ? (
                        <div className="op-confirm-box" role="alert">
                          <strong>Confirm dispute review decision</strong>
                          <p>
                            Appends an immutable dispute decision for call{" "}
                            <code>{selectedCall.id}</code>. Coverage never decreases recorded usage.
                          </p>
                          <div className="op-actions">
                            <button
                              type="button"
                              className="secondary danger"
                              disabled={actionBusy}
                              onClick={() => void executeDisputeReview()}
                            >
                              Confirm dispute review
                            </button>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => setConfirmDispute(false)}
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="op-actions">
                          <button
                            type="button"
                            className="secondary danger"
                            disabled={actionBusy}
                            onClick={() => setConfirmDispute(true)}
                          >
                            Submit dispute review…
                          </button>
                        </div>
                      )}
                      {lastDisputeRes && (
                        <p className="op-quiet">
                          Now: {humanize(lastDisputeRes.current_state)} · allowance{" "}
                          {humanize(lastDisputeRes.allocation_state).toLowerCase()}
                        </p>
                      )}
                    </>
                  )}
                  <p className="op-quiet num">Earlier dispute decisions: {disputeHistory.length}</p>
                </div>
              </article>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

/* ============================================================================
   Tab 5: Legal Agent Capabilities Suspension
   ============================================================================ */

function LegalAgentCapabilitiesTab() {
  const capIdInput = useId();
  const taskTypeInput = useId();
  const reasonInput = useId();

  const [capabilityId, setCapabilityId] = useState("");
  const [taskType, setTaskType] = useState<"" | LegalAgentTaskType>("");
  const [reason, setReason] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<CapabilitySuspensionSummary | null>(null);

  async function executeSuspend() {
    setError(null);
    const id = capabilityId.trim();
    const cleanReason = reason.trim();
    if (!id || !cleanReason) {
      setError("Capability ID and suspension reason are required.");
      return;
    }
    setBusy(true);
    try {
      const res = await operatorApi.suspendLegalAgentCapability(id, {
        reason: cleanReason,
        task_type: taskType || null,
      });
      setSummary(res);
      setConfirming(false);
    } catch (err) {
      setError(err instanceof Error ? friendlyError(err) : "Could not suspend capability.");
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!capabilityId.trim()) {
      setError("Enter a capability version ID.");
      return;
    }
    if (!reason.trim()) {
      setError("A suspension reason is required.");
      return;
    }
    if (!confirming) {
      setConfirming(true);
      return;
    }
    void executeSuspend();
  }

  return (
    <section className="console-step" aria-label="Suspend a legal agent capability">
      <SectionHead title="Suspend a legal agent capability" />
      <p className="muted op-lede">
        An emergency stop for every firm. It pauses work in progress and blocks new work for a
        capability version, or for one task type in it, without opening firm or client content.
      </p>

        <form className="op-form" onSubmit={handleSubmit}>
          <div className="op-field-row">
            <div className="op-field">
              <label htmlFor={capIdInput}>Capability version ID</label>
              <input
                id={capIdInput}
                type="text"
                placeholder="Opaque capability version ID"
                value={capabilityId}
                onChange={(e) => {
                  setCapabilityId(e.target.value);
                  setConfirming(false);
                }}
                disabled={busy}
              />
            </div>

            <div className="op-field">
              <label htmlFor={taskTypeInput}>Task type scope (optional)</label>
              <select
                id={taskTypeInput}
                value={taskType}
                onChange={(e) => {
                  setTaskType(e.target.value as "" | LegalAgentTaskType);
                  setConfirming(false);
                }}
                disabled={busy}
              >
                <option value="">All task types in this version</option>
                {LEGAL_AGENT_TASK_TYPES.map((tt) => (
                  <option key={tt} value={tt}>
                    {humanize(tt)}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="op-field">
            <label htmlFor={reasonInput}>Suspension reason</label>
            <textarea
              id={reasonInput}
              rows={2}
              placeholder="Documented operational or safety reason (1–500 chars)"
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
                setConfirming(false);
              }}
              disabled={busy}
            />
          </div>

          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}

          {confirming && (
            <div className="op-confirm-box" role="alert">
              <strong>
                <AlertTriangle size={14} aria-hidden="true" /> Confirm global capability suspension
              </strong>
              <p>
                Suspending capability <code>{capabilityId.trim()}</code>
                {taskType ? (
                  <>
                    {" "}
                    for <strong>{humanize(taskType).toLowerCase()}</strong>
                  </>
                ) : (
                  " across all task types"
                )}{" "}
                pauses work in progress for every firm at once. Firms cannot resume it until an
                operator restores it.
              </p>
              <div className="op-actions">
                <button
                  type="button"
                  className="secondary danger"
                  disabled={busy}
                  onClick={() => void executeSuspend()}
                >
                  {busy ? "Suspending…" : "Confirm capability suspension"}
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => setConfirming(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          {!confirming && (
            <div className="op-actions">
              <button type="submit" className="secondary danger" disabled={busy}>
                <ShieldOff size={15} aria-hidden="true" />
                Suspend capability…
              </button>
            </div>
          )}
        </form>

        {summary && (
          <div className="op-result" role="status">
            <p className="op-result-title">Capability suspended</p>
            <dl className="op-kv-list">
              <div className="op-kv">
                <dt>Capability ID</dt>
                <dd>{summary.capability_id}</dd>
              </div>
              <div className="op-kv">
                <dt>Version key</dt>
                <dd>{summary.version_key}</dd>
              </div>
              <div className="op-kv">
                <dt>Task type</dt>
                <dd>{summary.task_type ? humanize(summary.task_type) : "All"}</dd>
              </div>
              <div className="op-kv">
                <dt>State</dt>
                <dd>{summary.state}</dd>
              </div>
              <div className="op-kv">
                <dt>Affected instances</dt>
                <dd className="num">{formatInteger(summary.affected_instance_count)}</dd>
              </div>
              <div className="op-kv">
                <dt>Paused work orders</dt>
                <dd className="num">{formatInteger(summary.paused_work_order_count)}</dd>
              </div>
            </dl>
          </div>
        )}
    </section>
  );
}

/* ============================================================================
   Root Operator Console
   ============================================================================ */

export function OperatorConsole({ initialTab = "capabilities" }: OperatorConsoleProps) {
  const [selectedTab, setSelectedTab] = useState<string>(initialTab);

  const tabs: TabSpec[] = [
    {
      id: "capabilities",
      label: "Capabilities",
      icon: <Activity size={15} aria-hidden="true" />,
      panel: <CapabilitiesTab />,
    },
    {
      id: "verifications",
      label: "Verifications",
      icon: <Shield size={15} aria-hidden="true" />,
      panel: <VerificationsSuspensionsTab />,
    },
    {
      id: "advisory",
      label: "Advisory categories",
      icon: <FileCheck2 size={15} aria-hidden="true" />,
      panel: <AdvisoryCategoriesTab />,
    },
    {
      id: "model-usage",
      label: "Model usage",
      icon: <Cpu size={15} aria-hidden="true" />,
      panel: <ModelUsageTab />,
    },
    {
      id: "legal-agents",
      label: "Legal agent capabilities",
      icon: <ShieldOff size={15} aria-hidden="true" />,
      panel: <LegalAgentCapabilitiesTab />,
    },
  ];

  return (
    <section className="op-console" aria-label="Operator console">
      <PageHeader title="Operator console">
        Platform status, professional verification, advisory governance, usage repairs and
        emergency stops.
      </PageHeader>

      <Tabs
        tabs={tabs}
        selected={selectedTab}
        onSelect={setSelectedTab}
        label="Operator console sections"
      />
    </section>
  );
}
