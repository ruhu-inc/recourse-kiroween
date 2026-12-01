// Exact disclosure preview and consent approval screen (Requirements 3.1, 3.2, 10.2).
//
// Shows the exact server-built disclosure package, lets the person opt into
// confirmed facts one by one (nothing pre-ticked), keeps unconfirmed facts
// visibly private and unshareable, and sends approval only for the exact
// preview shown via shared `sendConfirmed` from `@recourse/core/contactSend`.
import { useCallback, useEffect, useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, View } from "react-native";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react-native";
import { api, type MandatePreview } from "@recourse/core/api";
import {
  isPreviewChanged,
  keptSelection,
  sendConfirmed,
  type SendAttempt,
} from "@recourse/core/contactSend";
import {
  budgetsAvailable,
  DEFAULT_CONTACT_GOAL,
  DEFAULT_CONTACT_QUESTION,
  DISCLOSURE_COPY,
  requestSummaryLine,
} from "@recourse/core/disclosure";
import { friendlyError } from "@recourse/core/errors";
import { factLabel } from "@recourse/core/factLabels";
import { routePath } from "@recourse/core/routes";
import { titleCase } from "@recourse/core/titleCase";
import { Button, Card, ErrorText, Field, Heading, Loading, Txt } from "@/components/ui";
import { keys, useSummary } from "@/lib/queries";
import { radius, space, TOUCH, usePalette } from "@/theme";

