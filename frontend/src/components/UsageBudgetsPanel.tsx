import { friendlyError } from "../lib/errors";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Gauge, RefreshCw, ShieldCheck } from "lucide-react";
import "../styles/ux-budgets.css";
import { PageHeader } from "./PageHeader";
import { Skeleton } from "./Skeleton";
import { EmptyState } from "./EmptyState";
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
  formatUsdCents,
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
  // Tokens, model calls and dollars. A person sees a simple allowance instead
  // (manual test A5); firms and operators keep the detail.
  showDetails?: boolean;
}

// How much of today's allowance is left, as a share of the tightest limit.
export function allowanceLeftPct(today: ModelBudgetView["today"]): number {
  const shares = [
    today.max_tokens > 0 ? today.tokens_available / today.max_tokens : 0,
    today.max_cost_usd_nanos > 0 ? today.cost_available_usd_nanos / today.max_cost_usd_nanos : 0,
    today.max_model_calls > 0 ? today.model_calls_available / today.max_model_calls : 1,
  ];
  return Math.max(0, Math.min(100, Math.floor(Math.min(...shares) * 100)));
}

export function allowanceSentence(pct: number): string {
  if (pct >= 100) return "All of today's replies are left.";
  if (pct >= 50) return "More than half of today's replies are left.";
  if (pct > 10) return "Fewer than half of today's replies are left.";
  if (pct > 0) return "Only a few replies are left today.";
  return "No replies are left today.";
}

// "About 12 replies left today", from the server's cautious count (A5).
export function repliesLeftSentence(count: number): string {
  if (count <= 0) return "No replies left today.";
  if (count === 1) return "About 1 reply left today.";
  return `About ${count} replies left today.`;
}

