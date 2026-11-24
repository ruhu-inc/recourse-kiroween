import { ApiError, req } from "./api";
import type { StatusBadgeTone } from "./legalAgentsApi";

export { ApiError };

export const COST_LABEL_FIRM_INTERNAL = "firm_internal_cost" as const;

export const WORK_PLAN_INTERNAL_COST_NOTICE =
  "firm_internal_cost — Firm-internal cost estimate only; never a client price and grants no authority.";

export const UNTRUSTED_WEB_FINDING_WARNING =
  "Untrusted web finding — requires professional verification; never official legal authority";

export const NEGOTIATION_NO_DIRECT_CONTACT_NOTICE =
  "Legal agents never communicate directly with counterparties";

export const FILING_UNCONFIRMED_DEADLINE_BADGE = "Unconfirmed candidate deadline";

export const FILING_HUMAN_REQUIRED_NOTICE = "Always human-required — timeout never files";

// ---------------------------------------------------------------------------
// 1. Work Plans & Internal Cost Estimates
// ---------------------------------------------------------------------------

export type WorkPlanStatus = "draft" | "active" | "paused" | "completed" | "cancelled";

export type WorkPlanStepStatus =
  | "pending"
  | "held_payment"
  | "blocked_dependency"
  | "running"
  | "completed"
  | "partial"
  | "failed"
  | "invalidated"
  | "cancelled";

export interface WorkPlanStepInput {
  task_type: string;
  instruction: string;
  desired_output: string;
  source_scope?: string;
  relevant_dates?: Record<string, unknown>;
  input_scope_refs?: Record<string, unknown>;
  depends_on_step_orders?: number[];
  requires_payment_before_start?: boolean | null;
  quote_id?: string | null;
  invoice_id?: string | null;
}

export interface CreateWorkPlanRequest {
  profile_id: string;
  matter_id: string;
  title: string;
  jurisdiction: string;
  represented_party: string;
  currency?: string;
  requires_payment_before_start?: boolean;
  quote_id?: string | null;
  invoice_id?: string | null;
  quoted_step_count?: number | null;
  steps: WorkPlanStepInput[];
}

export interface StartWorkPlanStepRequest {
  idempotency_key: string;
  parent_task_id?: string | null;
  mandate_id?: string | null;
  caller_is_legal_agent?: boolean;
}

export interface WorkPlanStateActionRequest {
  reason: string;
}

export interface LegalWorkPlanStep {
  id: string;
  work_plan_id: string;
  step_order: number;
  task_type: string;
  instruction: string;
  desired_output: string;
  source_scope: string;
  relevant_dates: Record<string, unknown>;
  input_scope_refs: Record<string, unknown>;
  depends_on_step_ids: string[];
  cost_label: string;
  estimated_cost_minor: number;
  estimated_duration_seconds: number;
  requires_payment_before_start: boolean;
  quote_id: string | null;
  invoice_id: string | null;
  work_order_id: string | null;
  work_product_id: string | null;
  status: WorkPlanStepStatus;
  blocked_reason: string | null;
}

export interface LegalWorkPlan {
  id: string;
  revision: number;
  owner_principal_id: string;
  profile_id: string;
  professional_agent_id: string;
  matter_id: string;
  title: string;
  jurisdiction: string;
  represented_party: string;
  status: WorkPlanStatus;
  cost_label: string;
  currency: string;
  estimated_cost_minor: number;
  estimated_duration_seconds: number;
  is_client_price: boolean;
  grants_authority: boolean;
  readable_by_legal_agents: boolean;
  requires_payment_before_start: boolean;
  quote_id: string | null;
  invoice_id: string | null;
  quoted_step_count: number | null;
  paused_at: string | null;
  cancelled_at: string | null;
  state_reason: string | null;
  steps: LegalWorkPlanStep[];
}

export interface WorkPlanBillingStepEstimate {
  step_id: string;
  step_order: number;
  task_type: string;
  cost_label: string;
  estimated_cost_minor: number;
  estimated_duration_seconds: number;
}

export interface WorkPlanBillingEstimate {
  work_plan_id: string;
  work_plan_revision: number;
  matter_id: string;
  cost_label: string;
  is_client_price: boolean;
  creates_or_sends_quote: boolean;
  currency: string;
  estimated_cost_minor: number;
  estimated_duration_seconds: number;
  step_estimates: WorkPlanBillingStepEstimate[];
}

export interface StartWorkPlanStepResponse {
  work_plan_id: string;
  work_plan_status: WorkPlanStatus;
  step: LegalWorkPlanStep;
  work_order_id: string;
  durable_task_id: string;
}

// ---------------------------------------------------------------------------
// 2. M9 Bulk Review
// ---------------------------------------------------------------------------

export type BulkReviewStatus =
  | "draft"
  | "in_progress"
  | "awaiting_stage_approval"
  | "completed"
  | "cancelled";

export type BulkCoverageStatus = "unread" | "read" | "partial" | "failed";

export interface BulkCoverageCounts {
  unread: number;
  read: number;
  partial: number;
  failed: number;
}

export interface CreateBulkReviewRequest {
  profile_id: string;
  matter_id: string;
  title: string;
  document_ids: string[];
  total_stages?: number;
  stage_budget_minor?: number;
  is_sampled?: boolean;
  sampling_label?: string | null;
  work_order_id?: string | null;
}

export interface ApproveBulkStageRequest {
  stages_to_approve: number;
}

export interface RecordBulkCoverageRequest {
  coverage_status: BulkCoverageStatus;
  findings_summary?: Record<string, unknown> | null;
  failure_reason?: string | null;
}

export interface RecordBulkConclusionRequest {
  conclusion: string;
}

export interface BulkReviewDocumentCoverage {
  id: string;
  bulk_review_set_id: string;
  document_id: string;
  document_version_id: string;
  document_sha256: string;
  stage_number: number;
  coverage_status: BulkCoverageStatus;
  is_sampled: boolean;
  findings_summary: Record<string, unknown>;
  failure_reason: string | null;
}

