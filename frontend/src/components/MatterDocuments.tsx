// The documents a person has added to a matter, with where each one is in its
// checks, in plain words. A document is only read by the agent once it has
// passed the safety scan and been extracted; until then it says so. Points the
// agent found in a document are suggestions the person confirms or rejects.
//
// Adding a file is the choice to rely on it: a clean file is read as uploaded
// with nothing more to do. Only a file with tracked changes or comments asks
// how to read it, once. Version numbers people see count files from 1.
import { useCallback, useEffect, useMemo, useState, type ChangeEvent, type DragEvent } from "react";
import { FileText, FileUp, Image as ImageIcon, Loader2, PanelRight, Trash2, Upload } from "lucide-react";
import {
  ACCEPTED_DOCUMENT_HINT,
  ACCEPTED_DOCUMENT_TYPES,
  type DocumentState,
  type MatterDocument,
} from "../lib/api";
import {
  documentName,
  documentTypeLabel,
  fileVersionLabel,
  readingViewLabel,
  readingViewPhrase,
  rememberDocumentName,
  unsupportedFeatureText,
} from "../lib/documentNames";
import {
  documentsExtendedApi,
  type ContractSetMemberRole,
  type ContractSetView,
  type DocumentReadingsCandidates,
  type DocumentReadingView,
  type DocumentsExtendedClient,
} from "../lib/documentsExtendedApi";
import { titleCase } from "../lib/titleCase";
import { useOpenDocument } from "./DocumentPane";
import { DocumentReview, type ReviewableDocument } from "./DocumentReview";
import { ReviewScopePicker } from "./ReviewScopePicker";

export interface PendingUpload { key: string; name: string; type: string }

const STATE: Record<DocumentState, { label: string; tone: "neutral" | "busy" | "ok" | "warn" | "bad"; detail: string }> = {
  uploading: { label: "Uploading", tone: "busy", detail: "Sending the file." },
  quarantined: { label: "Waiting for a safety scan", tone: "warn",
    detail: "Every file is scanned before anything reads it. Your agent can't use it yet." },
  scanning: { label: "Safety scan", tone: "busy", detail: "Checking the file before it is read." },
  extracting: { label: "Reading", tone: "busy", detail: "Extracting the text and clauses." },
  needs_confirmation: { label: "Needs your choice", tone: "warn", detail: "Choose how your agent reads this file first." },
  ready: { label: "Ready", tone: "ok", detail: "Your agent can use this document." },
  partial: { label: "Partly read", tone: "warn", detail: "Some pages could not be read. Your agent uses the rest." },
  rejected: { label: "Not accepted", tone: "bad", detail: "The file was not accepted." },
  failed: { label: "Could not be read", tone: "bad", detail: "Try a clearer copy, or a PDF or Word version." },
};

