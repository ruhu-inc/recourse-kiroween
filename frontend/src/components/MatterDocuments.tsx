// The documents a person has added to a matter, with where each one is in its
// checks, in plain words. A document is only read by the agent once it has
// passed the safety scan and been extracted; until then it says so. Points the
// agent found in a document are suggestions the person confirms or rejects.
import { useState } from "react";
import { FileText, Image as ImageIcon, Loader2 } from "lucide-react";
import { api, type DocumentFact, type DocumentState, type MatterDocument } from "../lib/api";
import { documentName, documentTypeLabel } from "../lib/documentNames";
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

function current(doc: MatterDocument) {
  return doc.versions.find((v) => v.id === doc.current_version_id) ?? doc.versions[doc.versions.length - 1];
}

function sizeLabel(bytes: number) {
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

export function MatterDocuments({ matterId, documents, uploads, onChanged }: {
  matterId: string;
  documents: MatterDocument[];
  uploads: PendingUpload[];
  onChanged: () => void;
}) {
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
      {documents.map((doc) => <DocumentRow key={doc.id} matterId={matterId} doc={doc} onChanged={onChanged} />)}
    </ul>
    <ReviewScopePicker matterId={matterId} documents={documents} />
  </>;
}

function DocIcon({ type }: { type: string | null | undefined }) {
  const Icon = type?.startsWith("image/") ? ImageIcon : FileText;
  return <span className="doc-icon" aria-hidden="true"><Icon size={18} /></span>;
}

function DocumentRow({ matterId, doc, onChanged }: { matterId: string; doc: MatterDocument; onChanged: () => void }) {
  const version = current(doc);
  const state = version ? STATE[version.state] ?? STATE.failed : STATE.uploading;
  const [facts, setFacts] = useState<DocumentFact[] | null>(null);
  const [open, setOpen] = useState(false);
  const [inspectingAnchorId, setInspectingAnchorId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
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
      catch (e) { setError(String(e)); }
    }
  }
  async function decide(fact: DocumentFact, decision: "confirm" | "reject") {
    setBusy(fact.id); setError(null);
    try {
      const updated = await api.decideDocumentFact(matterId, fact.id, decision);
      setFacts((all) => all?.map((f) => (f.id === updated.id ? updated : f)) ?? null);
      onChanged();
    } catch (e) { setError(String(e)); }
    finally { setBusy(null); }
  }
  const candidates = facts?.filter((f) => f.state === "candidate") ?? [];
  const confirmed = facts?.filter((f) => f.state === "confirmed") ?? [];
  return (
    <li className="doc-item">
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
        {version?.model_eligible && (
          <button className="link-btn" aria-expanded={open} onClick={toggle}>
            {open ? "Hide what your agent found" : "What your agent found"}
          </button>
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
