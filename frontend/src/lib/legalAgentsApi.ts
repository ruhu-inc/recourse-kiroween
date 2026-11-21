import { ApiError, req, reqRaw } from "./api";

export { ApiError };

export type CapabilityState = "draft" | "evaluated" | "enabled" | "suspended";
export type LegalAgentInstanceStatus = "active" | "paused" | "suspended";
export type WorkOrderState =
  | "proposed"
  | "submitted"
  | "refused"
  | "working"
  | "waiting_clarification"
  | "delivered"
  | "returned"
  | "cancelled"
  | "expired"
  | "failed"
  | "invalidated";
export type WorkProductStatus = "complete" | "partial" | "no_supported_result";
export type StatusBadgeTone = "success" | "warning" | "danger" | "info" | "neutral";

export interface LegalAgentEnabledScope {
  jurisdiction: string;
  source_scope: string;
  capability_version_id: string;
  enabled_by: string;
  enabled_at: string;
  evidence_refs: string[];
}

export interface LegalAgentCard {
  id: string;
  agent_id: string;
  agent_type: string;
  owner_principal_id: string;
  profile_id: string;
  professional_agent_id: string;
  task_type: string;
  display_name: string;
  client_attribution: string;
  supplier: string;
  capability_version_id: string;
  capability_version: string | null;
  capability_hash: string | null;
  capability_state: CapabilityState;
  task_type_state: CapabilityState;
  enabled_scopes: LegalAgentEnabledScope[];
  inbox_key: string;
  client_facing_channel: boolean;
  public_discoverable: boolean;
  is_credential: boolean;
  is_authority_grant: boolean;
  card_version: number;
  status: LegalAgentInstanceStatus;
  paused_at: string | null;
  suspended_at: string | null;
}

export interface ProvisionLegalAgentRequest {
  profile_id: string;
  capability_version_id?: string | null;
}

export interface WorkOrderClarification {
  id: string;
  round: number;
  direction: "question" | "answer";
  text: string;
  actor_user_id?: string | null;
  recorded_at?: string | null;
}

export interface WorkOrderRevision {
  id: string;
  revision: number;
  change_kind: string;
  authority_hash: string;
  reason: string | null;
  created_at: string;
}

export interface LegalWorkOrder {
  id: string;
  revision: number;
  owner_principal_id: string;
  instructing_agent_id: string;
  instructing_user_id: string;
  legal_agent_instance_id: string;
  legal_agent_id: string;
  task_type: string;
  task_type_version_id: string;
  capability_version_id: string;
  idempotency_key: string;
  matter_id: string;
  instruction: string;
  represented_party: string;
  jurisdiction: string;
  source_scope: string;
  relevant_dates: Record<string, unknown>;
  desired_output: string;
  input_scope_refs: Record<string, unknown>;
  resolved_manifest: Record<string, unknown>;
  policy_config_id: string;
  policy_version: number;
  policy_hash: string;
  screening_id: string;
  screening_revision: number;
  substantive_consent_id: string;
  substantive_consent_revision: number;
  authority_snapshot: Record<string, unknown>;
  authority_hash: string;
  durable_task_id: string;
  parent_task_id: string | null;
  max_delegation_depth: number;
  max_clarification_rounds: number;
  clarification_rounds_used: number;
  clarifications: WorkOrderClarification[];
  budget_max_tokens: number;
  budget_max_cost_usd_nanos: number;
  budget_reserved_tokens: number;
  budget_reserved_cost_usd_nanos: number;
  budget_used_tokens: number;
  budget_used_cost_usd_nanos: number;
  deadline_at: string | null;
  expires_at: string | null;
  state: WorkOrderState;
  state_reason: string | null;
  paused_at: string | null;
  cancelled_at: string | null;
  completed_at: string | null;
  late_results: Array<Record<string, unknown>>;
  replayed?: boolean;
  revisions?: WorkOrderRevision[];
  work_product_id?: string | null;
  latest_work_product_id?: string | null;
  work_product_ids?: string[];
}

export interface ListWorkOrdersParams {
  matter_id?: string;
}

export interface CreateWorkOrderRequest {
  profile_id: string;
  matter_id: string;
  task_type: string;
  instruction: string;
  represented_party: string;
  jurisdiction: string;
  source_scope?: string;
  relevant_dates?: Record<string, unknown>;
  desired_output: string;
  input_scope_refs?: Record<string, unknown>;
  idempotency_key: string;
  parent_task_id?: string | null;
  mandate_id?: string | null;
  target_instance_id?: string | null;
  budget_max_tokens?: number | null;
  budget_max_cost_usd_nanos?: number | null;
  max_clarification_rounds?: number | null;
  deadline_at?: string | null;
  expires_at?: string | null;
}

