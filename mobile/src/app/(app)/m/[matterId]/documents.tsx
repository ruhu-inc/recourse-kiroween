// Documents on one matter: upload with a stable idempotency key (reused on
// retry after a dropped connection), show the scan and quarantine wait in plain
// words, and open any ready document at its text and anchors.
import { useState } from "react";
import { FlatList, Pressable, RefreshControl, View } from "react-native";
import { router, useLocalSearchParams } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { FileText, Upload } from "lucide-react-native";
import { ACCEPTED_DOCUMENT_HINT, api, type MatterDocument } from "@recourse/core/api";
import {
  createUploadIdempotencyKey,
  currentDocumentVersion,
  DOCUMENT_STATES,
  documentSizeLabel,
  documentTypeLabel,
  executeIdempotentUpload,
  READING_ELIGIBLE_STATES,
  type PendingDocumentUpload,
} from "@recourse/core/documents";
import { friendlyError } from "@recourse/core/errors";
import { Button, Card, Empty, ErrorText, Loading, Txt } from "@/components/ui";
import { documentName, rememberDocumentName } from "@/lib/documentNames";
import { pickDocumentFromDevice } from "@/lib/documentPicker";
import { keys, useMatterDocuments } from "@/lib/queries";
import { radius, space, TOUCH, usePalette } from "@/theme";

export default function MatterDocumentsScreen() {
  const { matterId } = useLocalSearchParams<{ matterId: string }>();
  const id = String(matterId);
  const c = usePalette();
  const client = useQueryClient();
  const docs = useMatterDocuments(id);
  const [pending, setPending] = useState<PendingDocumentUpload[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function runUpload(item: PendingDocumentUpload) {
    setError("");
    setNotice("");
    setPending((prev) =>
      prev.map((u) => (u.idempotencyKey === item.idempotencyKey ? { ...u, status: "uploading", error: null } : u)),
    );
    try {
      const result = await executeIdempotentUpload(api, item);
      rememberDocumentName(result.document.id, item.fileName);
      setPending((prev) => prev.filter((u) => u.idempotencyKey !== item.idempotencyKey));
      setNotice(
        result.deduplicated
          ? `${item.fileName} is already on this matter.`
          : `${item.fileName} uploaded. Every file is scanned before anything reads it.`,
      );
      await client.invalidateQueries({ queryKey: keys.documents(id) });
    } catch (e) {
      const msg = friendlyError(e);
      setPending((prev) =>
        prev.map((u) =>
          u.idempotencyKey === item.idempotencyKey ? { ...u, status: "failed", error: msg } : u,
        ),
      );
    }
  }

  async function addDocument() {
    setError("");
    setNotice("");
    const picked = await pickDocumentFromDevice();
    if (picked.status === "cancelled") return;
    if (picked.status === "unavailable" || picked.status === "unsupported") {
      setError(picked.reason);
      return;
    }
    const item: PendingDocumentUpload = {
      idempotencyKey: createUploadIdempotencyKey(),
      matterId: id,
      fileName: picked.file.name,
      contentType: picked.file.mimeType,
      file: picked.file.blob,
      status: "queued",
      error: null,
    };
    setPending((prev) => [item, ...prev]);
    await runUpload(item);
    await picked.file.cleanup?.();
  }

  function abandonUpload(key: string) {
    setPending((prev) => prev.filter((u) => u.idempotencyKey !== key));
  }

  if (docs.isPending) return <Loading label="Loading documents" />;
  const items = docs.data ?? [];

  return (
    <FlatList
      data={items}
      keyExtractor={(d) => d.id}
      contentContainerStyle={{ padding: space[4], gap: space[3], paddingBottom: space[12] }}
      refreshControl={<RefreshControl refreshing={docs.isRefetching} onRefresh={() => void docs.refetch()} />}
      ListHeaderComponent={
        <View style={{ gap: space[3], marginBottom: space[2] }}>
          <Txt tone="muted" size="sm">
            Documents added here stay private to your matter. Every file passes a safety scan before your agent reads it.
          </Txt>
          <Button
            label="Add Document"
            accessibilityLabel="Add a document from files"
            onPress={() => void addDocument()}
          />
          <Txt tone="subtle" size="xs">{ACCEPTED_DOCUMENT_HINT}</Txt>
          {notice ? <Txt tone="success" size="sm" accessibilityLiveRegion="polite">{notice}</Txt> : null}
          {error ? <ErrorText>{error}</ErrorText> : null}
          {docs.error ? (
            <View style={{ gap: space[2] }}>
              <ErrorText>{friendlyError(docs.error)}</ErrorText>
              <Button label="Try Again" variant="secondary" onPress={() => void docs.refetch()} />
            </View>
          ) : null}
          {pending.map((u) => (
            <Card key={u.idempotencyKey} tone={u.status === "failed" ? "warning" : "sunken"}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: space[2] }}>
                <Upload size={18} color={c.text} />
                <Txt weight="medium" style={{ flex: 1 }} numberOfLines={1}>{u.fileName}</Txt>
                <Txt size="sm" tone="muted">
                  {u.status === "uploading" ? "Uploading…" : u.status === "failed" ? "Failed" : "Queued"}
                </Txt>
              </View>
              {u.error ? <ErrorText>{u.error}</ErrorText> : null}
              {u.status === "failed" ? (
                <View style={{ flexDirection: "row", gap: space[3] }}>
                  <Button
                    label="Retry Upload"
                    variant="secondary"
                    accessibilityLabel={`Retry uploading ${u.fileName}`}
                    onPress={() => void runUpload(u)}
                    style={{ flex: 1 }}
                  />
                  <Button
                    label="Remove"
                    variant="link"
                    accessibilityLabel={`Remove failed upload ${u.fileName}`}
                    onPress={() => abandonUpload(u.idempotencyKey)}
                  />
                </View>
              ) : null}
            </Card>
          ))}
        </View>
      }
      ListEmptyComponent={
        <Empty title="No Documents Yet">
          Add a contract, letter or photo of paperwork so your agent can read it for this matter.
        </Empty>
      }
      renderItem={({ item }) => <DocumentRow matterId={id} doc={item} />}
    />
  );
}

