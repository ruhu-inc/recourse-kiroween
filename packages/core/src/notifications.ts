// Safe projection, deduplication and opaque navigation for client in-app
// notifications (personal-agent Requirement 24, task 8.3).
//
// Rules:
// - Renders ONLY the notification type, safe state/action text resolved from
//   closed vocabularies, and creation time.
// - Never renders or forwards party names, client names, matter narratives,
//   fact values, document names, quotes, drafts or package content.
// - Collapses duplicate rows sharing one stable deduplication_key.
// - Orders newest first.
// - Resolves navigation strictly through opaque identifiers in authenticated
//   application state (never URLs, query strings, browser titles or logs).
// - Treats a notice strictly as a state or action update, never as consent,
//   authority, approval, delivery, engagement or completion.
import type { InAppNotification, NotificationListResponse, NotificationReadResponse } from "./api";

export const SAFE_NOTIFICATION_TYPES: Readonly<Record<string, string>> = Object.freeze({
  screening_requested: "Conflict screening",
  screening_updated: "Conflict screening update",
  exact_consent_requested: "Disclosure consent",
  request_held: "Held request",
  review_needed: "Human review",
  consultation_update: "Consultation update",
  referral_update: "Referral update",
  billing_update: "Billing update",
  verification_decided: "Practice verification",
});

export const SAFE_NOTIFICATION_STATUS: Readonly<Record<string, string>> = Object.freeze({
  action_required: "Action required",
  screening_requested: "Conflict screening requested",
  screening_in_review: "Conflict screening in review",
  screening_cleared: "Conflict screening cleared",
  screening_conflict: "Conflict screening update: unavailable",
  screening_unavailable: "Conflict screening update: unavailable",
  screening_needs_information: "Conflict screening needs more information",
  screening_withdrawn: "Conflict screening withdrawn",
  screening_expired: "Conflict screening expired",
  screening_decided: "Conflict screening decided",
  consent_required: "Exact disclosure consent required",
  consent_needed: "Exact disclosure consent required",
  request_held: "Request held pending screening or consent",
  held_request_waiting: "Request held pending screening or consent",
  held_request_released: "Held request released",
  held_request_expired: "Held request expired",
  review_pending: "Draft awaiting human review",
  review_approved: "Draft review completed",
  review_rejected: "Draft review rejected",
  consultation_updated: "Consultation state updated",
  consultation_delivered: "Consultation request delivered",
  consultation_decided: "Consultation decision recorded",
  referral_pending_client: "Referral awaiting client approval",
  referral_awaiting_lawyer: "Referral awaiting lawyer response",
  referral_accepted: "Referral accepted",
  referral_declined: "Referral declined",
  referral_withdrawn: "Referral withdrawn",
  quote_sent: "Quote sent for review",
  quote_accepted: "Quote accepted",
  quote_declined: "Quote declined",
  invoice_issued: "Invoice issued",
  invoice_paid: "Invoice paid",
  invoice_disputed: "Invoice disputed",
  task_waiting: "Task waiting for your decision",
  task_updated: "Task state updated",
  verification_approved: "Your practice is verified",
  verification_rejected: "Verification not approved: send new evidence",
});

export interface SafeNotificationView {
  readonly id: string;
  readonly type: string;
  readonly typeLabel: string;
  readonly statusCode: string;
  readonly statusText: string;
  readonly createdAt: string;
  readonly readAt: string | null;
  readonly isUnread: boolean;
  readonly deduplicationKey: string;
  readonly objectType: string;
  readonly objectId: string;
  readonly matterId: string | null;
  readonly taskId: string | null;
}

export type NotificationNavigationTarget =
  | {
      readonly kind: "matter";
      readonly matterId: string;
      readonly taskId: string | null;
      readonly tab?: "billing";
    }
  | { readonly kind: "practice"; readonly tab: "inbox" | "referrals" | "billing" | "agent" }
  | { readonly kind: "none" };

function compareNewestFirst(a: InAppNotification, b: InAppNotification): number {
  const ta = Date.parse(a.created_at);
  const tb = Date.parse(b.created_at);
  if (!Number.isNaN(ta) && !Number.isNaN(tb) && ta !== tb) {
    return tb - ta;
  }
  if (a.created_at !== b.created_at) {
    return a.created_at < b.created_at ? 1 : -1;
  }
  return a.id < b.id ? 1 : a.id > b.id ? -1 : 0;
}