export interface ClarificationRequest {
  direction?: "question" | "answer";
  text: string;
}

export interface CompleteWorkOrderRequest {
  status?: WorkProductStatus;
  body: Record<string, unknown>;
  evidence?: Array<Record<string, unknown>>;
  validation_results?: Record<string, unknown>;
  limits?: string[];
  unresolved_issues?: string[];
  used_tokens?: number;
  used_cost_usd_nanos?: number;
  docx_diff_payload?: Record<string, unknown> | null;
}

export interface CompleteWorkOrderResponse {
  work_order: LegalWorkOrder;
  work_product: LegalWorkProduct;
  archived_inert: boolean;
}

export interface WorkProductRedlineChange {
  kind?: "ins" | "del" | "equal" | string;
  text?: string;
  author?: string;
  date?: string;
  comment?: string;
}

export interface LegalWorkProduct {
  id: string;
  revision: number;
  work_order_id: string;
  work_order_revision: number;
  product_version: number;
  owner_principal_id: string;
  matter_id: string;
  legal_agent_instance_id: string;
  task_type: string;
  capability_version_id: string;
  status: WorkProductStatus;
  is_private: boolean;
  ai_prepared: boolean;
  human_reviewed: boolean;
  archived_inert: boolean;
  body: Record<string, unknown>;
  evidence: Array<Record<string, unknown>>;
  validation_results: Record<string, unknown>;
  limits: string[];
  unresolved_issues: string[];
  usage: Record<string, unknown>;
  resolved_input_manifest: Record<string, unknown>;
  manifest_hash: string;
  content_hash: string;
  invalidated_at: string | null;
  invalidation_reason: string | null;
  has_docx_export: boolean;
}

export interface DocxDownloadResult {
  blob: Blob;
  filename: string;
  readingHash: string | null;
  docxSha256: string | null;
  unsupportedFeatures: string[];
  proposedOnly: boolean;
}

export interface CapabilityStatusInfo {
  code: "draft" | "evaluated" | "enabled" | "paused" | "suspended";
  badgeLabel: string;
  tone: StatusBadgeTone;
  explanation: string;
  canAcceptWorkOrders: boolean;
}

export interface WorkProductFreshnessInfo {
  isStale: boolean;
  isInert: boolean;
  canExportDocx: boolean;
  badgeLabel: string;
  tone: StatusBadgeTone;
  explanation: string;
}

export const WORK_ORDER_TERMINAL_STATES: ReadonlySet<string> = new Set([
  "refused",
  "delivered",
  "cancelled",
  "expired",
  "failed",
  "invalidated",
]);

export const TASK_TYPE_LABELS: Readonly<Record<string, string>> = Object.freeze({
  document_review: "Document review",
  legal_research: "Legal research",
  citation_check: "Citation check",
  drafting: "Drafting",
  comparison: "Comparison",
  summary: "Summary",
  bulk_review: "Bulk review",
  web_research: "Web research",
  negotiation_support: "Negotiation support",
  filing_preparation: "Filing preparation",
  contract_review: "Contract review",
  document_summary: "Document summary",
  document_comparison: "Document comparison",
  legal_drafting: "Legal drafting",
});

export function getTaskTypeLabel(taskType: string): string {
  const normalized = (taskType ?? "").trim().toLowerCase();
  if (!normalized) return "Unknown task";
  const known = TASK_TYPE_LABELS[normalized];
  if (known) return known;
  const spaced = normalized.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : "Unknown task";
}

export function getStatusBadgeTone(status: string): StatusBadgeTone {
  switch ((status ?? "").trim().toLowerCase()) {
    case "enabled":
    case "active":
    case "delivered":
    case "complete":
    case "fresh":
    case "current":
      return "success";
    case "waiting_clarification":
    case "paused":
    case "partial":
    case "proposed":
    case "submitted":
    case "returned":
      return "warning";
    case "suspended":
    case "refused":
    case "cancelled":
    case "expired":
    case "failed":
    case "invalidated":
    case "stale":
    case "no_supported_result":
    case "archived_inert":
      return "danger";
    case "working":
    case "evaluated":
      return "info";
    case "draft":
    default:
      return "neutral";
  }
}

