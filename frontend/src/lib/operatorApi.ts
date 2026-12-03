import { ApiError, req } from "./api";

export { ApiError };

/* ============================================================================
   Constants & Honest Capability / Metadata Helpers
   ============================================================================ */

export const LEGAL_AGENT_TASK_TYPES = [
  "legal_research",
  "contract_review",
  "document_summary",
  "document_comparison",
  "legal_drafting",
  "citation_check",
] as const;

export type LegalAgentTaskType = (typeof LEGAL_AGENT_TASK_TYPES)[number];

export const ADVISORY_STATES = [
  "draft",
  "approved_for_pilot",
  "active",
  "suspended",
  "retired",
] as const;

export type AdvisoryState = (typeof ADVISORY_STATES)[number];

export type CapabilityTone = "ok" | "info" | "warn" | "danger" | "neutral";

export interface CapabilityBadgeInfo {
  label: string;
  tone: CapabilityTone;
  liveVerified: boolean;
}

/**
 * Honest capability classification.
 * Never reports a `configured` or `available` capability as live when
 * `live_access === "not_verified"` or omitted.
 */
export function classifyCapabilityState(
  state: string | null | undefined,
  liveAccess?: string | null,
): CapabilityBadgeInfo {
  const norm = (state ?? "").trim().toLowerCase();
  const isNotVerified = !liveAccess || liveAccess === "not_verified";

  switch (norm) {
    case "configured":
      return {
        label: isNotVerified ? "Configured (unverified)" : "Configured",
        tone: "info",
        liveVerified: false,
      };
    case "available":
      return {
        label: isNotVerified ? "Available (unverified)" : "Available",
        tone: "info",
        liveVerified: false,
      };
    case "gated":
      return {
        label: "Gated",
        tone: "warn",
        liveVerified: false,
      };
    case "blocked":
      return {
        label: "Blocked",
        tone: "danger",
        liveVerified: false,
      };
    case "not_configured":
      return {
        label: "Not configured",
        tone: "warn",
        liveVerified: false,
      };
    case "not_built":
      return {
        label: "Not built",
        tone: "neutral",
        liveVerified: false,
      };
    case "deferred":
      return {
        label: "Deferred",
        tone: "neutral",
        liveVerified: false,
      };
    default:
      return {
        label: state || "Unknown",
        tone: "neutral",
        liveVerified: false,
      };
  }
}

export function isValidSha256Hex(value: string): boolean {
  return /^[0-9a-f]{64}$/.test(value.trim());
}

export function isValidIsoDate(value: string): boolean {
  const trimmed = value.trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return false;
  const [y, m, d] = trimmed.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return (
    dt.getUTCFullYear() === y &&
    dt.getUTCMonth() === m - 1 &&
    dt.getUTCDate() === d
  );
}

export function isValidBudgetScopeKey(value: string): boolean {
  return /^(platform|(?:user|organisation):[0-9a-f]{32})$/.test(value.trim());
}

export function isValidHistoricalProfessionalScope(value: string): boolean {
  return /^(user|organisation):[0-9a-f]{32}$/.test(value.trim());
}

/**
 * Redacts obvious raw PII tokens (emails or long phone-like sequences) from
 * arbitrary operator-rendered strings as defense-in-depth; operator views
 * already select only opaque IDs, hashes, counts, and status fields.
 */
export function redactPotentialPii(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .replace(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "[redacted-email]")
    .replace(/(?:\+?\d[\d\s().-]{7,}\d)/g, "[redacted-number]");
}

/* ============================================================================
   1. Capabilities Report Types
   ============================================================================ */

export interface ModelRoleCapability {
  state: string;
  provider?: string;
  model_id?: string;
  region?: string;
  project_configured?: boolean;
  detail?: string;
  live_access?: string;
}

export interface TaskBudgetCapability {
  state: string;
  missing_rate_roles: string[];
  counting: string;
  cost_accounting: string;
  live_access?: string;
}

export interface ModelsCapability {
  provider: string;
  primary: ModelRoleCapability;
  bulk: ModelRoleCapability;
  fallback: ModelRoleCapability;
  task_budget: TaskBudgetCapability;
  detail?: string;
}