export function safeTypeLabel(type: string): string {
  return Object.prototype.hasOwnProperty.call(SAFE_NOTIFICATION_TYPES, type)
    ? SAFE_NOTIFICATION_TYPES[type]
    : "Notice";
}

export function safeStatusText(statusCode: string): string {
  return Object.prototype.hasOwnProperty.call(SAFE_NOTIFICATION_STATUS, statusCode)
    ? SAFE_NOTIFICATION_STATUS[statusCode]
    : "State update available";
}

export function projectNotification(item: InAppNotification): SafeNotificationView {
  return {
    id: item.id,
    type: item.type,
    typeLabel: safeTypeLabel(item.type),
    statusCode: item.status_code,
    statusText: safeStatusText(item.status_code),
    createdAt: item.created_at,
    readAt: item.read_at ?? null,
    isUnread: item.read_at === null || item.read_at === undefined,
    deduplicationKey: item.deduplication_key,
    objectType: item.object_type,
    objectId: item.object_id,
    matterId: item.matter_id ?? null,
    taskId: item.task_id ?? null,
  };
}

/**
 * Sort newest-first, collapse duplicates sharing one stable deduplication_key,
 * and project strictly to safe display fields.
 */
export function projectNotifications(items: readonly InAppNotification[]): SafeNotificationView[] {
  const sorted = [...items].sort(compareNewestFirst);
  const seen = new Set<string>();
  const out: SafeNotificationView[] = [];
  for (const raw of sorted) {
    const key = raw.deduplication_key || raw.id;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(projectNotification(raw));
  }
  return out;
}

export function reconcileNotificationList(response: NotificationListResponse): {
  notifications: SafeNotificationView[];
  unreadCount: number;
} {
  const notifications = projectNotifications(response.notifications);
  const derivedUnread = notifications.filter((n) => n.isUnread).length;
  const serverUnread =
    typeof response.unread_count === "number" && response.unread_count >= 0
      ? Math.min(response.unread_count, derivedUnread)
      : derivedUnread;
  return {
    notifications,
    unreadCount: response.notifications.length === 0 ? 0 : Math.max(serverUnread, derivedUnread),
  };
}

export function applyNotificationRead(
  current: readonly SafeNotificationView[],
  response: NotificationReadResponse,
): {
  notifications: SafeNotificationView[];
  unreadCount: number;
} {
  const updated = projectNotification(response.notification);
  const next = current.map((n) => (n.id === updated.id ? updated : n));
  return {
    notifications: next,
    unreadCount:
      typeof response.unread_count === "number" && response.unread_count >= 0
        ? response.unread_count
        : next.filter((n) => n.isUnread).length,
  };
}

export function removeOmittedNotification(
  current: readonly SafeNotificationView[],
  notificationId: string,
): {
  notifications: SafeNotificationView[];
  unreadCount: number;
} {
  const next = current.filter((n) => n.id !== notificationId);
  return {
    notifications: next,
    unreadCount: next.filter((n) => n.isUnread).length,
  };
}

export function resolveNavigationTarget(
  notice: Pick<SafeNotificationView, "objectType" | "objectId" | "matterId" | "taskId">,
): NotificationNavigationTarget {
  const isBillingObject =
    notice.objectType === "billing" ||
    notice.objectType === "quote" ||
    notice.objectType === "invoice";

  if (notice.matterId) {
    if (isBillingObject) {
      return { kind: "matter", matterId: notice.matterId, taskId: notice.taskId, tab: "billing" };
    }
    return { kind: "matter", matterId: notice.matterId, taskId: notice.taskId };
  }
  if (notice.objectType === "matter" && notice.objectId) {
    return { kind: "matter", matterId: notice.objectId, taskId: notice.taskId };
  }
  if (
    notice.objectType === "review" ||
    notice.objectType === "screening" ||
    notice.objectType === "consultation"
  ) {
    return { kind: "practice", tab: "inbox" };
  }
  if (notice.objectType === "referral") {
    return { kind: "practice", tab: "referrals" };
  }
  if (isBillingObject) {
    return { kind: "practice", tab: "billing" };
  }
  // A verification decision opens the practice's Agents page, where Publish is.
  if (notice.objectType === "verification") {
    return { kind: "practice", tab: "agent" };
  }
  return { kind: "none" };
}

export function formatNotificationTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
