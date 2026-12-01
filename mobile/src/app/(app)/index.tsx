// Home: start a new chat in your own words. Everything else (notifications,
// memory, your chats, your account) is one tap away in the side menu, so the
// screen is the question and the message box, with the box at the bottom
// where the thumb and the keyboard are.
import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, View } from "react-native";
import { router } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { useQueryClient } from "@tanstack/react-query";
import { Briefcase, FileText, House, Menu, type LucideIcon } from "lucide-react-native";
import { api } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { routePath } from "@recourse/core/routes";
import { Composer } from "@/components/Composer";
import { IconButton } from "@/components/IconButton";
import { SideMenu } from "@/components/SideMenu";
import { ErrorText, Heading, Txt } from "@/components/ui";
import { keys, useAgentName } from "@/lib/queries";
import { useNotifications } from "@/lib/useNotifications";
import { radius, space, TOUCH, usePalette } from "@/theme";

const STARTERS: { label: string; icon: LucideIcon }[] = [
  { label: "My landlord won't return my deposit", icon: House },
  { label: "I was dismissed without notice", icon: Briefcase },
  { label: "Check a contract before I sign it", icon: FileText },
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
          {/* Starters sit just above the box as plain rows, and step aside once you type. */}
          {!draft.trim() ? (
            <View style={{ paddingHorizontal: space[2] }}>
              {STARTERS.map(({ label, icon: Icon }) => (
                <Pressable key={label} accessibilityRole="button" onPress={() => setDraft(label)}
                  style={({ pressed }) => ({
                    flexDirection: "row", alignItems: "center", gap: space[3], minHeight: TOUCH,
                    paddingHorizontal: space[2], borderRadius: radius.md,
                    backgroundColor: pressed ? c.surfaceHover : "transparent",
                  })}>
                  <Icon size={20} color={c.textMuted} />
                  <Txt tone="muted" style={{ flex: 1 }}>{label}</Txt>
                </Pressable>
              ))}
            </View>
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
