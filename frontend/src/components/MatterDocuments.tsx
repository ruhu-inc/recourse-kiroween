// The documents a person has added to a matter, with where each one is in its
// checks, in plain words. A document is only read by the agent once it has
// passed the safety scan and been extracted; until then it says so. Points the
// agent found in a document are suggestions the person confirms or rejects.
import { useCallback, useEffect, useMemo, useState, type ChangeEvent } from "react";
import { FileText, Image as ImageIcon, Loader2, Trash2, Upload } from "lucide-react";
import {
  ACCEPTED_DOCUMENT_TYPES,
  api,
  type DocumentFact,
  type DocumentState,
  type MatterDocument,
} from "../lib/api";
import {
  documentName,
  documentTypeLabel,
  readingLabel,
  readingViewLabel,
  rememberDocumentName,
} from "../lib/documentNames";
import {
  documentsExtendedApi,
  type ContractSetMemberRole,
  type ContractSetView,
  type DocumentReadingsCandidates,
  type DocumentReadingView,
  type DocumentsExtendedClient,
} from "../lib/documentsExtendedApi";
import { AnchorViewer } from "./AnchorViewer";
import { ReviewScopePicker } from "./ReviewScopePicker";

export interface PendingUpload { key: string; name: string; type: string }

const STATE: Record<DocumentState, { label: string; tone: "neutral" | "busy" | "ok" | "warn" | "bad"; detail: string }> = {
  uploading: { label: "Uploading", tone: "busy", detail: "Sending the file." },
  quarantined: { label: "Waiting for a safety scan", tone: "warn",
    detail: "Every file is scanned before anything reads it. Your agent can't use it yet." },
  scanning: { label: "Safety scan", tone: "busy", detail: "Checking the file before it is read." },
  extracting: { label: "Reading", tone: "busy", detail: "Extracting the text and clauses." },
  needs_confirmation: { label: "Needs your check", tone: "warn", detail: "Confirm what was read before your agent relies on it." },
  ready: { label: "Ready", tone: "ok", detail: "Your agent can use this document." },
  partial: { label: "Partly read", tone: "warn", detail: "Some pages could not be read. Your agent uses the rest." },
  rejected: { label: "Not accepted", tone: "bad", detail: "The file was not accepted." },
  failed: { label: "Could not be read", tone: "bad", detail: "Try a clearer copy, or a PDF or Word version." },
};

const READING_ELIGIBLE_STATES = new Set<DocumentState>(["ready", "partial", "needs_confirmation"]);

const CONTRACT_ROLES: ContractSetMemberRole[] = ["main", "schedule", "amendment", "side_letter"];

function current(doc: MatterDocument) {
  return doc.versions.find((v) => v.id === doc.current_version_id) ?? doc.versions[doc.versions.length - 1];
}

