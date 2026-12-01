// Document reading and anchor viewer: shows extracted document text with cited
// or found passages highlighted at their anchors, and lets the person confirm
// or reject candidate points found in the document.
import { useMemo, useState } from "react";
import { Pressable, ScrollView, Text, View } from "react-native";
import { Stack, useLocalSearchParams } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, type DocumentFact } from "@recourse/core/api";
import { pageLabel, segmentText } from "@recourse/core/documents";
import { friendlyError } from "@recourse/core/errors";
import { Button, Card, ErrorText, Heading, Loading, Txt } from "@/components/ui";
import { documentName } from "@/lib/documentNames";
import { keys, useDocumentFacts, useDocumentText } from "@/lib/queries";
import { font, space, text as textSize, TOUCH, usePalette } from "@/theme";

export default function DocumentViewerScreen() {
  const { matterId, documentId, anchorId } = useLocalSearchParams<{
    matterId: string;
    documentId: string;
    anchorId?: string;
  }>();
  const mId = String(matterId);
  const dId = String(documentId);
  const c = usePalette();
  const client = useQueryClient();
  const docText = useDocumentText(mId, dId);
  const docFacts = useDocumentFacts(mId, dId);
  const [activeAnchor, setActiveAnchor] = useState<string | null>(anchorId ? String(anchorId) : null);
  const [busyFactId, setBusyFactId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const title = documentName(dId) || "Document";

  const segments = useMemo(
    () => (docText.data ? segmentText(docText.data.text, docText.data.anchors) : []),
    [docText.data],
  );

  const activeAnchorObj = useMemo(
    () => docText.data?.anchors.find((a) => a.anchor_id === activeAnchor),
    [docText.data, activeAnchor],
  );

  const missingAnchor = Boolean(
    docText.data &&
      anchorId &&
      !docText.data.anchors.some((a) => a.anchor_id === String(anchorId) && a.in_text),
  );

  async function decide(fact: DocumentFact, decision: "confirm" | "reject") {
    setBusyFactId(fact.id);
    setError("");
    setNotice("");
    try {
      await api.decideDocumentFact(mId, fact.id, decision);
      setNotice(decision === "confirm" ? "Point confirmed." : "Point rejected. It will not be used.");
      await client.invalidateQueries({ queryKey: keys.documentFacts(mId, dId) });
      await client.invalidateQueries({ queryKey: keys.documents(mId) });
    } catch (e) {
      setError(friendlyError(e));
    } finally {
      setBusyFactId(null);
    }
  }

  if (docText.isPending) return <Loading label="Loading document text" />;

  const pageCount = docText.data?.page_count;
  const facts = docFacts.data ?? [];

  return (
    <ScrollView contentContainerStyle={{ padding: space[4], gap: space[4], paddingBottom: space[12] }}>
      <Stack.Screen options={{ title }} />
      <View style={{ gap: 2 }}>
        <Heading level={2}>{title}</Heading>
        <Txt tone="muted" size="sm">
          {pageCount ? `${pageCount} ${pageCount === 1 ? "page" : "pages"} · ` : ""}
          Only you can see this document.
        </Txt>
      </View>

      {missingAnchor ? (
        <Card tone="warning">
          <Txt size="sm" tone="warning">
            The cited passage is from an earlier version of this document, so it isn't marked here.
          </Txt>
        </Card>
      ) : null}

      {docText.data?.ocr_unverified ? (
        <Card tone="warning">
          <Txt size="sm" tone="warning">
            This text was read from an image and may contain mistakes.
          </Txt>
        </Card>
      ) : null}

      {activeAnchorObj ? (
        <Card tone="sunken">
          <Txt size="sm" weight="medium">
            {pageLabel(activeAnchorObj)
              ? `Highlighted Passage · ${pageLabel(activeAnchorObj)}`
              : "Highlighted Passage"}
          </Txt>
          <Txt size="sm" tone="muted">
            {docText.data?.text.slice(activeAnchorObj.start, activeAnchorObj.end)}
          </Txt>
        </Card>
      ) : null}

      {docText.error ? (
        <Card>
          <ErrorText>This document's text can't be shown here. It may still be checked or read.</ErrorText>
          <Button label="Try Again" variant="secondary" onPress={() => void docText.refetch()} />
        </Card>
      ) : (
        <Card>
          <Text
            selectable
            accessibilityLabel={`Text of ${title}`}
            style={{
              color: c.text,
              fontFamily: font.serif,
              fontSize: textSize.base,
              lineHeight: textSize.base * 1.6,
            }}
          >
            {segments.map((seg, i) =>
              seg.anchorId ? (
                <Text
                  key={`${seg.anchorId}-${i}`}
                  onPress={() => setActiveAnchor(seg.anchorId)}
                  style={{
                    backgroundColor: seg.anchorId === activeAnchor ? c.warningBg : c.surfaceSelected,
                    color: seg.anchorId === activeAnchor ? c.warningText : c.text,
                    fontFamily: seg.anchorId === activeAnchor ? font.serifSemibold : font.serif,
                  }}
                >
                  {seg.text}
                </Text>
              ) : (
                <Text key={`plain-${i}`}>{seg.text}</Text>
              ),
            )}
          </Text>
          {docText.data?.truncated ? (
            <Txt tone="muted" size="sm">Only the first part of this document is shown.</Txt>
          ) : null}
        </Card>
      )}

      {facts.length > 0 ? (
        <View style={{ gap: space[3] }}>
          <Heading level={3}>What Your Agent Found</Heading>
          <Txt tone="muted" size="sm">Nothing found in a document is used until you confirm it.</Txt>
          {notice ? <Txt tone="success" size="sm" accessibilityLiveRegion="polite">{notice}</Txt> : null}
          {error ? <ErrorText>{error}</ErrorText> : null}
          {facts.map((fact) => {
            const isSelected = Boolean(fact.anchor_id && fact.anchor_id === activeAnchor);
            const anchor = docText.data?.anchors.find((a) => a.anchor_id === fact.anchor_id);
            const pLabel = pageLabel(anchor);
            return (
              <Card key={fact.id} tone={isSelected ? "warning" : "default"}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`Highlight passage for: ${fact.assertion}`}
                  disabled={!fact.anchor_id}
                  onPress={() => {
                    if (fact.anchor_id) setActiveAnchor(fact.anchor_id);
                  }}
                  style={{ minHeight: TOUCH, justifyContent: "center", gap: space[1] }}
                >
                  <Txt>{fact.assertion}</Txt>
                  {fact.uncertainty ? <Txt tone="warning" size="sm">{fact.uncertainty}</Txt> : null}
                  <Txt tone="subtle" size="xs">
                    {[pLabel, fact.state === "confirmed" ? "Confirmed" : fact.state === "rejected" ? "Rejected" : "Candidate"]
                      .filter(Boolean)
                      .join(" · ")}
                  </Txt>
                </Pressable>
                {fact.state === "candidate" ? (
                  <View style={{ flexDirection: "row", gap: space[3] }}>
                    <Button
                      label="Confirm"
                      busy={busyFactId === fact.id}
                      disabled={busyFactId !== null}
                      onPress={() => void decide(fact, "confirm")}
                      style={{ flex: 1 }}
                    />
                    <Button
                      label="Reject"
                      variant="secondary"
                      disabled={busyFactId !== null}
                      onPress={() => void decide(fact, "reject")}
                      style={{ flex: 1 }}
                    />
                  </View>
                ) : null}
              </Card>
            );
          })}
        </View>
      ) : null}
    </ScrollView>
  );
}