export interface BulkReviewSet {
  id: string;
  revision: number;
  owner_principal_id: string;
  profile_id: string;
  matter_id: string;
  work_order_id: string | null;
  title: string;
  set_version: number;
  set_hash: string;
  screening_id: string;
  substantive_consent_id: string;
  total_documents: number;
  total_stages: number;
  approved_stages: number;
  current_stage: number;
  stage_budget_minor: number;
  estimated_cost_minor: number;
  estimated_duration_seconds: number;
  cost_label: string;
  is_sampled: boolean;
  sampling_label: string | null;
  conclusion_allowed: boolean;
  set_conclusion: string | null;
  status: BulkReviewStatus;
  max_delegation_depth: number;
  documents?: BulkReviewDocumentCoverage[];
  coverage_counts?: BulkCoverageCounts;
}

export interface RecordBulkCoverageResponse {
  bulk_review_set: BulkReviewSet;
  document_coverage: BulkReviewDocumentCoverage;
}

// ---------------------------------------------------------------------------
// 3. M9 Governed Open-Web Research
// ---------------------------------------------------------------------------

export type WebUrlSource = "search_adapter" | "firm_member";

export interface SuppliedWebUrlInput {
  url: string;
  url_source: string;
  title?: string | null;
  snippet?: string | null;
  rights_note?: string | null;
}

export interface ExecuteWebResearchRequest {
  work_order_id: string;
  query: string;
  jurisdictions?: string[] | null;
  topic?: string | null;
  private_terms?: string[];
  supplied_urls?: SuppliedWebUrlInput[];
  include_web_grounding?: boolean;
  limit?: number;
}

export interface VerifyWebFindingRequest {
  verification_notes: string;
}

export interface WebResearchFinding {
  id: string;
  revision: number;
  owner_principal_id: string;
  matter_id: string;
  work_order_id: string;
  minimized_query: string;
  redactions: string[];
  jurisdiction: string;
  title: string;
  snippet: string;
  url: string;
  url_source: string;
  source_api: string;
  retrieved_at: string;
  content_sha256: string;
  rights_note: string;
  provenance_class: string;
  is_official_authority: boolean;
  corpus_identifier: string | null;
  requires_exact_human_review: boolean;
  verified_by_professional_id: string | null;
  verified_at: string | null;
  verification_notes: string | null;
}

export interface ExecuteWebResearchResponse {
  work_order_id: string;
  minimized_query: string;
  redactions: string[];
  adapter_statuses: Record<string, string>;
  findings: WebResearchFinding[];
}

// ---------------------------------------------------------------------------
// 4. M10 Negotiations
// ---------------------------------------------------------------------------

export type NegotiationAuthorityStatus = "draft" | "active" | "revoked" | "expired";

export type NegotiationPositionStatus =
  | "draft"
  | "awaiting_approvals"
  | "approved"
  | "dispatched"
  | "rejected"
  | "withdrawn";

export type NegotiationActionMode = "human_required" | "automatic";

export type NegotiationDispatchActorType =
  | "professional_human"
  | "professional_agent"
  | "legal_agent";

export interface CreateNegotiationAuthorityRequest {
  profile_id: string;
  matter_id: string;
  engagement_reference: string;
  counterparty_name: string;
  approved_channel?: string | null;
  objectives: string[];
  limits?: Record<string, unknown>;
  allowed_concessions?: string[];
  excluded_terms?: string[];
  expires_at: string;
}

export interface ClientApproveNegotiationAuthorityRequest {
  expected_authority_hash: string;
}

export interface DraftNegotiationPositionRequest {
  position_kind: string;
  summary: string;
  terms_body?: Record<string, unknown>;
  is_binding_or_settlement?: boolean;
  action_mode?: NegotiationActionMode;
  channel?: string | null;
  work_order_id?: string | null;
  drafted_by_agent_type?: string;
}

export interface ClientApprovePositionRequest {
  expected_terms_hash: string;
}

export interface ProfessionalApprovePositionRequest {
  expected_terms_hash: string;
  approved_channel?: string | null;
}

export interface DispatchNegotiationPositionRequest {
  actor_type?: NegotiationDispatchActorType;
  channel?: string | null;
  outbox_receipt_reference?: string | null;
}

export interface NegotiationAuthority {
  id: string;
  revision: number;
  owner_principal_id: string;
  profile_id: string;
  professional_agent_id: string;
  matter_id: string;
  client_user_id: string;
  engagement_reference: string;
  counterparty_name: string;
  approved_channel: string | null;
  objectives: string[];
  limits: Record<string, unknown>;
  allowed_concessions: string[];
  excluded_terms: string[];
  expires_at: string;
  authority_hash: string;
  client_approved_hash: string | null;
  client_approved_at: string | null;
  status: NegotiationAuthorityStatus;
  revoked_at: string | null;
}

export interface NegotiationPosition {
  id: string;
  revision: number;
  negotiation_authority_id: string;
  owner_principal_id: string;
  matter_id: string;
  work_order_id: string | null;
  position_kind: string;
  summary: string;
  terms_body: Record<string, unknown>;
  terms_hash: string;
  action_mode: NegotiationActionMode;
  is_binding_or_settlement: boolean;
  client_exact_approval_hash: string | null;
  client_approved_by_user_id: string | null;
  client_approved_at: string | null;
  professional_exact_approval_id: string | null;
  professional_approved_hash: string | null;
  professional_approved_at: string | null;
  channel: string | null;
  channel_approved: boolean;
  external_contact_blocked: boolean;
  drafted_by_agent_type: string;
  dispatched_by_actor_type: string | null;
  dispatched_by_user_id: string | null;
  dispatched_at: string | null;
  outbox_receipt_reference: string | null;
  client_visible_receipt: boolean;
  status: NegotiationPositionStatus;
}

// ---------------------------------------------------------------------------
// 5. M10 Filings
// ---------------------------------------------------------------------------

export type FilingDeadlineStatus = "unconfirmed_candidate" | "confirmed";

export type FilingPackageStatus =
  | "draft"
  | "client_authorized"
  | "ready_to_submit"
  | "submitted"
  | "confirmed"
  | "failed"
  | "cancelled";

export type FilingSubmissionChannel = "verified_forum_adapter" | "manual_with_receipt";

export type FilingSubmissionStatus =
  | "draft"
  | "submitted"
  | "uncertain"
  | "confirmed"
  | "failed";