export interface GenericCapability {
  state: string;
  detail?: string | null;
  mode?: string;
  missing?: string[];
  live_access?: string;
  [key: string]: unknown;
}

export interface DailyModelCeilingSpec {
  max_tokens: number;
  max_model_calls: number;
  max_cost_usd_nanos: number;
}

export interface OperatorCapabilitiesReport {
  environment: string;
  gcp_region: string;
  capabilities: {
    "auth.firebase": GenericCapability;
    models: ModelsCapability;
    "worker.dispatch": GenericCapability;
    "worker.oidc": GenericCapability;
    database: GenericCapability;
    "professional.substantive_responses": GenericCapability & {
      task?: string;
      allowed_reply_scopes?: string[];
      gated_reply_scopes?: string[];
      requires?: string[];
    };
    documents: GenericCapability & {
      storage?: { state: string; reason?: string | null };
      malware_scanner?: { state: string; detail?: string | null };
      ocr?: { state: string; detail?: string | null };
      docx_parser?: { state: string; parser?: string };
      pdf_parser?: { state: string; detail?: string | null };
    };
    "notifications.in_app": GenericCapability;
    "notifications.email": GenericCapability;
    consultations: GenericCapability & {
      calendar_booking?: string;
      email_notices?: string;
    };
    [key: string]: unknown;
  };
  limits: {
    step_budget_seconds: number;
    worker_request_timeout_seconds: number;
    lease_seconds: number;
    dispatch_deadline_seconds: number;
    model_daily: {
      period: string;
      platform: DailyModelCeilingSpec;
      user: DailyModelCeilingSpec;
      organisation: DailyModelCeilingSpec;
    };
    message_daily: {
      period: string;
      platform: number;
      user: number;
      organisation: number;
    };
  };
  note: string;
}

/* ============================================================================
   2. Verification & Profile Suspension Types
   ============================================================================ */

export interface DecideVerificationRequest {
  approve: boolean;
  expires_at?: string | null;
  /** Required when rejecting; kept in the verification history. */
  reason?: string | null;
}

export interface VerificationDecisionRecord {
  id: string;
  profile_id: string;
  check_type: string;
  state: string;
  reviewer: string;
  expires_at: string | null;
}

/** A pending verification in the operator queue (manual test O1). */
export interface PendingVerification {
  id: string;
  profile_id: string;
  display_name: string;
  organisation_name: string | null;
  check_type: string;
  evidence_reference: string | null;
  jurisdictions: string[];
  submitted_at: string | null;
  /** The operator's own profile or firm: listed, but another operator decides it. */
  own: boolean;
}

export interface OperatorProfileRecord {
  id: string;
  organisation_id?: string | null;
  agent_id: string;
  agent_type: string;
  jurisdictions: string[];
  practice_areas: string[];
  languages: string[];
  publication_state: string;
  verified: boolean;
  paused_at?: string | null;
  suspended_at?: string | null;
  suspension_reason?: string | null;
}

/* ============================================================================
   3. Advisory Category Types
   ============================================================================ */

export interface AdvisoryCategoryScope {
  jurisdictions: string[];
  topic_families: string[];
  issue_families?: string[];
  party_roles?: string[];
}

export interface AdvisoryCategorySummary {
  id: string;
  category_key: string;
  version: number;
  state: AdvisoryState | string;
  revision: number;
  content_hash: string;
  created_by_user_id: string;
  state_reason: string | null;
  title: string;
  scope: AdvisoryCategoryScope;
  required_facts: string[];
  required_source_classes: string[];
  source_checks: {
    currentness_required: boolean;
    applicability_required: boolean;
  };
  permitted_claim_kinds: string[];
  permitted_recommendation_types: string[];
  prohibited_outputs: string[];
  review_triggers: string[];
  evaluation_evidence: Record<string, unknown> | null;
  evaluation_evidence_hash: string | null;
  contract_family: string | null;
  supported_languages: string[];
  qualified_approvers: Array<{ user_id: string; scope: Record<string, string[]> }>;
  generator_version: string | null;
  validator_version: string | null;
  prompt_version: string | null;
  producing_pipeline_hash: string | null;
  effective_at: string | null;
  expires_at: string | null;
  activation_blockers: string[];
  activated_at: string | null;
  suspended_at: string | null;
}

