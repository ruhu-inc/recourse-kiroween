import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Gauge, History, RefreshCw, ShieldAlert } from "lucide-react";
import "../styles/ux-budgets.css";
import {
  ApiError,
  MAX_COST_USD_NANOS_LIMIT,
  MAX_MESSAGES_LIMIT,
  MAX_MODEL_CALLS_LIMIT,
  MAX_MODEL_TOKENS_LIMIT,
  budgetsApi,
  computeUtilizationBreakdown,
  formatCallCount,
  formatInteger,
  formatMessageCount,
  formatTokenCount,
  formatUsdNanos,
  nanosToUsdInput,
  parseNonNegativeInt,
  parseUsdToNanos,
  type BudgetScope,
  type MessageBudgetPolicyVersion,
  type MessageBudgetView,
  type ModelBudgetPolicyVersion,
  type ModelBudgetView,
} from "../lib/budgetsApi";

export interface UsageBudgetsPanelProps {
  scope: BudgetScope;
  organisationId?: string | null;
  canEdit?: boolean;
}

function makeOperationId(prefix: string): string {
  const random =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
  return `${prefix}-${random}`;
}

function shortHash(hash: string | null | undefined): string {
  if (!hash) return "—";
  return hash.length > 14 ? `${hash.slice(0, 14)}…` : hash;
}

function formatUtcTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  return iso.replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC");
}

function accountingStateTone(state: string): "ok" | "warn" | "info" {
  if (state === "current") return "ok";
  if (state === "incomplete") return "warn";
  return "info";
}

function accountingStateLabel(state: string): string {
  if (state === "current") return "Accounting current";
  if (state === "incomplete") return "Accounting incomplete";
  if (state === "not_started") return "Enforcement not started";
  return state;
}

interface UtilizationBarProps {
  label: string;
  used: number;
  reserved?: number;
  max: number;
  summaryText: string;
  detailLeft: string;
  detailRight: string;
}

function UtilizationBar({
  label,
  used,
  reserved = 0,
  max,
  summaryText,
  detailLeft,
  detailRight,
}: UtilizationBarProps) {
  const breakdown = computeUtilizationBreakdown(used, reserved, max);
  return (
    <div className="ub-meter">
      <div className="ub-meter-head">
        <span className="ub-meter-label">{label}</span>
        <span className="ub-meter-value">{summaryText}</span>
      </div>
      <div
        className="ub-bar-track"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={breakdown.totalPct}
      >
        <div
          className={`ub-bar-fill ub-bar-fill--${breakdown.tone}`}
          style={{ width: `${breakdown.usedPct}%` }}
        />
        {breakdown.reservedPct > 0 && (
          <div
            className="ub-bar-reserved"
            style={{ width: `${breakdown.reservedPct}%` }}
          />
        )}
      </div>
      <div className="ub-meter-foot">
        <span>{detailLeft}</span>
        <span>{detailRight}</span>
      </div>
    </div>
  );
}

