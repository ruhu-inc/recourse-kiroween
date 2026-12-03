// Authenticated client notifications list (personal-agent Requirement 24, task 8.3).
//
// Displays ONLY notification type, safe state/action text and creation time.
// Never displays private content and never treats a notice as consent,
// authority, approval, delivery, engagement or completion.
import { Bell, Check, ChevronRight, Lock, RefreshCw } from "lucide-react";
import { useT } from "../i18n/i18n";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import {
  formatNotificationTime,
  resolveNavigationTarget,
  type SafeNotificationView,
} from "../lib/notifications";

export function NotificationsPanel({
  notifications,
  unreadCount,
  loading,
  error,
  onRefresh,
  onMarkRead,
  onOpenNotice,
  matterName,
  onSignIn,
}: {
  notifications: SafeNotificationView[];
  unreadCount: number;
  loading: boolean;
  error: string | null;
  onRefresh: () => void;
  onMarkRead: (id: string) => void;
  onOpenNotice: (notice: SafeNotificationView) => void;
  /** The person's own name for a matter, so each notice says what it is about. */
  matterName?: (matterId: string) => string | null;
  /** Given for a signed-out visitor: they have no notifications, so they are asked to sign in. */
  onSignIn?: () => void;
}) {
  const t = useT();
  if (onSignIn) {
    // Not a refresh error: a guest simply has no notifications yet (manual test G2).
    return (
      <section className="notifications-view" aria-label={t("notifications.title")}>
        <header className="notifications-header">
          <div><h1>{t("notifications.title")}</h1></div>
        </header>
        <div className="notifications-empty">
          <EmptyState icon={<Lock size={22} />} title={t("notifications.signInTitle")}>
            {t("notifications.signInBody")}
          </EmptyState>
          <button type="button" className="primary" onClick={onSignIn}>{t("common.signIn")}</button>
        </div>
      </section>
    );
  }
  return (
    <section className="notifications-view" aria-label={t("notifications.title")}>
      <header className="notifications-header">
        <div>
          <h1>{t("notifications.title")}</h1>
          <p className="notifications-note">
            {t("notifications.note")}
          </p>
        </div>
        <div className="notifications-actions">
          <span className="notifications-summary" aria-live="polite">
            {unreadCount === 0
              ? t("notifications.allCaughtUp")
              : t("notifications.unreadCount", { count: unreadCount })}
          </span>
          <button
            type="button"
            className="secondary"
            onClick={onRefresh}
            aria-label={t("notifications.refreshAria")}
          >
            <RefreshCw size={14} aria-hidden="true" /> {t("notifications.refresh")}
          </button>
        </div>
      </header>

      {error && (
        <p className="notifications-error" role="alert">
          {error}
        </p>
      )}

      {loading && notifications.length === 0 ? (
        <Skeleton label={t("notifications.loading")} variant="lines" count={3} />
      ) : notifications.length === 0 ? (
        <div className="notifications-empty">
          <EmptyState icon={<Bell size={22} />} title={t("notifications.emptyTitle")}>
            {t("notifications.emptyBody")}
          </EmptyState>
        </div>
      ) : (
        <ul className="notifications-list">
          {notifications.map((notice) => {
            const target = resolveNavigationTarget(notice);
            const canOpen = target.kind !== "none";
            return (
              <li
                key={notice.id}
                className={
                  notice.isUnread
                    ? "notification-row notification-unread"
                    : "notification-row notification-read"
                }
              >
                <div className="notification-main">
                  <div className="notification-meta">
                    <span className="notification-type">{notice.typeLabel}</span>
                    {notice.matterId && matterName?.(notice.matterId) && (
                      <span className="notification-matter" dir="auto">{matterName(notice.matterId)}</span>
                    )}
                    <span className="sr-only">
                      {notice.isUnread ? t("notifications.unread") : t("notifications.read")}
                    </span>
                    <time
                      className="notification-time"
                      dateTime={notice.createdAt}
                    >
                      {formatNotificationTime(notice.createdAt)}
                    </time>
                  </div>
                  <p className="notification-status" dir="auto">{notice.statusText}</p>
                </div>
                <div className="notification-controls">
                  {notice.isUnread && (
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => onMarkRead(notice.id)}
                    >
                      <Check size={14} aria-hidden="true" /> {t("notifications.markAsRead")}
                    </button>
                  )}
                  {canOpen && (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => onOpenNotice(notice)}
                    >
                      {t("notifications.open")} <ChevronRight size={14} aria-hidden="true" className="flip-rtl" />
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