export function formatWorkOrderStateLabel(state: string): string {
  switch ((state ?? "").trim().toLowerCase()) {
    case "proposed":
      return "Proposed";
    case "submitted":
      return "Submitted";
    case "refused":
      return "Refused";
    case "working":
      return "Working";
    case "waiting_clarification":
      return "Waiting for clarification";
    case "delivered":
      return "Delivered";
    case "returned":
      return "Returned";
    case "cancelled":
      return "Cancelled";
    case "expired":
      return "Expired";
    case "failed":
      return "Failed";
    case "invalidated":
      return "Invalidated";
    default:
      return getTaskTypeLabel(state);
  }
}

export function getCapabilityStatusInfo(
  card: Pick<LegalAgentCard, "capability_state" | "task_type_state" | "status" | "enabled_scopes">,
): CapabilityStatusInfo {
  if (
    card.status === "suspended" ||
    card.capability_state === "suspended" ||
    card.task_type_state === "suspended"
  ) {
    return {
      code: "suspended",
      badgeLabel: "Suspended",
      tone: "danger",
      explanation:
        "Suspended by platform operator. New work orders are blocked and firm resume is disabled until the suspension is lifted.",
      canAcceptWorkOrders: false,
    };
  }

  if (card.task_type_state === "draft" || card.capability_state === "draft") {
    return {
      code: "draft",
      badgeLabel: "Draft — not yet enabled",
      tone: "neutral",
      explanation:
        "This task type is still in draft and is not yet enabled for live work orders.",
      canAcceptWorkOrders: false,
    };
  }

  if (card.task_type_state === "evaluated" || card.capability_state === "evaluated") {
    return {
      code: "evaluated",
      badgeLabel: "Evaluated — not yet enabled",
      tone: "info",
      explanation:
        "Evaluated by platform review, but not yet enabled for live work orders.",
      canAcceptWorkOrders: false,
    };
  }

  if (card.status === "paused") {
    return {
      code: "paused",
      badgeLabel: "Paused by firm",
      tone: "warning",
      explanation:
        "Paused by your firm. In-flight work orders on this agent are paused and new orders are held until you resume it.",
      canAcceptWorkOrders: false,
    };
  }

  if (!card.enabled_scopes || card.enabled_scopes.length === 0) {
    return {
      code: "draft",
      badgeLabel: "Enabled — no active scopes",
      tone: "warning",
      explanation:
        "Capability is marked enabled, but no jurisdiction and source scopes are currently active.",
      canAcceptWorkOrders: false,
    };
  }

  return {
    code: "enabled",
    badgeLabel: "Enabled",
    tone: "success",
    explanation:
      "Enabled for approved scopes. Strictly firm-private with no client-facing channel.",
    canAcceptWorkOrders: true,
  };
}

const NANOS_PER_USD = 1_000_000_000;

export function formatUsdNanos(nanos: number | null | undefined): string {
  if (nanos === null || nanos === undefined || !Number.isFinite(nanos)) {
    return "—";
  }
  const sign = nanos < 0 ? "-" : "";
  const absNanos = Math.abs(nanos);
  if (absNanos === 0) return "$0.00";
  const usd = absNanos / NANOS_PER_USD;
  if (usd < 0.0001) {
    return `${sign}<$0.0001`;
  }
  if (usd < 0.01) {
    return `${sign}$${usd.toFixed(4)}`;
  }
  return `${sign}$${usd.toFixed(2)}`;
}

export function usdToNanos(usd: number): number | null {
  if (!Number.isFinite(usd) || usd <= 0) return null;
  return Math.max(1, Math.round(usd * NANOS_PER_USD));
}

export function formatTokenCount(tokens: number | null | undefined): string {
  if (tokens === null || tokens === undefined || !Number.isFinite(tokens)) {
    return "—";
  }
  const rounded = Math.max(0, Math.round(tokens));
  return `${rounded.toLocaleString("en-US")} tokens`;
}

export function formatBudgetSummary(
  usedNanos: number | null | undefined,
  reservedNanos: number | null | undefined,
  maxNanos: number | null | undefined,
): string {
  return `Used ${formatUsdNanos(usedNanos)} · Reserved ${formatUsdNanos(reservedNanos)} · Cap ${formatUsdNanos(maxNanos)}`;
}

