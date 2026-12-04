// Lawyer directory: suggests verified lawyers and firms from the same API as
// the web app, in the same order and with the same labels. Searching shares
// nothing; contacting a lawyer opens the exact disclosure preview first.
import { useState } from "react";
import { FlatList, Pressable, RefreshControl, ScrollView, View } from "react-native";
import { router, useLocalSearchParams } from "expo-router";
import { Check } from "lucide-react-native";
import type { LawyerMatch } from "@recourse/core/api";
import {
  DISCLOSURE_COPY,
  directorySummaryLine,
  hadSomethingToMatch,
} from "@recourse/core/disclosure";
import { friendlyError } from "@recourse/core/errors";
import { matterTitle } from "@recourse/core/matters";
import { Button, Card, Empty, ErrorText, Field, Loading, Txt } from "@/components/ui";
import { useLawyerMatches, useMatters } from "@/lib/queries";
import { radius, space, TOUCH, usePalette } from "@/theme";

export default function LawyersScreen() {
  const { matterId: initialMatterId, q: initialQ } = useLocalSearchParams<{
    matterId?: string;
    q?: string;
  }>();
  const c = usePalette();
  const matters = useMatters();
  const matterList = matters.data ?? [];

  const [pickedMatter, setPickedMatter] = useState<string | null | undefined>(
    initialMatterId ? String(initialMatterId) : undefined,
  );
  const basis = pickedMatter !== undefined ? pickedMatter : matterList[0]?.id ?? null;
  const [draft, setDraft] = useState(initialQ ? String(initialQ) : "");
  const [query, setQuery] = useState(initialQ ? String(initialQ) : "");

  const result = useLawyerMatches(basis, query);
  const basisMatter = matterList.find((m) => m.id === basis) ?? null;

  function openProfile(agent: LawyerMatch) {
    const params = new URLSearchParams();
    if (basis) params.set("matterId", basis);
    if (query) params.set("q", query);
    const qs = params.toString();
    router.push(`/lawyers/${encodeURIComponent(agent.agent_id)}${qs ? `?${qs}` : ""}` as never);
  }

  function openContact(agent: LawyerMatch) {
    if (!basis) {
      router.push("/" as never);
      return;
    }
    router.push(
      `/m/${encodeURIComponent(basis)}/contact?agentId=${encodeURIComponent(agent.agent_id)}` as never,
    );
  }

  const matches = result.data?.matches ?? [];

  return (
    <FlatList
      data={matches}
      keyExtractor={(a) => a.agent_id}
      contentContainerStyle={{ padding: space[4], gap: space[3], paddingBottom: space[12] }}
      refreshControl={
        <RefreshControl refreshing={result.isRefetching} onRefresh={() => void result.refetch()} />
      }
      ListHeaderComponent={
        <View style={{ gap: space[3], marginBottom: space[2] }}>
          <Txt tone="muted" size="sm">{DISCLOSURE_COPY.directoryIntro}</Txt>
          <View style={{ flexDirection: "row", gap: space[2], alignItems: "center" }}>
            <View style={{ flex: 1 }}>
              <Field
                value={draft}
                onChangeText={(t) => {
                  setDraft(t);
                  if (!t) setQuery("");
                }}
                placeholder="Describe what you need, or search @handle"
                accessibilityLabel="Search lawyers by need or handle"
                returnKeyType="search"
                onSubmitEditing={() => setQuery(draft)}
              />
            </View>
            <Button
              label="Search"
              accessibilityLabel="Search lawyers"
              onPress={() => setQuery(draft)}
            />
          </View>

          {matterList.length > 0 ? (
            <View style={{ gap: space[1.5] }}>
              <Txt tone="muted" size="sm">Suggest For</Txt>
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ gap: space[2] }}>
                {matterList.slice(0, 6).map((m) => {
                  const selected = basis === m.id;
                  return (
                    <Pressable
                      key={m.id}
                      accessibilityRole="button"
                      accessibilityState={{ selected }}
                      accessibilityLabel={`Suggest lawyers for ${matterTitle(m)}`}
                      onPress={() => setPickedMatter(m.id)}
                      style={{
                        minHeight: TOUCH,
                        paddingHorizontal: space[3],
                        justifyContent: "center",
                        borderRadius: radius.full,
                        borderWidth: 1,
                        borderColor: selected ? c.primary : c.border,
                        backgroundColor: selected ? c.primary : c.surface,
                      }}
                    >
                      <Txt
                        size="sm"
                        weight="medium"
                        style={{ color: selected ? c.onPrimary : c.text }}
                        numberOfLines={1}
                      >
                        {matterTitle(m)}
                      </Txt>
                    </Pressable>
                  );
                })}
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ selected: basis === null }}
                  accessibilityLabel="Suggest lawyers from my search only"
                  onPress={() => setPickedMatter(null)}
                  style={{
                    minHeight: TOUCH,
                    paddingHorizontal: space[3],
                    justifyContent: "center",
                    borderRadius: radius.full,
                    borderWidth: 1,
                    borderColor: basis === null ? c.primary : c.border,
                    backgroundColor: basis === null ? c.primary : c.surface,
                  }}
                >
                  <Txt
                    size="sm"
                    weight="medium"
                    style={{ color: basis === null ? c.onPrimary : c.text }}
                  >
                    My Search Only
                  </Txt>
                </Pressable>
              </ScrollView>
            </View>
          ) : null}

          {result.isPending ? <Loading label="Finding lawyers for you" /> : null}
          {result.error ? (
            <View style={{ gap: space[2] }}>
              <ErrorText>{friendlyError(result.error)}</ErrorText>
              <Button label="Try Again" variant="secondary" onPress={() => void result.refetch()} />
            </View>
          ) : null}
          {result.data && matches.length > 0 ? (
            <Txt tone="muted" size="sm" accessibilityLiveRegion="polite">
              {directorySummaryLine(result.data, basisMatter)}
            </Txt>
          ) : null}
        </View>
      }
      ListEmptyComponent={
        result.isPending || result.error ? undefined : result.data && hadSomethingToMatch(result.data) ? (
          <Empty title="Nothing Matched">
            {`No listed lawyer or firm matches ${result.data.query ? `“${result.data.query}”` : "this matter"} yet. Try different words, or choose “My Search Only”.`}
          </Empty>
        ) : (
          <Empty title="No Lawyers or Firms Listed Yet">
            {DISCLOSURE_COPY.emptyNoListings}
          </Empty>
        )
      }
      renderItem={({ item }) => (
        <Card>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`View profile for ${item.display_name}`}
            onPress={() => openProfile(item)}
            style={{ gap: space[2] }}
          >
            <View style={{ flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: space[2] }}>
              <Txt weight="semibold" size="lg">{item.display_name}</Txt>
              {item.handle ? <Txt tone="muted" size="sm">{`@${item.handle}`}</Txt> : null}
              {item.verified ? (
                <Txt tone="success" size="xs" weight="medium">Verified</Txt>
              ) : (
                <Txt tone="muted" size="xs">Unverified</Txt>
              )}
            </View>
            <Txt tone="muted" size="sm">
              {`AI agent for ${item.owner_display_name}${item.agent_type ? ` · ${item.agent_type === "firm" ? "Law firm" : "Lawyer"}` : ""}`}
            </Txt>
            {item.reasons.length > 0 ? (
              <View style={{ gap: space[1] }}>
                {item.reasons.map((r) => (
                  <View key={r} style={{ flexDirection: "row", alignItems: "center", gap: space[1.5] }}>
                    <Check size={14} color={c.textMuted} />
                    <Txt size="sm" tone="muted" style={{ flex: 1 }}>{r}</Txt>
                  </View>
                ))}
              </View>
            ) : null}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[1.5] }}>
              {item.practice_areas.map((p) => (
                <View
                  key={p}
                  style={{
                    paddingHorizontal: space[2],
                    paddingVertical: 2,
                    borderRadius: radius.full,
                    backgroundColor: c.surfaceSunken,
                  }}
                >
                  <Txt size="xs" tone="muted">{p.replaceAll("_", " ")}</Txt>
                </View>
              ))}
              {item.jurisdictions.map((j) => (
                <View
                  key={j}
                  style={{
                    paddingHorizontal: space[2],
                    paddingVertical: 2,
                    borderRadius: radius.full,
                    backgroundColor: c.surfaceSelected,
                  }}
                >
                  <Txt size="xs">{j}</Txt>
                </View>
              ))}
            </View>
          </Pressable>
          <View style={{ flexDirection: "row", gap: space[3] }}>
            <Button
              label={basisMatter ? "Ask About This Matter" : "Start a Chat First"}
              onPress={() => openContact(item)}
              style={{ flex: 1 }}
            />
            <Button
              label="Profile"
              variant="secondary"
              accessibilityLabel={`View profile for ${item.display_name}`}
              onPress={() => openProfile(item)}
            />
          </View>
        </Card>
      )}
    />
  );
}
