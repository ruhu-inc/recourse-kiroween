// In-app notifications, shown only through the shared safe projection: a
// type and a status, never content. A notification only says something
// changed; it is never consent or approval.
import { useState } from "react";
import { FlatList, RefreshControl, View } from "react-native";
import { router } from "expo-router";
import { friendlyError } from "@recourse/core/errors";
import { formatNotificationTime, resolveNavigationTarget, type SafeNotificationView } from "@recourse/core/notifications";
import { routePath } from "@recourse/core/routes";
import { Button, Empty, ErrorText, Loading, Txt } from "@/components/ui";
import { useNotifications } from "@/lib/useNotifications";
import { space, usePalette } from "@/theme";

export default function Notifications() {
  const c = usePalette();
  const list = useNotifications();
  const [error, setError] = useState("");

  async function markRead(id: string) {
    setError("");
    try { await list.markRead(id); } catch { setError("Could not update notification read state."); }
  }

  if (list.isPending) return <Loading label="Loading notifications" />;
  const items = list.data?.notifications ?? [];
  const unread = list.data?.unreadCount ?? 0;

  return (
    <FlatList
      data={items}
      keyExtractor={(n) => n.id}
      contentContainerStyle={{ padding: space[4], gap: space[3], paddingBottom: space[12] }}
      refreshControl={<RefreshControl refreshing={list.isRefetching} onRefresh={() => void list.refetch()} />}
      ListHeaderComponent={
        <View style={{ gap: space[2], marginBottom: space[2] }}>
          <Txt tone="muted" size="sm">
            Updates on your chats, lawyers and billing. A notification only tells you something changed: it is never consent, authority, approval, delivery, engagement or a completed action.
          </Txt>
          <Txt weight="medium">{unread ? `${unread} unread` : "All caught up"}</Txt>
          {list.error ? <ErrorText>{`Notifications could not be refreshed right now. ${friendlyError(list.error)}`}</ErrorText> : null}
          {error ? <ErrorText>{error}</ErrorText> : null}
        </View>
      }
      ListEmptyComponent={
        <Empty title="No notifications right now">
          When a lawyer replies, a quote arrives or a review finishes, it will appear here.
        </Empty>
      }
      ItemSeparatorComponent={() => <View style={{ height: 1, backgroundColor: c.divider }} />}
      renderItem={({ item }) => <Row notice={item} onMarkRead={() => void markRead(item.id)} />}
    />
  );
}

function Row({ notice, onMarkRead }: { notice: SafeNotificationView; onMarkRead: () => void }) {
  const target = resolveNavigationTarget(notice);
  // Practice and billing screens are not in the app yet; those open on the web.
  const href = target.kind === "matter" ? routePath({ name: "matter", matterId: target.matterId }) : null;
  return (
    <View style={{ paddingVertical: space[3], gap: space[1.5] }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
        {notice.isUnread ? <Txt accessibilityLabel="Unread" weight="semibold">•</Txt> : null}
        <Txt weight={notice.isUnread ? "semibold" : "regular"} style={{ flex: 1 }}>{notice.typeLabel}</Txt>
        <Txt tone="subtle" size="sm">{formatNotificationTime(notice.createdAt)}</Txt>
      </View>
      <Txt tone="muted">{notice.statusText}</Txt>
      <View style={{ flexDirection: "row", gap: space[4] }}>
        {href ? <Button variant="link" label="Open" onPress={() => router.push(href as never)} /> : null}
        {notice.isUnread ? <Button variant="link" label="Mark as read" onPress={onMarkRead} /> : null}
      </View>
    </View>
  );
}