export function getWorkProductFreshness(
  product: Pick<
    LegalWorkProduct,
    "invalidated_at" | "invalidation_reason" | "archived_inert" | "has_docx_export"
  >,
): WorkProductFreshnessInfo {
  if (product.archived_inert) {
    return {
      isStale: true,
      isInert: true,
      canExportDocx: false,
      badgeLabel: "Archived inert",
      tone: "danger",
      explanation:
        "Late result archived inertly after the work order terminated. It cannot be relied upon or exported.",
    };
  }

  if (product.invalidated_at) {
    const reason = product.invalidation_reason
      ? ` Reason: ${product.invalidation_reason.replace(/_/g, " ")}.`
      : "";
    return {
      isStale: true,
      isInert: false,
      canExportDocx: false,
      badgeLabel: "Stale / Invalidated",
      tone: "danger",
      explanation: `Underlying matter facts, readings, conflict screening, or substantive consent changed.${reason} DOCX export is blocked until work is rerun.`,
    };
  }

  return {
    isStale: false,
    isInert: false,
    canExportDocx: Boolean(product.has_docx_export),
    badgeLabel: "Fresh",
    tone: "success",
    explanation:
      "Live freshness check passed. Bound facts, readings, conflict screening, and consent remain current.",
  };
}

function sanitizeIdFragment(raw: string): string {
  const cleaned = (raw ?? "")
    .trim()
    .replace(/[^a-zA-Z0-9_-]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^-+|-+$/g, "");
  return cleaned.slice(0, 64);
}

export function sanitizeDocxFilename(
  rawFilename: string | null | undefined,
  fallbackProductId: string,
): string {
  const safeId = sanitizeIdFragment(fallbackProductId);
  const fallback = safeId ? `work-product-${safeId}.docx` : "work-product.docx";

  if (!rawFilename || typeof rawFilename !== "string") {
    return fallback;
  }

  // Drop any path segments before sanitizing the basename.
  const withoutControls = rawFilename.replace(/[\x00-\x1f\x7f]/g, "").trim();
  const baseSegment = withoutControls.split(/[\\/]/).pop() ?? "";
  let cleaned = baseSegment
    .replace(/\.\.+/g, ".")
    .replace(/[<>:"|?*;/\\]/g, "-")
    .replace(/\s+/g, "-")
    .replace(/[^a-zA-Z0-9._-]+/g, "-")
    .replace(/-+/g, "-")
    .replace(/^[.-]+|[.-]+$/g, "");

  if (!cleaned) {
    return fallback;
  }

  const lower = cleaned.toLowerCase();
  if (lower === "docx" || lower === ".docx") {
    return fallback;
  }

  if (!lower.endsWith(".docx")) {
    cleaned = `${cleaned}.docx`;
  }

  if (cleaned.length > 120) {
    const stem = cleaned.slice(0, cleaned.length - 5).slice(0, 115).replace(/[.-]+$/g, "");
    cleaned = stem ? `${stem}.docx` : fallback;
  }

  return cleaned;
}

export function parseContentDispositionFilename(
  headerValue: string | null | undefined,
  fallbackProductId: string,
): string {
  if (!headerValue || typeof headerValue !== "string") {
    return sanitizeDocxFilename(null, fallbackProductId);
  }

  // Prefer RFC 5987 filename*=UTF-8''... when present.
  const extMatch = headerValue.match(/filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)/i);
  if (extMatch && extMatch[1]) {
    const rawValue = extMatch[1].trim().replace(/^"(.*)"$/, "$1");
    try {
      return sanitizeDocxFilename(decodeURIComponent(rawValue), fallbackProductId);
    } catch {
      return sanitizeDocxFilename(rawValue, fallbackProductId);
    }
  }

  const quotedMatch = headerValue.match(/filename\s*=\s*"([^"\r\n]*)"/i);
  if (quotedMatch && quotedMatch[1]) {
    return sanitizeDocxFilename(quotedMatch[1], fallbackProductId);
  }

  const bareMatch = headerValue.match(/filename\s*=\s*([^;\r\n]+)/i);
  if (bareMatch && bareMatch[1]) {
    return sanitizeDocxFilename(bareMatch[1].trim(), fallbackProductId);
  }

  return sanitizeDocxFilename(null, fallbackProductId);
}

export function resolveWorkOrderProductId(order: LegalWorkOrder): string | null {
  if (order.work_product_id && order.work_product_id.trim()) {
    return order.work_product_id.trim();
  }
  if (order.latest_work_product_id && order.latest_work_product_id.trim()) {
    return order.latest_work_product_id.trim();
  }
  if (Array.isArray(order.work_product_ids) && order.work_product_ids.length > 0) {
    const first = order.work_product_ids[0];
    if (typeof first === "string" && first.trim()) return first.trim();
  }
  return null;
}