export interface AdvisoryCategoryApprovalItem {
  id: string;
  kind: "pilot_entry" | "activation";
  approver_user_id: string;
  current: boolean;
  content_hash: string;
  evaluation_evidence_hash: string | null;
  verified_scope: Record<string, unknown>;
  statement: string;
  evidence_refs: string[];
  recorded_at: string;
}

export interface CategoryTransitionReceipt {
  id: string;
  category_version_id: string;
  category_key: string;
  category_version: number;
  prior_state: string;
  resulting_state: string;
  operator_user_id: string | null;
  roadmap_approval_record_ids: string[];
  qualified_approvers: Array<Record<string, unknown>>;
  category_hash: string;
  evaluation_hash: string | null;
  producing_pipeline_hash: string | null;
  reason: string | null;
  receipt_hash: string;
  created_at: string | null;
}

export interface AdvisoryCategoryDetail extends AdvisoryCategorySummary {
  approvals: AdvisoryCategoryApprovalItem[];
  transition_receipts: CategoryTransitionReceipt[];
}

export interface CreateAdvisoryCategoryRequest {
  category_key: string;
  title: string;
  scope?: Partial<AdvisoryCategoryScope>;
  contract_family?: string | null;
  supported_languages?: string[];
  required_facts?: string[];
  required_source_classes?: string[];
  source_checks?: {
    currentness_required: boolean;
    applicability_required: boolean;
  };
  permitted_claim_kinds?: string[];
  permitted_recommendation_types?: string[];
  prohibited_outputs?: string[];
  review_triggers?: string[];
}

export interface UpdateAdvisoryCategoryRequest {
  expected_revision: number;
  title?: string;
  scope?: Partial<AdvisoryCategoryScope>;
  contract_family?: string | null;
  supported_languages?: string[];
  required_facts?: string[];
  required_source_classes?: string[];
  source_checks?: {
    currentness_required: boolean;
    applicability_required: boolean;
  };
  permitted_claim_kinds?: string[];
  permitted_recommendation_types?: string[];
  prohibited_outputs?: string[];
  review_triggers?: string[];
  generator_version?: string | null;
  validator_version?: string | null;
  prompt_version?: string | null;
  producing_pipeline_hash?: string | null;
  effective_at?: string | null;
  expires_at?: string | null;
}

export interface RecordCategoryApprovalRequest {
  kind: "pilot_entry" | "activation";
  statement?: string;
  evidence_refs?: string[];
}

export interface CategoryApprovalResponse {
  id: string;
  kind: "pilot_entry" | "activation";
  content_hash: string;
  evaluation_evidence_hash: string | null;
  verified_scope: Record<string, unknown>;
  state_changed: boolean;
}

export interface TransitionAdvisoryCategoryRequest {
  target: "approved_for_pilot" | "active" | "suspended" | "retired";
  reason?: string;
  roadmap_approval_record_ids?: string[];
}

export interface AdviceAdmissionDecisionView {
  id: string;
  plan_id: string;
  run_number: number;
  kind: string;
  decision: string;
  category_key: string | null;
  category_version: number | null;
  category_hash: string | null;
  predicates: Record<string, unknown>;
  boundary: Record<string, unknown>;
  per_issue: Record<string, unknown>;
  bound_authority: Record<string, unknown>;
  effective_authority: Record<string, unknown>;
  autonomous_release_enabled: boolean;
  generator_version: string | null;
  validator_version: string | null;
  prompt_version: string | null;
  input_hash: string | null;
  output_hash: string | null;
  note: string | null;
}

/* ============================================================================
   4. Model Usage, Allocation, Repair & Dispute Types
   ============================================================================ */

