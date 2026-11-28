// Home: start a new chat in your own words, or pick up a recent one.
import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { router } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { useQueryClient } from "@tanstack/react-query";
import { Bell, Brain, CircleUserRound } from "lucide-react-native";
import { api } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { matterTitle, openedOn } from "@recourse/core/matters";
import { routePath } from "@recourse/core/routes";
import { Composer } from "@/components/Composer";
import { Button, ErrorText, Heading, Txt } from "@/components/ui";
import { keys, useAgentName, useMatters } from "@/lib/queries";
import { useNotifications } from "@/lib/useNotifications";
import { radius, space, TOUCH, usePalette } from "@/theme";

const STARTERS = [
  "My landlord won't return my deposit",
  "I was dismissed without notice",
  "Check a contract before I sign it",
];

export default function Home() {
  const c = usePalette();
  const client = useQueryClient();
  const agentName = useAgentName();
  const matters = useMatters();
  const notifications = useNotifications();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // One matter and one idempotency key per message, so a retry after a lost
  // response neither opens a second chat nor sends the message twice.
  const pending = useRef<{ message: string; matterId: string | null; key: string } | null>(null);

  async function start() {
    const message = draft.trim();
    if (!message || busy) return;
    setBusy(true); setError("");
    try {
      if (!pending.current || pending.current.message !== message) {
        pending.current = { message, matterId: pending.current?.matterId ?? null, key: crypto.randomUUID() };
      }
      if (!pending.current.matterId) {
        pending.current.matterId = (await api.createInquiry({ conversation_language: "en" })).id;
      }
      const matterId = pending.current.matterId;
      await api.ask(matterId, message, pending.current.key);
      pending.current = null;
      setDraft("");
      void client.invalidateQueries({ queryKey: keys.matters });
      router.push(routePath({ name: "matter", matterId }) as never);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusy(false);
    }
  }

  const unread = notifications.data?.unreadCount ?? 0;
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }} edges={["top", "left", "right"]}>
      <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: space[4], height: TOUCH + space[2] }}>
        <Txt weight="semibold" size="lg" style={{ flex: 1 }}>Recourse</Txt>
        <IconButton label={unread ? `Notifications, ${unread} unread` : "Notifications"}
          onPress={() => router.push("/notifications")} badge={unread}>
          <Bell size={22} color={c.text} />
        </IconButton>
        <IconButton label="What your agent remembers" onPress={() => router.push("/memory")}>
          <Brain size={22} color={c.text} />
        </IconButton>
        <IconButton label="Account" onPress={() => router.push("/account")}>
          <CircleUserRound size={22} color={c.text} />
        </IconButton>
      </View>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}
          keyboardShouldPersistTaps="handled">
          <Heading style={{ marginTop: space[6] }}>What's going on?</Heading>
          <Composer value={draft} onChange={setDraft} onSend={() => void start()} busy={busy}
            placeholder="Tell me what happened, in your own words…" />
          {error ? <ErrorText>{error}</ErrorText> : null}
          <Txt tone="subtle" size="sm">{agentName} can make mistakes, so check important points.</Txt>
          <View style={{ gap: space[2] }}>
            {STARTERS.map((s) => (
              <Button key={s} label={s} variant="secondary" onPress={() => setDraft(s)}
                style={{ alignSelf: "flex-start" }} />
            ))}
          </View>
          <Txt tone="muted" size="sm">
            Private. Recourse helps you understand and prepare your matter. It isn't a lawyer and doesn't give legal advice.
          </Txt>

          <Heading level={2} style={{ marginTop: space[4] }}>Chats</Heading>
          {matters.isPending ? <Txt tone="muted">Loading your chats…</Txt> : null}
          {matters.error ? (
            <View style={{ gap: space[2] }}>
              <ErrorText>{friendlyError(matters.error)}</ErrorText>
              <Button label="Try again" variant="secondary" onPress={() => void matters.refetch()} />
            </View>
          ) : null}
          {matters.data && matters.data.length === 0 ? (
            <Txt tone="muted">Your conversations will appear here.</Txt>
          ) : null}
          {matters.data?.map((m) => (
            <Pressable key={m.id} accessibilityRole="button"
              onPress={() => router.push(routePath({ name: "matter", matterId: m.id }) as never)}
              style={({ pressed }) => ({
                paddingVertical: space[3], paddingHorizontal: space[3], borderRadius: radius.md, gap: 2,
                backgroundColor: pressed ? c.surfaceHover : "transparent",
              })}>
              <Txt weight="medium" numberOfLines={1}>{matterTitle(m)}</Txt>
              <Txt tone="subtle" size="sm">{openedOn(m.created_at)}</Txt>
            </Pressable>
          ))}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function IconButton({ label, onPress, children, badge = 0 }: {
  label: string; onPress: () => void; children: React.ReactNode; badge?: number;
}) {
  const c = usePalette();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress}
      style={({ pressed }) => ({
        width: TOUCH, height: TOUCH, alignItems: "center", justifyContent: "center",
        borderRadius: radius.full, backgroundColor: pressed ? c.surfaceHover : "transparent",
      })}>
      {children}
      {badge > 0 ? (
        <View style={{
          position: "absolute", top: 8, right: 8, width: 9, height: 9, borderRadius: 5,
          backgroundColor: c.text, borderWidth: 1.5, borderColor: c.bg,
        }} />
      ) : null}
    </Pressable>
  );
}
