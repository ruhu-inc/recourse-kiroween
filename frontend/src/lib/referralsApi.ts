import { req } from "./api";
import { formatJurisdictionLabel } from "./groundedResearchApi";

export type ReferralState =
  | "draft"
  | "awaiting_client_approval"
  | "sent"
  | "accepted"
  | "declined"
  | "withdrawn"
  | "expired";

export type ReferralRoleFilter = "all" | "client" | "outgoing" | "incoming";

export type ReferralViewerRole =
  | "client"
  | "referring_lawyer"
  | "receiving_lawyer";

export type ReferralStatusTone =
  | "neutral"
  | "warning"
  | "info"
  | "success"
  | "danger";

export interface ReferralConfirmedFact {
  key: string;
  value: string;
}

export interface ReferralApprovedPayload {
  confirmed_fact_keys: string[];
  confirmed_facts?: ReferralConfirmedFact[];
  summary: string;
  reason: string;
}

export interface ReferralEventRecord {
  id: string;
  operation_id: string;
  action: string;
  from_state: string;
  to_state: string;
  actor_kind: string;
  reason_code: string | null;
  package_hash: string;
  expected_revision: number;
  resulting_revision: number;
  created_at: string;
}

export interface ReferralRecord {
  id: string;
  referring_profile_id: string;
  referring_display_name: string;
  receiving_profile_id: string;
  receiving_display_name: string;
  connection_id: string;
  matter_id: string;
  state: ReferralState;
  revision: number;
  package_hash: string;
  approved_payload: ReferralApprovedPayload;
  client_approved_at: string | null;
  sent_at: string | null;
  decided_at: string | null;
  decision_reason_code: string | null;
  withdrawn_at: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  viewer_role: ReferralViewerRole;
  replayed: boolean;
  is_engagement: boolean;
  history?: ReferralEventRecord[];
}

export interface ReferralListResponse {
  client_referrals: ReferralRecord[];
  outgoing_referrals: ReferralRecord[];
  incoming_referrals: ReferralRecord[];
  referrals: ReferralRecord[];
}

export interface ListReferralsParams {
  role?: ReferralRoleFilter;
  state?: ReferralState;
  limit?: number;
}

export interface CreateReferralBody {
  referring_profile_id: string;
  receiving_profile_id: string;
  matter_id: string;
  fact_keys: string[];
  summary: string;
  reason: string;
  idempotency_key?: string;
  save_as_draft?: boolean;
}

export interface DecideReferralOptions {
  expectedRevision: number;
  expectedHash: string;
  reasonCode?: string;
  operationId?: string;
}

export interface ReferralStatusMeta {
  label: string;
  tone: ReferralStatusTone;
  isTerminal: boolean;
}

export interface ReasonOption {
  code: string;
  label: string;
}

export const REFERRAL_CLIENT_DECLINE_REASONS: readonly ReasonOption[] = [
  { code: "client_declined", label: "Declined by client" },
  { code: "prefer_current_counsel", label: "Prefer to stay with current counsel" },
  { code: "not_ready_to_share", label: "Not ready to share these facts" },
  { code: "scope_mismatch", label: "Referral scope does not match my matter" },
  { code: "other_reason", label: "Other reason" },
];

export const REFERRAL_ACCEPT_REASONS: readonly ReasonOption[] = [
  { code: "accepted_for_review", label: "Accepted for initial review" },
  { code: "capacity_available", label: "Capacity available for screening" },
];

export const REFERRAL_DECLINE_REASONS: readonly ReasonOption[] = [
  { code: "conflict_of_interest", label: "Conflict of interest" },
  { code: "outside_practice_area", label: "Outside practice area" },
  { code: "outside_jurisdiction", label: "Outside licensed jurisdiction" },
  { code: "no_capacity", label: "No current capacity" },
  { code: "declined_by_firm", label: "Declined by firm" },
];

export const REFERRAL_WITHDRAW_REASONS: readonly ReasonOption[] = [
  { code: "withdrawn", label: "Withdrawn" },
  { code: "facts_changed", label: "Confirmed facts changed" },
  { code: "no_longer_needed", label: "Referral no longer needed" },
  { code: "superseded_by_new_referral", label: "Replaced by updated referral" },
];

const STATUS_META: Record<ReferralState, ReferralStatusMeta> = {
  draft: { label: "Draft", tone: "neutral", isTerminal: false },
  awaiting_client_approval: {
    label: "Awaiting client approval",
    tone: "warning",
    isTerminal: false,
  },
  sent: { label: "Sent to receiving lawyer", tone: "info", isTerminal: false },
  accepted: { label: "Accepted", tone: "success", isTerminal: true },
  declined: { label: "Declined", tone: "danger", isTerminal: true },
  withdrawn: { label: "Withdrawn", tone: "neutral", isTerminal: true },
  expired: { label: "Expired", tone: "danger", isTerminal: true },
};

