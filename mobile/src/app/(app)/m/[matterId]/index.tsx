// One chat (matter): the conversation, the details to confirm, where it is
// happening, and the message box. Replies are awaited by polling the saved
// request, exactly as on the web (no push yet; that is Phase 4).
import { useMemo, useRef, useState, type ComponentRef } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { SafeAreaView } from "react-native-safe-area-context";
import { useQueryClient } from "@tanstack/react-query";
import { Menu, SquarePen } from "lucide-react-native";
import { api, type FactView } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { factLabel } from "@recourse/core/factLabels";
import { matterTitle } from "@recourse/core/matters";
import { collapseRequestTurns, turnContent } from "@recourse/core/timeline";
import { Composer } from "@/components/Composer";
import { FactCheckCard } from "@/components/FactCheckCard";
import { IconButton } from "@/components/IconButton";
import { SideMenu } from "@/components/SideMenu";
import { Timeline } from "@/components/Timeline";
import { Button, Card, ErrorText, Loading, Txt } from "@/components/ui";
import { keys, useAgentName, useCoverage, useMatters, useSummary, useTimeline } from "@/lib/queries";
import { useConversationWork } from "@/lib/useConversationWork";
import { useNotifications } from "@/lib/useNotifications";
import { space, usePalette } from "@/theme";