const READING_ELIGIBLE_STATES = new Set<DocumentState>(["ready", "partial", "needs_confirmation"]);
// Plain names for the parts of a grouped contract.
const ROLE_LABELS: Record<ContractSetMemberRole, string> = {
  main: "Main contract", schedule: "Schedule", amendment: "Amendment", side_letter: "Side letter",
};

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
  onAttach,
  extendedClient = documentsExtendedApi,
}: {
  matterId: string;
  documents: MatterDocument[];
  uploads: PendingUpload[];
  onChanged: () => void;
  // Adds files to the matter, as the composer's paperclip does.
  onAttach?: (files: File[]) => void;
  extendedClient?: DocExtendedClient;
}) {
  // The document open on the full-screen review, if any.
  const [reviewing, setReviewing] = useState<string | null>(null);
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
      setContractSetError("Choose at least one document for the group.");
      return;
    }
    const mainCount = selectedMembers.filter((m) => m.role === "main").length;
    if (mainCount !== 1) {
      setContractSetError("Mark exactly one document as the main contract.");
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
      {onAttach ? <DocumentDropZone onFiles={onAttach} /> : (
        <p className="muted">Attach a contract, letter or notice with the paperclip, and your agent will read it with you.</p>
      )}
    </>;
  }

  // Documents the agent has read, in list order: these open on the review screen.
  const reviewable: ReviewableDocument[] = documents.filter((d) => current(d)?.model_eligible).map((d) => {
    const v = current(d);
    return {
      id: d.id,
      name: documentName(d.id) ?? documentTypeLabel(v?.detected_type),
      details: [documentTypeLabel(v?.detected_type),
        v?.page_count ? `${v.page_count} ${v.page_count === 1 ? "page" : "pages"}` : null].filter(Boolean).join(" · "),
    };
  });

  return <>
    {reviewing && <DocumentReview
      matterId={matterId}
      documents={reviewable}
      startId={reviewing}
      onClose={() => setReviewing(null)}
      onChanged={onChanged}
    />}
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
          onReview={() => setReviewing(doc.id)}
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

    {(confirmedReadings.length >= 2 || contractSets.length > 0) && (
    <section className="contract-sets-panel" aria-label="Group related documents">
      <div className="panel-subtitle">{titleCase("Group related documents")}</div>
      <p className="muted small doc-step-note">
        When a contract comes in parts, such as schedules or a side letter, group them so they are read together.
      </p>
      {contractSetError && <p className="error small" role="alert">{contractSetError}</p>}

      {contractSets.length === 0 ? null : (
        <ul className="doc-list">
          {contractSets.map((cs, index) => (
            <li key={cs.id} className="doc-item" data-testid={`contract-set-${cs.id}`}>
              <span className="doc-text">
                <span className="doc-name">Group {index + 1}</span>
                <span className={`doc-state doc-state-${cs.state === "confirmed" ? "ok" : "warn"}`}>
                  {cs.state === "confirmed" ? "Confirmed" : cs.state === "unconfirmed" ? "Needs your confirmation" : cs.state.charAt(0).toUpperCase() + cs.state.slice(1).replaceAll("_", " ")}
                </span>
                <span className="muted small">
                  {cs.members.map((m) => `${ROLE_LABELS[m.role as ContractSetMemberRole] ?? m.role}${m.label ? ` (${m.label})` : ""}`).join(", ")}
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
                    {contractSetBusy === cs.id ? "Confirming…" : "Confirm group"}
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
          Group documents
        </button>
      )}

      {showContractSetForm && (
        <div className="contract-set-form" data-testid="contract-set-form">
          <p className="muted small">
            Mark one document as the main contract, and any schedules, amendments or side letters.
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
                          {ROLE_LABELS[role]}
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
              {contractSetBusy === "create" ? "Creating…" : "Create group"}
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
    )}

    <ReviewScopePicker
      matterId={matterId}
      documents={documents}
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
  onReview,
  onReadingsUpdated,
  onChanged,
}: {
  matterId: string;
  doc: MatterDocument;
  readingsCandidates: DocumentReadingsCandidates | null;
  extendedClient: DocExtendedClient;
  onReview: () => void;
  onReadingsUpdated: (next: DocumentReadingsCandidates) => void;
  onChanged: () => void;
}) {
  const version = current(doc);
  const state = version ? STATE[version.state] ?? STATE.failed : STATE.uploading;
  const openDocument = useOpenDocument();
  const [selectedView, setSelectedView] = useState<string>("");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const availableViews = useMemo(
    () => (readingsCandidates?.views ?? []).filter((v) => v.available),
    [readingsCandidates],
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
    fileVersionLabel(doc.versions.map((v) => v.id), version?.id ?? null),
  ].filter(Boolean).join(" · ");

  // Only a file with tracked changes or comments asks how to read it.
  const needsChoice = version?.state === "needs_confirmation";
  const chosen = (readingsCandidates?.readings ?? []).find((r) => r.state === "confirmed");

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

  // One step: record the chosen way of reading it and confirm it.
  async function handleChoose() {
    const candidates = readingsCandidates;
    if (!candidates || !candidates.extraction_hash || !candidates.revision_map_hash) {
      setError("This document isn't ready yet. Try again in a moment.");
      return;
    }
    const chosenView = availableViews.find((v) => v.view === selectedView) ?? availableViews[0];
    if (!chosenView) return;
    setBusy("choose");
    setError(null);
    try {
      const reading = await extendedClient.createReading(matterId, doc.id, {
        client_request_id: makeRequestId("rd"),
        view: chosenView.view,
        expected_extraction_hash: candidates.extraction_hash,
        expected_revision_map_hash: candidates.revision_map_hash,
        selected_revision_ids: chosenView.requires_revision_selection
          ? chosenView.selectable_revision_ids
          : [],
      });
      if (reading.state !== "confirmed") {
        await extendedClient.confirmReading(matterId, doc.id, reading.id, reading.revision);
      }
      onReadingsUpdated(await extendedClient.listReadings(matterId, doc.id));
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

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
        {state.tone !== "ok" && !needsChoice && <span className="muted small">{version?.state_reason && state.tone === "bad"
          ? `${state.detail} (${version.state_reason.replaceAll("_", " ")})` : state.detail}</span>}
        {chosen && chosen.view !== "as_authored" && (
          <span className="muted small">Read {readingViewPhrase(chosen.view)}.</span>
        )}

        {needsChoice && (
          <div className="fact candidate" data-testid={`doc-reading-choice-${doc.id}`}>
            <span className="small">
              This file has tracked changes or comments, so choose how your agent reads it.
            </span>
            {readingsCandidates === null && <span className="muted small">Loading…</span>}
            {readingsCandidates && readingsCandidates.unsupported_features.length > 0 && (
              <span className="small" role="status">
                Your agent can't read this file reliably:{" "}
                {readingsCandidates.unsupported_features.map(unsupportedFeatureText).join("; ")}.
                Accept or reject the changes in Word, then replace the file.
              </span>
            )}
            {readingsCandidates && readingsCandidates.unsupported_features.length === 0
              && availableViews.length === 0 && (
              <span className="small" role="status">
                Your agent can't read this file as it is. Accept or reject the changes in Word, then replace the file.
              </span>
            )}
            {readingsCandidates && readingsCandidates.unsupported_features.length === 0
              && availableViews.length > 0 && (
              <div className="fact-actions">
                {availableViews.length === 1 ? (
                  <span className="small">Your agent can read it {readingViewPhrase(availableViews[0].view)}.</span>
                ) : (
                  <select
                    aria-label={`How to read ${name}`}
                    value={selectedView}
                    onChange={(e) => setSelectedView(e.target.value)}
                  >
                    {availableViews.map((v) => (
                      <option key={v.view} value={v.view}>{readingViewLabel(v.view)}</option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  className="primary"
                  disabled={busy !== null}
                  onClick={() => void handleChoose()}
                >
                  {busy === "choose" ? "Saving…" : titleCase("Read it this way")}
                </button>
              </div>
            )}
          </div>
        )}

        <div className="fact-actions">
          {version?.model_eligible && (
            <button type="button" className="link-btn" onClick={onReview}>
              Review what your agent found
            </button>
          )}
          {version?.model_eligible && openDocument && (
            <button type="button" className="link-btn" onClick={() => openDocument({ documentId: doc.id })}>
              <PanelRight size={12} aria-hidden="true" /> Open beside chat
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

        {error && <p className="error small" role="alert">{error}</p>}
      </span>
    </li>
  );
}

// The empty Documents tab: drop files here or choose them, the same way the
// paperclip adds them.
function DocumentDropZone({ onFiles }: { onFiles: (files: File[]) => void }) {
  const [over, setOver] = useState(false);
  const carriesFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
  return (
    <label
      className={over ? "doc-drop over" : "doc-drop"}
      onDragOver={(e) => { if (!carriesFiles(e)) return; e.preventDefault(); e.stopPropagation(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        if (!carriesFiles(e)) return;
        e.preventDefault(); e.stopPropagation(); setOver(false);
        const files = Array.from(e.dataTransfer.files);
        if (files.length) onFiles(files);
      }}
    >
      <FileUp size={22} strokeWidth={1.75} aria-hidden="true" />
      <span className="doc-drop-title">Drop a contract, letter or notice here</span>
      <span className="doc-drop-hint">or choose a file · {ACCEPTED_DOCUMENT_HINT}</span>
      <span className="doc-drop-hint">Each file is checked for safety, then your agent reads it as you uploaded it. You confirm each point it finds.</span>
      <input
        type="file"
        multiple
        accept={ACCEPTED_DOCUMENT_TYPES}
        className="sr-only"
        aria-label="Add documents"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = "";
          if (files.length) onFiles(files);
        }}
      />
    </label>
  );
}
