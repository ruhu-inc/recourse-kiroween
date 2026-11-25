// Authenticated client notification state hook (personal-agent Requirement 24, task 8.3).
//
// Polls GET /v1/notifications ONLY while the window is visible, stores no
// notification content in web storage/URLs/title/logs, updates read state and
// unread count strictly from authorised server responses, and drops any notice
// omitted by the server without revealing that the protected object exists.
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "./api";
import {
  applyNotificationRead,
  reconcileNotificationList,
  removeOmittedNotification,
  type SafeNotificationView,
} from "./notifications";

export interface NotificationsState {
  notifications: SafeNotificationView[];
  unreadCount: number;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  markRead: (notificationId: string) => Promise<boolean>;
}

function isWindowVisible(): boolean {
  if (typeof document === "undefined") return true;
  return document.visibilityState !== "hidden";
}

// `enabled` is false for guests: they have no notifications and the API
// would refuse the request.
export function useNotifications(pollIntervalMs = 15000, enabled = true): NotificationsState {
  const [notifications, setNotifications] = useState<SafeNotificationView[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  const fetchVersion = useRef(0);

  const refresh = useCallback(async () => {
    const version = ++fetchVersion.current;
    try {
      const response = await api.listNotifications();
      if (!mounted.current || version !== fetchVersion.current) return;
      const next = reconcileNotificationList(response);
      setNotifications(next.notifications);
      setUnreadCount(next.unreadCount);
      setError(null);
    } catch {
      if (!mounted.current || version !== fetchVersion.current) return;
      setError("Notifications could not be refreshed right now.");
    } finally {
      if (mounted.current && version === fetchVersion.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    if (!enabled) { setLoading(false); return () => { mounted.current = false; }; }
    void refresh();

    let timer: ReturnType<typeof setInterval> | null = null;
    const startPolling = () => {
      if (timer !== null || pollIntervalMs <= 0) return;
      timer = setInterval(() => {
        if (isWindowVisible()) void refresh();
      }, pollIntervalMs);
    };
    const stopPolling = () => {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    };

    if (isWindowVisible()) startPolling();

    const onVisibilityChange = () => {
      if (isWindowVisible()) {
        void refresh();
        startPolling();
      } else {
        stopPolling();
      }
    };

    if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
      document.addEventListener("visibilitychange", onVisibilityChange);
    }
    return () => {
      mounted.current = false;
      stopPolling();
      if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
        document.removeEventListener("visibilitychange", onVisibilityChange);
      }
    };
  }, [pollIntervalMs, refresh, enabled]);

  const markRead = useCallback(async (notificationId: string): Promise<boolean> => {
    try {
      const response = await api.markNotificationRead(notificationId);
      if (!mounted.current) return false;
      setNotifications((prev) => {
        const next = applyNotificationRead(prev, response);
        setUnreadCount(next.unreadCount);
        return next.notifications;
      });
      setError(null);
      return true;
    } catch (err) {
      if (!mounted.current) return false;
      if (err instanceof ApiError && err.status === 404) {
        // Authority was withdrawn or object is no longer accessible: remove
        // immediately without revealing that the protected object exists.
        setNotifications((prev) => {
          const next = removeOmittedNotification(prev, notificationId);
          setUnreadCount(next.unreadCount);
          return next.notifications;
        });
        void refresh();
        return false;
      }
      setError("Could not update notification read state.");
      return false;
    }
  }, [refresh]);

  return { notifications, unreadCount, loading, error, refresh, markRead };
}