export interface CreateFilingPackageRequest {
  profile_id: string;
  matter_id: string;
  engagement_reference: string;
  forum: string;
  jurisdiction: string;
  title: string;
  forms_and_bundles?: Array<Record<string, unknown>>;
  checklist?: Array<Record<string, unknown>>;
  computed_deadline_at?: string | null;
  filing_fee_minor?: number;
  filing_fee_currency?: string;
  fee_authority_reference?: string | null;
  work_order_id?: string | null;
}

export interface ClientAuthorizeFilingRequest {
  expected_package_hash: string;
  fee_authority_reference?: string | null;
}

export interface ProfessionalApproveFilingRequest {
  expected_package_hash: string;
  confirm_forum_deadline_fees?: boolean;
  fee_authority_reference?: string | null;
}

export interface SubmitFilingRequest {
  action_identity: string;
  submission_channel: FilingSubmissionChannel;
  action_mode?: string;
  receipt_reference?: string | null;
  initial_status?: "submitted" | "uncertain" | "confirmed" | null;
  caller_is_legal_agent?: boolean;
}

export interface ReconcileFilingRequest {
  reconciled_status: "confirmed" | "failed";
  receipt_reference?: string | null;
  reconciliation_notes?: string | null;
}

export interface FilingSubmission {
  id: string;
  revision: number;
  filing_package_id: string;
  owner_principal_id: string;
  matter_id: string;
  action_mode: string;
  action_identity: string;
  package_hash: string;
  submission_channel: FilingSubmissionChannel;
  submitted_by_user_id: string;
  receipt_reference: string | null;
  status: FilingSubmissionStatus;
  submitted_at: string | null;
  reconciled_at: string | null;
  reconciliation_notes: string | null;
  replayed?: boolean;
}

export interface FilingPackage {
  id: string;
  revision: number;
  owner_principal_id: string;
  profile_id: string;
  professional_agent_id: string;
  matter_id: string;
  client_user_id: string;
  work_order_id: string | null;
  engagement_reference: string;
  forum: string;
  jurisdiction: string;
  title: string;
  forms_and_bundles: Array<Record<string, unknown>>;
  checklist: Array<Record<string, unknown>>;
  package_hash: string;
  computed_deadline_at: string | null;
  deadline_status: FilingDeadlineStatus;
  filing_fee_minor: number;
  filing_fee_currency: string;
  fee_authority_reference: string | null;
  client_authorized_hash: string | null;
  client_authorized_at: string | null;
  professional_approved_hash: string | null;
  professional_approved_by_user_id: string | null;
  professional_approved_at: string | null;
  professional_confirmed_forum_deadline_fees: boolean;
  status: FilingPackageStatus;
  submissions?: FilingSubmission[];
}

// ---------------------------------------------------------------------------
// Integer-safe formatting & domain invariant helpers
// ---------------------------------------------------------------------------

const ZERO_DECIMAL_CURRENCIES = new Set(["JPY", "KRW", "VND", "CLP", "ISK", "UGX"]);
const CURRENCY_SYMBOLS: Readonly<Record<string, string>> = {
  USD: "$",
  GBP: "£",
  EUR: "€",
  CAD: "CA$",
  AUD: "A$",
  CHF: "CHF ",
  JPY: "¥",
};

export function assertSafeNonNegInt(value: number, fieldName: string): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) {
    throw new Error(`${fieldName} must be a non-negative integer in minor units.`);
  }
  return value;
}

export function assertSafePosInt(value: number, fieldName: string): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 1) {
    throw new Error(`${fieldName} must be a positive integer.`);
  }
  return value;
}

export function formatMinorAmount(
  minor: number | null | undefined,
  currency = "USD",
): string {
  if (minor === null || minor === undefined || !Number.isSafeInteger(minor)) {
    return "—";
  }
  const code = (currency || "USD").trim().toUpperCase();
  const sign = minor < 0 ? "-" : "";
  const abs = Math.abs(minor);
  const symbol = CURRENCY_SYMBOLS[code] ?? `${code} `;
  if (ZERO_DECIMAL_CURRENCIES.has(code)) {
    return `${sign}${symbol}${abs.toLocaleString("en-US")}`;
  }
  const major = Math.trunc(abs / 100);
  const frac = abs % 100;
  return `${sign}${symbol}${major.toLocaleString("en-US")}.${String(frac).padStart(2, "0")}`;
}

export type MajorAmountParse =
  | { ok: true; minor: number | null }
  | { ok: false; error: string };

/**
 * Turn an amount typed in major units ("25", "25.50", "1,250.00") into exact
 * integer minor units (2500, 2550, 125000) using string/BigInt arithmetic, so
 * the API still receives a safe integer. Zero-decimal currencies (JPY, KRW, …)
 * take whole numbers only. A blank field parses to `minor: null`.
 */
export function parseMajorAmountToMinor(input: string, currency = "USD"): MajorAmountParse {
  const code = (currency || "USD").trim().toUpperCase();
  const trimmed = (input ?? "").trim().replace(/^[£$€¥]/, "").trim();
  if (!trimmed) return { ok: true, minor: null };
  if (trimmed.startsWith("-")) return { ok: false, error: "Enter zero or more." };
  const plain = /^\d{1,3}(,\d{3})+(\.\d*)?$/.test(trimmed) ? trimmed.replaceAll(",", "") : trimmed;
  if (!/^(\d+(\.\d*)?|\.\d+)$/.test(plain)) {
    return { ok: false, error: "Enter an amount such as 25 or 25.50." };
  }
  const [wholeRaw, fracRaw = ""] = plain.split(".");
  const zeroDecimal = ZERO_DECIMAL_CURRENCIES.has(code);
  if (zeroDecimal && /[1-9]/.test(fracRaw)) {
    return { ok: false, error: `${code} amounts are whole numbers.` };
  }
  if (!zeroDecimal && fracRaw.length > 2) {
    return { ok: false, error: "Use at most 2 decimal places." };
  }
  const whole = BigInt(wholeRaw || "0");
  const minorBig = zeroDecimal ? whole : whole * 100n + BigInt((fracRaw + "00").slice(0, 2));
  if (minorBig > BigInt(Number.MAX_SAFE_INTEGER)) {
    return { ok: false, error: "That amount is too large." };
  }
  return { ok: true, minor: Number(minorBig) };
}