export interface ModelUsageReceipt {
  id: string;
  task_id: string;
  job_id: string;
  lease_token: number;
  model: string;
  location: string;
  state: string;
  created_at: string;
  updated_at: string;
  count_source: string | null;
  counted_input_tokens: number;
  max_output_tokens: number;
  reserved_tokens: number;
  reserved_cost_usd_nanos: number;
  actual_input_tokens: number | null;
  actual_output_tokens: number | null;
  accounted_tokens: number | null;
  accounted_cost_usd_nanos: number | null;
  usage_source: string | null;
  error_code: string | null;
  input_rate_usd_nanos: number;
  output_rate_usd_nanos: number;
  rate_source: string | null;
  rate_expires_at: string | null;
  allowance_status: string;
  allowance_scope_hash: string | null;
  snapshot: string;
}

export interface ModelUsageResolutionRecord {
  id: string;
  call_id: string;
  resolved_by_user_id: string;
  created_at: string;
  outcome: "reported_usage" | "no_execution" | "retain_ceiling";
  receipt_snapshot_hash: string;
  evidence_reference: string;
  evidence_sha256: string;
  reported_input_tokens: number | null;
  reported_output_tokens: number | null;
  tokens_accounted: number;
  cost_accounted_usd_nanos: number;
}

export interface ModelUsageDetail extends ModelUsageReceipt {
  worker: {
    state: string;
    lease_token: number;
    lease_expires_at: string | null;
  } | null;
  resolution: ModelUsageResolutionRecord | null;
}

export interface ModelUsageResolutionCommand {
  expected_snapshot: string;
  outcome: "reported_usage" | "no_execution" | "retain_ceiling";
  evidence_reference: string;
  evidence_sha256: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
}

export interface ModelUsageObservation {
  id: string;
  call_id: string;
  created_at: string;
  observation_hash: string;
  input_tokens: number | null;
  output_tokens: number | null;
  usage_source: string | null;
  tokens_added: number;
  cost_added_usd_nanos: number;
}

export interface ModelAllocationReconstructionRecord {
  id: string;
  call_id: string;
  resolved_by_user_id: string;
  created_at: string;
  receipt_snapshot_hash: string;
  evidence_reference: string;
  evidence_sha256: string;
  scope_snapshot: string;
  scope_snapshot_hash: string;
  tokens_reserved: number;
  cost_reserved_usd_nanos: number;
  tokens_accounted: number;
  cost_accounted_usd_nanos: number;
}

export interface ModelAllocationInspection {
  receipt: Omit<ModelUsageReceipt, "snapshot">;
  bindings: Array<[string, string, string]>;
  worker: {
    id: string;
    kind: string;
    state: string;
    lease_token: number;
    lease_expires_at: string | null;
  };
  snapshot: string;
  reconstruction: ModelAllocationReconstructionRecord | null;
}

export interface ModelAllocationCommand {
  expected_snapshot: string;
  evidence_reference: string;
  evidence_sha256: string;
  historical_professional_scope?: string | null;
}

export interface LedgerBalance {
  tokens_reserved: number;
  cost_reserved_usd_nanos: number;
  tokens_used: number;
  cost_accounted_usd_nanos: number;
}

export interface AccountingRepairPreview {
  schema: string;
  source: {
    receipt: Omit<ModelUsageReceipt, "snapshot">;
    bindings: Array<[string, string, string]>;
    worker: {
      id: string;
      kind: string;
      state: string;
      lease_token: number;
      lease_expires_at: string | null;
    };
  };
  original_scope_hash: string;
  bindings_after: Array<[string, string, string]>;
  tasks: Array<{
    id: string;
    state: string;
    state_revision: number;
    before: LedgerBalance;
    ledger_floor: LedgerBalance;
    after: LedgerBalance;
    ledger_hash: string;
    receipt_count: number;
  }>;
  allowances: Array<{
    id: string;
    scope_key: string;
    period_start: string;
    max_tokens: number;
    max_cost_usd_nanos: number;
    before: LedgerBalance;
    ledger_floor: LedgerBalance;
    after: LedgerBalance;
    ledger_hash: string;
    receipt_count: number;
  }>;
  grants_execution: boolean;
  snapshot: string;
}

export interface AccountingRepairCommand {
  original_scopes: string[];
  client_operation_id: string;
  expected_snapshot: string;
  evidence_reference: string;
  evidence_sha256: string;
}