const REASON_LABELS: Record<string, string> = Object.fromEntries(
  [
    ...REFERRAL_CLIENT_DECLINE_REASONS,
    ...REFERRAL_ACCEPT_REASONS,
    ...REFERRAL_DECLINE_REASONS,
    ...REFERRAL_WITHDRAW_REASONS,
  ].map((opt) => [opt.code, opt.label]),
);

const SAFE_REASON_CODE_RE = /^[a-z][a-z0-9_]{1,63}$/;
const SAFE_FACT_KEY_RE = /^[a-zA-Z0-9_.-]{1,128}$/;

function generateOperationId(): string {
  return crypto.randomUUID();
}

export function referralStatusMeta(state: string): ReferralStatusMeta {
  const key = state.trim() as ReferralState;
  if (key in STATUS_META) return STATUS_META[key];
  const label = key.replace(/[_-]+/g, " ").trim();
  return {
    label: label ? label.charAt(0).toUpperCase() + label.slice(1) : "Unknown",
    tone: "neutral",
    isTerminal: false,
  };
}

export function referralStatusLabel(state: string): string {
  return referralStatusMeta(state).label;
}

export function referralStatusTone(state: string): ReferralStatusTone {
  return referralStatusMeta(state).tone;
}

/**
 * Truncates a 64-character SHA-256 package hash into a compact readable token
 * (e.g. `a1b2c3d4…90ef12`) while keeping both prefix and suffix verifiable.
 */
export function shortHash(
  hash: string | null | undefined,
  head = 8,
  tail = 6,
): string {
  if (typeof hash !== "string") return "—";
  const clean = hash.trim();
  if (!clean) return "—";
  if (clean.length <= head + tail + 1) return clean;
  return `${clean.slice(0, head)}…${clean.slice(-tail)}`;
}

/**
 * Converts a reason code (or short label) into a backend-valid lowercase
 * snake_case code (`^[a-z][a-z0-9_]{1,63}$`), falling back to `fallback`.
 */
export function normalizeReasonCode(
  input: string | null | undefined,
  fallback: string,
): string {
  const safeFallback = SAFE_REASON_CODE_RE.test(fallback)
    ? fallback
    : "unspecified_reason";
  if (typeof input !== "string") return safeFallback;
  const candidate = input
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 64);
  if (!SAFE_REASON_CODE_RE.test(candidate)) return safeFallback;
  return candidate;
}

export function formatReasonCode(code: string | null | undefined): string {
  if (!code) return "";
  const key = code.trim().toLowerCase();
  if (REASON_LABELS[key]) return REASON_LABELS[key];
  const words = key.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "";
}

/**
 * Parses comma-, semicolon-, or newline-separated fact keys into a deduplicated
 * list matching backend key constraints (`^[a-zA-Z0-9_.-]{1,128}$`, max 50).
 */
export function parseFactKeysInput(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const token of raw.split(/[\s,;]+/)) {
    const clean = token.trim();
    if (!clean || !SAFE_FACT_KEY_RE.test(clean) || seen.has(clean)) continue;
    seen.add(clean);
    out.push(clean);
    if (out.length >= 50) break;
  }
  return out;
}

export function canClientApprove(referral: ReferralRecord): boolean {
  return (
    referral.state === "awaiting_client_approval" &&
    referral.package_hash.trim().length === 64
  );
}

export function canWithdrawReferral(referral: ReferralRecord): boolean {
  return (
    referral.state === "draft" ||
    referral.state === "awaiting_client_approval" ||
    referral.state === "sent"
  );
}

export function canReceivingDecide(referral: ReferralRecord): boolean {
  return (
    referral.state === "sent" &&
    Boolean(referral.client_approved_at) &&
    referral.package_hash.trim().length === 64
  );
}

export function listReferrals(
  params?: ListReferralsParams,
  signal?: AbortSignal,
): Promise<ReferralListResponse> {
  const query = new URLSearchParams();
  if (params?.role) query.set("role", params.role);
  if (params?.state) query.set("state", params.state);
  if (typeof params?.limit === "number" && Number.isFinite(params.limit)) {
    const clamped = Math.max(1, Math.min(100, Math.round(params.limit)));
    query.set("limit", String(clamped));
  }
  const qs = query.toString();
  return req<ReferralListResponse>(
    "GET",
    `/v1/referrals${qs ? `?${qs}` : ""}`,
    undefined,
    undefined,
    signal,
  );
}

export type ReferableMatterSource = "consultation" | "conversation" | "direct_chat" | "referral";

/** A matter this profile may refer, described only by what it was already shown. */
export interface ReferableMatter {
  matter_id: string;
  sources: ReferableMatterSource[];
  last_activity_at: string | null;
  /** Present only when a delivered consultation brief already disclosed it. */
  jurisdiction: string | null;
  topic: string | null;
  /** Fact keys (never values) the client has already shared with this professional. */
  shared_fact_keys: string[];
}