export function formatFirmInternalCost(
  minor: number | null | undefined,
  currency = "USD",
  costLabel: string = COST_LABEL_FIRM_INTERNAL,
): string {
  const safeLabel = costLabel === COST_LABEL_FIRM_INTERNAL ? COST_LABEL_FIRM_INTERNAL : COST_LABEL_FIRM_INTERNAL;
  const formatted = formatMinorAmount(minor, currency);
  const code = (currency || "USD").trim().toUpperCase();
  return `${safeLabel}: ${formatted} ${code} (not a client price)`;
}

export function formatDurationSeconds(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "—";
  }
  const total = Math.round(seconds);
  if (total < 60) return `${total}s`;
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return rem === 0 ? `${mins}m` : `${mins}m ${rem}s`;
}

export function getPhaseStatusTone(status: string): StatusBadgeTone {
  switch ((status ?? "").trim().toLowerCase()) {
    case "active":
    case "completed":
    case "read":
    case "approved":
    case "dispatched":
    case "confirmed":
    case "ready_to_submit":
    case "verified":
      return "success";
    case "paused":
    case "held_payment":
    case "blocked_dependency":
    case "awaiting_stage_approval":
    case "awaiting_approvals":
    case "partial":
    case "client_authorized":
    case "submitted":
    case "uncertain":
    case "unconfirmed_candidate":
      return "warning";
    case "cancelled":
    case "failed":
    case "invalidated":
    case "revoked":
    case "expired":
    case "rejected":
    case "withdrawn":
      return "danger";
    case "running":
    case "in_progress":
    case "pending":
      return "info";
    case "draft":
    case "unread":
    default:
      return "neutral";
  }
}

export interface BulkConclusionGateInfo {
  allowed: boolean;
  counts: BulkCoverageCounts;
  badgeLabel: string;
  tone: StatusBadgeTone;
  reason: string;
}

export function computeBulkCoverageCounts(
  reviewSet: Pick<BulkReviewSet, "coverage_counts" | "documents">,
): BulkCoverageCounts {
  if (reviewSet.coverage_counts) {
    return {
      unread: reviewSet.coverage_counts.unread ?? 0,
      read: reviewSet.coverage_counts.read ?? 0,
      partial: reviewSet.coverage_counts.partial ?? 0,
      failed: reviewSet.coverage_counts.failed ?? 0,
    };
  }
  const counts: BulkCoverageCounts = { unread: 0, read: 0, partial: 0, failed: 0 };
  for (const doc of reviewSet.documents ?? []) {
    if (doc.coverage_status === "read") counts.read += 1;
    else if (doc.coverage_status === "partial") counts.partial += 1;
    else if (doc.coverage_status === "failed") counts.failed += 1;
    else counts.unread += 1;
  }
  return counts;
}

export function evaluateBulkReviewConclusionGate(
  reviewSet: Pick<
    BulkReviewSet,
    | "total_documents"
    | "is_sampled"
    | "sampling_label"
    | "conclusion_allowed"
    | "coverage_counts"
    | "documents"
  >,
): BulkConclusionGateInfo {
  const counts = computeBulkCoverageCounts(reviewSet);
  const total = reviewSet.total_documents;

  if (reviewSet.is_sampled) {
    const label = reviewSet.sampling_label ? ` (${reviewSet.sampling_label})` : "";
    return {
      allowed: false,
      counts,
      badgeLabel: "Conclusion blocked — sampled set",
      tone: "danger",
      reason: `Set-level conclusion is blocked because this review set is sampled${label}. Only an unsampled set with 100% read coverage can support a set-level conclusion.`,
    };
  }

  const allRead =
    total > 0 &&
    counts.read === total &&
    counts.unread === 0 &&
    counts.partial === 0 &&
    counts.failed === 0;

  if (!allRead || !reviewSet.conclusion_allowed) {
    return {
      allowed: false,
      counts,
      badgeLabel: "Conclusion blocked — incomplete coverage",
      tone: "warning",
      reason: `Set-level conclusion is blocked until 100% of documents are read (${counts.read}/${total} read, ${counts.partial} partial, ${counts.failed} failed, ${counts.unread} unread).`,
    };
  }

  return {
    allowed: true,
    counts,
    badgeLabel: "100% read — conclusion allowed",
    tone: "success",
    reason: `All ${total} documents in this versioned set are marked read. A set-level conclusion may now be recorded.`,
  };
}

export interface WebFindingSafetyInfo {
  warning: string;
  isVerified: boolean;
  badgeLabel: string;
  tone: StatusBadgeTone;
  detail: string;
}

export function getWebFindingSafetyInfo(
  finding: Pick<
    WebResearchFinding,
    | "provenance_class"
    | "is_official_authority"
    | "requires_exact_human_review"
    | "verified_at"
    | "verified_by_professional_id"
  >,
): WebFindingSafetyInfo {
  const isVerified = Boolean(finding.verified_at && finding.verified_by_professional_id);
  return {
    warning: UNTRUSTED_WEB_FINDING_WARNING,
    isVerified,
    badgeLabel: isVerified ? "Professionally verified (non-official web)" : "Unverified web finding",
    tone: isVerified ? "info" : "warning",
    detail: isVerified
      ? "Professional verification recorded. Provenance remains untrusted_web_finding and never official legal authority."
      : "Requires professional verification and exact human review before any client-bound reliance.",
  };
}

export interface NegotiationDualApprovalInfo {
  clientApprovedExact: boolean;
  professionalApprovedExact: boolean;
  requiresDualApproval: boolean;
  dualApprovalComplete: boolean;
  channelApproved: boolean;
  legalAgentContactBlocked: boolean;
  canDispatch: boolean;
  badgeLabel: string;
  tone: StatusBadgeTone;
  summary: string;
}