export interface AccountingRepairRecord {
  id: string;
  call_id: string;
  client_operation_id: string;
  actor_user_id: string;
  created_at: string;
  evidence_reference: string;
  evidence_sha256: string;
  before_snapshot: string;
  before_hash: string;
  result_snapshot: string;
  result_hash: string;
}

export interface UsageDisputeInspection {
  schema: string;
  source: {
    receipt: Omit<ModelUsageReceipt, "snapshot">;
    bindings: Array<[string, string, string]>;
    worker: {
      id: string;
      kind: string;
      state: string;
      lease_token: number;
      lease_expires_at: string | null;
    };
  };
  resolution: ModelUsageResolutionRecord;
  observations: { count: number; hash: string };
  previous: { id: string; revision: number; result_hash: string } | null;
  tasks: Array<{ id: string; state: string; balance: LedgerBalance }>;
  allowances: Array<{ id: string; balance: LedgerBalance }>;
  grants_execution: boolean;
  snapshot: string;
}

export interface UsageDisputeCommand {
  client_operation_id: string;
  expected_snapshot: string;
  evidence_reference: string;
  evidence_sha256: string;
  outcome: "reported_usage" | "retain_ceiling";
  input_tokens?: number | null;
  output_tokens?: number | null;
}

export interface UsageDisputeDecision {
  id: string;
  call_id: string;
  resolution_id: string;
  revision: number;
  client_operation_id: string;
  actor_user_id: string;
  created_at: string;
  outcome: "reported_usage" | "retain_ceiling";
  reported_input_tokens: number | null;
  reported_output_tokens: number | null;
  tokens_covered: number;
  cost_covered_usd_nanos: number;
  evidence_reference: string;
  evidence_sha256: string;
  before_snapshot: string;
  before_hash: string;
  result_snapshot: string;
  result_hash: string;
}

export interface UsageDisputeReviewResponse {
  decision: UsageDisputeDecision;
  current_state: string;
  allocation_state: string;
}

/* ============================================================================
   5. Legal Agent Capability Suspension Types
   ============================================================================ */

export interface SuspendLegalAgentCapabilityRequest {
  reason: string;
  task_type?: LegalAgentTaskType | null;
}

export interface CapabilitySuspensionSummary {
  capability_id: string;
  version_key: string;
  task_type: string | null;
  state: string;
  suspended_at: string;
  suspended_by_subject: string;
  reason: string;
  affected_instance_count: number;
  paused_work_order_count: number;
}

/* ============================================================================
   Typed Operator API Client
   ============================================================================ */

function buildCursorQuery(params?: {
  limit?: number;
  after_id?: string;
  after_revision?: number;
}): string {
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(Math.trunc(params.limit)));
  if (params?.after_id) qs.set("after_id", params.after_id);
  if (params?.after_revision !== undefined && params.after_revision > 0) {
    qs.set("after_revision", String(Math.trunc(params.after_revision)));
  }
  const str = qs.toString();
  return str ? `?${str}` : "";
}