export default function Conversation() {
  const { matterId } = useLocalSearchParams<{ matterId: string }>();
  const id = String(matterId);
  const c = usePalette();
  const client = useQueryClient();
  const agentName = useAgentName();
  const summary = useSummary(id);
  const timeline = useTimeline(id);
  const coverage = useCoverage();
  const matters = useMatters();
  const notifications = useNotifications();
  const [menuOpen, setMenuOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  // The footer floats over the conversation; the list leaves room for it.
  const [footerHeight, setFooterHeight] = useState(0);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);

  async function refreshMatter(matter: string) {
    await Promise.all([
      client.invalidateQueries({ queryKey: keys.summary(matter) }),
      client.invalidateQueries({ queryKey: keys.timeline(matter) }),
      client.invalidateQueries({ queryKey: keys.matters }),
    ]);
  }
  const work = useConversationWork(id, refreshMatter);

  const items = useMemo(
    () => collapseRequestTurns(timeline.data ?? []).map((t) => ({ ...turnContent(t), at: t.created_at ?? null })),
    [timeline.data]);

  async function send() {
    const message = draft.trim();
    if (!message || sending) return;
    setSending(true); setError(""); setNotice("");
    try {
      await work.submit(message);
      setDraft("");
      await refreshMatter(id);
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setSending(false);
    }
  }

  async function confirmFact(f: FactView) {
    try {
      await api.confirmFact(f.id);
      setNotice(`${factLabel(f.key)} confirmed.`);
      await refreshMatter(id);
    } catch (e) {
      setError(friendlyError(e));
      throw e;
    }
  }

  async function rejectFact(f: FactView) {
    try {
      await api.rejectFact(f.id);
      setNotice(`Suggestion removed: ${factLabel(f.key).toLowerCase()}. It will not be used or shared.`);
      await refreshMatter(id);
    } catch (e) {
      setError(friendlyError(e));
      throw e;
    }
  }

  async function control(action: "pause" | "resume" | "cancel") {
    try { await work.control(action); } catch (e) { setError(friendlyError(e)); }
  }

  if (summary.isPending || timeline.isPending) return <Loading label="Loading conversation…" />;
  if (summary.error || timeline.error) {
    return (
      <View style={{ flex: 1, padding: space[6], gap: space[3], justifyContent: "center" }}>
        <ErrorText>{friendlyError(summary.error ?? timeline.error)}</ErrorText>
        <Button label="Try again" variant="secondary" onPress={() => { void summary.refetch(); void timeline.refetch(); }} />
      </View>
    );
  }

  const inquiry = summary.data.inquiry;
  const openQuestions = summary.data.open_questions;
  const needsPlace = !inquiry.jurisdiction && !openQuestions.some((f) => f.key === "jurisdiction");
  const pending = work.pending;
  const busy = sending || (!!pending && pending.state !== "paused");
  const covered = coverage.data?.jurisdictions ?? [];
  const unread = notifications.data?.unreadCount ?? 0;
  // The same title the chat list shows: the summary alone has no preview of
  // the first message, so it would say "New matter".
  const listed = matters.data?.find((m) => m.id === id);
  const title = matterTitle(listed ? { ...inquiry, ...listed } : inquiry);

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: c.bg }} edges={["bottom", "left", "right"]}>
      {/* The menu replaces Back; new chat sits on the right beside Facts. */}
      <Stack.Screen options={{
        title,
        headerBackVisible: false,
        headerLeft: () => (
          <IconButton label={unread ? `Menu, ${unread} unread notifications` : "Menu"}
            onPress={() => setMenuOpen(true)} badge={unread}>
            <Menu size={22} color={c.text} />
          </IconButton>
        ),
        headerRight: () => (
          <View style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
            <Button variant="link" label="Docs" accessibilityLabel="Matter documents" style={{ alignSelf: "center" }}
              onPress={() => router.push(`/m/${encodeURIComponent(id)}/documents` as never)} />
            <Button variant="link" label="Facts" accessibilityLabel="Matter facts" style={{ alignSelf: "center" }}
              onPress={() => router.push(`/m/${encodeURIComponent(id)}/facts` as never)} />
            <IconButton label="New chat" onPress={() => router.dismissTo("/")}>
              <SquarePen size={20} color={c.text} />
            </IconButton>
          </View>
        ),
      }} />
      <SideMenu open={menuOpen} onClose={() => setMenuOpen(false)} unread={unread} current={id} />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}
        keyboardVerticalOffset={Platform.OS === "ios" ? 100 : 0}>
        <View style={{ flex: 1 }}>
        <ScrollView ref={scroll}
          contentContainerStyle={{ padding: space[4], gap: space[5], paddingBottom: footerHeight + space[4] }}
          onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: false })}
          keyboardShouldPersistTaps="handled" keyboardDismissMode="interactive">
          {!inquiry.jurisdiction ? (
            <Txt tone="warning" size="sm">Jurisdiction not confirmed yet</Txt>
          ) : null}
          <Timeline items={items} agentName={agentName} />
          {pending && pending.state === "running" ? (
            <Txt tone="muted" accessibilityLiveRegion="polite">{`${agentName} is preparing a response…`}</Txt>
          ) : null}
        </ScrollView>

        {/* Floats over the conversation, which scrolls under it and fades out
            into the page above the message box. No divider line. */}
        <View pointerEvents="box-none"
          onLayout={(e) => {
            const h = Math.round(e.nativeEvent.layout.height);
            if (h !== footerHeight) {
              setFooterHeight(h);
              requestAnimationFrame(() => scroll.current?.scrollToEnd({ animated: false }));
            }
          }}
          style={{
            position: "absolute", left: 0, right: 0, bottom: 0,
            paddingHorizontal: space[4], paddingTop: space[8], gap: space[3],
            backgroundImage: `linear-gradient(to bottom, ${c.bg}00 0px, ${c.bg} ${space[8]}px)`,
          }}>
          {notice ? <Txt tone="muted" size="sm" accessibilityLiveRegion="polite">{notice}</Txt> : null}
          {error ? <ErrorText>{error}</ErrorText> : null}
          <FactCheckCard facts={openQuestions} agentName={agentName}
            onConfirm={confirmFact} onReject={rejectFact}
            onReview={() => router.push(`/m/${encodeURIComponent(id)}/facts` as never)} />
          {needsPlace && openQuestions.length === 0 ? (
            <Card tone="sunken">
              <Txt>
                <Txt weight="semibold">Where is this happening? </Txt>
                {`The law depends on the country or region. Tell ${agentName} in your message, for example "This is in England", and you can confirm it here before contacting a lawyer.`}
              </Txt>
              {covered.length ? (
                <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[2] }}>
                  {covered.map((place) => (
                    <Button key={place} label={place} variant="secondary"
                      onPress={() => setDraft(`This is happening in ${place}.`)} />
                  ))}
                </View>
              ) : null}
            </Card>
          ) : null}
          {pending ? (
            <View accessibilityLiveRegion="polite" style={{ gap: space[1.5] }}>
              <Txt tone="muted" size="sm">
                {pending.state === "paused" ? "Response paused."
                  : pending.state === "running"
                    ? "Your agent is preparing a response. You can leave and return to this chat."
                    : "Your message is saved and waiting to be processed. You can leave and return."}
              </Txt>
              <View style={{ flexDirection: "row", gap: space[4] }}>
                <Button variant="link" label={pending.state === "paused" ? "Resume response" : "Pause response"}
                  onPress={() => void control(pending.state === "paused" ? "resume" : "pause")} />
                <Button variant="link" label="Cancel response" onPress={() => void control("cancel")} />
              </View>
            </View>
          ) : null}
          {work.latest?.state === "failed" ? (
            <Txt tone="muted" size="sm">
              The response could not be completed. Your message is saved; you can send a new message.
            </Txt>
          ) : null}
          {work.error ? (
            // Wraps so "Check again" moves under the message on a narrow screen
            // instead of running off the edge.
            <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", columnGap: space[3] }}>
              <ErrorText>Response status could not be refreshed.</ErrorText>
              <Button variant="link" label="Check again" onPress={work.refresh} />
            </View>
          ) : null}
          <Composer value={draft} onChange={setDraft} onSend={() => void send()} busy={busy}
            placeholder={`Message ${agentName}…`} />
          <View style={{ height: space[2] }} />
        </View>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
