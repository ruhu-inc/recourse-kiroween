// Turns a failure into a sentence a person can act on (.kiro/drafts/multilingual,
// Requirement 4.8). Stable problem codes from the API are worded through the
// interface catalogue with their parameters; technical failures (sign-in,
// network, overload, server faults) get a plain localised explanation and next
// step. Duck-typed on `status`, `code`, and `params` so it works for ApiError
// without importing the API.
import { t, type MessageKey, type Params } from "../i18n/i18n";

const CODE_TO_KEY: Record<string, MessageKey> = {
  not_found: "errors.code.not_found",
  invalid_request: "errors.code.invalid_request",
  precondition_failed: "errors.code.stale_revision",
  revision_conflict: "errors.code.stale_revision",
  if_match_required: "errors.code.stale_revision",
  invalid_if_match: "errors.code.stale_revision",
  duplicate_conflict: "errors.code.duplicate_conflict",
  file_too_large: "errors.code.file_too_large",
  unsupported_media_type: "errors.code.unsupported_file",
  unsupported_file_type: "errors.code.unsupported_file",
  invalid_file: "errors.code.unsupported_file",
  document_storage_unavailable: "errors.code.document_storage_unavailable",
  document_storage_blocked: "errors.code.document_storage_unavailable",
  language_not_offered: "errors.code.language_not_offered",
  translation_check_failed: "errors.code.translation_check_failed",
  guest_expired: "errors.code.guest_expired",
  guest_limit_reached: "errors.code.guest_limit_reached",
  guest_not_claimable: "errors.code.guest_not_claimable",
  sign_in_required: "errors.code.sign_in_required",
  disclosure_stale: "errors.code.stale_preview",
  stale_preview: "errors.code.stale_preview",
  direct_chat_preview_invalid: "errors.code.stale_preview",
  screening_stale: "errors.code.screening_stale",
  screening_conflict: "errors.code.screening_stale",
  screening_state: "errors.code.screening_stale",
  screening_required: "errors.code.screening_stale",
  message_budget: "errors.code.limit_reached",
  budget_exceeded: "errors.code.limit_reached",
  limit_reached: "errors.code.limit_reached",
  rate_limited: "errors.code.rate_limited",
  rename_too_soon: "errors.code.rename_too_soon",
  research_unavailable: "errors.code.research_unavailable",
  update_rolled_back: "errors.code.not_saved",
  correction_rolled_back: "errors.code.not_saved",
  deletion_rolled_back: "errors.code.not_saved",
  task_state: "errors.code.task_state",
  task_limit: "errors.code.task_state",
  conversation_control: "errors.code.task_state",
};

interface ErrorShape {
  status?: unknown;
  code?: unknown;
  reason?: unknown;
  params?: unknown;
}

// Why a reply a firm tried to send was refused, keyed by the server's check.
const REPLY_CHECK_KEYS: Record<string, MessageKey> = {
  output_unconfirmed_fee: "errors.code.reply_check_fee",
  output_forbidden_promise: "errors.code.reply_check_promise",
  output_unresolved_citation: "errors.code.reply_check_citation",
  output_empty: "errors.code.reply_check_empty",
};

export function friendlyError(error: unknown): string {
  const shape = (typeof error === "object" && error !== null ? error : null) as ErrorShape | null;
  const status = typeof shape?.status === "number" ? shape.status : null;
  const code = typeof shape?.code === "string" ? shape.code : null;
  const params = shape?.params && typeof shape.params === "object"
    ? (shape.params as Params)
    : undefined;
  const raw = error instanceof Error ? error.message : String(error ?? "");
  const message = raw.replace(/^Error:\s*/, "").trim();

  if (status === 401) return t("errors.signedOut");
  if (status === 429) {
    if (code === "rename_too_soon" && message) return message;
    return t("errors.busy");
  }
  if (status !== null && status >= 500) return t("errors.server");
  // fetch() rejects with a TypeError when the network is unreachable.
  if (status === null && (error instanceof TypeError || /failed to fetch|network ?error|load failed/i.test(message))) {
    return t("errors.offline");
  }
  if (code === "language_not_chat_ready") {
    return params && "language" in params
      ? t("errors.code.language_not_chat_ready", params)
      : t("errors.code.language_not_chat_ready_generic");
  }
  if (code === "reply_checks_failed") {
    const reason = typeof shape?.reason === "string" ? shape.reason : "";
    return t(REPLY_CHECK_KEYS[reason] ?? "errors.code.reply_check_other");
  }
  if (code && code in CODE_TO_KEY) {
    return t(CODE_TO_KEY[code], params);
  }
  if (!message || /^request failed \(\d+\)$/.test(message)) {
    return t("errors.generic");
  }
  return message;
}
