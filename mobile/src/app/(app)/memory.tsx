// What your agent remembers, with the controls to correct, dispute, keep or
// forget each item. Labels and grouping are shared with the web app
// (packages/core/src/memory.ts).
import { useState } from "react";
import { Alert, ScrollView, Switch, View } from "react-native";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type MemoryItem } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import {
  CLASS_LABELS, ORIGIN_LABELS, STATE_LABELS, TOMBSTONE_LABELS, groupMemories, memoryLabel, memoryUsedIn,
} from "@recourse/core/memory";
import { Button, Card, Empty, ErrorText, Field, Heading, Loading, Txt } from "@/components/ui";
import { keys, useMatters } from "@/lib/queries";
import { space, usePalette } from "@/theme";

export default function Memory() {
  const c = usePalette();
  const client = useQueryClient();
  const matters = useMatters();
  const data = useQuery({ queryKey: keys.memories, queryFn: () => api.memories() });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [showHistory, setShowHistory] = useState<Set<string>>(() => new Set());
  const [newKey, setNewKey] = useState("");
  const [newValue, setNewValue] = useState("");

  async function run(action: () => Promise<string | void>) {
    if (busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const said = await action();
      if (said) setNotice(said);
      await client.invalidateQueries({ queryKey: keys.memories });
    } catch (e) {
      if ((e as { status?: unknown }).status === 412) {
        setEditing(null);
        await client.invalidateQueries({ queryKey: keys.memories });
        setNotice("That changed elsewhere since you opened it. The latest value is shown; correct it again if it is still wrong.");
      } else setError(friendlyError(e));
    } finally { setBusy(false); }
  }

  function confirmForget(item: MemoryItem) {
    Alert.alert("Forget this?", "Your agent will stop using it. This cannot be undone.", [
      { text: "Keep it", style: "cancel" },
      { text: "Forget", style: "destructive", onPress: () => void run(async () => {
        const tombstone = await api.forgetMemory(item.id);
        return `${memoryLabel(item.key)} forgotten. ${TOMBSTONE_LABELS[tombstone.status] ?? "It is gone."}`;
      }) },
    ]);
  }

  if (data.isPending) return <Loading label="Loading what your agent remembers" />;
  if (data.error) return <View style={{ padding: space[4] }}><ErrorText>{friendlyError(data.error)}</ErrorText></View>;
  const groups = groupMemories(data.data.items);

  function renderItem(item: MemoryItem) {
    const current = item.state === "active" || item.state === "candidate";
    const deleted = item.state === "deleted";
    return (
      <Card key={item.id}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
          <Txt weight="medium" style={{ flex: 1 }}>{memoryLabel(item.key)}</Txt>
          <Txt size="xs" tone={item.state === "disputed" ? "danger" : item.state === "active" ? "success" : "subtle"}>
            {STATE_LABELS[item.state] ?? item.state}
          </Txt>
        </View>
        {editing === item.id ? (
          <>
            <Field label="Correct value" value={editValue} onChangeText={setEditValue} maxLength={4000} autoFocus />
            <View style={{ flexDirection: "row", gap: space[2] }}>
              <Button label="Save correction" style={{ flex: 1 }} busy={busy}
                disabled={!editValue.trim() || editValue.trim() === item.value}
                onPress={() => void run(async () => {
                  await api.correctMemory(item, editValue.trim());
                  setEditing(null); setEditValue("");
                  return `${memoryLabel(item.key)} corrected.`;
                })} />
              <Button label="Cancel" variant="secondary" style={{ flex: 1 }} onPress={() => setEditing(null)} />
            </View>
          </>
        ) : <Txt tone={deleted ? "muted" : "default"}>{deleted ? "Forgotten" : item.value}</Txt>}
        <Txt tone="subtle" size="sm">
          {(ORIGIN_LABELS[item.origin] ?? item.origin.replaceAll("_", " ")) + memoryUsedIn(item.matters_using, matters.data ?? [])}
        </Txt>
        {item.source_quote ? <Txt tone="muted" size="sm">{`“${item.source_quote}”`}</Txt> : null}
        {!deleted && editing !== item.id ? (
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[4] }}>
            {current && item.memory_class !== "source" ? (
              <Button variant="link" label="Correct" disabled={busy}
                onPress={() => { setEditing(item.id); setEditValue(item.value ?? ""); }} />
            ) : null}
            {item.state === "active" ? (
              <Button variant="link" label="This is wrong" disabled={busy} onPress={() => void run(async () => {
                await api.disputeMemory(item.id);
                return `${memoryLabel(item.key)} marked as wrong. Your agent will not rely on it until you decide.`;
              })} />
            ) : null}
            {item.state === "disputed" ? (
              <Button variant="link" label="Keep" disabled={busy} onPress={() => void run(async () => {
                await api.keepMemory(item.id);
                return `${memoryLabel(item.key)} kept.`;
              })} />
            ) : null}
            {current || item.state === "disputed" ? (
              <Button variant="link" label="Forget" disabled={busy} onPress={() => confirmForget(item)} />
            ) : null}
          </View>
        ) : null}
      </Card>
    );
  }

  return (
    <ScrollView contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}
      keyboardShouldPersistTaps="handled">
      <Heading>What your agent remembers</Heading>
      <Txt tone="muted">
        Your agent keeps track of what you tell it so you don't have to repeat yourself. Correct anything, mark it as wrong, or make it forget. Nothing here is shared without your approval.
      </Txt>
      {notice ? <Txt tone="muted" accessibilityLiveRegion="polite">{notice}</Txt> : null}
      {error ? <ErrorText>{error}</ErrorText> : null}
      <View style={{ flexDirection: "row", alignItems: "center", gap: space[3] }}>
        <Txt style={{ flex: 1 }}>Use what I tell you about myself across chats</Txt>
        <Switch
          accessibilityLabel="Use what I tell you about myself across chats"
          value={data.data.cross_session_preferences_enabled} disabled={busy}
          trackColor={{ true: c.primary, false: c.borderStrong }}
          onValueChange={(enabled) => void run(async () => {
            await api.setCrossSessionMemory(enabled);
            return enabled
              ? "Your agent will use what you tell it about yourself in every chat."
              : "Your agent will keep what you tell it about yourself to the chat where you said it.";
          })} />
      </View>
      {groups.length === 0 ? (
        <Empty title="Nothing remembered yet">
          As you chat, confirmed facts and what you tell your agent about yourself appear here.
        </Empty>
      ) : null}
      {groups.map((g) => (
        <View key={g.memoryClass} style={{ gap: space[3] }}>
          <Heading level={2}>{CLASS_LABELS[g.memoryClass]}</Heading>
          {g.current.length ? g.current.map(renderItem) : <Txt tone="muted" size="sm">Nothing in use.</Txt>}
          {g.history.length ? (
            <>
              <Button variant="link" label={`History (${g.history.length})`}
                onPress={() => setShowHistory((s) => {
                  const next = new Set(s);
                  if (next.has(g.memoryClass)) next.delete(g.memoryClass); else next.add(g.memoryClass);
                  return next;
                })} />
              {showHistory.has(g.memoryClass) ? g.history.map(renderItem) : null}
            </>
          ) : null}
        </View>
      ))}
      <Card tone="sunken">
        <Heading level={3}>Tell your agent something about yourself</Heading>
        <Field label="What it is about" value={newKey} onChangeText={setNewKey} maxLength={128}
          placeholder="e.g. preferred contact time" />
        <Field label="What to remember" value={newValue} onChangeText={setNewValue} maxLength={4000}
          placeholder="e.g. weekday mornings" />
        <Button label="Remember this" variant="secondary" disabled={busy || !newKey.trim() || !newValue.trim()}
          onPress={() => void run(async () => {
            await api.rememberPreference(newKey.trim(), newValue.trim());
            setNewKey(""); setNewValue("");
            return "Saved. Your agent will remember this.";
          })} />
      </Card>
    </ScrollView>
  );
}