export default function ContactConsentScreen() {
  const { matterId, agentId } = useLocalSearchParams<{ matterId: string; agentId?: string }>();
  const mId = String(matterId);
  const recipientId = agentId ? String(agentId) : "";
  const c = usePalette();
  const client = useQueryClient();
  const summary = useSummary(mId);

  const [myAgentId, setMyAgentId] = useState<string | null>(null);
  const [preview, setPreview] = useState<MandatePreview | null>(null);
  const [sharedKeys, setSharedKeys] = useState<Set<string>>(() => new Set());
  const [goal, setGoal] = useState(DEFAULT_CONTACT_GOAL);
  const [question, setQuestion] = useState(DEFAULT_CONTACT_QUESTION);
  const [loadingPreview, setLoadingPreview] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const attempt = useRef<SendAttempt | null>(null);

  const loadPreview = useCallback(
    async (previous?: MandatePreview | null, prevSelected?: ReadonlySet<string>) => {
      if (!recipientId) {
        setLoadingPreview(false);
        setError("Choose a lawyer or firm first.");
        return;
      }
      setLoadingPreview(true);
      setError("");
      try {
        const agent = await api.myAgent();
        setMyAgentId(agent.agent_id);
        const confirmedKeys = (summary.data?.confirmed_facts ?? []).map((f) => f.key);
        const fresh = await api.previewMandate({
          grantee_agent_id: agent.agent_id,
          matter_id: mId,
          goal,
          question,
          recipient_agent_ids: [recipientId],
          message_types: ["service_query"],
          requested_fact_keys: confirmedKeys,
        });
        setPreview(fresh);
        if (previous && prevSelected) {
          setSharedKeys(keptSelection(previous, fresh, prevSelected));
        } else {
          // Facts are strictly opt-in: never pre-ticked.
          setSharedKeys(new Set());
        }
      } catch (e) {
        setError(friendlyError(e));
      } finally {
        setLoadingPreview(false);
      }
    },
    [mId, recipientId, summary.data?.confirmed_facts, goal, question],
  );

  useEffect(() => {
    if (summary.isSuccess) {
      void loadPreview();
    }
    // Load once when matter summary arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [summary.isSuccess, mId, recipientId]);

  function toggleFact(key: string) {
    setSharedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  async function confirmAndSend() {
    if (!preview || !myAgentId || sending) return;
    setSending(true);
    setError("");
    setNotice("");
    try {
      await sendConfirmed(api, attempt, {
        agentId: myAgentId,
        matterId: mId,
        shown: preview,
        chosenKeys: [...sharedKeys],
        goal,
        question,
      });
      await Promise.all([
        client.invalidateQueries({ queryKey: keys.timeline(mId) }),
        client.invalidateQueries({ queryKey: keys.summary(mId) }),
      ]);
      router.replace(routePath({ name: "matter", matterId: mId }) as never);
    } catch (e) {
      if (isPreviewChanged(e)) {
        setNotice(DISCLOSURE_COPY.previewChangedNotice);
        await loadPreview(preview, sharedKeys);
      } else {
        setError(friendlyError(e));
      }
    } finally {
      setSending(false);
    }
  }

  if (summary.isPending || loadingPreview) return <Loading label="Preparing disclosure preview" />;

  const candidateFacts = summary.data?.open_questions ?? [];
  const canSend =
    Boolean(preview) &&
    question.trim().length > 0 &&
    Boolean(preview && budgetsAvailable(preview)) &&
    !sending;

  return (
    <KeyboardAvoidingView
      style={{ flex: 1 }}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      keyboardVerticalOffset={Platform.OS === "ios" ? 100 : 0}
    >
      <Stack.Screen options={{ title: "Review What You'll Share" }} />
      <ScrollView
        contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}
        keyboardShouldPersistTaps="handled"
      >
        {notice ? (
          <Card tone="warning">
            <Txt tone="warning" size="sm" accessibilityLiveRegion="polite">{notice}</Txt>
          </Card>
        ) : null}

        {error ? (
          <Card>
            <ErrorText>{error}</ErrorText>
            <Button label="Reload Preview" variant="secondary" onPress={() => void loadPreview()} />
          </Card>
        ) : null}

        {preview ? (
          <>
            <Card>
              <Heading level={3}>Recipients</Heading>
              {preview.recipients.map((r) => (
                <View key={r.agent_id} style={{ gap: 2 }}>
                  <View style={{ flexDirection: "row", alignItems: "center", gap: space[2], flexWrap: "wrap" }}>
                    <Txt weight="semibold">{r.display_name}</Txt>
                    <Txt size="xs" tone={r.verified ? "success" : "muted"}>
                      {r.verified ? "Verified" : "Unverified"}
                    </Txt>
                  </View>
                  {r.handle ? <Txt size="sm" tone="muted">{`@${r.handle}`}</Txt> : null}
                  <Txt size="sm" tone="muted">{`AI agent for ${r.owner_display_name}`}</Txt>
                  <Txt size="sm" tone="subtle">
                    {`${r.jurisdictions.join(", ") || "No listed jurisdiction"} · ${r.practice_areas.join(", ") || "No listed practice area"}`}
                  </Txt>
                </View>
              ))}
            </Card>

            <Card>
              <Heading level={3}>Confirmed Facts to Share</Heading>
              <Txt tone="muted" size="sm">{DISCLOSURE_COPY.factsNotice(preview.jurisdiction)}</Txt>
              {preview.shared_facts.length === 0 ? (
                <Txt tone="muted" size="sm">{DISCLOSURE_COPY.noConfirmedFacts}</Txt>
              ) : (
                <View style={{ gap: space[2] }}>
                  {preview.shared_facts.map((f) => {
                    const checked = sharedKeys.has(f.key);
                    const label = titleCase(factLabel(f.key));
                    return (
                      <Pressable
                        key={f.key}
                        accessibilityRole="checkbox"
                        accessibilityState={{ checked }}
                        accessibilityLabel={`Share ${label}: ${f.value}`}
                        onPress={() => toggleFact(f.key)}
                        style={{
                          minHeight: TOUCH,
                          flexDirection: "row",
                          alignItems: "center",
                          gap: space[3],
                          padding: space[3],
                          borderRadius: radius.md,
                          borderWidth: 1,
                          borderColor: checked ? c.primary : c.border,
                          backgroundColor: checked ? c.surfaceSelected : c.surface,
                        }}
                      >
                        <View
                          style={{
                            width: 22,
                            height: 22,
                            borderRadius: radius.sm,
                            borderWidth: 1,
                            borderColor: checked ? c.primary : c.border,
                            backgroundColor: checked ? c.primary : "transparent",
                            alignItems: "center",
                            justifyContent: "center",
                          }}
                        >
                          {checked ? <Check size={14} color={c.onPrimary} /> : null}
                        </View>
                        <View style={{ flex: 1, gap: 2 }}>
                          <Txt weight="medium" size="sm">{label}</Txt>
                          <Txt size="sm" tone="muted">{f.value}</Txt>
                        </View>
                      </Pressable>
                    );
                  })}
                </View>
              )}
            </Card>

            <Card tone="sunken">
              <Heading level={3}>Kept Private in Vault</Heading>
              {preview.shared_facts
                .filter((f) => !sharedKeys.has(f.key))
                .map((f) => (
                  <View key={`priv-${f.key}`} style={{ gap: 2 }}>
                    <Txt size="sm" weight="medium">{titleCase(factLabel(f.key))}</Txt>
                    <Txt size="xs" tone="muted">Not selected · stays in your vault</Txt>
                  </View>
                ))}
              {candidateFacts.map((f) => (
                <View key={`cand-${f.id}`} style={{ gap: 2 }}>
                  <Txt size="sm" weight="medium">{titleCase(factLabel(f.key))}</Txt>
                  <Txt size="xs" tone="muted">Unconfirmed · private and unshareable</Txt>
                </View>
              ))}
              <Txt size="xs" tone="muted">{DISCLOSURE_COPY.privacyBoundary}</Txt>
            </Card>

            <Card>
              <Field
                label="Your Question"
                value={question}
                onChangeText={setQuestion}
                placeholder="Type the exact question to ask the professional"
                multiline
                style={{ minHeight: 88, textAlignVertical: "top" }}
              />
              <Txt size="xs" tone="muted">
                {question.trim().length === 0
                  ? "A question is required before you can send."
                  : "This is exactly what will be asked."}
              </Txt>
              <Field
                label="Purpose"
                value={goal}
                onChangeText={setGoal}
                placeholder="Why you're contacting them"
              />
            </Card>

            <Card>
              <Heading level={3}>What Happens When You Confirm</Heading>
              <Txt size="sm">{`• ${DISCLOSURE_COPY.whatHappensRecipient(preview)}`}</Txt>
              <Txt size="sm">{`• ${DISCLOSURE_COPY.whatHappensScope(preview.jurisdiction)}`}</Txt>
              {budgetsAvailable(preview) ? (
                <Txt size="sm">{`• ${DISCLOSURE_COPY.whatHappensCap(preview.max_cost_usd_nanos)}`}</Txt>
              ) : (
                <ErrorText>{DISCLOSURE_COPY.missingBudgets}</ErrorText>
              )}
              {preview.preview_hash ? (
                <Txt size="xs" tone="subtle">{`Package hash: ${preview.preview_hash}`}</Txt>
              ) : null}
            </Card>

            <Txt size="sm" tone="muted" accessibilityLiveRegion="polite">
              {requestSummaryLine(preview, sharedKeys)}
            </Txt>

            <View style={{ gap: space[2] }}>
              <Button
                label={sending ? "Sending…" : DISCLOSURE_COPY.confirmAndSend}
                busy={sending}
                disabled={!canSend}
                onPress={() => void confirmAndSend()}
              />
              <Button
                label="Cancel"
                variant="secondary"
                disabled={sending}
                onPress={() => router.back()}
              />
            </View>
          </>
        ) : null}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