export async function listLegalAgents(profileId?: string): Promise<LegalAgentCard[]> {
  const query = profileId ? `?profile_id=${encodeURIComponent(profileId)}` : "";
  return req<LegalAgentCard[]>("GET", `/v1/legal-agents${query}`);
}

export async function provisionLegalAgent(
  body: ProvisionLegalAgentRequest,
): Promise<LegalAgentCard[]> {
  const payload: ProvisionLegalAgentRequest = {
    profile_id: body.profile_id,
    ...(body.capability_version_id ? { capability_version_id: body.capability_version_id } : {}),
  };
  return req<LegalAgentCard[]>("POST", "/v1/legal-agents/provision", payload);
}

export async function pauseLegalAgent(instanceId: string): Promise<LegalAgentCard> {
  return req<LegalAgentCard>(
    "POST",
    `/v1/legal-agents/${encodeURIComponent(instanceId)}/pause`,
  );
}

export async function resumeLegalAgent(instanceId: string): Promise<LegalAgentCard> {
  return req<LegalAgentCard>(
    "POST",
    `/v1/legal-agents/${encodeURIComponent(instanceId)}/resume`,
  );
}

export async function listWorkOrders(
  params?: ListWorkOrdersParams,
): Promise<LegalWorkOrder[]> {
  const search = new URLSearchParams();
  if (params?.matter_id) {
    search.set("matter_id", params.matter_id);
  }
  const qs = search.toString();
  return req<LegalWorkOrder[]>("GET", `/v1/legal-work-orders${qs ? `?${qs}` : ""}`);
}

export async function getWorkOrder(orderId: string): Promise<LegalWorkOrder> {
  return req<LegalWorkOrder>(
    "GET",
    `/v1/legal-work-orders/${encodeURIComponent(orderId)}`,
  );
}

export async function createWorkOrder(
  body: CreateWorkOrderRequest,
): Promise<LegalWorkOrder> {
  return req<LegalWorkOrder>("POST", "/v1/legal-work-orders", body);
}

export async function cancelWorkOrder(
  orderId: string,
  reason?: string,
): Promise<LegalWorkOrder> {
  const cleanReason = reason?.trim() || "cancelled_by_firm";
  return req<LegalWorkOrder>(
    "POST",
    `/v1/legal-work-orders/${encodeURIComponent(orderId)}/cancel`,
    { reason: cleanReason },
  );
}

export async function answerClarification(
  orderId: string,
  body: ClarificationRequest,
): Promise<LegalWorkOrder> {
  return req<LegalWorkOrder>(
    "POST",
    `/v1/legal-work-orders/${encodeURIComponent(orderId)}/clarifications`,
    {
      direction: body.direction ?? "answer",
      text: body.text,
    },
  );
}

export async function completeWorkOrder(
  orderId: string,
  body: CompleteWorkOrderRequest,
): Promise<CompleteWorkOrderResponse> {
  return req<CompleteWorkOrderResponse>(
    "POST",
    `/v1/legal-work-orders/${encodeURIComponent(orderId)}/complete`,
    {
      status: body.status ?? "complete",
      body: body.body,
      evidence: body.evidence ?? [],
      validation_results: body.validation_results ?? {},
      limits: body.limits ?? [],
      unresolved_issues: body.unresolved_issues ?? [],
      used_tokens: body.used_tokens ?? 0,
      used_cost_usd_nanos: body.used_cost_usd_nanos ?? 0,
      docx_diff_payload: body.docx_diff_payload ?? null,
    },
  );
}

export async function getWorkProduct(productId: string): Promise<LegalWorkProduct> {
  return req<LegalWorkProduct>(
    "GET",
    `/v1/legal-work-products/${encodeURIComponent(productId)}`,
  );
}

export async function downloadWorkProductDocx(
  productId: string,
): Promise<DocxDownloadResult> {
  const res = await reqRaw(
    "GET",
    `/v1/legal-work-products/${encodeURIComponent(productId)}/export-docx`,
  );
  const blob = await res.blob();
  const filename = parseContentDispositionFilename(
    res.headers.get("Content-Disposition"),
    productId,
  );
  const unsupportedRaw = res.headers.get("X-Unsupported-Features") ?? "";
  const unsupportedFeatures = unsupportedRaw
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  return {
    blob,
    filename,
    readingHash: res.headers.get("X-Reading-Hash"),
    docxSha256: res.headers.get("X-Docx-Sha256"),
    unsupportedFeatures,
    proposedOnly: res.headers.get("X-Work-Product-Proposed-Only") !== "false",
  };
}
