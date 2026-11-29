// Home: start a new chat in your own words. Everything else (notifications,
// memory, your chats, your account) is one tap away in the side menu, so the
// screen is the question and the message box, with the box at the bottom
// where the thumb and the keyboard are.
import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { router } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { useQueryClient } from "@tanstack/react-query";
import { Menu } from "lucide-react-native";
import { api } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { routePath } from "@recourse/core/routes";
import { Composer } from "@/components/Composer";
import { SideMenu } from "@/components/SideMenu";
import { Button, ErrorText, Heading, Txt } from "@/components/ui";
import { keys, useAgentName } from "@/lib/queries";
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
  const notifications = useNotifications();
  const [menuOpen, setMenuOpen] = useState(false);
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
    <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }}>
      <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: space[2], height: TOUCH + space[2] }}>
        <IconButton label={unread ? `Menu, ${unread} unread notifications` : "Menu"}
          onPress={() => setMenuOpen(true)} badge={unread}>
          <Menu size={22} color={c.text} />
        </IconButton>
        <Txt weight="semibold" size="lg" style={{ flex: 1, textAlign: "center" }}>Recourse</Txt>
        <View style={{ width: TOUCH }} />
      </View>

      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <View style={{ flex: 1, paddingHorizontal: space[4], paddingTop: space[6] }}>
          <Heading>What's going on?</Heading>
        </View>

        <View style={{ gap: space[3], paddingBottom: space[2] }}>
          {/* Starters sit just above the box and step aside once you type. */}
          {!draft.trim() ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} keyboardShouldPersistTaps="handled"
              contentContainerStyle={{ paddingHorizontal: space[4], gap: space[2] }}>
              {STARTERS.map((s) => (
                <Button key={s} label={s} variant="secondary" onPress={() => setDraft(s)} />
              ))}
            </ScrollView>
          ) : null}
          <View style={{ paddingHorizontal: space[4], gap: space[2] }}>
            {error ? <ErrorText>{error}</ErrorText> : null}
            <Composer value={draft} onChange={setDraft} onSend={() => void start()} busy={busy}
              placeholder="Tell me what happened, in your own words…" />
            <View style={{ gap: space[1] }}>
              <Txt tone="subtle" size="sm" style={{ textAlign: "center" }}>
                {agentName} can make mistakes, so check important points.
              </Txt>
              <Txt tone="subtle" size="sm" style={{ textAlign: "center" }}>
                Private. Recourse helps you understand and prepare your matter. It isn't a lawyer and doesn't give legal advice.
              </Txt>
            </View>
          </View>
        </View>
      </KeyboardAvoidingView>

      <SideMenu open={menuOpen} onClose={() => setMenuOpen(false)} unread={unread} />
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