export function getNegotiationDualApprovalStatus(
  position: Pick<
    NegotiationPosition,
    | "is_binding_or_settlement"
    | "terms_hash"
    | "client_exact_approval_hash"
    | "client_approved_at"
    | "professional_approved_hash"
    | "professional_approved_at"
    | "channel"
    | "channel_approved"
    | "action_mode"
    | "external_contact_blocked"
    | "status"
  >,
): NegotiationDualApprovalInfo {
  const clientApprovedExact = Boolean(
    position.client_approved_at &&
      position.client_exact_approval_hash &&
      position.client_exact_approval_hash === position.terms_hash,
  );
  const professionalApprovedExact = Boolean(
    position.professional_approved_at &&
      position.professional_approved_hash &&
      position.professional_approved_hash === position.terms_hash,
  );
  const requiresDualApproval = Boolean(position.is_binding_or_settlement);
  const dualApprovalComplete = clientApprovedExact && professionalApprovedExact;
  const channelApproved = Boolean(position.channel && position.channel_approved);
  const legalAgentContactBlocked = position.external_contact_blocked !== false;
  const alreadyDispatched = position.status === "dispatched";

  const canDispatch =
    !alreadyDispatched &&
    channelApproved &&
    (requiresDualApproval ? dualApprovalComplete : professionalApprovedExact);

  if (alreadyDispatched) {
    return {
      clientApprovedExact,
      professionalApprovedExact,
      requiresDualApproval,
      dualApprovalComplete,
      channelApproved,
      legalAgentContactBlocked,
      canDispatch: false,
      badgeLabel: "Dispatched",
      tone: "success",
      summary: "Dispatched through an approved channel by the firm's professional representative.",
    };
  }

  if (requiresDualApproval && !dualApprovalComplete) {
    const missing: string[] = [];
    if (!clientApprovedExact) missing.push("client exact-terms approval");
    if (!professionalApprovedExact) missing.push("professional exact-terms approval");
    return {
      clientApprovedExact,
      professionalApprovedExact,
      requiresDualApproval,
      dualApprovalComplete,
      channelApproved,
      legalAgentContactBlocked,
      canDispatch: false,
      badgeLabel: "Dual approval required",
      tone: "warning",
      summary: `Binding/settlement position requires both client and professional exact-terms approval (pending: ${missing.join(", ")}).`,
    };
  }

  if (!professionalApprovedExact) {
    return {
      clientApprovedExact,
      professionalApprovedExact,
      requiresDualApproval,
      dualApprovalComplete,
      channelApproved,
      legalAgentContactBlocked,
      canDispatch: false,
      badgeLabel: "Awaiting professional approval",
      tone: "warning",
      summary: "Professional exact-terms approval is required before dispatch.",
    };
  }

  if (!channelApproved) {
    return {
      clientApprovedExact,
      professionalApprovedExact,
      requiresDualApproval,
      dualApprovalComplete,
      channelApproved,
      legalAgentContactBlocked,
      canDispatch: false,
      badgeLabel: "Channel approval required",
      tone: "warning",
      summary: "An approved outbound channel must be recorded before dispatch.",
    };
  }

  return {
    clientApprovedExact,
    professionalApprovedExact,
    requiresDualApproval,
    dualApprovalComplete,
    channelApproved,
    legalAgentContactBlocked,
    canDispatch,
    badgeLabel: requiresDualApproval ? "Dual-approved & ready" : "Approved & ready",
    tone: "success",
    summary: requiresDualApproval
      ? "Both client and professional exact-terms approvals match the current terms hash."
      : "Professional exact-terms approval and channel verified. Ready for professional dispatch.",
  };
}

export interface FilingDeadlineInfo {
  isConfirmed: boolean;
  badgeLabel: string;
  tone: StatusBadgeTone;
  explanation: string;
}

export function getFilingDeadlineInfo(
  pkg: Pick<
    FilingPackage,
    "computed_deadline_at" | "deadline_status" | "professional_confirmed_forum_deadline_fees"
  >,
): FilingDeadlineInfo {
  const confirmed =
    pkg.deadline_status === "confirmed" && Boolean(pkg.professional_confirmed_forum_deadline_fees);
  if (confirmed) {
    return {
      isConfirmed: true,
      badgeLabel: "Confirmed deadline",
      tone: "success",
      explanation:
        "Forum, deadline, and filing fees have been explicitly confirmed by a qualified professional.",
    };
  }
  return {
    isConfirmed: false,
    badgeLabel: FILING_UNCONFIRMED_DEADLINE_BADGE,
    tone: "warning",
    explanation:
      "Agent-computed candidate deadline is unconfirmed until a professional explicitly confirms the forum, deadline, and filing fees.",
  };
}

export interface FilingSubmissionGateInfo {
  clientAuthorizedExact: boolean;
  professionalApprovedExact: boolean;
  forumDeadlineFeesConfirmed: boolean;
  readyToSubmit: boolean;
  missingReasons: string[];
}

export function getFilingSubmissionGate(
  pkg: Pick<
    FilingPackage,
    | "package_hash"
    | "client_authorized_hash"
    | "professional_approved_hash"
    | "professional_confirmed_forum_deadline_fees"
    | "deadline_status"
    | "status"
  >,
): FilingSubmissionGateInfo {
  const clientAuthorizedExact = Boolean(
    pkg.client_authorized_hash && pkg.client_authorized_hash === pkg.package_hash,
  );
  const professionalApprovedExact = Boolean(
    pkg.professional_approved_hash && pkg.professional_approved_hash === pkg.package_hash,
  );
  const forumDeadlineFeesConfirmed =
    Boolean(pkg.professional_confirmed_forum_deadline_fees) && pkg.deadline_status === "confirmed";

  const missingReasons: string[] = [];
  if (!clientAuthorizedExact) missingReasons.push("exact client authorization");
  if (!professionalApprovedExact) missingReasons.push("exact professional package approval");
  if (!forumDeadlineFeesConfirmed) {
    missingReasons.push("professional confirmation of forum, deadline, and fees");
  }

  return {
    clientAuthorizedExact,
    professionalApprovedExact,
    forumDeadlineFeesConfirmed,
    readyToSubmit: missingReasons.length === 0 && pkg.status !== "cancelled",
    missingReasons,
  };
}

