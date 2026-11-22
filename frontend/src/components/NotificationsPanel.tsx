// Authenticated client notifications list (personal-agent Requirement 24, task 8.3).
//
// Displays ONLY notification type, safe state/action text and creation time.
// Never displays private content and never treats a notice as consent,
// authority, approval, delivery, engagement or completion.
import { Bell, Check, ChevronRight, RefreshCw } from "lucide-react";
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
}) {
  return (
    <section className="notifications-view" aria-label="Notifications">
      <header className="notifications-header">
        <div>
          <h1>Notifications</h1>
          <p className="notifications-note">
            Updates on your chats, lawyers and billing. A notification only tells
            you something changed: it is never consent, authority, approval,
            delivery, engagement or a completed action.
          </p>
        </div>
        <div className="notifications-actions">
          <span className="notifications-summary" aria-live="polite">
            {unreadCount === 0
              ? "All caught up"
              : `${unreadCount} unread`}
          </span>
          <button
            type="button"
            className="secondary"
            onClick={onRefresh}
            aria-label="Refresh notifications"
          >
            <RefreshCw size={14} aria-hidden="true" /> Refresh
          </button>
        </div>
      </header>

      {error && (
        <p className="notifications-error" role="alert">
          {error}
        </p>
      )}

      {loading && notifications.length === 0 ? (
        <Skeleton label="Loading notifications" variant="lines" count={3} />
      ) : notifications.length === 0 ? (
        <div className="notifications-empty">
          <EmptyState icon={<Bell size={22} />} title="No notifications right now">
            When a lawyer replies, a quote arrives or a review finishes, it will appear here.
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
                      <span className="notification-matter">{matterName(notice.matterId)}</span>
                    )}
                    <span className="sr-only">
                      {notice.isUnread ? "Unread" : "Read"}
                    </span>
                    <time
                      className="notification-time"
                      dateTime={notice.createdAt}
                    >
                      {formatNotificationTime(notice.createdAt)}
                    </time>
                  </div>
                  <p className="notification-status">{notice.statusText}</p>
                </div>
                <div className="notification-controls">
                  {notice.isUnread && (
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => onMarkRead(notice.id)}
                    >
                      <Check size={14} aria-hidden="true" /> Mark as read
                    </button>
                  )}
                  {canOpen && (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => onOpenNotice(notice)}
                    >
                      Open <ChevronRight size={14} aria-hidden="true" />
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
