import { ApiError, req } from "./api";

export { ApiError };

/* ============================================================================
   Constants & Integer-Safe Formatting / Parsing Helpers
   ============================================================================ */

export const NANOS_PER_USD = 1_000_000_000n;
export const MAX_MODEL_TOKENS_LIMIT = 1_000_000_000_000;
export const MAX_COST_USD_NANOS_LIMIT = 1_000_000_000_000;
export const MAX_MODEL_CALLS_LIMIT = 1_000_000;
export const MAX_MESSAGES_LIMIT = 1_000_000;

export type BudgetScope = "personal" | "organisation";

function groupDigits(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function toSafeBigInt(value: number | bigint, label: string): bigint {
  if (typeof value === "bigint") return value;
  if (!Number.isFinite(value) || !Number.isInteger(value)) {
    throw new RangeError(`${label} must be an integer`);
  }
  return BigInt(value);
}

/**
 * Pure integer formatting with thousands separators. Never uses floating-point
 * rounding or locale-dependent scientific notation.
 */
export function formatInteger(value: number | bigint): string {
  const n = toSafeBigInt(value, "value");
  const negative = n < 0n;
  const abs = negative ? -n : n;
  return `${negative ? "-" : ""}${groupDigits(abs.toString())}`;
}

/**
 * Formats an integer token count without floating-point inaccuracy.
 */
export function formatTokenCount(tokens: number | bigint): string {
  const n = toSafeBigInt(tokens, "tokens");
  return `${formatInteger(n)} ${n === 1n ? "token" : "tokens"}`;
}

/**
 * Formats an integer message count without floating-point inaccuracy.
 */
export function formatMessageCount(messages: number | bigint): string {
  const n = toSafeBigInt(messages, "messages");
  return `${formatInteger(n)} ${n === 1n ? "message" : "messages"}`;
}

/**
 * Formats an integer model call count.
 */
export function formatCallCount(calls: number | bigint): string {
  const n = toSafeBigInt(calls, "calls");
  return `${formatInteger(n)} ${n === 1n ? "call" : "calls"}`;
}

export interface FormatUsdNanosOptions {
  minDecimals?: number;
  maxDecimals?: number;
}

/**
 * Pure BigInt formatter for USD nanos (1 USD = 1,000,000,000 nanos).
 * Never converts to IEEE-754 float, so sub-cent amounts such as 1 nano
 * (`$0.000000001`) or `$19.99` (`19_990_000_000`) format with exact precision.
 */
// Money for people to read: whole cents, rounded; a small non-zero amount says
// so instead of showing $0.00. Operator views keep formatUsdNanos' precision.
// On 2026-11-26 the usage page showed "$0.0650475".
export function formatUsdCents(nanos: number | bigint): string {
  const raw = toSafeBigInt(nanos, "nanos");
  const negative = raw < 0n;
  const abs = negative ? -raw : raw;
  const centNanos = NANOS_PER_USD / 100n;
  if (abs > 0n && abs < centNanos / 2n) return negative ? "-under $0.01" : "under $0.01";
  const cents = (abs + centNanos / 2n) / centNanos;
  return formatUsdNanos((negative ? -cents : cents) * centNanos, { minDecimals: 2, maxDecimals: 2 });
}

export function formatUsdNanos(
  nanos: number | bigint,
  options: FormatUsdNanosOptions = {},
): string {
  const minDecimals = Math.max(0, Math.min(9, Math.trunc(options.minDecimals ?? 2)));
  const maxDecimals = Math.max(
    minDecimals,
    Math.min(9, Math.trunc(options.maxDecimals ?? 9)),
  );
  const raw = toSafeBigInt(nanos, "nanos");
  const negative = raw < 0n;
  const abs = negative ? -raw : raw;
  const whole = abs / NANOS_PER_USD;
  const remainder = abs % NANOS_PER_USD;

  if (maxDecimals === 0) {
    return `${negative ? "-" : ""}$${groupDigits(whole.toString())}`;
  }

  const padded = remainder.toString().padStart(9, "0").slice(0, maxDecimals);
  let trimmed = padded.replace(/0+$/, "");
  if (trimmed.length < minDecimals) {
    trimmed = padded.slice(0, minDecimals);
  }
  const suffix = trimmed.length > 0 ? `.${trimmed}` : "";
  return `${negative ? "-" : ""}$${groupDigits(whole.toString())}${suffix}`;
}

/**
 * Converts USD nanos into a plain decimal string suitable for controlled form
 * inputs (no `$` symbol or thousands commas), preserving exact integer precision.
 */
export function nanosToUsdInput(nanos: number | bigint): string {
  const raw = toSafeBigInt(nanos, "nanos");
  if (raw < 0n) return "0.00";
  const whole = raw / NANOS_PER_USD;
  const remainder = raw % NANOS_PER_USD;
  const padded = remainder.toString().padStart(9, "0");
  let frac = padded.replace(/0+$/, "");
  if (frac.length < 2) frac = padded.slice(0, 2);
  return `${whole.toString()}.${frac}`;
}

/**
 * Pure string-to-integer USD parser returning exact USD nanos (no floats).
 * Accepts optional `$` prefix and thousands commas, up to 9 fractional digits.
 * Returns `null` on invalid, negative, >9 decimal places, or out-of-range input.
 */
export function parseUsdToNanos(
  input: string,
  maxNanos: number = MAX_COST_USD_NANOS_LIMIT,
): number | null {
  const cleaned = input.trim().replace(/^\$/, "").replace(/,/g, "").trim();
  if (!cleaned) return null;
  const match = /^(\d+)(?:\.(\d{1,9}))?$/.exec(cleaned);
  if (!match) return null;

  const wholePart = match[1];
  const fracPart = (match[2] ?? "").padEnd(9, "0");
  const nanos = BigInt(wholePart) * NANOS_PER_USD + BigInt(fracPart);
  if (nanos < 0n || nanos > BigInt(maxNanos) || nanos > BigInt(Number.MAX_SAFE_INTEGER)) {
    return null;
  }
  return Number(nanos);
}

/**
 * Pure string-to-integer parser for non-negative integer inputs (tokens, calls,
 * messages). Rejects decimals, signs, and scientific notation.
 */
export function parseNonNegativeInt(input: string, max: number): number | null {
  const cleaned = input.trim().replace(/,/g, "");
  if (!/^\d+$/.test(cleaned)) return null;
  const value = BigInt(cleaned);
  if (value < 0n || value > BigInt(max) || value > BigInt(Number.MAX_SAFE_INTEGER)) {
    return null;
  }
  return Number(value);
}

export type UtilizationTone = "ok" | "warn" | "critical" | "exhausted";

export interface UtilizationBreakdown {
  usedPct: number;
  reservedPct: number;
  totalPct: number;
  tone: UtilizationTone;
}

/**
 * Pure BigInt utilization breakdown (0..100 integer percentages) separating
 * settled/accounted usage from currently reserved holds.
 */
export function computeUtilizationBreakdown(
  used: number,
  reserved: number,
  max: number,
): UtilizationBreakdown {
  const u = used > 0 ? BigInt(Math.trunc(used)) : 0n;
  const r = reserved > 0 ? BigInt(Math.trunc(reserved)) : 0n;
  const m = max > 0 ? BigInt(Math.trunc(max)) : 0n;

  if (m === 0n) {
    const anyUsage = u + r > 0n;
    return {
      usedPct: anyUsage ? 100 : 0,
      reservedPct: 0,
      totalPct: anyUsage ? 100 : 0,
      tone: "exhausted",
    };
  }

  const clampPct = (num: bigint): number => {
    if (num <= 0n) return 0;
    if (num >= m) return 100;
    const scaled = (num * 100n) / m;
    return scaled === 0n ? 1 : Number(scaled);
  };

  const usedPct = clampPct(u);
  const totalPct = clampPct(u + r);
  const reservedPct = Math.max(0, totalPct - usedPct);

  let tone: UtilizationTone = "ok";
  if (u + r >= m) {
    tone = "exhausted";
  } else if (totalPct >= 90) {
    tone = "critical";
  } else if (totalPct >= 75) {
    tone = "warn";
  }

  return { usedPct, reservedPct, totalPct, tone };
}

/* ============================================================================
   Backend Contract Types
   ============================================================================ */

export interface ModelBudgetPolicyVersion {
  id: string;
  schema: string;
  scope_key: string;
  revision: number;
  actor_user_id: string;
  client_operation_id: string;
  max_tokens: number;
  max_cost_usd_nanos: number;
  max_model_calls?: number | null;
  daily_timezone: string;
  grants_execution: boolean;
  created_at: string;
  policy_hash: string;
  authority_hash: string;
}

export interface ModelBudgetCeiling {
  max_tokens: number;
  max_cost_usd_nanos: number;
  max_model_calls: number;
}

export interface ModelBudgetToday {
  period_start: string;
  resets_at: string;
  max_tokens: number;
  max_cost_usd_nanos: number;
  max_model_calls: number;
  model_calls_admitted: number;
  model_calls_available: number;
  tokens_used: number;
  tokens_reserved: number;
  cost_accounted_usd_nanos: number;
  cost_reserved_usd_nanos: number;
  tokens_available: number;
  cost_available_usd_nanos: number;
  // About how many chat replies are left: today's remaining allowance over the
  // most one reply may reserve, floored. Absent from older servers.
  replies_available?: number;
}

export interface ModelBudgetView {
  scope_key: string;
  revision: number;
  policy: ModelBudgetPolicyVersion | null;
  platform_ceiling: ModelBudgetCeiling;
  today: ModelBudgetToday;
  cost_basis: string;
  model_call_basis: string;
  grants_execution: boolean;
}

export interface ModelBudgetCommand {
  client_operation_id: string;
  expected_revision: number;
  max_tokens: number;
  max_cost_usd_nanos: number;
  max_model_calls?: number | null;
}

export interface ModelBudgetSaveResponse {
  saved_policy: ModelBudgetPolicyVersion;
  current: ModelBudgetView;
}

export interface ModelBudgetVersionsResponse {
  versions: ModelBudgetPolicyVersion[];
  next_after_revision: number | null;
}

export interface MessageBudgetPolicyVersion {
  id: string;
  schema: string;
  scope_key: string;
  revision: number;
  actor_user_id: string;
  client_operation_id: string;
  max_messages: number;
  daily_timezone: string;
  grants_execution: boolean;
  snapshot_hash: string;
  created_at: string;
}

export interface MessageBudgetToday {
  period_start: string;
  max_messages: number;
  messages_admitted: number;
  messages_available: number | null;
}

export type MessageAccountingState = "current" | "incomplete" | "not_started" | string;

export interface MessageBudgetView {
  scope_key: string;
  revision: number;
  policy: MessageBudgetPolicyVersion | null;
  platform_ceiling: number;
  today: MessageBudgetToday;
  enforcement_started_at: string | null;
  accounting_state: MessageAccountingState;
  coverage: string;
  grants_execution: boolean;
}

export interface MessageBudgetCommand {
  client_operation_id: string;
  expected_revision: number;
  max_messages: number;
}

export interface MessageBudgetSaveResponse {
  saved_policy: MessageBudgetPolicyVersion;
  current: MessageBudgetView;
}

export interface MessageBudgetVersionsResponse {
  versions: MessageBudgetPolicyVersion[];
  next_after_revision: number | null;
}

export interface BudgetVersionsQuery {
  after_revision?: number;
  limit?: number;
}

/* ============================================================================
   Typed API Client Functions
   ============================================================================ */

function versionsQueryString(query?: BudgetVersionsQuery): string {
  const params = new URLSearchParams();
  if (query?.after_revision !== undefined && query.after_revision > 0) {
    params.set("after_revision", String(Math.trunc(query.after_revision)));
  }
  if (query?.limit !== undefined) {
    params.set("limit", String(Math.trunc(query.limit)));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

function modelBudgetBasePath(scope: BudgetScope, organisationId?: string | null): string {
  if (scope === "organisation") {
    if (!organisationId || !organisationId.trim()) {
      throw new Error("organisationId is required for organisation budget scope.");
    }
    return `/v1/organisations/${encodeURIComponent(organisationId.trim())}/model-budget`;
  }
  return "/v1/model-budget";
}

function messageBudgetBasePath(scope: BudgetScope, organisationId?: string | null): string {
  if (scope === "organisation") {
    if (!organisationId || !organisationId.trim()) {
      throw new Error("organisationId is required for organisation budget scope.");
    }
    return `/v1/organisations/${encodeURIComponent(organisationId.trim())}/message-budget`;
  }
  return "/v1/message-budget";
}

export function getPersonalModelBudget(signal?: AbortSignal): Promise<ModelBudgetView> {
  return req<ModelBudgetView>("GET", "/v1/model-budget", undefined, undefined, signal);
}

export function updatePersonalModelBudget(
  command: ModelBudgetCommand,
): Promise<ModelBudgetSaveResponse> {
  return req<ModelBudgetSaveResponse>("PUT", "/v1/model-budget", command);
}

export function listPersonalModelBudgetVersions(
  query?: BudgetVersionsQuery,
  signal?: AbortSignal,
): Promise<ModelBudgetVersionsResponse> {
  return req<ModelBudgetVersionsResponse>(
    "GET",
    `/v1/model-budget/versions${versionsQueryString(query)}`,
    undefined,
    undefined,
    signal,
  );
}

export function getOrganisationModelBudget(
  organisationId: string,
  signal?: AbortSignal,
): Promise<ModelBudgetView> {
  return req<ModelBudgetView>(
    "GET",
    modelBudgetBasePath("organisation", organisationId),
    undefined,
    undefined,
    signal,
  );
}

export function updateOrganisationModelBudget(
  organisationId: string,
  command: ModelBudgetCommand,
): Promise<ModelBudgetSaveResponse> {
  return req<ModelBudgetSaveResponse>(
    "PUT",
    modelBudgetBasePath("organisation", organisationId),
    command,
  );
}

export function listOrganisationModelBudgetVersions(
  organisationId: string,
  query?: BudgetVersionsQuery,
  signal?: AbortSignal,
): Promise<ModelBudgetVersionsResponse> {
  return req<ModelBudgetVersionsResponse>(
    "GET",
    `${modelBudgetBasePath("organisation", organisationId)}/versions${versionsQueryString(query)}`,
    undefined,
    undefined,
    signal,
  );
}

export function getPersonalMessageBudget(signal?: AbortSignal): Promise<MessageBudgetView> {
  return req<MessageBudgetView>("GET", "/v1/message-budget", undefined, undefined, signal);
}

export function updatePersonalMessageBudget(
  command: MessageBudgetCommand,
): Promise<MessageBudgetSaveResponse> {
  return req<MessageBudgetSaveResponse>("PUT", "/v1/message-budget", command);
}

export function listPersonalMessageBudgetVersions(
  query?: BudgetVersionsQuery,
  signal?: AbortSignal,
): Promise<MessageBudgetVersionsResponse> {
  return req<MessageBudgetVersionsResponse>(
    "GET",
    `/v1/message-budget/versions${versionsQueryString(query)}`,
    undefined,
    undefined,
    signal,
  );
}

export function getOrganisationMessageBudget(
  organisationId: string,
  signal?: AbortSignal,
): Promise<MessageBudgetView> {
  return req<MessageBudgetView>(
    "GET",
    messageBudgetBasePath("organisation", organisationId),
    undefined,
    undefined,
    signal,
  );
}

export function updateOrganisationMessageBudget(
  organisationId: string,
  command: MessageBudgetCommand,
): Promise<MessageBudgetSaveResponse> {
  return req<MessageBudgetSaveResponse>(
    "PUT",
    messageBudgetBasePath("organisation", organisationId),
    command,
  );
}

export function listOrganisationMessageBudgetVersions(
  organisationId: string,
  query?: BudgetVersionsQuery,
  signal?: AbortSignal,
): Promise<MessageBudgetVersionsResponse> {
  return req<MessageBudgetVersionsResponse>(
    "GET",
    `${messageBudgetBasePath("organisation", organisationId)}/versions${versionsQueryString(query)}`,
    undefined,
    undefined,
    signal,
  );
}

export const budgetsApi = {
  getModelBudget(
    scope: BudgetScope,
    organisationId?: string | null,
    signal?: AbortSignal,
  ): Promise<ModelBudgetView> {
    return req<ModelBudgetView>(
      "GET",
      modelBudgetBasePath(scope, organisationId),
      undefined,
      undefined,
      signal,
    );
  },
  updateModelBudget(
    scope: BudgetScope,
    command: ModelBudgetCommand,
    organisationId?: string | null,
  ): Promise<ModelBudgetSaveResponse> {
    return req<ModelBudgetSaveResponse>(
      "PUT",
      modelBudgetBasePath(scope, organisationId),
      command,
    );
  },
  listModelBudgetVersions(
    scope: BudgetScope,
    organisationId?: string | null,
    query?: BudgetVersionsQuery,
    signal?: AbortSignal,
  ): Promise<ModelBudgetVersionsResponse> {
    return req<ModelBudgetVersionsResponse>(
      "GET",
      `${modelBudgetBasePath(scope, organisationId)}/versions${versionsQueryString(query)}`,
      undefined,
      undefined,
      signal,
    );
  },
  getMessageBudget(
    scope: BudgetScope,
    organisationId?: string | null,
    signal?: AbortSignal,
  ): Promise<MessageBudgetView> {
    return req<MessageBudgetView>(
      "GET",
      messageBudgetBasePath(scope, organisationId),
      undefined,
      undefined,
      signal,
    );
  },
  updateMessageBudget(
    scope: BudgetScope,
    command: MessageBudgetCommand,
    organisationId?: string | null,
  ): Promise<MessageBudgetSaveResponse> {
    return req<MessageBudgetSaveResponse>(
      "PUT",
      messageBudgetBasePath(scope, organisationId),
      command,
    );
  },
  listMessageBudgetVersions(
    scope: BudgetScope,
    organisationId?: string | null,
    query?: BudgetVersionsQuery,
    signal?: AbortSignal,
  ): Promise<MessageBudgetVersionsResponse> {
    return req<MessageBudgetVersionsResponse>(
      "GET",
      `${messageBudgetBasePath(scope, organisationId)}/versions${versionsQueryString(query)}`,
      undefined,
      undefined,
      signal,
    );
  },
};