export function isSafeHttpUrl(raw: string | null | undefined): boolean {
  if (!raw || typeof raw !== "string") return false;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// API Client Functions — exact match to backend/app/api/legal_agents_phases.py
// ---------------------------------------------------------------------------

// 1. Work Plans (/v1/legal-work-plans*)

export async function listWorkPlans(params?: { matter_id?: string }): Promise<LegalWorkPlan[]> {
  const qs = params?.matter_id ? `?matter_id=${encodeURIComponent(params.matter_id)}` : "";
  return req<LegalWorkPlan[]>("GET", `/v1/legal-work-plans${qs}`);
}

export async function createWorkPlan(body: CreateWorkPlanRequest): Promise<LegalWorkPlan> {
  if (body.quoted_step_count !== undefined && body.quoted_step_count !== null) {
    assertSafePosInt(body.quoted_step_count, "quoted_step_count");
  }
  const payload: CreateWorkPlanRequest = {
    profile_id: body.profile_id,
    matter_id: body.matter_id,
    title: body.title,
    jurisdiction: body.jurisdiction,
    represented_party: body.represented_party,
    ...(body.currency !== undefined ? { currency: body.currency } : {}),
    ...(body.requires_payment_before_start !== undefined
      ? { requires_payment_before_start: body.requires_payment_before_start }
      : {}),
    ...(body.quote_id !== undefined ? { quote_id: body.quote_id } : {}),
    ...(body.invoice_id !== undefined ? { invoice_id: body.invoice_id } : {}),
    ...(body.quoted_step_count !== undefined ? { quoted_step_count: body.quoted_step_count } : {}),
    steps: body.steps.map((step) => ({
      task_type: step.task_type,
      instruction: step.instruction,
      desired_output: step.desired_output,
      ...(step.source_scope !== undefined ? { source_scope: step.source_scope } : {}),
      ...(step.relevant_dates !== undefined ? { relevant_dates: step.relevant_dates } : {}),
      ...(step.input_scope_refs !== undefined ? { input_scope_refs: step.input_scope_refs } : {}),
      ...(step.depends_on_step_orders !== undefined
        ? { depends_on_step_orders: step.depends_on_step_orders }
        : {}),
      ...(step.requires_payment_before_start !== undefined
        ? { requires_payment_before_start: step.requires_payment_before_start }
        : {}),
      ...(step.quote_id !== undefined ? { quote_id: step.quote_id } : {}),
      ...(step.invoice_id !== undefined ? { invoice_id: step.invoice_id } : {}),
    })),
  };
  return req<LegalWorkPlan>("POST", "/v1/legal-work-plans", payload);
}

export async function getWorkPlan(planId: string): Promise<LegalWorkPlan> {
  return req<LegalWorkPlan>("GET", `/v1/legal-work-plans/${encodeURIComponent(planId)}`);
}

export async function getWorkPlanBillingEstimate(planId: string): Promise<WorkPlanBillingEstimate> {
  return req<WorkPlanBillingEstimate>(
    "GET",
    `/v1/legal-work-plans/${encodeURIComponent(planId)}/billing-estimate`,
  );
}

export async function startWorkPlanStep(
  planId: string,
  stepId: string,
  body: StartWorkPlanStepRequest,
): Promise<StartWorkPlanStepResponse> {
  const payload: StartWorkPlanStepRequest = {
    idempotency_key: body.idempotency_key,
    ...(body.parent_task_id !== undefined ? { parent_task_id: body.parent_task_id } : {}),
    ...(body.mandate_id !== undefined ? { mandate_id: body.mandate_id } : {}),
    ...(body.caller_is_legal_agent !== undefined
      ? { caller_is_legal_agent: body.caller_is_legal_agent }
      : {}),
  };
  return req<StartWorkPlanStepResponse>(
    "POST",
    `/v1/legal-work-plans/${encodeURIComponent(planId)}/steps/${encodeURIComponent(stepId)}/start`,
    payload,
  );
}

export async function pauseWorkPlan(
  planId: string,
  reason = "requested_by_firm",
): Promise<LegalWorkPlan> {
  return req<LegalWorkPlan>(
    "POST",
    `/v1/legal-work-plans/${encodeURIComponent(planId)}/pause`,
    { reason: reason.trim() || "requested_by_firm" },
  );
}

export async function cancelWorkPlan(
  planId: string,
  reason = "requested_by_firm",
): Promise<LegalWorkPlan> {
  return req<LegalWorkPlan>(
    "POST",
    `/v1/legal-work-plans/${encodeURIComponent(planId)}/cancel`,
    { reason: reason.trim() || "requested_by_firm" },
  );
}

// 2. M9 Bulk Review (/v1/legal-bulk-reviews*)

export async function createBulkReview(body: CreateBulkReviewRequest): Promise<BulkReviewSet> {
  if (body.total_stages !== undefined) {
    assertSafePosInt(body.total_stages, "total_stages");
  }
  if (body.stage_budget_minor !== undefined) {
    assertSafeNonNegInt(body.stage_budget_minor, "stage_budget_minor");
  }
  const payload: CreateBulkReviewRequest = {
    profile_id: body.profile_id,
    matter_id: body.matter_id,
    title: body.title,
    document_ids: body.document_ids,
    ...(body.total_stages !== undefined ? { total_stages: body.total_stages } : {}),
    ...(body.stage_budget_minor !== undefined
      ? { stage_budget_minor: body.stage_budget_minor }
      : {}),
    ...(body.is_sampled !== undefined ? { is_sampled: body.is_sampled } : {}),
    ...(body.sampling_label !== undefined ? { sampling_label: body.sampling_label } : {}),
    ...(body.work_order_id !== undefined ? { work_order_id: body.work_order_id } : {}),
  };
  return req<BulkReviewSet>("POST", "/v1/legal-bulk-reviews", payload);
}

export async function getBulkReview(setId: string): Promise<BulkReviewSet> {
  return req<BulkReviewSet>("GET", `/v1/legal-bulk-reviews/${encodeURIComponent(setId)}`);
}

export async function approveBulkReviewStage(
  setId: string,
  stagesToApprove = 1,
): Promise<BulkReviewSet> {
  assertSafePosInt(stagesToApprove, "stages_to_approve");
  return req<BulkReviewSet>(
    "POST",
    `/v1/legal-bulk-reviews/${encodeURIComponent(setId)}/approve-stage`,
    { stages_to_approve: stagesToApprove },
  );
}

export async function recordBulkDocumentCoverage(
  setId: string,
  documentId: string,
  body: RecordBulkCoverageRequest,
): Promise<RecordBulkCoverageResponse> {
  const payload: RecordBulkCoverageRequest = {
    coverage_status: body.coverage_status,
    ...(body.findings_summary !== undefined ? { findings_summary: body.findings_summary } : {}),
    ...(body.failure_reason !== undefined ? { failure_reason: body.failure_reason } : {}),
  };
  return req<RecordBulkCoverageResponse>(
    "POST",
    `/v1/legal-bulk-reviews/${encodeURIComponent(setId)}/documents/${encodeURIComponent(documentId)}/coverage`,
    payload,
  );
}

export async function concludeBulkReview(
  setId: string,
  conclusion: string,
): Promise<BulkReviewSet> {
  return req<BulkReviewSet>(
    "POST",
    `/v1/legal-bulk-reviews/${encodeURIComponent(setId)}/conclude`,
    { conclusion },
  );
}

// 3. M9 Governed Open-Web Research (/v1/legal-web-research*)

export async function executeWebResearch(
  body: ExecuteWebResearchRequest,
): Promise<ExecuteWebResearchResponse> {
  if (body.limit !== undefined) {
    assertSafePosInt(body.limit, "limit");
    if (body.limit > 20) {
      throw new Error("limit must be between 1 and 20.");
    }
  }
  const payload: ExecuteWebResearchRequest = {
    work_order_id: body.work_order_id,
    query: body.query,
    ...(body.jurisdictions !== undefined ? { jurisdictions: body.jurisdictions } : {}),
    ...(body.topic !== undefined ? { topic: body.topic } : {}),
    ...(body.private_terms !== undefined ? { private_terms: body.private_terms } : {}),
    ...(body.supplied_urls !== undefined
      ? {
          supplied_urls: body.supplied_urls.map((u) => ({
            url: u.url,
            url_source: u.url_source,
            ...(u.title !== undefined ? { title: u.title } : {}),
            ...(u.snippet !== undefined ? { snippet: u.snippet } : {}),
            ...(u.rights_note !== undefined ? { rights_note: u.rights_note } : {}),
          })),
        }
      : {}),
    ...(body.include_web_grounding !== undefined
      ? { include_web_grounding: body.include_web_grounding }
      : {}),
    ...(body.limit !== undefined ? { limit: body.limit } : {}),
  };
  return req<ExecuteWebResearchResponse>("POST", "/v1/legal-web-research/execute", payload);
}

export async function listWebResearchFindings(params?: {
  work_order_id?: string;
}): Promise<WebResearchFinding[]> {
  const qs = params?.work_order_id
    ? `?work_order_id=${encodeURIComponent(params.work_order_id)}`
    : "";
  return req<WebResearchFinding[]>("GET", `/v1/legal-web-research/findings${qs}`);
}

export async function getWebResearchFinding(findingId: string): Promise<WebResearchFinding> {
  return req<WebResearchFinding>(
    "GET",
    `/v1/legal-web-research/findings/${encodeURIComponent(findingId)}`,
  );
}

export async function verifyWebResearchFinding(
  findingId: string,
  verificationNotes: string,
): Promise<WebResearchFinding> {
  return req<WebResearchFinding>(
    "POST",
    `/v1/legal-web-research/findings/${encodeURIComponent(findingId)}/verify`,
    { verification_notes: verificationNotes },
  );
}

// 4. M10 Negotiations (/v1/negotiations*)

export async function createNegotiationAuthority(
  body: CreateNegotiationAuthorityRequest,
): Promise<NegotiationAuthority> {
  const payload: CreateNegotiationAuthorityRequest = {
    profile_id: body.profile_id,
    matter_id: body.matter_id,
    engagement_reference: body.engagement_reference,
    counterparty_name: body.counterparty_name,
    ...(body.approved_channel !== undefined ? { approved_channel: body.approved_channel } : {}),
    objectives: body.objectives,
    ...(body.limits !== undefined ? { limits: body.limits } : {}),
    ...(body.allowed_concessions !== undefined
      ? { allowed_concessions: body.allowed_concessions }
      : {}),
    ...(body.excluded_terms !== undefined ? { excluded_terms: body.excluded_terms } : {}),
    expires_at: body.expires_at,
  };
  return req<NegotiationAuthority>("POST", "/v1/negotiations/authorities", payload);
}

export async function getNegotiationAuthority(authorityId: string): Promise<NegotiationAuthority> {
  return req<NegotiationAuthority>(
    "GET",
    `/v1/negotiations/authorities/${encodeURIComponent(authorityId)}`,
  );
}

export async function clientApproveNegotiationAuthority(
  authorityId: string,
  expectedAuthorityHash: string,
): Promise<NegotiationAuthority> {
  return req<NegotiationAuthority>(
    "POST",
    `/v1/negotiations/authorities/${encodeURIComponent(authorityId)}/client-approve`,
    { expected_authority_hash: expectedAuthorityHash },
  );
}

export async function revokeNegotiationAuthority(
  authorityId: string,
): Promise<NegotiationAuthority> {
  return req<NegotiationAuthority>(
    "POST",
    `/v1/negotiations/authorities/${encodeURIComponent(authorityId)}/revoke`,
  );
}

export async function draftNegotiationPosition(
  authorityId: string,
  body: DraftNegotiationPositionRequest,
): Promise<NegotiationPosition> {
  const payload: DraftNegotiationPositionRequest = {
    position_kind: body.position_kind,
    summary: body.summary,
    ...(body.terms_body !== undefined ? { terms_body: body.terms_body } : {}),
    ...(body.is_binding_or_settlement !== undefined
      ? { is_binding_or_settlement: body.is_binding_or_settlement }
      : {}),
    ...(body.action_mode !== undefined ? { action_mode: body.action_mode } : {}),
    ...(body.channel !== undefined ? { channel: body.channel } : {}),
    ...(body.work_order_id !== undefined ? { work_order_id: body.work_order_id } : {}),
    ...(body.drafted_by_agent_type !== undefined
      ? { drafted_by_agent_type: body.drafted_by_agent_type }
      : {}),
  };
  return req<NegotiationPosition>(
    "POST",
    `/v1/negotiations/authorities/${encodeURIComponent(authorityId)}/positions`,
    payload,
  );
}

export async function getNegotiationPosition(positionId: string): Promise<NegotiationPosition> {
  return req<NegotiationPosition>(
    "GET",
    `/v1/negotiations/positions/${encodeURIComponent(positionId)}`,
  );
}

export async function clientApproveNegotiationPosition(
  positionId: string,
  expectedTermsHash: string,
): Promise<NegotiationPosition> {
  return req<NegotiationPosition>(
    "POST",
    `/v1/negotiations/positions/${encodeURIComponent(positionId)}/client-approve`,
    { expected_terms_hash: expectedTermsHash },
  );
}

export async function professionalApproveNegotiationPosition(
  positionId: string,
  body: ProfessionalApprovePositionRequest,
): Promise<NegotiationPosition> {
  const payload: ProfessionalApprovePositionRequest = {
    expected_terms_hash: body.expected_terms_hash,
    ...(body.approved_channel !== undefined ? { approved_channel: body.approved_channel } : {}),
  };
  return req<NegotiationPosition>(
    "POST",
    `/v1/negotiations/positions/${encodeURIComponent(positionId)}/professional-approve`,
    payload,
  );
}

export async function dispatchNegotiationPosition(
  positionId: string,
  body: DispatchNegotiationPositionRequest = {},
): Promise<NegotiationPosition> {
  const payload: DispatchNegotiationPositionRequest = {
    ...(body.actor_type !== undefined ? { actor_type: body.actor_type } : {}),
    ...(body.channel !== undefined ? { channel: body.channel } : {}),
    ...(body.outbox_receipt_reference !== undefined
      ? { outbox_receipt_reference: body.outbox_receipt_reference }
      : {}),
  };
  return req<NegotiationPosition>(
    "POST",
    `/v1/negotiations/positions/${encodeURIComponent(positionId)}/dispatch`,
    payload,
  );
}

// 5. M10 Filings (/v1/filings*)

export async function createFilingPackage(
  body: CreateFilingPackageRequest,
): Promise<FilingPackage> {
  if (body.filing_fee_minor !== undefined) {
    assertSafeNonNegInt(body.filing_fee_minor, "filing_fee_minor");
  }
  const payload: CreateFilingPackageRequest = {
    profile_id: body.profile_id,
    matter_id: body.matter_id,
    engagement_reference: body.engagement_reference,
    forum: body.forum,
    jurisdiction: body.jurisdiction,
    title: body.title,
    ...(body.forms_and_bundles !== undefined ? { forms_and_bundles: body.forms_and_bundles } : {}),
    ...(body.checklist !== undefined ? { checklist: body.checklist } : {}),
    ...(body.computed_deadline_at !== undefined
      ? { computed_deadline_at: body.computed_deadline_at }
      : {}),
    ...(body.filing_fee_minor !== undefined ? { filing_fee_minor: body.filing_fee_minor } : {}),
    ...(body.filing_fee_currency !== undefined
      ? { filing_fee_currency: body.filing_fee_currency }
      : {}),
    ...(body.fee_authority_reference !== undefined
      ? { fee_authority_reference: body.fee_authority_reference }
      : {}),
    ...(body.work_order_id !== undefined ? { work_order_id: body.work_order_id } : {}),
  };
  return req<FilingPackage>("POST", "/v1/filings/packages", payload);
}

export async function getFilingPackage(packageId: string): Promise<FilingPackage> {
  return req<FilingPackage>("GET", `/v1/filings/packages/${encodeURIComponent(packageId)}`);
}

export async function clientAuthorizeFilingPackage(
  packageId: string,
  body: ClientAuthorizeFilingRequest,
): Promise<FilingPackage> {
  const payload: ClientAuthorizeFilingRequest = {
    expected_package_hash: body.expected_package_hash,
    ...(body.fee_authority_reference !== undefined
      ? { fee_authority_reference: body.fee_authority_reference }
      : {}),
  };
  return req<FilingPackage>(
    "POST",
    `/v1/filings/packages/${encodeURIComponent(packageId)}/client-authorize`,
    payload,
  );
}

export async function professionalApproveFilingPackage(
  packageId: string,
  body: ProfessionalApproveFilingRequest,
): Promise<FilingPackage> {
  const payload: ProfessionalApproveFilingRequest = {
    expected_package_hash: body.expected_package_hash,
    ...(body.confirm_forum_deadline_fees !== undefined
      ? { confirm_forum_deadline_fees: body.confirm_forum_deadline_fees }
      : {}),
    ...(body.fee_authority_reference !== undefined
      ? { fee_authority_reference: body.fee_authority_reference }
      : {}),
  };
  return req<FilingPackage>(
    "POST",
    `/v1/filings/packages/${encodeURIComponent(packageId)}/professional-approve`,
    payload,
  );
}

export async function submitFilingPackage(
  packageId: string,
  body: SubmitFilingRequest,
): Promise<FilingSubmission> {
  const payload: SubmitFilingRequest = {
    action_identity: body.action_identity,
    submission_channel: body.submission_channel,
    action_mode: body.action_mode ?? "human_required",
    ...(body.receipt_reference !== undefined ? { receipt_reference: body.receipt_reference } : {}),
    ...(body.initial_status !== undefined ? { initial_status: body.initial_status } : {}),
    ...(body.caller_is_legal_agent !== undefined
      ? { caller_is_legal_agent: body.caller_is_legal_agent }
      : {}),
  };
  return req<FilingSubmission>(
    "POST",
    `/v1/filings/packages/${encodeURIComponent(packageId)}/submissions`,
    payload,
  );
}

export async function reconcileFilingSubmission(
  submissionId: string,
  body: ReconcileFilingRequest,
): Promise<FilingSubmission> {
  const payload: ReconcileFilingRequest = {
    reconciled_status: body.reconciled_status,
    ...(body.receipt_reference !== undefined ? { receipt_reference: body.receipt_reference } : {}),
    ...(body.reconciliation_notes !== undefined
      ? { reconciliation_notes: body.reconciliation_notes }
      : {}),
  };
  return req<FilingSubmission>(
    "POST",
    `/v1/filings/submissions/${encodeURIComponent(submissionId)}/reconcile`,
    payload,
  );
}