function sizeLabel(bytes: number) {
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

function makeRequestId(prefix: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}_${crypto.randomUUID()}`;
  }
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

function errorText(err: unknown): string {
  if (err instanceof Error && err.message) return err.message;
  return String(err);
}

type DocExtendedClient = Pick<
  DocumentsExtendedClient,
  | "deleteDocument"
  | "replaceDocument"
  | "listReadings"
  | "createReading"
  | "confirmReading"
  | "listContractSets"
  | "createContractSet"
  | "confirmContractSet"
>;

export function MatterDocuments({
  matterId,
  documents,
  uploads,
  onChanged,
  extendedClient = documentsExtendedApi,
}: {
  matterId: string;
  documents: MatterDocument[];
  uploads: PendingUpload[];
  onChanged: () => void;
  extendedClient?: DocExtendedClient;
}) {
  const [readingsByDoc, setReadingsByDoc] = useState<Record<string, DocumentReadingsCandidates>>({});
  const [contractSets, setContractSets] = useState<ContractSetView[]>([]);
  const [contractSetError, setContractSetError] = useState<string | null>(null);
  const [contractSetBusy, setContractSetBusy] = useState<string | null>(null);
  const [showContractSetForm, setShowContractSetForm] = useState(false);
  const [memberDrafts, setMemberDrafts] = useState<
    Record<string, { included: boolean; role: ContractSetMemberRole; label: string }>
  >({});
  const [refreshTick, setRefreshTick] = useState(0);

  const docIdsKey = useMemo(
    () =>
      documents
        .map((d) => `${d.id}:${d.current_version_id ?? ""}:${current(d)?.state ?? ""}`)
        .join("|"),
    [documents],
  );

  const reloadMeta = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    if (documents.length === 0) {
      setReadingsByDoc({});
      setContractSets([]);
      return;
    }
    let active = true;
    const eligibleDocs = documents.filter((doc) => {
      const v = current(doc);
      return Boolean(v && READING_ELIGIBLE_STATES.has(v.state));
    });

    void Promise.all(
      eligibleDocs.map(async (doc) => {
        try {
          const data = await extendedClient.listReadings(matterId, doc.id);
          return [doc.id, data] as const;
        } catch {
          return null;
        }
      }),
    ).then((entries) => {
      if (!active) return;
      const next: Record<string, DocumentReadingsCandidates> = {};
      for (const entry of entries) {
        if (entry) next[entry[0]] = entry[1];
      }
      setReadingsByDoc(next);
    });

    void extendedClient
      .listContractSets(matterId)
      .then((res) => {
        if (active) setContractSets(res.contract_sets);
      })
      .catch(() => {
        if (active) setContractSets([]);
      });

    return () => {
      active = false;
    };
  }, [matterId, docIdsKey, refreshTick, extendedClient, documents]);

  const confirmedReadings = useMemo(() => {
    const out: Array<{ docId: string; docLabel: string; reading: DocumentReadingView }> = [];
    for (const doc of documents) {
      const candidates = readingsByDoc[doc.id];
      if (!candidates) continue;
      const version = current(doc);
      const docLabel = documentName(doc.id) ?? documentTypeLabel(version?.detected_type);
      for (const reading of candidates.readings) {
        if (reading.state === "confirmed") {
          out.push({ docId: doc.id, docLabel, reading });
        }
      }
    }
    return out;
  }, [documents, readingsByDoc]);

  const availableReadingIds = useMemo(
    () => confirmedReadings.map((item) => item.reading.id),
    [confirmedReadings],
  );

  const readingLabels = useMemo(
    () =>
      Object.fromEntries(
        confirmedReadings.map(({ docLabel, reading }) => [
          reading.id,
          readingLabel(docLabel, reading.view, reading.revision),
        ]),
      ),
    [confirmedReadings],
  );

  const availableContractSetId = useMemo(() => {
    const confirmed = contractSets.filter((cs) => cs.state === "confirmed");
    return confirmed.length > 0 ? confirmed[confirmed.length - 1].id : null;
  }, [contractSets]);

  function openNewContractSetForm() {
    const nextDrafts: Record<
      string,
      { included: boolean; role: ContractSetMemberRole; label: string }
    > = {};
    confirmedReadings.forEach((item, index) => {
      nextDrafts[item.reading.id] = {
        included: true,
        role: index === 0 ? "main" : "schedule",
        label: "",
      };
    });
    setMemberDrafts(nextDrafts);
    setContractSetError(null);
    setShowContractSetForm(true);
  }

  async function handleCreateContractSet() {
    const selectedMembers = confirmedReadings
      .filter((item) => memberDrafts[item.reading.id]?.included)
      .map((item) => {
        const draft = memberDrafts[item.reading.id];
        return {
          reading_version_id: item.reading.id,
          role: draft.role,
          label: draft.label.trim() || null,
        };
      });

    if (selectedMembers.length === 0) {
      setContractSetError("Select at least one confirmed reading for the contract set.");
      return;
    }
    const mainCount = selectedMembers.filter((m) => m.role === "main").length;
    if (mainCount !== 1) {
      setContractSetError("A contract set must designate exactly one reading as main.");
      return;
    }

    setContractSetBusy("create");
    setContractSetError(null);
    try {
      const created = await extendedClient.createContractSet(matterId, {
        client_request_id: makeRequestId("cs"),
        members: selectedMembers,
      });
      setContractSets((prev) => [...prev.filter((cs) => cs.id !== created.id), created]);
      setShowContractSetForm(false);
      onChanged();
      reloadMeta();
    } catch (err) {
      setContractSetError(errorText(err));
    } finally {
      setContractSetBusy(null);
    }
  }

  async function handleConfirmContractSet(cs: ContractSetView) {
    setContractSetBusy(cs.id);
    setContractSetError(null);
    try {
      const confirmed = await extendedClient.confirmContractSet(matterId, cs.id, cs.revision);
      setContractSets((prev) => prev.map((row) => (row.id === confirmed.id ? confirmed : row)));
      onChanged();
      reloadMeta();
    } catch (err) {
      setContractSetError(errorText(err));
    } finally {
      setContractSetBusy(null);
    }
  }

  if (documents.length === 0 && uploads.length === 0) {
    return <>
      <div className="panel-subtitle">Documents</div>
      <p className="muted">Attach a contract, letter or notice with the paperclip, and your agent will read it with you.</p>
    </>;
  }

  return <>
    <div className="panel-subtitle">Documents</div>
    <ul className="doc-list">
      {uploads.map((u) => (
        <li key={u.key} className="doc-item">
          <DocIcon type={u.type} />
          <span className="doc-text">
            <span className="doc-name">{u.name}</span>
            <span className="doc-state doc-state-busy"><Loader2 size={12} className="spin" aria-hidden="true" /> Uploading</span>
          </span>
        </li>
      ))}
      {documents.map((doc) => (
        <DocumentRow
          key={doc.id}
          matterId={matterId}
          doc={doc}
          readingsCandidates={readingsByDoc[doc.id] ?? null}
          extendedClient={extendedClient}
          onReadingsUpdated={(next) => {
            setReadingsByDoc((prev) => ({ ...prev, [doc.id]: next }));
            reloadMeta();
          }}
          onChanged={() => {
            onChanged();
            reloadMeta();
          }}
        />
      ))}
    </ul>

    <section className="contract-sets-panel" aria-label="Contract sets">
      <div className="panel-subtitle">Contract Sets</div>
      {contractSetError && <p className="error small" role="alert">{contractSetError}</p>}

      {contractSets.length === 0 ? (
        <p className="muted small">
          {confirmedReadings.length > 0
            ? "Combine confirmed document readings into a contract set before advice."
            : "Confirm at least one document reading to create a contract set."}
        </p>
      ) : (
        <ul className="doc-list">
          {contractSets.map((cs, index) => (
            <li key={cs.id} className="doc-item" data-testid={`contract-set-${cs.id}`}>
              <span className="doc-text">
                <span className="doc-name" title={`Contract set ${cs.id}, revision ${cs.revision}`}>
                  Contract set {index + 1}
                  {cs.revision > 1 && <span className="muted small"> · version {cs.revision}</span>}
                </span>
                <span className={`doc-state doc-state-${cs.state === "confirmed" ? "ok" : "warn"}`}>
                  {cs.state === "confirmed" ? "Confirmed" : cs.state === "unconfirmed" ? "Needs your confirmation" : cs.state.charAt(0).toUpperCase() + cs.state.slice(1).replaceAll("_", " ")}
                </span>
                <span className="muted small">
                  {cs.members.map((m) => `${m.role}${m.label ? ` (${m.label})` : ""}`).join(", ")}
                </span>
                {cs.gaps.length > 0 && (
                  <span className="muted small">
                    Missing references: {cs.gaps.map((g) => g.label).join(", ")}
                  </span>
                )}
                {cs.unresolved_conflicts.length > 0 && (
                  <span className="muted small">
                    Unresolved conflicts: {cs.unresolved_conflicts.map((c) => c.statement).join(", ")}
                  </span>
                )}
                {cs.state === "unconfirmed" && (
                  <button
                    type="button"
                    className="primary"
                    disabled={contractSetBusy === cs.id}
                    onClick={() => void handleConfirmContractSet(cs)}
                  >
                    {contractSetBusy === cs.id ? "Confirming…" : "Confirm contract set"}
                  </button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}

      {confirmedReadings.length > 0 && !showContractSetForm && (
        <button
          type="button"
          className="secondary"
          disabled={contractSetBusy !== null}
          onClick={openNewContractSetForm}
        >
          New contract set
        </button>
      )}

      {showContractSetForm && (
        <div className="contract-set-form" data-testid="contract-set-form">
          <p className="muted small">
            Assign one confirmed reading as main and any schedules, amendments or side letters.
          </p>
          {confirmedReadings.map(({ docLabel, reading }) => {
            const draft = memberDrafts[reading.id] ?? {
              included: true,
              role: "schedule" as ContractSetMemberRole,
              label: "",
            };
            return (
              <div key={reading.id} className="fact">
                <label className="scope-option">
                  <input
                    type="checkbox"
                    checked={draft.included}
                    onChange={(e) =>
                      setMemberDrafts((prev) => ({
                        ...prev,
                        [reading.id]: { ...draft, included: e.target.checked },
                      }))
                    }
                  />
                  <span>
                    {docLabel} ({readingViewLabel(reading.view)})
                  </span>
                </label>
                {draft.included && (
                  <div className="fact-actions">
                    <select
                      aria-label={`Role for ${docLabel}`}
                      value={draft.role}
                      onChange={(e) =>
                        setMemberDrafts((prev) => ({
                          ...prev,
                          [reading.id]: {
                            ...draft,
                            role: e.target.value as ContractSetMemberRole,
                          },
                        }))
                      }
                    >
                      {CONTRACT_ROLES.map((role) => (
                        <option key={role} value={role}>
                          {role.replaceAll("_", " ")}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      aria-label={`Label for ${docLabel}`}
                      placeholder="Optional label (e.g. Schedule A)"
                      value={draft.label}
                      onChange={(e) =>
                        setMemberDrafts((prev) => ({
                          ...prev,
                          [reading.id]: { ...draft, label: e.target.value },
                        }))
                      }
                    />
                  </div>
                )}
              </div>
            );
          })}
          <div className="fact-actions">
            <button
              type="button"
              className="primary"
              disabled={contractSetBusy === "create"}
              onClick={() => void handleCreateContractSet()}
            >
              {contractSetBusy === "create" ? "Creating…" : "Create contract set"}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={contractSetBusy === "create"}
              onClick={() => setShowContractSetForm(false)}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
    </section>

    <ReviewScopePicker
      matterId={matterId}
      documents={documents}
      availableReadingIds={availableReadingIds}
      readingLabels={readingLabels}
      availableContractSetId={availableContractSetId}
    />
  </>;
}

function DocIcon({ type }: { type: string | null | undefined }) {
  const Icon = type?.startsWith("image/") ? ImageIcon : FileText;
  return <span className="doc-icon" aria-hidden="true"><Icon size={18} /></span>;
}

function DocumentRow({
  matterId,
  doc,
  readingsCandidates,
  extendedClient,
  onReadingsUpdated,
  onChanged,
}: {
  matterId: string;
  doc: MatterDocument;
  readingsCandidates: DocumentReadingsCandidates | null;
  extendedClient: DocExtendedClient;
  onReadingsUpdated: (next: DocumentReadingsCandidates) => void;
  onChanged: () => void;
}) {
  const version = current(doc);
  const state = version ? STATE[version.state] ?? STATE.failed : STATE.uploading;
  const [facts, setFacts] = useState<DocumentFact[] | null>(null);
  const [open, setOpen] = useState(false);
  const [readingsOpen, setReadingsOpen] = useState(false);
  const [localReadings, setLocalReadings] = useState<DocumentReadingsCandidates | null>(
    readingsCandidates,
  );
  const [selectedView, setSelectedView] = useState<string>("");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [inspectingAnchorId, setInspectingAnchorId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (readingsCandidates) {
      setLocalReadings(readingsCandidates);
    }
  }, [readingsCandidates]);

  const effectiveReadings = localReadings ?? readingsCandidates;
  const availableViews = useMemo(
    () => (effectiveReadings?.views ?? []).filter((v) => v.available),
    [effectiveReadings],
  );

  useEffect(() => {
    if (availableViews.length > 0 && !availableViews.some((v) => v.view === selectedView)) {
      setSelectedView(availableViews[0].view);
    }
  }, [availableViews, selectedView]);

  const name = documentName(doc.id) ?? documentTypeLabel(version?.detected_type);
  const details = [
    documentTypeLabel(version?.detected_type),
    version?.page_count ? `${version.page_count} ${version.page_count === 1 ? "page" : "pages"}` : null,
    version ? sizeLabel(version.size_bytes) : null,
  ].filter(Boolean).join(" · ");

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && facts === null) {
      try { setFacts((await api.documentFacts(matterId, doc.id)).facts); }
      catch (e) { setError(errorText(e)); }
    }
  }

  async function toggleReadings() {
    const next = !readingsOpen;
    setReadingsOpen(next);
    if (next) {
      setBusy("readings-load");
      setError(null);
      try {
        const data = await extendedClient.listReadings(matterId, doc.id);
        setLocalReadings(data);
        onReadingsUpdated(data);
      } catch (e) {
        setError(errorText(e));
      } finally {
        setBusy(null);
      }
    }
  }

  async function decide(fact: DocumentFact, decision: "confirm" | "reject") {
    setBusy(fact.id); setError(null);
    try {
      const updated = await api.decideDocumentFact(matterId, fact.id, decision);
      setFacts((all) => all?.map((f) => (f.id === updated.id ? updated : f)) ?? null);
      onChanged();
    } catch (e) { setError(errorText(e)); }
    finally { setBusy(null); }
  }

  async function handleDelete() {
    setBusy("delete");
    setError(null);
    try {
      await extendedClient.deleteDocument(matterId, doc.id);
      setConfirmingDelete(false);
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleReplaceFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setBusy("replace");
    setError(null);
    try {
      await extendedClient.replaceDocument(matterId, doc.id, file);
      if (file.name) rememberDocumentName(doc.id, file.name);
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleCreateReading() {
    if (!effectiveReadings || !effectiveReadings.extraction_hash || !effectiveReadings.revision_map_hash) {
      setError("Document extraction is not ready for reading selection yet.");
      return;
    }
    const chosen = availableViews.find((v) => v.view === selectedView);
    if (!chosen) {
      setError("Choose an available reading view first.");
      return;
    }
    setBusy("create-reading");
    setError(null);
    try {
      await extendedClient.createReading(matterId, doc.id, {
        client_request_id: makeRequestId("rd"),
        view: chosen.view,
        expected_extraction_hash: effectiveReadings.extraction_hash,
        expected_revision_map_hash: effectiveReadings.revision_map_hash,
        selected_revision_ids: chosen.requires_revision_selection
          ? chosen.selectable_revision_ids
          : [],
      });
      const refreshed = await extendedClient.listReadings(matterId, doc.id);
      setLocalReadings(refreshed);
      onReadingsUpdated(refreshed);
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function handleConfirmReading(reading: DocumentReadingView) {
    setBusy(`confirm-reading:${reading.id}`);
    setError(null);
    try {
      await extendedClient.confirmReading(matterId, doc.id, reading.id, reading.revision);
      const refreshed = await extendedClient.listReadings(matterId, doc.id);
      setLocalReadings(refreshed);
      onReadingsUpdated(refreshed);
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  const candidates = facts?.filter((f) => f.state === "candidate") ?? [];
  const confirmed = facts?.filter((f) => f.state === "confirmed") ?? [];
  const canInspectReadings = Boolean(version && READING_ELIGIBLE_STATES.has(version.state));

  return (
    <li className="doc-item" data-testid={`document-row-${doc.id}`}>
      <DocIcon type={version?.detected_type} />
      <span className="doc-text">
        <span className="doc-name" title={name}>{name}</span>
        <span className="muted small">{details}</span>
        <span className={`doc-state doc-state-${state.tone}`} title={state.detail}>
          {state.tone === "busy" && <Loader2 size={12} className="spin" aria-hidden="true" />}
          {state.label}
        </span>
        {state.tone !== "ok" && <span className="muted small">{version?.state_reason && state.tone === "bad"
          ? `${state.detail} (${version.state_reason.replaceAll("_", " ")})` : state.detail}</span>}

        <div className="fact-actions">
          {version?.model_eligible && (
            <button type="button" className="link-btn" aria-expanded={open} onClick={toggle}>
              {open ? "Hide what your agent found" : "What your agent found"}
            </button>
          )}
          {canInspectReadings && (
            <button
              type="button"
              className="link-btn"
              aria-expanded={readingsOpen}
              onClick={() => void toggleReadings()}
            >
              {readingsOpen ? "Hide readings" : "Readings"}
            </button>
          )}
          <label className="link-btn">
            <Upload size={12} aria-hidden="true" />{" "}
            {busy === "replace" ? "Replacing…" : "Replace file"}
            <input
              type="file"
              accept={ACCEPTED_DOCUMENT_TYPES}
              aria-label={`Replace ${name}`}
              disabled={busy !== null}
              onChange={(e) => void handleReplaceFile(e)}
              style={{ display: "none" }}
            />
          </label>
          {!confirmingDelete && (
            <button
              type="button"
              className="link-btn"
              disabled={busy !== null}
              onClick={() => setConfirmingDelete(true)}
            >
              <Trash2 size={12} aria-hidden="true" /> Delete
            </button>
          )}
        </div>

        {confirmingDelete && (
          <div className="fact candidate" role="alertdialog" aria-label={`Confirm delete ${name}`}>
            <span className="small">Delete this document permanently?</span>
            <div className="fact-actions">
              <button
                type="button"
                className="primary"
                disabled={busy === "delete"}
                onClick={() => void handleDelete()}
              >
                {busy === "delete" ? "Deleting…" : "Confirm delete"}
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy === "delete"}
                onClick={() => setConfirmingDelete(false)}
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {error && !open && <p className="error small" role="alert">{error}</p>}

        {readingsOpen && (
          <div className="doc-facts" data-testid={`doc-readings-${doc.id}`}>
            {busy === "readings-load" && !effectiveReadings && (
              <p className="muted small">Loading readings…</p>
            )}
            {effectiveReadings && (
              <>
                {effectiveReadings.unsupported_features.length > 0 && (
                  <p className="error small" role="status">
                    Unsupported features block confirmation:{" "}
                    {effectiveReadings.unsupported_features.join(", ")}
                  </p>
                )}
                {effectiveReadings.omitted_features.length > 0 && (
                  <p className="muted small">
                    Omitted features: {effectiveReadings.omitted_features.join(", ")}
                  </p>
                )}

                {effectiveReadings.readings.length === 0 ? (
                  <p className="muted small">No readings recorded for this document yet.</p>
                ) : (
                  effectiveReadings.readings.map((r) => (
                    <div key={r.id} className="fact">
                      <span className="fact-value">
                        {readingViewLabel(r.view)}
                        {r.revision > 1 && <span className="muted small"> · version {r.revision}</span>}
                      </span>
                      <span className={r.confirmed ? "badge verified" : "badge"}>
                        {r.confirmed ? "Confirmed" : r.state === "unconfirmed" ? "Needs your confirmation" : r.state.replaceAll("_", " ")}
                      </span>
                      {r.state === "unconfirmed" && r.unsupported_features.length === 0 && (
                        <button
                          type="button"
                          className="primary"
                          disabled={busy === `confirm-reading:${r.id}`}
                          onClick={() => void handleConfirmReading(r)}
                        >
                          {busy === `confirm-reading:${r.id}` ? "Confirming…" : "Confirm reading"}
                        </button>
                      )}
                    </div>
                  ))
                )}

                {effectiveReadings.ready_for_selection && availableViews.length > 0 && (
                  <div className="fact-actions">
                    <select
                      aria-label={`Reading view for ${name}`}
                      value={selectedView}
                      onChange={(e) => setSelectedView(e.target.value)}
                    >
                      {effectiveReadings.views.map((v) => (
                        <option key={v.view} value={v.view} disabled={!v.available}>
                          {readingViewLabel(v.view)}
                          {!v.available && v.reason ? ` (${v.reason.replaceAll("_", " ")})` : ""}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy === "create-reading" || !selectedView}
                      onClick={() => void handleCreateReading()}
                    >
                      {busy === "create-reading" ? "Creating…" : "Create reading"}
                    </button>
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {open && <div className="doc-facts">
          {error && <p className="error" role="alert">{error}</p>}
          {facts === null && !error && <p className="muted small">Loading…</p>}
          {facts && facts.length === 0 && <p className="muted small">Nothing to confirm from this document yet.</p>}
          {candidates.map((f) => (
            <div key={f.id} className="fact candidate">
              <span className="fact-value">{f.assertion}</span>
              {f.uncertainty && <span className="muted small">{f.uncertainty}</span>}
              <div className="fact-actions">
                <button className="primary" disabled={busy === f.id} onClick={() => decide(f, "confirm")}>Confirm</button>
                <button className="secondary" disabled={busy === f.id} onClick={() => decide(f, "reject")}>Reject</button>
                {f.anchor_id && (
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() =>
                      setInspectingAnchorId((prev) => (prev === f.anchor_id ? null : f.anchor_id))
                    }
                  >
                    {inspectingAnchorId === f.anchor_id ? "Hide quote" : "View quote"}
                  </button>
                )}
              </div>
              {f.anchor_id && inspectingAnchorId === f.anchor_id && (
                <AnchorViewer
                  matterId={matterId}
                  anchorId={f.anchor_id}
                  onClose={() => setInspectingAnchorId(null)}
                />
              )}
            </div>
          ))}
          {confirmed.map((f) => (
            <div key={f.id} className="fact">
              <span className="fact-value">{f.assertion}</span>
              <span className="badge verified">Confirmed</span>
              {f.anchor_id && (
                <button
                  type="button"
                  className="link-btn"
                  onClick={() =>
                    setInspectingAnchorId((prev) => (prev === f.anchor_id ? null : f.anchor_id))
                  }
                >
                  {inspectingAnchorId === f.anchor_id ? "Hide quote" : "View quote"}
                </button>
              )}
              {f.anchor_id && inspectingAnchorId === f.anchor_id && (
                <AnchorViewer
                  matterId={matterId}
                  anchorId={f.anchor_id}
                  onClose={() => setInspectingAnchorId(null)}
                />
              )}
            </div>
          ))}
        </div>}
      </span>
    </li>
  );
}
