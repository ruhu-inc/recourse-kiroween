// Guarded recipient shared-documents viewer.
// Calls POST /v1/recipients/{recipient_agent_id}/shared-documents/read behind
// the server's exact conflict-screening and client-consent gate. Never exposes
// storage references or signed URLs, and stops immediately on withdrawal or deletion.
import { useState, type FormEvent } from "react";
import { FileText, Lock } from "lucide-react";
import {
  ApiError,
  documentsExtendedApi,
  type DocumentsExtendedClient,
  type RecipientSharedDocumentReadResponse,
} from "../lib/documentsExtendedApi";

export interface SharedDocReaderProps {
  recipientAgentId: string;
  initialMatterId?: string;
  initialPurpose?: string;
  initialPackageHash?: string;
  initialPackageRevision?: number;
  initialVersionId?: string;
  initialAnchorId?: string;
  client?: Pick<DocumentsExtendedClient, "readRecipientSharedDocument">;
}

type TargetKind = "file" | "excerpt";

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 409) {
      return err.message || "Substantive access gate is closed for this file or excerpt.";
    }
    if (err.status === 404) {
      return "Shared document or excerpt is not available.";
    }
    return err.message;
  }
  if (err instanceof Error && err.message) return err.message;
  return "Could not read shared document.";
}