export function UsageBudgetsPanel({
  scope,
  organisationId = null,
  canEdit = true,
}: UsageBudgetsPanelProps) {
  const tokensInputId = useId();
  const costInputId = useId();
  const callsInputId = useId();
  const messagesInputId = useId();

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [modelBudget, setModelBudget] = useState<ModelBudgetView | null>(null);
  const [modelVersions, setModelVersions] = useState<ModelBudgetPolicyVersion[]>([]);
  const [modelNextRevision, setModelNextRevision] = useState<number | null>(null);
  const [loadingMoreModelVersions, setLoadingMoreModelVersions] = useState(false);

  const [messageBudget, setMessageBudget] = useState<MessageBudgetView | null>(null);
  const [messageVersions, setMessageVersions] = useState<MessageBudgetPolicyVersion[]>([]);
  const [messageNextRevision, setMessageNextRevision] = useState<number | null>(null);
  const [loadingMoreMessageVersions, setLoadingMoreMessageVersions] = useState(false);

  // Model budget form state
  const [maxTokensInput, setMaxTokensInput] = useState("");
  const [maxCostUsdInput, setMaxCostUsdInput] = useState("");
  const [maxCallsInput, setMaxCallsInput] = useState("");
  const [modelOpId, setModelOpId] = useState(() => makeOperationId("model-budget"));
  const [modelSaving, setModelSaving] = useState(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const [modelConflict, setModelConflict] = useState(false);
  const [modelSavedMsg, setModelSavedMsg] = useState<string | null>(null);

  // Message budget form state
  const [maxMessagesInput, setMaxMessagesInput] = useState("");
  const [messageOpId, setMessageOpId] = useState(() => makeOperationId("message-budget"));
  const [messageSaving, setMessageSaving] = useState(false);
  const [messageError, setMessageError] = useState<string | null>(null);
  const [messageConflict, setMessageConflict] = useState(false);
  const [messageSavedMsg, setMessageSavedMsg] = useState<string | null>(null);

  const mountedRef = useRef(true);

  const missingOrgId = scope === "organisation" && !organisationId?.trim();

  const syncModelForm = useCallback((view: ModelBudgetView) => {
    const activeTokens = view.policy?.max_tokens ?? view.today.max_tokens;
    const activeCostNanos = view.policy?.max_cost_usd_nanos ?? view.today.max_cost_usd_nanos;
    const activeCalls =
      view.policy?.max_model_calls !== undefined && view.policy?.max_model_calls !== null
        ? view.policy.max_model_calls
        : view.today.max_model_calls;
    setMaxTokensInput(String(activeTokens));
    setMaxCostUsdInput(nanosToUsdInput(activeCostNanos));
    setMaxCallsInput(activeCalls !== undefined && activeCalls !== null ? String(activeCalls) : "");
  }, []);

  const syncMessageForm = useCallback((view: MessageBudgetView) => {
    const activeMessages = view.policy?.max_messages ?? view.today.max_messages;
    setMaxMessagesInput(String(activeMessages));
  }, []);

  const loadAll = useCallback(
    async (signal?: AbortSignal) => {
      if (missingOrgId) {
        setLoading(false);
        setLoadError(null);
        setModelBudget(null);
        setMessageBudget(null);
        return;
      }

      setLoading(true);
      setLoadError(null);
      setModelConflict(false);
      setMessageConflict(false);

      try {
        const [mView, mHist, msgView, msgHist] = await Promise.all([
          budgetsApi.getModelBudget(scope, organisationId, signal),
          budgetsApi.listModelBudgetVersions(scope, organisationId, { limit: 25 }, signal),
          budgetsApi.getMessageBudget(scope, organisationId, signal),
          budgetsApi.listMessageBudgetVersions(scope, organisationId, { limit: 25 }, signal),
        ]);
        if (!mountedRef.current || signal?.aborted) return;

        setModelBudget(mView);
        setModelVersions(mHist.versions);
        setModelNextRevision(mHist.next_after_revision);
        syncModelForm(mView);

        setMessageBudget(msgView);
        setMessageVersions(msgHist.versions);
        setMessageNextRevision(msgHist.next_after_revision);
        syncMessageForm(msgView);
      } catch (err) {
        if (!mountedRef.current || signal?.aborted) return;
        if (err instanceof ApiError && err.status === 404) {
          setLoadError(
            scope === "organisation"
              ? "Organisation budget limits are unavailable for your current permissions."
              : "Usage budget controls are unavailable for this account.",
          );
        } else {
          setLoadError(err instanceof Error ? err.message : "Could not load usage budgets.");
        }
      } finally {
        if (mountedRef.current && !signal?.aborted) {
          setLoading(false);
        }
      }
    },
    [missingOrgId, organisationId, scope, syncMessageForm, syncModelForm],
  );

  useEffect(() => {
    mountedRef.current = true;
    const controller = new AbortController();
    void loadAll(controller.signal);
    return () => {
      mountedRef.current = false;
      controller.abort();
    };
  }, [loadAll]);

  async function handleSaveModelBudget(event: FormEvent) {
    event.preventDefault();
    if (!modelBudget || !canEdit || modelSaving) return;

    setModelError(null);
    setModelSavedMsg(null);
    setModelConflict(false);

    const parsedTokens = parseNonNegativeInt(maxTokensInput, MAX_MODEL_TOKENS_LIMIT);
    if (parsedTokens === null) {
      setModelError("Max daily tokens must be a non-negative integer.");
      return;
    }
    if (parsedTokens > modelBudget.platform_ceiling.max_tokens) {
      setModelError(
        `Max daily tokens cannot exceed the platform ceiling (${formatInteger(
          modelBudget.platform_ceiling.max_tokens,
        )}).`,
      );
      return;
    }

    const parsedCostNanos = parseUsdToNanos(maxCostUsdInput, MAX_COST_USD_NANOS_LIMIT);
    if (parsedCostNanos === null) {
      setModelError(
        "Max daily cost must be a valid non-negative USD amount with at most 9 decimal places.",
      );
      return;
    }
    if (parsedCostNanos > modelBudget.platform_ceiling.max_cost_usd_nanos) {
      setModelError(
        `Max daily cost cannot exceed the platform ceiling (${formatUsdNanos(
          modelBudget.platform_ceiling.max_cost_usd_nanos,
        )}).`,
      );
      return;
    }

    let parsedCalls: number | null = null;
    if (maxCallsInput.trim() !== "") {
      parsedCalls = parseNonNegativeInt(maxCallsInput, MAX_MODEL_CALLS_LIMIT);
      if (parsedCalls === null) {
        setModelError("Max daily model calls must be a non-negative integer or blank.");
        return;
      }
      if (parsedCalls > modelBudget.platform_ceiling.max_model_calls) {
        setModelError(
          `Max daily model calls cannot exceed the platform ceiling (${formatInteger(
            modelBudget.platform_ceiling.max_model_calls,
          )}).`,
        );
        return;
      }
    }

    setModelSaving(true);
    try {
      const payload = {
        client_operation_id: modelOpId,
        expected_revision: modelBudget.revision,
        max_tokens: parsedTokens,
        max_cost_usd_nanos: parsedCostNanos,
        ...(parsedCalls !== null ? { max_model_calls: parsedCalls } : {}),
      };
      const saved = await budgetsApi.updateModelBudget(scope, payload, organisationId);
      if (!mountedRef.current) return;
      setModelBudget(saved.current);
      syncModelForm(saved.current);
      setModelOpId(makeOperationId("model-budget"));
      setModelSavedMsg(`Saved model budget revision ${saved.saved_policy.revision}.`);
      const hist = await budgetsApi.listModelBudgetVersions(scope, organisationId, { limit: 25 });
      if (mountedRef.current) {
        setModelVersions(hist.versions);
        setModelNextRevision(hist.next_after_revision);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      if (err instanceof ApiError && err.status === 409) {
        setModelConflict(true);
      }
      setModelError(err instanceof Error ? err.message : "Could not save model budget.");
    } finally {
      if (mountedRef.current) setModelSaving(false);
    }
  }

  async function handleSaveMessageBudget(event: FormEvent) {
    event.preventDefault();
    if (!messageBudget || !canEdit || messageSaving) return;

    setMessageError(null);
    setMessageSavedMsg(null);
    setMessageConflict(false);

    const parsedMessages = parseNonNegativeInt(maxMessagesInput, MAX_MESSAGES_LIMIT);
    if (parsedMessages === null) {
      setMessageError("Max daily messages must be a non-negative integer.");
      return;
    }
    if (parsedMessages > messageBudget.platform_ceiling) {
      setMessageError(
        `Max daily messages cannot exceed the platform ceiling (${formatInteger(
          messageBudget.platform_ceiling,
        )}).`,
      );
      return;
    }

    setMessageSaving(true);
    try {
      const saved = await budgetsApi.updateMessageBudget(
        scope,
        {
          client_operation_id: messageOpId,
          expected_revision: messageBudget.revision,
          max_messages: parsedMessages,
        },
        organisationId,
      );
      if (!mountedRef.current) return;
      setMessageBudget(saved.current);
      syncMessageForm(saved.current);
      setMessageOpId(makeOperationId("message-budget"));
      setMessageSavedMsg(`Saved message budget revision ${saved.saved_policy.revision}.`);
      const hist = await budgetsApi.listMessageBudgetVersions(scope, organisationId, {
        limit: 25,
      });
      if (mountedRef.current) {
        setMessageVersions(hist.versions);
        setMessageNextRevision(hist.next_after_revision);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      if (err instanceof ApiError && err.status === 409) {
        setMessageConflict(true);
      }
      setMessageError(err instanceof Error ? err.message : "Could not save message budget.");
    } finally {
      if (mountedRef.current) setMessageSaving(false);
    }
  }

  async function handleLoadMoreModelVersions() {
    if (modelNextRevision === null || loadingMoreModelVersions) return;
    setLoadingMoreModelVersions(true);
    try {
      const next = await budgetsApi.listModelBudgetVersions(scope, organisationId, {
        after_revision: modelNextRevision,
        limit: 25,
      });
      if (!mountedRef.current) return;
      setModelVersions((prev) => [...prev, ...next.versions]);
      setModelNextRevision(next.next_after_revision);
    } catch (err) {
      if (mountedRef.current) {
        setModelError(err instanceof Error ? err.message : "Could not load older model revisions.");
      }
    } finally {
      if (mountedRef.current) setLoadingMoreModelVersions(false);
    }
  }

  async function handleLoadMoreMessageVersions() {
    if (messageNextRevision === null || loadingMoreMessageVersions) return;
    setLoadingMoreMessageVersions(true);
    try {
      const next = await budgetsApi.listMessageBudgetVersions(scope, organisationId, {
        after_revision: messageNextRevision,
        limit: 25,
      });
      if (!mountedRef.current) return;
      setMessageVersions((prev) => [...prev, ...next.versions]);
      setMessageNextRevision(next.next_after_revision);
    } catch (err) {
      if (mountedRef.current) {
        setMessageError(
          err instanceof Error ? err.message : "Could not load older message revisions.",
        );
      }
    } finally {
      if (mountedRef.current) setLoadingMoreMessageVersions(false);
    }
  }

  const parsedCostPreview = parseUsdToNanos(maxCostUsdInput, MAX_COST_USD_NANOS_LIMIT);
  const scopeHeading =
    scope === "organisation" ? "Organisation Usage Budgets" : "Personal Usage Budgets";

  return (
    <section className="ub-panel" aria-label={scopeHeading}>
      <div className="ub-header">
        <div className="ub-title-group">
          <h2 className="ub-title">
            <Gauge size={18} aria-hidden="true" />
            <span>{scopeHeading}</span>
          </h2>
          <p className="ub-subtitle">
            Owner-controlled daily UTC resource ceilings for model usage and outbound agent
            messages.
          </p>
        </div>
        <button
          type="button"
          className="secondary"
          disabled={loading || missingOrgId}
          onClick={() => void loadAll()}
        >
          <RefreshCw size={14} aria-hidden="true" />
          <span>Refresh budgets</span>
        </button>
      </div>

      <div className="ub-disclosure" role="note">
        <div>
          <strong>Resource ceilings only (no execution or payment grant)</strong>
        </div>
        <p>
          Budget limits cap daily model tokens, approved upper-rate cost ceilings (not an invoice),
          model calls, and outbound messages. Lowering or raising a ceiling never grants legal
          delegation, disclosure consent, or payment authority.
        </p>
      </div>

      {missingOrgId && (
        <p className="ub-empty">
          Select an organisation to inspect or manage organisation-level usage budgets.
        </p>
      )}

      {loadError && (
        <div className="error" role="alert">
          {loadError}
        </div>
      )}

      {loading && !missingOrgId && (
        <p className="muted" role="status">
          Loading daily allowances and policy history…
        </p>
      )}

      {!loading && !loadError && !missingOrgId && modelBudget && messageBudget && (
        <div className="ub-grid">
          {/* ---------------- Model Usage Budget ---------------- */}
          <article className="ub-card" aria-label="Model usage budget">
            <div className="ub-card-head">
              <div>
                <h3 className="ub-card-title">Model Usage Budget</h3>
                <p className="muted small">
                  UTC day {modelBudget.today.period_start} · resets{" "}
                  {formatUtcTimestamp(modelBudget.today.resets_at)}
                </p>
              </div>
              <div className="ub-card-meta">
                <span className="ub-pill ub-pill--info">Rev {modelBudget.revision}</span>
                <span className="ub-pill">
                  {modelBudget.grants_execution ? "Grants execution" : "Ceiling only"}
                </span>
              </div>
            </div>

            <div className="ub-meters">
              <UtilizationBar
                label="Daily tokens"
                used={modelBudget.today.tokens_used}
                reserved={modelBudget.today.tokens_reserved}
                max={modelBudget.today.max_tokens}
                summaryText={`${formatInteger(
                  modelBudget.today.tokens_used + modelBudget.today.tokens_reserved,
                )} / ${formatTokenCount(modelBudget.today.max_tokens)}`}
                detailLeft={`Used ${formatInteger(
                  modelBudget.today.tokens_used,
                )} · Reserved ${formatInteger(modelBudget.today.tokens_reserved)}`}
                detailRight={`Available ${formatInteger(modelBudget.today.tokens_available)}`}
              />

              <UtilizationBar
                label="Daily cost ceiling (approved upper rates)"
                used={modelBudget.today.cost_accounted_usd_nanos}
                reserved={modelBudget.today.cost_reserved_usd_nanos}
                max={modelBudget.today.max_cost_usd_nanos}
                summaryText={`${formatUsdNanos(
                  modelBudget.today.cost_accounted_usd_nanos +
                    modelBudget.today.cost_reserved_usd_nanos,
                )} / ${formatUsdNanos(modelBudget.today.max_cost_usd_nanos)}`}
                detailLeft={`Accounted ${formatUsdNanos(
                  modelBudget.today.cost_accounted_usd_nanos,
                )} · Held ${formatUsdNanos(modelBudget.today.cost_reserved_usd_nanos)}`}
                detailRight={`Available ${formatUsdNanos(
                  modelBudget.today.cost_available_usd_nanos,
                )}`}
              />

              <UtilizationBar
                label="Daily model calls"
                used={modelBudget.today.model_calls_admitted}
                max={modelBudget.today.max_model_calls}
                summaryText={`${formatInteger(
                  modelBudget.today.model_calls_admitted,
                )} / ${formatCallCount(modelBudget.today.max_model_calls)}`}
                detailLeft={modelBudget.model_call_basis}
                detailRight={`Available ${formatInteger(modelBudget.today.model_calls_available)}`}
              />
            </div>

            <p className="muted small">
              Cost basis: {modelBudget.cost_basis}. Platform ceiling:{" "}
              {formatTokenCount(modelBudget.platform_ceiling.max_tokens)},{" "}
              {formatUsdNanos(modelBudget.platform_ceiling.max_cost_usd_nanos)},{" "}
              {formatCallCount(modelBudget.platform_ceiling.max_model_calls)}.
            </p>

            {canEdit && (
              <form className="ub-form" onSubmit={handleSaveModelBudget}>
                <h4 className="ub-form-title">Update Model Ceiling</h4>
                <div className="ub-field-grid">
                  <div className="ub-field">
                    <label htmlFor={tokensInputId}>Max daily tokens</label>
                    <input
                      id={tokensInputId}
                      type="text"
                      inputMode="numeric"
                      value={maxTokensInput}
                      onChange={(e) => {
                        setMaxTokensInput(e.target.value);
                        setModelOpId(makeOperationId("model-budget"));
                      }}
                      disabled={modelSaving}
                    />
                    <span className="ub-field-hint">
                      Max {formatInteger(modelBudget.platform_ceiling.max_tokens)}
                    </span>
                  </div>

                  <div className="ub-field">
                    <label htmlFor={costInputId}>Max daily cost (USD)</label>
                    <input
                      id={costInputId}
                      type="text"
                      inputMode="decimal"
                      value={maxCostUsdInput}
                      onChange={(e) => {
                        setMaxCostUsdInput(e.target.value);
                        setModelOpId(makeOperationId("model-budget"));
                      }}
                      disabled={modelSaving}
                    />
                    <span className="ub-field-hint">
                      {parsedCostPreview !== null
                        ? `${formatInteger(parsedCostPreview)} nanos`
                        : "Enter exact USD (up to 9 decimals)"}
                    </span>
                  </div>

                  <div className="ub-field">
                    <label htmlFor={callsInputId}>Max daily model calls</label>
                    <input
                      id={callsInputId}
                      type="text"
                      inputMode="numeric"
                      placeholder="Optional"
                      value={maxCallsInput}
                      onChange={(e) => {
                        setMaxCallsInput(e.target.value);
                        setModelOpId(makeOperationId("model-budget"));
                      }}
                      disabled={modelSaving}
                    />
                    <span className="ub-field-hint">
                      Max {formatInteger(modelBudget.platform_ceiling.max_model_calls)}
                    </span>
                  </div>
                </div>

                {modelError && (
                  <div className="error" role="alert">
                    <span>{modelError}</span>
                    {modelConflict && (
                      <div>
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => void loadAll()}
                        >
                          Reload latest revision
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {modelSavedMsg && (
                  <div className="ub-notice-ok" role="status">
                    {modelSavedMsg}
                  </div>
                )}

                <div className="ub-form-actions">
                  <span className="ub-op-meta">
                    expected_revision={modelBudget.revision} · op={modelOpId}
                  </span>
                  <button type="submit" className="primary" disabled={modelSaving}>
                    {modelSaving ? "Saving…" : "Save model budget"}
                  </button>
                </div>
              </form>
            )}

            <div className="ub-history">
              <div className="ub-history-head">
                <h4 className="ub-form-title">
                  <History size={13} aria-hidden="true" /> Immutable Model Budget History
                </h4>
                <span className="muted small">{modelVersions.length} loaded</span>
              </div>
              {modelVersions.length === 0 ? (
                <p className="ub-empty">No owner overrides recorded yet; platform ceiling applies.</p>
              ) : (
                <ul className="ub-history-list">
                  {modelVersions.map((ver) => (
                    <li key={ver.id} className="ub-history-item">
                      <div className="ub-history-row">
                        <span className="ub-pill ub-pill--info">Rev {ver.revision}</span>
                        <span className="muted small">{formatUtcTimestamp(ver.created_at)}</span>
                      </div>
                      <div className="ub-history-values">
                        {formatTokenCount(ver.max_tokens)} · {formatUsdNanos(ver.max_cost_usd_nanos)}
                        {ver.max_model_calls !== null && ver.max_model_calls !== undefined
                          ? ` · ${formatCallCount(ver.max_model_calls)}`
                          : ""}
                      </div>
                      <div className="ub-history-hash">
                        op {ver.client_operation_id} · policy {shortHash(ver.policy_hash)}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              {modelNextRevision !== null && (
                <button
                  type="button"
                  className="secondary"
                  disabled={loadingMoreModelVersions}
                  onClick={() => void handleLoadMoreModelVersions()}
                >
                  {loadingMoreModelVersions ? "Loading…" : "Load more model revisions"}
                </button>
              )}
            </div>
          </article>

          {/* ---------------- Message Usage Budget ---------------- */}
          <article className="ub-card" aria-label="Message usage budget">
            <div className="ub-card-head">
              <div>
                <h3 className="ub-card-title">Outbound Message Budget</h3>
                <p className="muted small">
                  UTC day {messageBudget.today.period_start} · sender admission ceiling
                </p>
              </div>
              <div className="ub-card-meta">
                <span className="ub-pill ub-pill--info">Rev {messageBudget.revision}</span>
                <span
                  className={`ub-pill ub-pill--${accountingStateTone(
                    messageBudget.accounting_state,
                  )}`}
                >
                  {accountingStateLabel(messageBudget.accounting_state)}
                </span>
              </div>
            </div>

            {messageBudget.accounting_state === "incomplete" && (
              <div className="ub-notice-warn" role="alert">
                <ShieldAlert size={14} aria-hidden="true" /> Earlier unallocated message delivery
                was detected. Remaining daily availability is withheld until investigated.
              </div>
            )}

            <div className="ub-meters">
              <UtilizationBar
                label="Daily outbound messages"
                used={messageBudget.today.messages_admitted}
                max={messageBudget.today.max_messages}
                summaryText={`${formatInteger(
                  messageBudget.today.messages_admitted,
                )} / ${formatMessageCount(messageBudget.today.max_messages)}`}
                detailLeft={`Admitted ${formatInteger(messageBudget.today.messages_admitted)}`}
                detailRight={
                  messageBudget.today.messages_available === null
                    ? "Available: withheld (incomplete accounting)"
                    : `Available ${formatInteger(messageBudget.today.messages_available)}`
                }
              />
            </div>

            <p className="muted small">
              Coverage: {messageBudget.coverage}. Platform ceiling:{" "}
              {formatMessageCount(messageBudget.platform_ceiling)}.
              {messageBudget.enforcement_started_at
                ? ` Enforcement epoch: ${formatUtcTimestamp(messageBudget.enforcement_started_at)}.`
                : ""}
            </p>

            {canEdit && (
              <form className="ub-form" onSubmit={handleSaveMessageBudget}>
                <h4 className="ub-form-title">Update Message Ceiling</h4>
                <div className="ub-field">
                  <label htmlFor={messagesInputId}>Max daily messages</label>
                  <input
                    id={messagesInputId}
                    type="text"
                    inputMode="numeric"
                    value={maxMessagesInput}
                    onChange={(e) => {
                      setMaxMessagesInput(e.target.value);
                      setMessageOpId(makeOperationId("message-budget"));
                    }}
                    disabled={messageSaving}
                  />
                  <span className="ub-field-hint">
                    Platform ceiling: {formatInteger(messageBudget.platform_ceiling)} messages/day
                  </span>
                </div>

                {messageError && (
                  <div className="error" role="alert">
                    <span>{messageError}</span>
                    {messageConflict && (
                      <div>
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => void loadAll()}
                        >
                          Reload latest revision
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {messageSavedMsg && (
                  <div className="ub-notice-ok" role="status">
                    {messageSavedMsg}
                  </div>
                )}

                <div className="ub-form-actions">
                  <span className="ub-op-meta">
                    expected_revision={messageBudget.revision} · op={messageOpId}
                  </span>
                  <button type="submit" className="primary" disabled={messageSaving}>
                    {messageSaving ? "Saving…" : "Save message budget"}
                  </button>
                </div>
              </form>
            )}

            <div className="ub-history">
              <div className="ub-history-head">
                <h4 className="ub-form-title">
                  <History size={13} aria-hidden="true" /> Immutable Message Budget History
                </h4>
                <span className="muted small">{messageVersions.length} loaded</span>
              </div>
              {messageVersions.length === 0 ? (
                <p className="ub-empty">No owner overrides recorded yet; platform ceiling applies.</p>
              ) : (
                <ul className="ub-history-list">
                  {messageVersions.map((ver) => (
                    <li key={ver.id} className="ub-history-item">
                      <div className="ub-history-row">
                        <span className="ub-pill ub-pill--info">Rev {ver.revision}</span>
                        <span className="muted small">{formatUtcTimestamp(ver.created_at)}</span>
                      </div>
                      <div className="ub-history-values">
                        {formatMessageCount(ver.max_messages)}
                      </div>
                      <div className="ub-history-hash">
                        op {ver.client_operation_id} · snapshot {shortHash(ver.snapshot_hash)}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              {messageNextRevision !== null && (
                <button
                  type="button"
                  className="secondary"
                  disabled={loadingMoreMessageVersions}
                  onClick={() => void handleLoadMoreMessageVersions()}
                >
                  {loadingMoreMessageVersions ? "Loading…" : "Load more message revisions"}
                </button>
              )}
            </div>
          </article>
        </div>
      )}
    </section>
  );
}