export const operatorApi = {
  // 1. Capabilities
  getCapabilities(signal?: AbortSignal): Promise<OperatorCapabilitiesReport> {
    return req<OperatorCapabilitiesReport>(
      "GET",
      "/v1/operator/capabilities",
      undefined,
      undefined,
      signal,
    );
  },

  // 2. Verifications & Profile Suspensions
  pendingVerifications(signal?: AbortSignal): Promise<PendingVerification[]> {
    return req<PendingVerification[]>("GET", "/v1/verifications/pending", undefined, undefined, signal);
  },

  decideVerification(
    verificationId: string,
    body: DecideVerificationRequest,
  ): Promise<VerificationDecisionRecord> {
    return req<VerificationDecisionRecord>(
      "POST",
      `/v1/verifications/${encodeURIComponent(verificationId.trim())}/decide`,
      body,
    );
  },

  suspendProfile(profileId: string, reason: string): Promise<OperatorProfileRecord> {
    return req<OperatorProfileRecord>(
      "POST",
      `/v1/operator/profiles/${encodeURIComponent(profileId.trim())}/suspend`,
      { reason: reason.trim() },
    );
  },

  liftProfileSuspension(profileId: string, reason: string): Promise<OperatorProfileRecord> {
    return req<OperatorProfileRecord>(
      "POST",
      `/v1/operator/profiles/${encodeURIComponent(profileId.trim())}/lift`,
      { reason: reason.trim() },
    );
  },

  // 3. Advisory Categories
  listAdvisoryCategories(
    state?: string,
    signal?: AbortSignal,
  ): Promise<{ categories: AdvisoryCategorySummary[] }> {
    const qs = state && state !== "all" ? `?state=${encodeURIComponent(state)}` : "";
    return req<{ categories: AdvisoryCategorySummary[] }>(
      "GET",
      `/v1/operator/advisory-categories${qs}`,
      undefined,
      undefined,
      signal,
    );
  },

  getAdvisoryCategory(
    categoryId: string,
    signal?: AbortSignal,
  ): Promise<AdvisoryCategoryDetail> {
    return req<AdvisoryCategoryDetail>(
      "GET",
      `/v1/operator/advisory-categories/${encodeURIComponent(categoryId.trim())}`,
      undefined,
      undefined,
      signal,
    );
  },

  createAdvisoryCategory(
    body: CreateAdvisoryCategoryRequest,
  ): Promise<AdvisoryCategoryDetail> {
    return req<AdvisoryCategoryDetail>("POST", "/v1/operator/advisory-categories", body);
  },

  createNoticeOptionsTemplateDraft(): Promise<AdvisoryCategoryDetail> {
    return req<AdvisoryCategoryDetail>(
      "POST",
      "/v1/operator/advisory-categories/templates/services_contract_notice_options_v1",
    );
  },

  updateAdvisoryCategory(
    categoryId: string,
    body: UpdateAdvisoryCategoryRequest,
  ): Promise<AdvisoryCategoryDetail> {
    return req<AdvisoryCategoryDetail>(
      "PATCH",
      `/v1/operator/advisory-categories/${encodeURIComponent(categoryId.trim())}`,
      body,
    );
  },

  recordCategoryApproval(
    categoryId: string,
    body: RecordCategoryApprovalRequest,
  ): Promise<CategoryApprovalResponse> {
    return req<CategoryApprovalResponse>(
      "POST",
      `/v1/operator/advisory-categories/${encodeURIComponent(categoryId.trim())}/approvals`,
      body,
    );
  },

  transitionAdvisoryCategory(
    categoryId: string,
    body: TransitionAdvisoryCategoryRequest,
  ): Promise<AdvisoryCategoryDetail> {
    return req<AdvisoryCategoryDetail>(
      "POST",
      `/v1/operator/advisory-categories/${encodeURIComponent(categoryId.trim())}/transitions`,
      body,
    );
  },

  listCategoryReceipts(
    categoryId: string,
    signal?: AbortSignal,
  ): Promise<{ receipts: CategoryTransitionReceipt[] }> {
    return req<{ receipts: CategoryTransitionReceipt[] }>(
      "GET",
      `/v1/operator/advisory-categories/${encodeURIComponent(categoryId.trim())}/receipts`,
      undefined,
      undefined,
      signal,
    );
  },

  getCategoryReceipt(
    receiptId: string,
    signal?: AbortSignal,
  ): Promise<CategoryTransitionReceipt> {
    return req<CategoryTransitionReceipt>(
      "GET",
      `/v1/operator/advisory-category-receipts/${encodeURIComponent(receiptId.trim())}`,
      undefined,
      undefined,
      signal,
    );
  },

  getAdviceAdmissionDecision(
    decisionId: string,
    signal?: AbortSignal,
  ): Promise<AdviceAdmissionDecisionView> {
    return req<AdviceAdmissionDecisionView>(
      "GET",
      `/v1/operator/advice-admissions/${encodeURIComponent(decisionId.trim())}`,
      undefined,
      undefined,
      signal,
    );
  },

  // 4. Model Usage Reconciliation, Allocation, Repairs & Disputes
  listPendingModelUsage(
    params?: { limit?: number; after_id?: string },
    signal?: AbortSignal,
  ): Promise<{ receipts: ModelUsageReceipt[]; next_after_id: string | null }> {
    return req<{ receipts: ModelUsageReceipt[]; next_after_id: string | null }>(
      "GET",
      `/v1/operator/model-usage${buildCursorQuery(params)}`,
      undefined,
      undefined,
      signal,
    );
  },

  getModelUsageRecord(callId: string, signal?: AbortSignal): Promise<ModelUsageDetail> {
    return req<ModelUsageDetail>(
      "GET",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}`,
      undefined,
      undefined,
      signal,
    );
  },

  resolveModelUsage(
    callId: string,
    body: ModelUsageResolutionCommand,
  ): Promise<ModelUsageResolutionRecord> {
    return req<ModelUsageResolutionRecord>(
      "POST",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/resolve`,
      body,
    );
  },

  listModelUsageObservations(
    callId: string,
    params?: { limit?: number; after_id?: string },
    signal?: AbortSignal,
  ): Promise<{ observations: ModelUsageObservation[]; next_after_id: string | null }> {
    return req<{ observations: ModelUsageObservation[]; next_after_id: string | null }>(
      "GET",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/observations${buildCursorQuery(
        params,
      )}`,
      undefined,
      undefined,
      signal,
    );
  },

  inspectModelAllocation(
    callId: string,
    signal?: AbortSignal,
  ): Promise<ModelAllocationInspection> {
    return req<ModelAllocationInspection>(
      "GET",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/allocation`,
      undefined,
      undefined,
      signal,
    );
  },

  reconstructModelAllocation(
    callId: string,
    body: ModelAllocationCommand,
  ): Promise<ModelAllocationReconstructionRecord> {
    return req<ModelAllocationReconstructionRecord>(
      "POST",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/allocation`,
      body,
    );
  },

  previewAccountingRepair(
    callId: string,
    originalScopes: string[],
  ): Promise<AccountingRepairPreview> {
    return req<AccountingRepairPreview>(
      "POST",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/repair-preview`,
      { original_scopes: originalScopes },
    );
  },

  applyAccountingRepair(
    callId: string,
    body: AccountingRepairCommand,
  ): Promise<AccountingRepairRecord> {
    return req<AccountingRepairRecord>(
      "POST",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/repair`,
      body,
    );
  },

  listAccountingRepairs(
    callId: string,
    params?: { limit?: number; after_id?: string },
    signal?: AbortSignal,
  ): Promise<{ repairs: AccountingRepairRecord[]; next_after_id: string | null }> {
    return req<{ repairs: AccountingRepairRecord[]; next_after_id: string | null }>(
      "GET",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/repairs${buildCursorQuery(
        params,
      )}`,
      undefined,
      undefined,
      signal,
    );
  },

  inspectUsageDispute(callId: string, signal?: AbortSignal): Promise<UsageDisputeInspection> {
    return req<UsageDisputeInspection>(
      "GET",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/dispute`,
      undefined,
      undefined,
      signal,
    );
  },

  reviewUsageDispute(
    callId: string,
    body: UsageDisputeCommand,
  ): Promise<UsageDisputeReviewResponse> {
    return req<UsageDisputeReviewResponse>(
      "POST",
      `/v1/operator/model-usage/${encodeURIComponent(callId.trim())}/dispute`,
      body,
    );
  },

  listUsageDisputeHistory(
    callId: string,
    params?: { limit?: number; after_revision?: number },
    signal?: AbortSignal,
  ): Promise<{ decisions: UsageDisputeDecision[]; next_after_revision: number | null }> {
    return req<{ decisions: UsageDisputeDecision[]; next_after_revision: number | null }>(
      "GET",
      `/v1/operator/model-usage/${encodeURIComponent(
        callId.trim(),
      )}/dispute-history${buildCursorQuery(params)}`,
      undefined,
      undefined,
      signal,
    );
  },

  // 5. Legal Agent Capability Suspension
  suspendLegalAgentCapability(
    capabilityId: string,
    body: SuspendLegalAgentCapabilityRequest,
  ): Promise<CapabilitySuspensionSummary> {
    return req<CapabilitySuspensionSummary>(
      "POST",
      `/v1/operator/legal-agents/capabilities/${encodeURIComponent(capabilityId.trim())}/suspend`,
      {
        reason: body.reason.trim(),
        ...(body.task_type ? { task_type: body.task_type } : {}),
      },
    );
  },
};
