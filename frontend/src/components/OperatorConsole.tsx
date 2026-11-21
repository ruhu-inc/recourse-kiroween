import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  Activity,
  AlertTriangle,
  Cpu,
  FileCheck2,
  RefreshCw,
  Shield,
  ShieldOff,
} from "lucide-react";
import { Tabs, type TabSpec } from "./Tabs";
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

function CapabilityBadge({
  state,
  liveAccess,
}: {
  state: string | null | undefined;
  liveAccess?: string | null;
}) {
  const info = classifyCapabilityState(state, liveAccess);
  return <span className={`op-pill op-pill--${info.tone}`}>{info.label}</span>;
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
        setError(err instanceof Error ? err.message : "Could not load capabilities report.");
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
      <div className="op-card" role="status">
        <h3 className="op-card-title">Operator workspace unavailable</h3>
        <p className="muted">
          This account does not have operator access to platform capability diagnostics.
        </p>
      </div>
    );
  }

  return (
    <div className="op-section">
      <div className="op-card-head">
        <div>
          <h3 className="op-card-title">Platform Configuration Capabilities</h3>
          <p className="muted small">
            Reports configured vs. unbuilt/blocked process state. Secret values are never returned.
          </p>
        </div>
        <button
          type="button"
          className="secondary"
          disabled={loading}
          onClick={() => void load()}
        >
          <RefreshCw size={14} aria-hidden="true" />
          <span>Refresh report</span>
        </button>
      </div>

      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {loading && (
        <p className="muted" role="status">
          Loading capability report…
        </p>
      )}

      {!loading && report && (
        <>
          <div className="op-banner" role="note">
            <strong>Configured is not live</strong>
            <p>{report.note}</p>
          </div>

          <dl className="op-kv-list">
            <div className="op-kv">
              <dt>Environment</dt>
              <dd>{report.environment}</dd>
            </div>
            <div className="op-kv">
              <dt>GCP Region</dt>
              <dd>{report.gcp_region}</dd>
            </div>
            <div className="op-kv">
              <dt>Step Budget</dt>
              <dd>{formatInteger(report.limits.step_budget_seconds)}s</dd>
            </div>
            <div className="op-kv">
              <dt>Worker Lease</dt>
              <dd>{formatInteger(report.limits.lease_seconds)}s</dd>
            </div>
          </dl>

          <div className="op-grid">
            {(
              [
                ["auth.clerk", "Clerk Auth", report.capabilities["auth.clerk"]],
                ["worker.dispatch", "Worker Dispatch", report.capabilities["worker.dispatch"]],
                ["worker.oidc", "Worker OIDC Auth", report.capabilities["worker.oidc"]],
                ["database", "Database", report.capabilities.database],
                [
                  "professional.substantive_responses",
                  "Substantive Responses",
                  report.capabilities["professional.substantive_responses"],
                ],
                ["documents", "Private Documents", report.capabilities.documents],
                [
                  "notifications.in_app",
                  "In-App Notifications",
                  report.capabilities["notifications.in_app"],
                ],
                [
                  "notifications.email",
                  "Email Notifications",
                  report.capabilities["notifications.email"],
                ],
                ["consultations", "Consultations", report.capabilities.consultations],
              ] as const
            ).map(([key, label, cap]) => (
              <article key={key} className="op-card">
                <div className="op-card-head">
                  <h4 className="op-card-title">{label}</h4>
                  <CapabilityBadge state={cap?.state} liveAccess={cap?.live_access} />
                </div>
                {cap?.mode && <p className="op-mono">mode: {cap.mode}</p>}
                {cap?.detail && <p className="muted small">{String(cap.detail)}</p>}
                {Array.isArray(cap?.missing) && cap.missing.length > 0 && (
                  <p className="op-mono">Missing env: {cap.missing.join(", ")}</p>
                )}
              </article>
            ))}

            <article className="op-card">
              <div className="op-card-head">
                <h4 className="op-card-title">Models ({report.capabilities.models.provider})</h4>
                <CapabilityBadge
                  state={report.capabilities.models.task_budget.state}
                  liveAccess={report.capabilities.models.task_budget.live_access}
                />
              </div>
              {report.capabilities.models.detail && (
                <p className="muted small">{report.capabilities.models.detail}</p>
              )}
              <ul className="op-list">
                {(["primary", "bulk", "fallback"] as const).map((role) => {
                  const m = report.capabilities.models[role];
                  return (
                    <li key={role} className="op-list-row">
                      <span className="op-mono">
                        {role}: {m.model_id || "none"}
                      </span>
                      <CapabilityBadge state={m.state} liveAccess={m.live_access} />
                    </li>
                  );
                })}
              </ul>
              <p className="muted small">
                {report.capabilities.models.task_budget.counting}.{" "}
                {report.capabilities.models.task_budget.cost_accounting}.
              </p>
            </article>
          </div>

          <div className="op-card">
            <h4 className="op-card-title">Configured Platform Daily Ceilings</h4>
            <div className="op-table-wrap">
              <table className="op-table">
                <thead>
                  <tr>
                    <th>Scope</th>
                    <th>Max Tokens</th>
                    <th>Max Cost Ceiling</th>
                    <th>Max Model Calls</th>
                    <th>Max Messages</th>
                  </tr>
                </thead>
                <tbody>
                  {(["platform", "user", "organisation"] as const).map((scopeName) => {
                    const m = report.limits.model_daily[scopeName];
                    const msgMax = report.limits.message_daily[scopeName];
                    return (
                      <tr key={scopeName}>
                        <td>{scopeName}</td>
                        <td>{formatTokenCount(m.max_tokens)}</td>
                        <td>{formatUsdNanos(m.max_cost_usd_nanos)}</td>
                        <td>{formatCallCount(m.max_model_calls)}</td>
                        <td>{formatMessageCount(msgMax)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

/* ============================================================================
   Tab 2: Verifications & Profile Suspensions
   ============================================================================ */

function VerificationsSuspensionsTab() {
  const verIdInput = useId();
  const verExpiryInput = useId();
  const profIdInput = useId();
  const profReasonInput = useId();

  // Verification decision state
  const [verificationId, setVerificationId] = useState("");
  const [approveDecision, setApproveDecision] = useState(true);
  const [expiresAt, setExpiresAt] = useState("");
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
    setVerBusy(true);
    try {
      const record = await operatorApi.decideVerification(id, {
        approve: approveDecision,
        ...(cleanExpiry ? { expires_at: cleanExpiry } : {}),
      });
      setVerResult(record);
      setConfirmReject(false);
    } catch (err) {
      setVerError(err instanceof Error ? err.message : "Could not record verification decision.");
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
      setProfError(err instanceof Error ? err.message : "Profile moderation action failed.");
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
    <div className="op-section">
      <div className="op-banner op-banner--info" role="note">
        <strong>Opaque identifier moderation (zero raw PII)</strong>
        <p>
          Operator verification decisions and profile suspensions operate strictly on opaque record
          IDs and structured states. Client content and raw personal contact details are not
          displayed here.
        </p>
      </div>

      <div className="op-grid">
        {/* Verification decision card */}
        <article className="op-card">
          <div className="op-card-head">
            <h3 className="op-card-title">Decide Professional Verification</h3>
            <span className="op-pill op-pill--info">Operator-only</span>
          </div>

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
                <label htmlFor={verExpiryInput}>Expiry date (optional YYYY-MM-DD)</label>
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
            <div className="op-success-box" role="status">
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
                  <dt>Check Type</dt>
                  <dd>{verResult.check_type}</dd>
                </div>
                <div className="op-kv">
                  <dt>State</dt>
                  <dd>{verResult.state}</dd>
                </div>
                <div className="op-kv">
                  <dt>Expires At</dt>
                  <dd>{verResult.expires_at ?? "None"}</dd>
                </div>
              </dl>
            </div>
          )}
        </article>

        {/* Profile suspension / lift card */}
        <article className="op-card">
          <div className="op-card-head">
            <h3 className="op-card-title">Suspend / Lift Professional Profile</h3>
            <span className="op-pill op-pill--danger">Destructive</span>
          </div>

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
                  <option value="suspend">Suspend profile (blocks owner resume)</option>
                  <option value="lift">Lift suspension (restores prior state)</option>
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
            <div className="op-success-box" role="status">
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
                  <dt>Publication State</dt>
                  <dd>{profResult.publication_state}</dd>
                </div>
                <div className="op-kv">
                  <dt>Verified</dt>
                  <dd>{profResult.verified ? "yes" : "no"}</dd>
                </div>
                <div className="op-kv">
                  <dt>Suspension Reason</dt>
                  <dd>{redactPotentialPii(profResult.suspension_reason) || "None"}</dd>
                </div>
              </dl>
            </div>
          )}
        </article>
      </div>
    </div>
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
        setError(err instanceof Error ? err.message : "Could not load advisory categories.");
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
        setError(err instanceof Error ? err.message : "Could not load category detail.");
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
        setError(err instanceof Error ? err.message : "Could not load notice-options template.");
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
        setError(err instanceof Error ? err.message : "Could not create draft category.");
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
        setError(err instanceof Error ? err.message : "Could not record qualified approval.");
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
        setError(err instanceof Error ? err.message : "Could not transition advisory category.");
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
        setError(err instanceof Error ? err.message : "Could not load admission decision.");
      }
    } finally {
      if (mountedRef.current) setAdmissionBusy(false);
    }
  }

  return (
    <div className="op-section">
      <div className="op-card-head">
        <div>
          <h3 className="op-card-title">Advisory Categories & Governance Receipts</h3>
          <p className="muted small">
            Categories never ship active or auto-advance. Approvals require distinct verified
            professionals and never change state without an explicit transition receipt.
          </p>
        </div>
        <div className="op-actions">
          <select
            aria-label="Filter categories by state"
            value={stateFilter}
            onChange={(e) => setStateFilter(e.target.value)}
          >
            <option value="all">All states</option>
            {ADVISORY_STATES.map((st) => (
              <option key={st} value={st}>
                {st}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="secondary"
            disabled={creating}
            onClick={() => void handleLoadTemplate()}
          >
            Load notice-options draft template
          </button>
        </div>
      </div>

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
            <h4 className="op-card-title">Category Versions ({categories.length})</h4>
            {loading ? (
              <p className="muted small">Loading categories…</p>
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
                        <strong className="op-mono">
                          {cat.category_key} v{cat.version}
                        </strong>
                        <span
                          className={`op-pill op-pill--${
                            cat.state === "active"
                              ? "ok"
                              : cat.state === "suspended"
                                ? "danger"
                                : cat.state === "approved_for_pilot"
                                  ? "info"
                                  : "neutral"
                          }`}
                        >
                          {cat.state}
                        </span>
                      </div>
                      <span className="muted small">{cat.title}</span>
                      <span className="op-mono muted">
                        rev {cat.revision} · {cat.activation_blockers.length} blocker(s)
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <form className="op-card op-form" onSubmit={handleCreateDraft}>
            <h4 className="op-card-title">New Draft Category</h4>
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
            <button type="submit" className="primary" disabled={creating}>
              {creating ? "Creating…" : "Create draft"}
            </button>
          </form>
        </div>

        <div className="op-section">
          {detailLoading && <p className="muted">Loading category detail…</p>}
          {!detailLoading && !detail && (
            <p className="op-empty">
              Select an advisory category version to inspect blockers, approvals, and transition
              receipts.
            </p>
          )}
          {!detailLoading && detail && (
            <article className="op-card">
              <div className="op-card-head">
                <div>
                  <h4 className="op-card-title">
                    {detail.category_key} v{detail.version}
                  </h4>
                  <p className="muted small">{detail.title}</p>
                </div>
                <div className="op-badge-row">
                  <span className="op-pill op-pill--info">{detail.state}</span>
                  <span className="op-pill">rev {detail.revision}</span>
                </div>
              </div>

              <dl className="op-kv-list">
                <div className="op-kv">
                  <dt>Content Hash</dt>
                  <dd>{shortHash(detail.content_hash)}</dd>
                </div>
                <div className="op-kv">
                  <dt>Evaluation Hash</dt>
                  <dd>{shortHash(detail.evaluation_evidence_hash)}</dd>
                </div>
                <div className="op-kv">
                  <dt>Jurisdictions</dt>
                  <dd>{detail.scope.jurisdictions.join(", ") || "None"}</dd>
                </div>
                <div className="op-kv">
                  <dt>Topic Families</dt>
                  <dd>{detail.scope.topic_families.join(", ") || "None"}</dd>
                </div>
              </dl>

              <div>
                <p className="op-overline">
                  Activation Blockers ({detail.activation_blockers.length})
                </p>
                {detail.activation_blockers.length === 0 ? (
                  <p className="muted small">No structural activation blockers.</p>
                ) : (
                  <ul className="op-list">
                    {detail.activation_blockers.map((blocker) => (
                      <li key={blocker} className="muted small">
                        • {blocker}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <p className="op-overline">Qualified Approvals ({detail.approvals.length})</p>
                {detail.approvals.length === 0 ? (
                  <p className="muted small">No qualified approvals recorded yet.</p>
                ) : (
                  <ul className="op-list">
                    {detail.approvals.map((app) => (
                      <li key={app.id} className="op-card op-card--sunken">
                        <div className="op-list-row">
                          <span className="op-mono">
                            {app.kind} · approver {app.approver_user_id}
                          </span>
                          <span
                            className={`op-pill op-pill--${app.current ? "ok" : "warn"}`}
                          >
                            {app.current ? "Current hash" : "Stale hash"}
                          </span>
                        </div>
                        {app.statement && (
                          <span className="muted small">{redactPotentialPii(app.statement)}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <form className="op-card op-card--sunken op-form" onSubmit={handleRecordApproval}>
                <h5 className="op-card-title">Record Qualified Approval (never changes state)</h5>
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
                      <option value="pilot_entry">pilot_entry</option>
                      <option value="activation">activation</option>
                    </select>
                  </div>
                  <div className="op-field">
                    <label htmlFor="op-app-refs">Evidence refs (comma-separated)</label>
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
                <button type="submit" className="secondary" disabled={approving}>
                  {approving ? "Recording…" : "Record approval"}
                </button>
              </form>

              <form className="op-card op-card--sunken op-form" onSubmit={handleTransitionSubmit}>
                <h5 className="op-card-title">Operational State Transition</h5>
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
                      <option value="approved_for_pilot">approved_for_pilot</option>
                      <option value="active">active</option>
                      <option value="suspended">suspended</option>
                      <option value="retired">retired</option>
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
                    <strong>Confirm category transition to {targetState}</strong>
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
                        {transitioning ? "Transitioning…" : `Confirm ${targetState}`}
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
                  <button
                    type="submit"
                    className={
                      targetState === "suspended" || targetState === "retired"
                        ? "secondary danger"
                        : "primary"
                    }
                    disabled={transitioning}
                  >
                    {transitioning ? "Transitioning…" : `Transition to ${targetState}`}
                  </button>
                )}
              </form>

              <div>
                <p className="op-overline">
                  Immutable Transition Receipts ({detail.transition_receipts.length})
                </p>
                {detail.transition_receipts.length === 0 ? (
                  <p className="muted small">No transitions recorded yet.</p>
                ) : (
                  <ul className="op-list">
                    {detail.transition_receipts.map((rcpt) => (
                      <li key={rcpt.id} className="op-card op-card--sunken">
                        <div className="op-list-row">
                          <span className="op-mono">
                            {rcpt.prior_state} → {rcpt.resulting_state}
                          </span>
                          <span className="op-mono muted">{shortHash(rcpt.receipt_hash)}</span>
                        </div>
                        {rcpt.reason && (
                          <span className="muted small">{redactPotentialPii(rcpt.reason)}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </article>
          )}

          <form className="op-card op-form" onSubmit={handleLookupAdmission}>
            <h4 className="op-card-title">Inspect Advice Admission Decision</h4>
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
            <button type="submit" className="secondary" disabled={admissionBusy}>
              {admissionBusy ? "Looking up…" : "Inspect admission decision"}
            </button>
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
                  <dt>Autonomous Release</dt>
                  <dd>{admission.autonomous_release_enabled ? "enabled" : "disabled"}</dd>
                </div>
              </dl>
            )}
          </form>
        </div>
      </div>
    </div>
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
      setError(err instanceof Error ? err.message : "Could not load pending model usage.");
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
        setError(err instanceof Error ? err.message : "Could not inspect model call record.");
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
        setError(err instanceof Error ? err.message : "Could not reconcile model usage.");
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
        setError(err instanceof Error ? err.message : "Could not inspect allocation.");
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
        setError(err instanceof Error ? err.message : "Could not reconstruct allocation.");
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
        setError(err instanceof Error ? err.message : "Could not preview accounting repair.");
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
        setError(err instanceof Error ? err.message : "Could not apply accounting repair.");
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
        setError(err instanceof Error ? err.message : "Could not inspect usage dispute.");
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
        setError(err instanceof Error ? err.message : "Could not submit dispute review.");
      }
    } finally {
      if (mountedRef.current) setActionBusy(false);
    }
  }

  return (
    <div className="op-section">
      <div className="op-banner op-banner--info" role="note">
        <strong>Restricted accounting metadata only (zero client content)</strong>
        <p>
          Model usage reconciliation, allocation reconstruction, accounting repairs, and dispute
          reviews display only numeric accounting metadata and cryptographic hashes. Prompts,
          documents, and cached model answers are excluded and never released here.
        </p>
      </div>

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
            <h4 className="op-card-title">Inspect Call by ID</h4>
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
            <button type="submit" className="secondary" disabled={detailLoading}>
              Inspect call
            </button>
          </form>

          <div className="op-card">
            <div className="op-card-head">
              <h4 className="op-card-title">Pending / Unbound Receipts ({receipts.length})</h4>
              <button
                type="button"
                className="secondary"
                disabled={loading}
                onClick={() => void loadPending()}
              >
                Refresh
              </button>
            </div>
            {loading && receipts.length === 0 ? (
              <p className="muted small">Loading pending usage receipts…</p>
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
                        <strong className="op-mono">{row.id}</strong>
                        <span
                          className={`op-pill op-pill--${
                            row.state === "usage_disputed" ? "danger" : "warn"
                          }`}
                        >
                          {row.state}
                        </span>
                      </div>
                      <span className="op-mono muted">
                        {row.model} · alloc={row.allowance_status}
                      </span>
                      <span className="op-mono muted">
                        reserved {formatTokenCount(row.reserved_tokens)} (
                        {formatUsdNanos(row.reserved_cost_usd_nanos)})
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {nextAfterId && (
              <button
                type="button"
                className="secondary"
                disabled={loading}
                onClick={() => void loadPending(nextAfterId)}
              >
                Load more receipts
              </button>
            )}
          </div>
        </div>

        <div className="op-section">
          {detailLoading && <p className="muted">Loading model call accounting metadata…</p>}
          {!detailLoading && !selectedCall && (
            <p className="op-empty">
              Select a pending model usage receipt or look up a call ID to reconcile usage,
              reconstruct allocation, preview repairs, or review disputes.
            </p>
          )}
          {!detailLoading && selectedCall && (
            <div className="op-section">
              <article className="op-card">
                <div className="op-card-head">
                  <div>
                    <h4 className="op-card-title">Call {selectedCall.id}</h4>
                    <p className="op-mono muted">
                      {selectedCall.model} · {selectedCall.location}
                    </p>
                  </div>
                  <div className="op-badge-row">
                    <span className="op-pill op-pill--warn">{selectedCall.state}</span>
                    <span className="op-pill op-pill--info">
                      alloc: {selectedCall.allowance_status}
                    </span>
                  </div>
                </div>

                <dl className="op-kv-list">
                  <div className="op-kv">
                    <dt>Snapshot SHA-256</dt>
                    <dd>{shortHash(selectedCall.snapshot)}</dd>
                  </div>
                  <div className="op-kv">
                    <dt>Reserved Tokens</dt>
                    <dd>{formatTokenCount(selectedCall.reserved_tokens)}</dd>
                  </div>
                  <div className="op-kv">
                    <dt>Reserved Cost</dt>
                    <dd>{formatUsdNanos(selectedCall.reserved_cost_usd_nanos)}</dd>
                  </div>
                  <div className="op-kv">
                    <dt>Accounted Tokens</dt>
                    <dd>
                      {selectedCall.accounted_tokens !== null
                        ? formatTokenCount(selectedCall.accounted_tokens)
                        : "Unsettled"}
                    </dd>
                  </div>
                  <div className="op-kv">
                    <dt>Accounted Cost</dt>
                    <dd>
                      {selectedCall.accounted_cost_usd_nanos !== null
                        ? formatUsdNanos(selectedCall.accounted_cost_usd_nanos)
                        : "Unsettled"}
                    </dd>
                  </div>
                  <div className="op-kv">
                    <dt>Worker State</dt>
                    <dd>{selectedCall.worker?.state ?? "none"}</dd>
                  </div>
                </dl>

                {/* Reconcile usage */}
                <div className="op-card op-card--sunken op-form">
                  <h5 className="op-card-title">Reconcile Unresolved Usage (POST /resolve)</h5>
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
                        <option value="retain_ceiling">retain_ceiling</option>
                        <option value="reported_usage">reported_usage</option>
                        <option value="no_execution">no_execution</option>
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
                        This permanently records outcome <code>{resolveOutcome}</code> for call{" "}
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
                    <button
                      type="button"
                      className="secondary danger"
                      disabled={actionBusy}
                      onClick={() => setConfirmResolve(true)}
                    >
                      Reconcile usage…
                    </button>
                  )}
                  {lastResolution && (
                    <p className="op-mono">
                      Last resolution: {lastResolution.id} · {lastResolution.outcome} ·{" "}
                      {formatTokenCount(lastResolution.tokens_accounted)}
                    </p>
                  )}
                </div>

                {/* Allocation reconstruction */}
                <div className="op-card op-card--sunken op-form">
                  <div className="op-card-head">
                    <h5 className="op-card-title">Allocation Inspection & Reconstruction</h5>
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
                      <p className="op-mono">
                        snapshot: {shortHash(allocationInfo.snapshot)} · bindings:{" "}
                        {allocationInfo.bindings.length}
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
                          <strong>Confirm historical allocation reconstruction</strong>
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
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={actionBusy}
                          onClick={() => setConfirmAlloc(true)}
                        >
                          Reconstruct allocation…
                        </button>
                      )}
                      {lastAlloc && (
                        <p className="op-mono">Reconstructed: {lastAlloc.id}</p>
                      )}
                    </>
                  )}
                </div>

                {/* Accounting repair preview & apply */}
                <div className="op-card op-card--sunken op-form">
                  <h5 className="op-card-title">Accounting Repair Preview & Apply</h5>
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
                    <button type="submit" className="secondary" disabled={actionBusy}>
                      Preview repair
                    </button>
                  </form>
                  {repairPreview && (
                    <div className="op-form">
                      <p className="op-mono">
                        Preview snapshot: {shortHash(repairPreview.snapshot)} · tasks:{" "}
                        {repairPreview.tasks.length} · allowances: {repairPreview.allowances.length}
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
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={actionBusy}
                          onClick={() => setConfirmRepair(true)}
                        >
                          Apply repair…
                        </button>
                      )}
                    </div>
                  )}
                  <p className="muted small">
                    Recorded repairs: {repairs.length} · Late observations: {observations.length}
                  </p>
                </div>

                {/* Usage dispute inspect & review */}
                <div className="op-card op-card--sunken op-form">
                  <div className="op-card-head">
                    <h5 className="op-card-title">Late-Usage Dispute Review</h5>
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
                      <p className="op-mono">
                        snapshot: {shortHash(disputeInfo.snapshot)} · observations:{" "}
                        {disputeInfo.observations.count}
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
                            <option value="retain_ceiling">retain_ceiling</option>
                            <option value="reported_usage">reported_usage</option>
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
                        <button
                          type="button"
                          className="secondary danger"
                          disabled={actionBusy}
                          onClick={() => setConfirmDispute(true)}
                        >
                          Submit dispute review…
                        </button>
                      )}
                      {lastDisputeRes && (
                        <p className="op-mono">
                          Closed state: {lastDisputeRes.current_state} · allocation:{" "}
                          {lastDisputeRes.allocation_state}
                        </p>
                      )}
                    </>
                  )}
                  <p className="muted small">Dispute history entries: {disputeHistory.length}</p>
                </div>
              </article>
            </div>
          )}
        </div>
      </div>
    </div>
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
      setError(err instanceof Error ? err.message : "Could not suspend capability.");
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
    <div className="op-section">
      <div className="op-banner" role="note">
        <strong>Cross-firm emergency capability suspension</strong>
        <p>
          Suspending a legal-agent capability version or specific task type pauses in-flight work
          orders and blocks new admissions across all firms without accessing firm or client
          content.
        </p>
      </div>

      <article className="op-card">
        <div className="op-card-head">
          <h3 className="op-card-title">Suspend Legal Agent Capability Version</h3>
          <span className="op-pill op-pill--danger">Global suspension</span>
        </div>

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
                <option value="">All task types in capability version</option>
                {LEGAL_AGENT_TASK_TYPES.map((tt) => (
                  <option key={tt} value={tt}>
                    {tt}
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
                    for task type <code>{taskType}</code>
                  </>
                ) : (
                  " across all task types"
                )}{" "}
                immediately pauses in-flight work orders and refuses firm resume until restored.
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
                Suspend capability…
              </button>
            </div>
          )}
        </form>

        {summary && (
          <div className="op-success-box" role="status">
            <dl className="op-kv-list">
              <div className="op-kv">
                <dt>Capability ID</dt>
                <dd>{summary.capability_id}</dd>
              </div>
              <div className="op-kv">
                <dt>Version Key</dt>
                <dd>{summary.version_key}</dd>
              </div>
              <div className="op-kv">
                <dt>Task Type</dt>
                <dd>{summary.task_type ?? "all"}</dd>
              </div>
              <div className="op-kv">
                <dt>State</dt>
                <dd>{summary.state}</dd>
              </div>
              <div className="op-kv">
                <dt>Affected Instances</dt>
                <dd>{formatInteger(summary.affected_instance_count)}</dd>
              </div>
              <div className="op-kv">
                <dt>Paused Work Orders</dt>
                <dd>{formatInteger(summary.paused_work_order_count)}</dd>
              </div>
            </dl>
          </div>
        )}
      </article>
    </div>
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
      label: "Verifications & Suspensions",
      icon: <Shield size={15} aria-hidden="true" />,
      panel: <VerificationsSuspensionsTab />,
    },
    {
      id: "advisory",
      label: "Advisory Categories",
      icon: <FileCheck2 size={15} aria-hidden="true" />,
      panel: <AdvisoryCategoriesTab />,
    },
    {
      id: "model-usage",
      label: "Model Usage & Repairs",
      icon: <Cpu size={15} aria-hidden="true" />,
      panel: <ModelUsageTab />,
    },
    {
      id: "legal-agents",
      label: "Legal Agent Capabilities",
      icon: <ShieldOff size={15} aria-hidden="true" />,
      panel: <LegalAgentCapabilitiesTab />,
    },
  ];

  return (
    <section className="op-console" aria-label="Operator Console">
      <div className="op-header">
        <div className="op-title-group">
          <h1 className="op-title">
            <Shield size={22} aria-hidden="true" />
            <span>Operator Console</span>
          </h1>
          <p className="op-subtitle">
            Platform configuration status, verification moderation, advisory governance, accounting
            repairs, and emergency capability controls.
          </p>
        </div>
      </div>

      <Tabs
        tabs={tabs}
        selected={selectedTab}
        onSelect={setSelectedTab}
        label="Operator Console sections"
      />
    </section>
  );
}
