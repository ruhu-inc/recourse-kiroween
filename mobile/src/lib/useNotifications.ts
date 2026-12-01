// In-app notifications, refreshed every 15 seconds while the app is in the
// foreground (the web app pauses while its tab is hidden; TanStack Query's
// focus manager does the same here through AppState). Only the safe projection
// from the shared core is ever shown.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@recourse/core/api";
import {
  applyNotificationRead, reconcileNotificationList, removeOmittedNotification,
  type SafeNotificationView,
} from "@recourse/core/notifications";
import { keys } from "./queries";

type List = { notifications: SafeNotificationView[]; unreadCount: number };

export function useNotifications() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: keys.notifications,
    queryFn: async (): Promise<List> => reconcileNotificationList(await api.listNotifications()),
    refetchInterval: 15_000,
    refetchIntervalInBackground: false,
  });

  async function markRead(id: string) {
    try {
      const response = await api.markNotificationRead(id);
      client.setQueryData<List>(keys.notifications, (current) =>
        current ? applyNotificationRead(current.notifications, response) : current);
    } catch (e) {
      // Gone on the server (withdrawn or no longer visible to this account).
      if ((e as { status?: unknown }).status === 404) {
        client.setQueryData<List>(keys.notifications, (current) =>
          current ? removeOmittedNotification(current.notifications, id) : current);
        void query.refetch();
        return;
      }
      throw e;
    }
  }

  return { ...query, markRead };
}