function resetTime(iso: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "midnight UTC";
  return at.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

// Replies left today, in plain words, for a person's own account.
function AllowanceCard({ today }: { today: ModelBudgetView["today"] }) {
  const pct = allowanceLeftPct(today);
  const replies = today.replies_available;
  const tone = replies === 0 || pct === 0 ? "danger"
    : (replies !== undefined && replies <= 3) || pct <= 10 ? "warning" : "normal";
  return (
    <article className="console-step ub-card ub-allowance" aria-label="Replies left today">
      <div className="console-step-head ub-card-head">
        <div className="ub-card-heading">
          <h2>Replies Left Today</h2>
          <p className="muted">How much your agent can still do for you today.</p>
        </div>
      </div>
      <div className={`ub-meter ub-meter--${tone}`}>
        <div className="ub-meter-head">
          <span className="ub-meter-label">
            {replies === undefined ? allowanceSentence(pct) : repliesLeftSentence(replies)}
          </span>
          {replies === undefined && <span className="ub-meter-value num">{pct}% left</span>}
        </div>
        <div className="ub-bar-track" role="progressbar" aria-label="Replies left today"
          aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-valuetext={replies === undefined ? `${pct}% of today's replies left` : repliesLeftSentence(replies)}>
          <div className="ub-bar-fill" style={{ width: `${pct}%` }} />
        </div>
        <p className="ub-meter-hint">
          {replies === undefined ? "" : "A cautious count: most replies use less. "}
          Your allowance starts again at {resetTime(today.resets_at)}.
        </p>
      </div>
    </article>
  );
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

// "20 Nov 2026, 10:00 UTC" — readable, and always in UTC because limits reset
// on the UTC day. Falls back to the raw value if it cannot be parsed.
function formatReadableUtc(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return formatUtcTimestamp(iso);
  try {
    return `${new Intl.DateTimeFormat("en-GB", {
      timeZone: "UTC",
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date)} UTC`;
  } catch {
    return formatUtcTimestamp(iso);
  }
}

// Plain-language status for message counting. Nothing is shown while counting
// is current: there is nothing for the person to notice.
function accountingPill(state: string): { label: string; tone: "warning" | "neutral" } | null {
  if (state === "current") return null;
  if (state === "incomplete") return { label: "Accounting incomplete", tone: "warning" };
  if (state === "not_started") return { label: "Not counted yet", tone: "neutral" };
  return { label: state, tone: "neutral" };
}

interface MeterProps {
  label: string;
  hint?: string;
  used: number;
  reserved?: number;
  max: number;
  summaryText: string;
  usedText: string;
  reservedText?: string;
  remainingText: string;
}

function UsageMeter({
  label,
  hint,
  used,
  reserved = 0,
  max,
  summaryText,
  usedText,
  reservedText,
  remainingText,
}: MeterProps) {
  const breakdown = computeUtilizationBreakdown(used, reserved, max);
  const tone =
    breakdown.tone === "exhausted" ? "danger" : breakdown.tone === "ok" ? "normal" : "warning";
  return (
    <div className={`ub-meter ub-meter--${tone}`}>
      <div className="ub-meter-head">
        <span className="ub-meter-label">{label}</span>
        <span className="ub-meter-value num">{summaryText}</span>
      </div>
      <div
        className="ub-bar-track"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={breakdown.totalPct}
        aria-valuetext={`${breakdown.totalPct}% used or reserved`}
      >
        <div className="ub-bar-fill" style={{ width: `${breakdown.usedPct}%` }} />
        {breakdown.reservedPct > 0 && (
          <div className="ub-bar-reserved" style={{ width: `${breakdown.reservedPct}%` }} />
        )}
      </div>
      <div className="ub-meter-foot">
        <span className="ub-meter-legend">
          <span className="ub-key ub-key--used num">{usedText}</span>
          {reservedText && <span className="ub-key ub-key--reserved num">{reservedText}</span>}
        </span>
        <span className="ub-meter-left num">{remainingText}</span>
      </div>
      {hint && <p className="ub-meter-hint">{hint}</p>}
    </div>
  );
}

function BudgetCard({
  nested,
  title,
  subtitle,
  label,
  action,
  children,
}: {
  nested: boolean;
  title: string;
  subtitle: string;
  label: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  const Heading = nested ? "h3" : "h2";
  return (
    <article
      className={nested ? "ub-card ub-card--nested" : "console-step ub-card"}
      aria-label={label}
    >
      <div className="console-step-head ub-card-head">
        <div className="ub-card-heading">
          <Heading>{title}</Heading>
          <p className="muted">{subtitle}</p>
        </div>
        {action}
      </div>
      {children}
    </article>
  );
}

export function UsageBudgetsPanel({
  scope,
  organisationId = null,
  canEdit = true,
  showDetails = true,
}: UsageBudgetsPanelProps) {
  const tokensInputId = useId();
  const costInputId = useId();
  const callsInputId = useId();
  const messagesInputId = useId();
  const modelEditorId = useId();
  const messageEditorId = useId();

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
  const [modelEditing, setModelEditing] = useState(false);
  const [maxTokensInput, setMaxTokensInput] = useState("");
  const [maxCostUsdInput, setMaxCostUsdInput] = useState("");
  const [maxCallsInput, setMaxCallsInput] = useState("");
  const [modelOpId, setModelOpId] = useState(() => makeOperationId("model-budget"));
  const [modelSaving, setModelSaving] = useState(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const [modelConflict, setModelConflict] = useState(false);
  const [modelSavedMsg, setModelSavedMsg] = useState<string | null>(null);

  // Message budget form state
  const [messageEditing, setMessageEditing] = useState(false);
  const [maxMessagesInput, setMaxMessagesInput] = useState("");
  const [messageOpId, setMessageOpId] = useState(() => makeOperationId("message-budget"));
  const [messageSaving, setMessageSaving] = useState(false);
  const [messageError, setMessageError] = useState<string | null>(null);
  const [messageConflict, setMessageConflict] = useState(false);
  const [messageSavedMsg, setMessageSavedMsg] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const modelFirstFieldRef = useRef<HTMLInputElement | null>(null);
  const messageFirstFieldRef = useRef<HTMLInputElement | null>(null);

  // Opening an editor moves focus to its first field.
  useEffect(() => {
    if (modelEditing) modelFirstFieldRef.current?.focus();
  }, [modelEditing]);
  useEffect(() => {
    if (messageEditing) messageFirstFieldRef.current?.focus();
  }, [messageEditing]);

  const missingOrgId = scope === "organisation" && !organisationId?.trim();
  const nested = scope === "organisation";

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
          setLoadError(err instanceof Error ? friendlyError(err) : "Could not load usage budgets.");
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
      setModelError("Tokens per day must be a whole number (0 or more).");
      return;
    }
    if (parsedTokens > modelBudget.platform_ceiling.max_tokens) {
      setModelError(
        `Tokens per day can be at most ${formatInteger(modelBudget.platform_ceiling.max_tokens)}.`,
      );
      return;
    }

    const parsedCostNanos = parseUsdToNanos(maxCostUsdInput, MAX_COST_USD_NANOS_LIMIT);
    if (parsedCostNanos === null) {
      setModelError("Cost per day must be a US dollar amount (0 or more), such as 7.50.");
      return;
    }
    if (parsedCostNanos > modelBudget.platform_ceiling.max_cost_usd_nanos) {
      setModelError(
        `Cost per day can be at most ${formatUsdNanos(
          modelBudget.platform_ceiling.max_cost_usd_nanos,
        )}.`,
      );
      return;
    }

    let parsedCalls: number | null = null;
    if (maxCallsInput.trim() !== "") {
      parsedCalls = parseNonNegativeInt(maxCallsInput, MAX_MODEL_CALLS_LIMIT);
      if (parsedCalls === null) {
        setModelError("Model calls per day must be a whole number (0 or more), or left blank.");
        return;
      }
      if (parsedCalls > modelBudget.platform_ceiling.max_model_calls) {
        setModelError(
          `Model calls per day can be at most ${formatInteger(
            modelBudget.platform_ceiling.max_model_calls,
          )}.`,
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
      setModelSavedMsg("New AI usage limits saved. They apply straight away.");
      setModelEditing(false);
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
      setModelError(err instanceof Error ? friendlyError(err) : "Could not save model budget.");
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
      setMessageError("Messages per day must be a whole number (0 or more).");
      return;
    }
    if (parsedMessages > messageBudget.platform_ceiling) {
      setMessageError(
        `Messages per day can be at most ${formatInteger(messageBudget.platform_ceiling)}.`,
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
      setMessageSavedMsg("New message limit saved. It applies straight away.");
      setMessageEditing(false);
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
      setMessageError(err instanceof Error ? friendlyError(err) : "Could not save message budget.");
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
        setModelError(err instanceof Error ? friendlyError(err) : "Could not load older model revisions.");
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
          err instanceof Error ? friendlyError(err) : "Could not load older message revisions.",
        );
      }
    } finally {
      if (mountedRef.current) setLoadingMoreMessageVersions(false);
    }
  }

  function cancelModelEdit() {
    if (modelBudget) syncModelForm(modelBudget);
    setModelError(null);
    setModelConflict(false);
    setModelEditing(false);
  }

  function cancelMessageEdit() {
    if (messageBudget) syncMessageForm(messageBudget);
    setMessageError(null);
    setMessageConflict(false);
    setMessageEditing(false);
  }

  const parsedCostPreview = parseUsdToNanos(maxCostUsdInput, MAX_COST_USD_NANOS_LIMIT);
  const scopeHeading =
    scope === "organisation" ? "Organisation usage and budgets" : "Usage and budgets";
  const whose = scope === "organisation" ? "the organisation's agents" : "your agent";
  const onBehalf = scope === "organisation" ? "on the organisation's behalf" : "on your behalf";

  const refreshButton = (
    <button
      type="button"
      className="secondary"
      disabled={loading || missingOrgId}
      onClick={() => void loadAll()}
    >
      <RefreshCw size={14} aria-hidden="true" />
      <span>Refresh</span>
    </button>
  );

  const lede = `Daily limits on how much ${whose} can use. They reset at midnight UTC.`;

  return (
    <section className={`ub-panel ub-panel--${scope}`} aria-label={scopeHeading}>
      {scope === "personal" ? (
        <PageHeader title={scopeHeading} actions={refreshButton}>
          {lede}
        </PageHeader>
      ) : (
        <>
          <div className="console-step-head ub-section-head">
            <h2>{scopeHeading}</h2>
            {refreshButton}
          </div>
          <p className="muted ub-section-lede">{lede}</p>
        </>
      )}

      <p className="ub-note" role="note">
        <ShieldCheck size={16} aria-hidden="true" />
        <span>
          Limits only cap usage. Changing them never lets {whose} act, share or pay {onBehalf}.
        </span>
      </p>

      {missingOrgId && (
        <EmptyState icon={<Gauge size={22} />} title="Choose an organisation">
          Select an organisation to see and manage its usage limits.
        </EmptyState>
      )}

      {loadError && (
        <div className="error" role="alert">
          {loadError}
        </div>
      )}

      {loading && !missingOrgId && (
        <Skeleton label="Loading usage and limits…" variant="cards" count={2} />
      )}

      {!loading && !loadError && !missingOrgId && modelBudget && messageBudget && (
        <div className="ub-stack">
          {!showDetails && scope === "personal" && <AllowanceCard today={modelBudget.today} />}
          {/* ---------------- AI model usage ---------------- */}
          {(showDetails || scope !== "personal") && <BudgetCard
            nested={nested}
            label="Model usage budget"
            title="AI usage"
            subtitle="What the AI model has used today. Resets at midnight UTC."
            action={
              canEdit && (
                <button
                  type="button"
                  className="secondary ub-edit-toggle"
                  aria-expanded={modelEditing}
                  aria-controls={modelEditorId}
                  onClick={() => (modelEditing ? cancelModelEdit() : setModelEditing(true))}
                >
                  Edit limits
                </button>
              )
            }
          >
            <div className="ub-meters">
              <UsageMeter
                label="Tokens"
                used={modelBudget.today.tokens_used}
                reserved={modelBudget.today.tokens_reserved}
                max={modelBudget.today.max_tokens}
                summaryText={`${formatInteger(
                  modelBudget.today.tokens_used + modelBudget.today.tokens_reserved,
                )} / ${formatTokenCount(modelBudget.today.max_tokens)}`}
                usedText={`Used ${formatInteger(modelBudget.today.tokens_used)}`}
                reservedText={`Reserved ${formatInteger(modelBudget.today.tokens_reserved)}`}
                remainingText={`${formatInteger(modelBudget.today.tokens_available)} left`}
              />

              <UsageMeter
                label="Cost"
                hint="An upper estimate, not an invoice."
                used={modelBudget.today.cost_accounted_usd_nanos}
                reserved={modelBudget.today.cost_reserved_usd_nanos}
                max={modelBudget.today.max_cost_usd_nanos}
                summaryText={`${formatUsdCents(
                  modelBudget.today.cost_accounted_usd_nanos +
                    modelBudget.today.cost_reserved_usd_nanos,
                )} / ${formatUsdCents(modelBudget.today.max_cost_usd_nanos)}`}
                usedText={`Spent ${formatUsdCents(modelBudget.today.cost_accounted_usd_nanos)}`}
                reservedText={`Reserved ${formatUsdCents(
                  modelBudget.today.cost_reserved_usd_nanos,
                )}`}
                remainingText={`${formatUsdCents(
                  modelBudget.today.cost_available_usd_nanos,
                )} left`}
              />

              <UsageMeter
                label="Model calls"
                used={modelBudget.today.model_calls_admitted}
                max={modelBudget.today.max_model_calls}
                summaryText={`${formatInteger(
                  modelBudget.today.model_calls_admitted,
                )} / ${formatCallCount(modelBudget.today.max_model_calls)}`}
                usedText={`Used ${formatInteger(modelBudget.today.model_calls_admitted)}`}
                remainingText={`${formatInteger(modelBudget.today.model_calls_available)} left`}
              />
            </div>

            <p className="ub-legend-note">
              Reserved is set aside for work {whose === "your agent" ? "your agent has" : "agents have"}{" "}
              started and is released if it isn’t needed.
            </p>

            {modelSavedMsg && (
              <p className="ub-notice-ok" role="status">
                <CheckCircle2 size={14} aria-hidden="true" />
                <span>{modelSavedMsg}</span>
              </p>
            )}

            {canEdit && (
              <div id={modelEditorId} className="ub-editor" hidden={!modelEditing}>
                <form className="ub-form" onSubmit={handleSaveModelBudget}>
                  <div className="ub-field-grid">
                    <div className="ub-field">
                      <label htmlFor={tokensInputId}>Tokens per day</label>
                      <input
                        ref={modelFirstFieldRef}
                        id={tokensInputId}
                        type="text"
                        inputMode="numeric"
                        className="num"
                        value={maxTokensInput}
                        onChange={(e) => {
                          setMaxTokensInput(e.target.value);
                          setModelOpId(makeOperationId("model-budget"));
                        }}
                        disabled={modelSaving}
                      />
                      <span className="ub-field-hint num">
                        Up to {formatInteger(modelBudget.platform_ceiling.max_tokens)}
                      </span>
                    </div>

                    <div className="ub-field">
                      <label htmlFor={costInputId}>Cost per day (US$)</label>
                      <input
                        id={costInputId}
                        type="text"
                        inputMode="decimal"
                        className="num"
                        value={maxCostUsdInput}
                        onChange={(e) => {
                          setMaxCostUsdInput(e.target.value);
                          setModelOpId(makeOperationId("model-budget"));
                        }}
                        disabled={modelSaving}
                      />
                      <span className="ub-field-hint num">
                        Up to {formatUsdNanos(modelBudget.platform_ceiling.max_cost_usd_nanos)}
                      </span>
                    </div>

                    <div className="ub-field">
                      <label htmlFor={callsInputId}>Model calls per day</label>
                      <input
                        id={callsInputId}
                        type="text"
                        inputMode="numeric"
                        className="num"
                        placeholder="Optional"
                        value={maxCallsInput}
                        onChange={(e) => {
                          setMaxCallsInput(e.target.value);
                          setModelOpId(makeOperationId("model-budget"));
                        }}
                        disabled={modelSaving}
                      />
                      <span className="ub-field-hint num">
                        Up to {formatInteger(modelBudget.platform_ceiling.max_model_calls)}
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

                  <div className="ub-form-actions">
                    <div className="ub-form-buttons">
                      <button
                        type="button"
                        className="link-btn"
                        disabled={modelSaving}
                        onClick={cancelModelEdit}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="primary" disabled={modelSaving}>
                        {modelSaving ? "Saving…" : "Save limits"}
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            )}

            <details className="tech-details">
              <summary>Technical details</summary>
              <dl>
                <dt>Revision</dt>
                <dd>{modelBudget.revision}</dd>
                <dt>UTC day</dt>
                <dd>{modelBudget.today.period_start}</dd>
                <dt>Resets at</dt>
                <dd>{formatUtcTimestamp(modelBudget.today.resets_at)}</dd>
                <dt>Cost basis</dt>
                <dd>{modelBudget.cost_basis}</dd>
                <dt>Call basis</dt>
                <dd>{modelBudget.model_call_basis}</dd>
                <dt>Platform ceiling</dt>
                <dd>
                  {formatTokenCount(modelBudget.platform_ceiling.max_tokens)} ·{" "}
                  {formatUsdNanos(modelBudget.platform_ceiling.max_cost_usd_nanos)} ·{" "}
                  {formatCallCount(modelBudget.platform_ceiling.max_model_calls)}
                </dd>
                <dt>Grants execution</dt>
                <dd>{modelBudget.grants_execution ? "yes" : "no"}</dd>
                {canEdit && (
                  <>
                    <dt>Next change</dt>
                    <dd>
                      expected_revision={modelBudget.revision} · op={modelOpId}
                      {parsedCostPreview !== null
                        ? ` · cost=${formatInteger(parsedCostPreview)} nanos`
                        : ""}
                    </dd>
                  </>
                )}
              </dl>
            </details>

            <details className="ub-history">
              <summary>
                Change history <span className="ub-count num">{modelVersions.length}</span>
              </summary>
              {modelVersions.length === 0 ? (
                <p className="ub-history-empty">
                  No changes yet. The standard daily limits apply.
                </p>
              ) : (
                <ul className="ub-history-list">
                  {modelVersions.map((ver) => (
                    <li key={ver.id} className="ub-history-item">
                      <div className="ub-history-row">
                        <span className="ub-history-values num">
                          {formatTokenCount(ver.max_tokens)} ·{" "}
                          {formatUsdNanos(ver.max_cost_usd_nanos)}
                          {ver.max_model_calls !== null && ver.max_model_calls !== undefined
                            ? ` · ${formatCallCount(ver.max_model_calls)}`
                            : ""}
                        </span>
                        <span className="ub-history-date">
                          {formatReadableUtc(ver.created_at)}
                        </span>
                      </div>
                      <details className="tech-details">
                        <summary>Technical details</summary>
                        <dl>
                          <dt>Revision</dt>
                          <dd>{ver.revision}</dd>
                          <dt>Operation ID</dt>
                          <dd>{ver.client_operation_id}</dd>
                          <dt>Policy hash</dt>
                          <dd>{shortHash(ver.policy_hash)}</dd>
                        </dl>
                      </details>
                    </li>
                  ))}
                </ul>
              )}
              {modelNextRevision !== null && (
                <button
                  type="button"
                  className="link-btn"
                  disabled={loadingMoreModelVersions}
                  onClick={() => void handleLoadMoreModelVersions()}
                >
                  {loadingMoreModelVersions ? "Loading…" : "Show older changes"}
                </button>
              )}
            </details>
          </BudgetCard>}

          {/* ---------------- Outgoing messages ---------------- */}
          <BudgetCard
            nested={nested}
            label="Message usage budget"
            title="Outgoing messages"
            subtitle={`Messages ${whose} sends to lawyers and other agents. Resets at midnight UTC.`}
            action={
              <div className="ub-card-actions">
                {(() => {
                  const pill = accountingPill(messageBudget.accounting_state);
                  return pill ? <span className={`pill pill--${pill.tone}`}>{pill.label}</span> : null;
                })()}
                {canEdit && (
                  <button
                    type="button"
                    className="secondary ub-edit-toggle"
                    aria-expanded={messageEditing}
                    aria-controls={messageEditorId}
                    onClick={() =>
                      messageEditing ? cancelMessageEdit() : setMessageEditing(true)
                    }
                  >
                    Edit limit
                  </button>
                )}
              </div>
            }
          >
            {messageBudget.accounting_state === "incomplete" && (
              <p className="ub-notice-warn" role="alert">
                <AlertTriangle size={14} aria-hidden="true" />
                <span>
                  Some earlier messages could not be matched to a day, so the rest of today’s
                  allowance is withheld until this is checked.
                </span>
              </p>
            )}

            <div className="ub-meters ub-meters--single">
              <UsageMeter
                label="Messages"
                used={messageBudget.today.messages_admitted}
                max={messageBudget.today.max_messages}
                summaryText={`${formatInteger(
                  messageBudget.today.messages_admitted,
                )} / ${formatMessageCount(messageBudget.today.max_messages)}`}
                usedText={`Sent ${formatInteger(messageBudget.today.messages_admitted)}`}
                remainingText={
                  messageBudget.today.messages_available === null
                    ? "Remaining withheld"
                    : `${formatInteger(messageBudget.today.messages_available)} left`
                }
              />
            </div>

            {messageSavedMsg && (
              <p className="ub-notice-ok" role="status">
                <CheckCircle2 size={14} aria-hidden="true" />
                <span>{messageSavedMsg}</span>
              </p>
            )}

            {canEdit && (
              <div id={messageEditorId} className="ub-editor" hidden={!messageEditing}>
                <form className="ub-form" onSubmit={handleSaveMessageBudget}>
                  <div className="ub-field-grid">
                    <div className="ub-field">
                      <label htmlFor={messagesInputId}>Messages per day</label>
                      <input
                        ref={messageFirstFieldRef}
                        id={messagesInputId}
                        type="text"
                        inputMode="numeric"
                        className="num"
                        value={maxMessagesInput}
                        onChange={(e) => {
                          setMaxMessagesInput(e.target.value);
                          setMessageOpId(makeOperationId("message-budget"));
                        }}
                        disabled={messageSaving}
                      />
                      <span className="ub-field-hint num">
                        Up to {formatInteger(messageBudget.platform_ceiling)}
                      </span>
                    </div>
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

                  <div className="ub-form-actions">
                    <div className="ub-form-buttons">
                      <button
                        type="button"
                        className="link-btn"
                        disabled={messageSaving}
                        onClick={cancelMessageEdit}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="primary" disabled={messageSaving}>
                        {messageSaving ? "Saving…" : "Save limit"}
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            )}

            <details className="tech-details">
              <summary>Technical details</summary>
              <dl>
                <dt>Revision</dt>
                <dd>{messageBudget.revision}</dd>
                <dt>UTC day</dt>
                <dd>{messageBudget.today.period_start}</dd>
                <dt>Counting</dt>
                <dd>{messageBudget.accounting_state}</dd>
                <dt>Coverage</dt>
                <dd>{messageBudget.coverage}</dd>
                <dt>Counted since</dt>
                <dd>{formatUtcTimestamp(messageBudget.enforcement_started_at)}</dd>
                <dt>Platform ceiling</dt>
                <dd>{formatMessageCount(messageBudget.platform_ceiling)}</dd>
                <dt>Grants execution</dt>
                <dd>{messageBudget.grants_execution ? "yes" : "no"}</dd>
                {canEdit && (
                  <>
                    <dt>Next change</dt>
                    <dd>
                      expected_revision={messageBudget.revision} · op={messageOpId}
                    </dd>
                  </>
                )}
              </dl>
            </details>

            <details className="ub-history">
              <summary>
                Change history <span className="ub-count num">{messageVersions.length}</span>
              </summary>
              {messageVersions.length === 0 ? (
                <p className="ub-history-empty">
                  No changes yet. The standard daily limit applies.
                </p>
              ) : (
                <ul className="ub-history-list">
                  {messageVersions.map((ver) => (
                    <li key={ver.id} className="ub-history-item">
                      <div className="ub-history-row">
                        <span className="ub-history-values num">
                          {formatMessageCount(ver.max_messages)}
                        </span>
                        <span className="ub-history-date">
                          {formatReadableUtc(ver.created_at)}
                        </span>
                      </div>
                      <details className="tech-details">
                        <summary>Technical details</summary>
                        <dl>
                          <dt>Revision</dt>
                          <dd>{ver.revision}</dd>
                          <dt>Operation ID</dt>
                          <dd>{ver.client_operation_id}</dd>
                          <dt>Snapshot hash</dt>
                          <dd>{shortHash(ver.snapshot_hash)}</dd>
                        </dl>
                      </details>
                    </li>
                  ))}
                </ul>
              )}
              {messageNextRevision !== null && (
                <button
                  type="button"
                  className="link-btn"
                  disabled={loadingMoreMessageVersions}
                  onClick={() => void handleLoadMoreMessageVersions()}
                >
                  {loadingMoreMessageVersions ? "Loading…" : "Show older changes"}
                </button>
              )}
            </details>
          </BudgetCard>
        </div>
      )}
    </section>
  );
}