function DocumentRow({ matterId, doc }: { matterId: string; doc: MatterDocument }) {
  const c = usePalette();
  const version = currentDocumentVersion(doc);
  const state = version ? DOCUMENT_STATES[version.state] : null;
  const canRead = Boolean(version && READING_ELIGIBLE_STATES.has(version.state));
  const title = documentName(doc.id) || documentTypeLabel(version?.detected_type);
  const tone =
    state?.tone === "ok"
      ? "success"
      : state?.tone === "warn"
        ? "warning"
        : state?.tone === "bad"
          ? "danger"
          : "muted";

  const metaParts: string[] = [];
  if (version?.detected_type) metaParts.push(documentTypeLabel(version.detected_type));
  if (version?.size_bytes != null) metaParts.push(documentSizeLabel(version.size_bytes));
  if (version?.page_count != null) {
    metaParts.push(`${version.page_count} ${version.page_count === 1 ? "page" : "pages"}`);
  }

  const content = (
    <Card>
      <View style={{ flexDirection: "row", alignItems: "center", gap: space[3] }}>
        <FileText size={20} color={c.text} />
        <View style={{ flex: 1, gap: 2 }}>
          <Txt weight="semibold" numberOfLines={1}>{title}</Txt>
          {metaParts.length > 0 ? <Txt tone="subtle" size="sm">{metaParts.join(" · ")}</Txt> : null}
        </View>
      </View>
      {state ? (
        <View style={{ gap: 2 }}>
          <Txt tone={tone} size="sm" weight="medium">{state.label}</Txt>
          <Txt tone="muted" size="sm">{state.detail}</Txt>
        </View>
      ) : null}
      {canRead ? (
        <Txt size="sm" weight="medium">Open Document</Txt>
      ) : null}
    </Card>
  );

  if (!canRead) return content;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Open ${title}, ${state?.label ?? "ready"}`}
      onPress={() => router.push(`/m/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(doc.id)}` as never)}
      style={({ pressed }) => ({
        minHeight: TOUCH,
        borderRadius: radius.lg,
        opacity: pressed ? 0.8 : 1,
      })}
    >
      {content}
    </Pressable>
  );
}
