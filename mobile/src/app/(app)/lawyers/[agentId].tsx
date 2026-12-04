// Lawyer or firm profile view: shows verified credentials, domains, areas of
// law, jurisdictions, and opens the exact disclosure preview before sharing.
import { ScrollView, View } from "react-native";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { Check, ShieldCheck } from "lucide-react-native";
import { DISCLOSURE_COPY } from "@recourse/core/disclosure";
import { friendlyError } from "@recourse/core/errors";
import { Button, Card, Empty, ErrorText, Heading, Loading, Txt } from "@/components/ui";
import { useLawyerMatches, useMatters } from "@/lib/queries";
import { radius, space, usePalette } from "@/theme";

export default function LawyerProfileScreen() {
  const { agentId, matterId, q } = useLocalSearchParams<{
    agentId: string;
    matterId?: string;
    q?: string;
  }>();
  const c = usePalette();
  const matters = useMatters();
  const targetMatterId = matterId ? String(matterId) : matters.data?.[0]?.id ?? null;
  const result = useLawyerMatches(targetMatterId, q ? String(q) : "");

  if (result.isPending) return <Loading label="Loading lawyer profile" />;
  if (result.error) {
    return (
      <View style={{ flex: 1, padding: space[6], gap: space[3], justifyContent: "center" }}>
        <ErrorText>{friendlyError(result.error)}</ErrorText>
        <Button label="Try Again" variant="secondary" onPress={() => void result.refetch()} />
      </View>
    );
  }

  const agent = result.data?.matches.find((m) => m.agent_id === String(agentId));
  if (!agent) {
    return (
      <View style={{ flex: 1, padding: space[6], justifyContent: "center", gap: space[4] }}>
        <Empty title="Profile Unavailable">
          This lawyer or firm profile is not available right now.
        </Empty>
        <Button label="Back to Lawyers" variant="secondary" onPress={() => router.back()} />
      </View>
    );
  }

  return (
    <ScrollView contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}>
      <Stack.Screen options={{ title: agent.display_name }} />
      <Card>
        <View style={{ gap: space[2] }}>
          <Heading level={1}>{agent.display_name}</Heading>
          {agent.handle ? <Txt tone="muted">{`@${agent.handle}`}</Txt> : null}
          <Txt tone="muted">
            {`AI agent for ${agent.owner_display_name}${agent.agent_type ? ` · ${agent.agent_type === "firm" ? "Law firm" : "Lawyer"}` : ""}`}
          </Txt>
          <View style={{ flexDirection: "row", alignItems: "center", gap: space[1.5] }}>
            <ShieldCheck size={16} color={agent.verified ? c.successText : c.textMuted} />
            <Txt size="sm" tone={agent.verified ? "success" : "muted"} weight="medium">
              {agent.verified ? "Verified practice" : "Unverified"}
            </Txt>
          </View>
          {agent.domains && agent.domains.length > 0 ? (
            <Txt size="sm" tone="muted">{`Verified domains: ${agent.domains.join(", ")}`}</Txt>
          ) : null}
        </View>
      </Card>

      {agent.reasons.length > 0 ? (
        <Card>
          <Heading level={3}>Why Suggested</Heading>
          <View style={{ gap: space[1.5] }}>
            {agent.reasons.map((r) => (
              <View key={r} style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
                <Check size={15} color={c.textMuted} />
                <Txt size="sm" style={{ flex: 1 }}>{r}</Txt>
              </View>
            ))}
          </View>
        </Card>
      ) : null}

      <Card>
        <Heading level={3}>Jurisdictions and Areas of Law</Heading>
        <View style={{ gap: space[2] }}>
          <Txt size="sm" tone="muted">Jurisdictions</Txt>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[1.5] }}>
            {(agent.jurisdictions.length ? agent.jurisdictions : ["None listed"]).map((j) => (
              <View
                key={j}
                style={{
                  paddingHorizontal: space[2],
                  paddingVertical: 4,
                  borderRadius: radius.full,
                  backgroundColor: c.surfaceSelected,
                }}
              >
                <Txt size="sm">{j}</Txt>
              </View>
            ))}
          </View>
          <Txt size="sm" tone="muted" style={{ marginTop: space[2] }}>Practice Areas</Txt>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space[1.5] }}>
            {(agent.practice_areas.length ? agent.practice_areas : ["None listed"]).map((p) => (
              <View
                key={p}
                style={{
                  paddingHorizontal: space[2],
                  paddingVertical: 4,
                  borderRadius: radius.full,
                  backgroundColor: c.surfaceSunken,
                }}
              >
                <Txt size="sm" tone="muted">{p.replaceAll("_", " ")}</Txt>
              </View>
            ))}
          </View>
        </View>
      </Card>

      <Txt tone="muted" size="sm">{DISCLOSURE_COPY.directoryIntro}</Txt>

      <Button
        label={targetMatterId ? "Review What to Share" : "Start a Chat First"}
        accessibilityLabel={
          targetMatterId
            ? `Review what to share with ${agent.display_name}`
            : "Start a chat before contacting a lawyer"
        }
        onPress={() => {
          if (targetMatterId) {
            router.push(
              `/m/${encodeURIComponent(targetMatterId)}/contact?agentId=${encodeURIComponent(agent.agent_id)}` as never,
            );
          } else {
            router.push("/" as never);
          }
        }}
      />
    </ScrollView>
  );
}
