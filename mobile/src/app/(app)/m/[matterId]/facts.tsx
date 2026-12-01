// Matter facts: details awaiting your confirmation, and confirmed facts you can
// correct. Same actions and words as the web app's Facts panel.
import { useState } from "react";
import { ScrollView, View } from "react-native";
import { useLocalSearchParams } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, type FactView } from "@recourse/core/api";
import { friendlyError } from "@recourse/core/errors";
import { factLabel } from "@recourse/core/factLabels";
import { titleCase } from "@recourse/core/titleCase";
import { Button, Card, ErrorText, Field, Heading, Loading, Txt } from "@/components/ui";
import { keys, useSummary } from "@/lib/queries";
import { space } from "@/theme";

export default function Facts() {
  const { matterId } = useLocalSearchParams<{ matterId: string }>();
  const id = String(matterId);
  const client = useQueryClient();
  const summary = useSummary(id);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function refresh() {
    await Promise.all([
      client.invalidateQueries({ queryKey: keys.summary(id) }),
      client.invalidateQueries({ queryKey: keys.timeline(id) }),
    ]);
  }

  async function run(fact: FactView, action: () => Promise<void>) {
    setBusyId(fact.id); setError(""); setNotice("");
    try { await action(); await refresh(); }
    catch (e) {
      if ((e as { status?: unknown }).status === 412) {
        // Changed since this screen loaded: show the latest, never overwrite blindly.
        await refresh();
        setNotice(`“${factLabel(fact.key)}” changed elsewhere since you opened it. The latest value is now shown — re-apply your correction if it is still needed.`);
      } else setError(friendlyError(e));
    } finally { setBusyId(null); }
  }

  if (summary.isPending) return <Loading label="Loading matter facts" />;
  if (summary.error) return <View style={{ padding: space[4] }}><ErrorText>{friendlyError(summary.error)}</ErrorText></View>;
  const candidates = summary.data.open_questions;
  const confirmed = summary.data.confirmed_facts;

  return (
    <ScrollView contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}
      keyboardShouldPersistTaps="handled">
      {notice ? <Txt tone="muted" accessibilityLiveRegion="polite">{notice}</Txt> : null}
      {error ? <ErrorText>{error}</ErrorText> : null}
      {candidates.length > 0 ? (
        <View style={{ gap: space[3] }}>
          <Heading level={2}>Awaiting Your Confirmation</Heading>
          <Txt tone="muted">Proposed from what you wrote. Not used or shared until you confirm.</Txt>
          {candidates.map((f) => (
            <Card key={f.id}>
              <Txt tone="muted" size="sm">
                {titleCase(factLabel(f.key))}{!f.controlled_key ? "  · custom" : ""}
              </Txt>
              <Txt weight="medium" size="lg">{f.value}</Txt>
              {f.source_quote ? <Txt tone="subtle" size="sm">{`“${f.source_quote}”`}</Txt> : null}
              <View style={{ flexDirection: "row", gap: space[2] }}>
                <Button label="Confirm" busy={busyId === f.id} style={{ flex: 1 }}
                  onPress={() => void run(f, async () => {
                    await api.confirmFact(f.id);
                    setNotice(`${factLabel(f.key)} confirmed.`);
                  })} />
                <Button label="Reject" variant="secondary" disabled={busyId === f.id} style={{ flex: 1 }}
                  onPress={() => void run(f, async () => {
                    await api.rejectFact(f.id);
                    setNotice(`Suggestion removed: ${factLabel(f.key).toLowerCase()}. It will not be used or shared.`);
                  })} />
              </View>
            </Card>
          ))}
        </View>
      ) : null}
      <View style={{ gap: space[3] }}>
        <Heading level={2}>Confirmed</Heading>
        {confirmed.length === 0 ? <Txt tone="muted">No confirmed facts yet.</Txt> : null}
        {confirmed.map((f) => (
          <Card key={f.id}>
            <Txt tone="muted" size="sm">{titleCase(factLabel(f.key))}</Txt>
            {editingId === f.id ? (
              <>
                <Field value={draft} onChangeText={setDraft} accessibilityLabel={`New value for ${factLabel(f.key)}`} autoFocus />
                <View style={{ flexDirection: "row", gap: space[2] }}>
                  <Button label="Save correction" busy={busyId === f.id} style={{ flex: 1 }}
                    disabled={!draft.trim() || draft.trim() === f.value}
                    onPress={() => void run(f, async () => {
                      await api.correctFact(f.id, draft.trim(), f.version);
                      setNotice("Corrected. Any pending preview, unused permission or unsent draft that included the old value now needs fresh approval.");
                    }).finally(() => setEditingId(null))} />
                  <Button label="Cancel" variant="secondary" style={{ flex: 1 }} onPress={() => setEditingId(null)} />
                </View>
              </>
            ) : (
              <>
                <Txt weight="medium" size="lg">{f.value}</Txt>
                <Button variant="link" label="Correct" onPress={() => { setEditingId(f.id); setDraft(f.value); }} />
              </>
            )}
          </Card>
        ))}
      </View>
    </ScrollView>
  );
}