export function SharedDocReader({
  recipientAgentId,
  initialMatterId = "",
  initialPurpose = "document_review",
  initialPackageHash = "",
  initialPackageRevision = 1,
  initialVersionId = "",
  initialAnchorId = "",
  client = documentsExtendedApi,
}: SharedDocReaderProps) {
  const [matterId, setMatterId] = useState(initialMatterId);
  const [purpose, setPurpose] = useState(initialPurpose);
  const [packageHash, setPackageHash] = useState(initialPackageHash);
  const [packageRevision, setPackageRevision] = useState(String(initialPackageRevision));
  const [targetKind, setTargetKind] = useState<TargetKind>(
    initialAnchorId && !initialVersionId ? "excerpt" : "file",
  );
  const [versionId, setVersionId] = useState(initialVersionId);
  const [anchorId, setAnchorId] = useState(initialAnchorId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RecipientSharedDocumentReadResponse | null>(null);

  async function handleRead(event: FormEvent) {
    event.preventDefault();
    const trimmedMatter = matterId.trim();
    const trimmedPurpose = purpose.trim();
    const trimmedHash = packageHash.trim();
    const rev = Number.parseInt(packageRevision.trim(), 10);
    const trimmedTarget = (targetKind === "file" ? versionId : anchorId).trim();

    if (!trimmedMatter || !trimmedPurpose || trimmedHash.length !== 64) {
      setError("Matter ID, purpose, and a 64-character package hash are required.");
      return;
    }
    if (!Number.isSafeInteger(rev) || rev < 1) {
      setError("Package revision must be a positive whole number.");
      return;
    }
    if (!trimmedTarget) {
      setError(
        targetKind === "file"
          ? "Enter the consented document version ID."
          : "Enter the consented excerpt anchor ID.",
      );
      return;
    }

    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = await client.readRecipientSharedDocument(recipientAgentId, {
        matter_id: trimmedMatter,
        purpose: trimmedPurpose,
        package_hash: trimmedHash,
        package_revision: rev,
        version_id: targetKind === "file" ? trimmedTarget : null,
        anchor_id: targetKind === "excerpt" ? trimmedTarget : null,
      });
      setResult(response);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="card shared-doc-reader"
      aria-label="Recipient shared document reader"
      data-testid="shared-doc-reader"
    >
      <div className="header-row">
        <h3>
          <FileText size={16} aria-hidden="true" /> Shared document reader
        </h3>
      </div>
      <p className="muted small">
        <Lock size={12} aria-hidden="true" /> Guarded read behind conflict screening and exact
        client consent. Withdrawn, deleted, or superseded documents are refused immediately.
      </p>

      <form onSubmit={(e) => void handleRead(e)}>
        <label className="field-label">
          Matter ID
          <input
            type="text"
            aria-label="Matter ID"
            value={matterId}
            onChange={(e) => setMatterId(e.target.value)}
            placeholder="Opaque matter ID"
          />
        </label>
        <label className="field-label">
          Consented purpose
          <input
            type="text"
            aria-label="Consented purpose"
            value={purpose}
            onChange={(e) => setPurpose(e.target.value)}
            placeholder="document_review"
          />
        </label>
        <label className="field-label">
          Package hash (64-char SHA-256)
          <input
            type="text"
            aria-label="Package hash"
            value={packageHash}
            onChange={(e) => setPackageHash(e.target.value)}
            placeholder="64-character hex hash"
          />
        </label>
        <label className="field-label">
          Package revision
          <input
            type="number"
            aria-label="Package revision"
            min={1}
            step={1}
            value={packageRevision}
            onChange={(e) => setPackageRevision(e.target.value)}
          />
        </label>

        <div className="fact-actions" role="group" aria-label="Shared read target">
          <button
            type="button"
            className={targetKind === "file" ? "primary" : "secondary"}
            aria-pressed={targetKind === "file"}
            onClick={() => setTargetKind("file")}
          >
            Full consented file
          </button>
          <button
            type="button"
            className={targetKind === "excerpt" ? "primary" : "secondary"}
            aria-pressed={targetKind === "excerpt"}
            onClick={() => setTargetKind("excerpt")}
          >
            Consented excerpt
          </button>
        </div>

        {targetKind === "file" ? (
          <label className="field-label">
            Document version ID
            <input
              type="text"
              aria-label="Document version ID"
              value={versionId}
              onChange={(e) => setVersionId(e.target.value)}
              placeholder="ver_..."
            />
          </label>
        ) : (
          <label className="field-label">
            Excerpt anchor ID
            <input
              type="text"
              aria-label="Excerpt anchor ID"
              value={anchorId}
              onChange={(e) => setAnchorId(e.target.value)}
              placeholder="anc_..."
            />
          </label>
        )}

        <button type="submit" className="primary" disabled={busy}>
          {busy
            ? "Reading…"
            : targetKind === "file"
              ? "Read shared document"
              : "Read consented excerpt"}
        </button>
      </form>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {result && result.kind === "file" && (
        <div className="review-card" data-testid="shared-doc-file-result">
          <p className="small">
            <strong>Consented file</strong> · Document {result.document_id} · Version{" "}
            {result.version_id}
            {result.detected_type ? ` · ${result.detected_type}` : ""}
            {result.page_count != null ? ` · ${result.page_count} pages` : ""} · Status:{" "}
            {result.status}
          </p>
          <p className="muted small">
            SHA-256: {result.sha256}
            {result.screening_id ? ` · Screening ${result.screening_id} (rev ${result.screening_revision ?? "?"})` : ""}
            {result.consent_id ? ` · Consent ${result.consent_id} (rev ${result.consent_revision ?? "?"})` : ""}
          </p>
          {result.warnings.length > 0 && (
            <p className="muted small">Warnings: {result.warnings.join(", ")}</p>
          )}
          <pre className="plain-message">{result.text_content}</pre>
        </div>
      )}

      {result && result.kind === "excerpt" && (
        <div className="review-card" data-testid="shared-doc-excerpt-result">
          <p className="small">
            <strong>Consented excerpt</strong> · Anchor {result.anchor_id} · {result.block_kind}{" "}
            {result.block_ref}
            {result.page != null ? ` · Page ${result.page}` : ""}
          </p>
          <p className="muted small">
            Quote hash: {result.quote_hash}
            {result.screening_id ? ` · Screening ${result.screening_id} (rev ${result.screening_revision ?? "?"})` : ""}
            {result.consent_id ? ` · Consent ${result.consent_id} (rev ${result.consent_revision ?? "?"})` : ""}
          </p>
          <blockquote>{result.quote}</blockquote>
        </div>
      )}
    </section>
  );
}