export function listReferableMatters(
  referringProfileId: string,
  signal?: AbortSignal,
): Promise<{ matters: ReferableMatter[] }> {
  const query = new URLSearchParams({ referring_profile_id: referringProfileId.trim() });
  return req<{ matters: ReferableMatter[] }>(
    "GET",
    `/v1/referrals/referable-matters?${query.toString()}`,
    undefined,
    undefined,
    signal,
  );
}

const SOURCE_LABELS: Record<ReferableMatterSource, string> = {
  consultation: "Consultation",
  conversation: "Conversation",
  direct_chat: "Direct chat",
  referral: "Referral you accepted",
};

function jurisdictionName(code: string): string {
  const known = formatJurisdictionLabel(code);
  if (known !== code.trim().toUpperCase()) return known;
  // Already readable ("England & Wales"), or a snake_case code ("england_and_wales")
  // turned into a place name: each word capitalised except joining words.
  if (/[A-Z ]/.test(code)) return code.trim();
  return code
    .trim()
    .split(/[_-]+/)
    .filter(Boolean)
    .map((word, i) =>
      i > 0 && ["and", "of", "the"].includes(word) ? word : word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

/**
 * A plain label for a referable matter, built only from what the lawyer has
 * already seen: how they know it, what a consultation brief disclosed, when
 * it was last active, and a short reference to tell similar matters apart.
 */
export function referableMatterLabel(matter: ReferableMatter, locale?: string): string {
  const source = SOURCE_LABELS[matter.sources[0]] ?? "Matter";
  const topic = matter.topic ? formatReasonCode(matter.topic) : "";
  const parts = [topic ? `${source}: ${topic}` : source];
  if (matter.jurisdiction) parts.push(jurisdictionName(matter.jurisdiction));
  if (matter.last_activity_at) {
    const when = new Date(matter.last_activity_at);
    if (!Number.isNaN(when.getTime())) {
      parts.push(when.toLocaleDateString(locale, { day: "numeric", month: "short" }));
    }
  }
  parts.push(`ref …${matter.matter_id.slice(-4)}`);
  return parts.join(" · ");
}

export function getReferral(
  referralId: string,
  signal?: AbortSignal,
): Promise<ReferralRecord> {
  return req<ReferralRecord>(
    "GET",
    `/v1/referrals/${encodeURIComponent(referralId)}`,
    undefined,
    undefined,
    signal,
  );
}

export function createReferral(body: CreateReferralBody): Promise<ReferralRecord> {
  return req<ReferralRecord>("POST", "/v1/referrals", {
    referring_profile_id: body.referring_profile_id.trim(),
    receiving_profile_id: body.receiving_profile_id.trim(),
    matter_id: body.matter_id.trim(),
    fact_keys: body.fact_keys.map((k) => k.trim()).filter(Boolean).slice(0, 50),
    summary: body.summary.trim(),
    reason: body.reason.trim(),
    idempotency_key: body.idempotency_key?.trim() || generateOperationId(),
    save_as_draft: Boolean(body.save_as_draft),
  });
}

export function clientApproveReferral(
  referralId: string,
  expectedPackageHash: string,
  expectedRevision = 1,
  operationId?: string,
): Promise<ReferralRecord> {
  return req<ReferralRecord>(
    "POST",
    `/v1/referrals/${encodeURIComponent(referralId)}/client-approve`,
    {
      package_hash: expectedPackageHash.trim(),
      expected_revision: expectedRevision,
      operation_id: operationId?.trim() || generateOperationId(),
    },
  );
}

export function clientDeclineReferral(
  referralId: string,
  note?: string,
  expectedRevision = 1,
  operationId?: string,
): Promise<ReferralRecord> {
  return req<ReferralRecord>(
    "POST",
    `/v1/referrals/${encodeURIComponent(referralId)}/client-decline`,
    {
      expected_revision: expectedRevision,
      operation_id: operationId?.trim() || generateOperationId(),
      reason_code: normalizeReasonCode(note, "client_declined"),
    },
  );
}

export function decideReferral(
  referralId: string,
  decision: "accept" | "decline",
  options: DecideReferralOptions,
): Promise<ReferralRecord> {
  const defaultCode =
    decision === "accept" ? "accepted_for_review" : "declined_by_firm";
  return req<ReferralRecord>(
    "POST",
    `/v1/referrals/${encodeURIComponent(referralId)}/decide`,
    {
      decision,
      expected_revision: options.expectedRevision,
      expected_hash: options.expectedHash.trim(),
      reason_code: normalizeReasonCode(options.reasonCode, defaultCode),
      operation_id: options.operationId?.trim() || generateOperationId(),
    },
  );
}

export function withdrawReferral(
  referralId: string,
  reason?: string,
  expectedRevision = 1,
  operationId?: string,
): Promise<ReferralRecord> {
  return req<ReferralRecord>(
    "POST",
    `/v1/referrals/${encodeURIComponent(referralId)}/withdraw`,
    {
      expected_revision: expectedRevision,
      operation_id: operationId?.trim() || generateOperationId(),
      reason_code: normalizeReasonCode(reason, "withdrawn"),
    },
  );
}
