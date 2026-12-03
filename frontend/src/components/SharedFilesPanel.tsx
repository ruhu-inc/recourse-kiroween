import { useEffect, useRef, useState } from "react";
import {
  api,
  type MatterDocument,
  type SharedPackage,
  type SharedPackagePreview,
  type SharedPackageRequest,
} from "../lib/api";
import { purposeLabel } from "../lib/purposes";
import { readyVersions } from "./lawyerWorkFiles";
import { useToast } from "./Toast";
import "../styles/ux-lawyer-work.css";

export interface SharedFilesApi {
  sharedPackages: (matterId: string) => Promise<{ shared_packages: SharedPackage[] }>;
  previewSharedPackage: (matterId: string, body: SharedPackageRequest) => Promise<SharedPackagePreview>;
  createSharedPackage: (matterId: string, body: SharedPackageRequest & {
    screening_id: string; screening_revision: number; package_hash: string;
  }) => Promise<SharedPackage>;
  withdrawSharedPackage: (consentId: string) => Promise<{ id: string; revision: number; revoked_at: string }>;
}

export interface SharedFilesPanelProps {
  matterId: string;
  recipient: { agent_id: string; display_name: string };
  cleared: boolean;
  // The purpose the firm cleared and whether it allows files.
  purpose?: string | null;
  filesAllowed?: boolean | null;
  documents: MatterDocument[];
  documentName?: (documentId: string) => string;
  client?: SharedFilesApi;
}

type ReplyScope = "document_review" | "legal_opinion" | "legal_advice" | "none";
const SCOPES: Record<ReplyScope, string> = {
  document_review: "Review of the documents",
  legal_opinion: "A legal opinion",
  legal_advice: "Legal advice",
  none: "No reply needed",
};

const statusOf = (e: unknown) =>
  typeof e === "object" && e && "status" in e && typeof (e as { status: unknown }).status === "number"
    ? (e as { status: number }).status : null;
const messageOf = (e: unknown) => String(e instanceof Error ? e.message : e).replace(/^Error: /, "");
const day = (iso: string | null | undefined) => iso
  ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "no end date";

// Files from this matter shared with one lawyer's agent, only after that
// lawyer's conflict check has cleared. The client sees exactly which files
// and for what before sharing, and can withdraw access at any time.
export function SharedFilesPanel({
  matterId, recipient, cleared, purpose: clearedPurpose = null, filesAllowed = true, documents, documentName, client = api,
}: SharedFilesPanelProps) {
  const notify = useToast();
  const live = useRef(true);
  const [packages, setPackages] = useState<SharedPackage[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const purpose = clearedPurpose || "consultation_request";
  const [scope, setScope] = useState<ReplyScope>("document_review");
  const [validDays, setValidDays] = useState(30);
  const [preview, setPreview] = useState<SharedPackagePreview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const files = readyVersions(documents);
  const label = (documentId: string, index: number) => documentName?.(documentId) || `Document ${index + 1}`;
  const nameOfVersion = (versionId: string) => {
    const f = files.find((x) => x.versionId === versionId);
    return f ? label(f.documentId, f.index) : "An earlier file version";
  };

  async function refresh() {
    try {
      const { shared_packages } = await client.sharedPackages(matterId);
      if (live.current) setPackages(shared_packages.filter((p) => p.recipient_agent_id === recipient.agent_id));
    } catch (e) {
      if (live.current) setError(`Shared files could not be loaded: ${messageOf(e)}`);
    }
  }

  useEffect(() => {
    live.current = true;
    if (cleared) void refresh();
    return () => { live.current = false; };
  }, [matterId, recipient.agent_id, cleared]);

  if (!cleared) {
    return (
      <section className="sf-panel" aria-label={`Files shared with ${recipient.display_name}`}>
        <p className="muted small">
          You can share files with {recipient.display_name} only after their conflict check clears.
        </p>
      </section>
    );
  }

  const request = (): SharedPackageRequest => ({
    recipient_agent_id: recipient.agent_id,
    purpose: purpose.trim(),
    version_ids: chosen,
    anchor_ids: [],
    reply_scope: scope === "none" ? null : scope,
    valid_days: validDays,
  });

  function explain(e: unknown) {
    const status = statusOf(e);
    if (status === 409) {
      setPreview(null);
      return "The conflict check changed; nothing was shared. Review again.";
    }
    return status === 422 ? `Nothing was shared. ${messageOf(e)}` : messageOf(e);
  }

  async function review() {
    if (busy || chosen.length === 0 || !purpose.trim()) return;
    setBusy(true); setError("");
    try {
      const pv = await client.previewSharedPackage(matterId, request());
      if (live.current) setPreview(pv);
    } catch (e) {
      if (live.current) setError(explain(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  async function share() {
    if (busy || !preview) return;
    setBusy(true); setError("");
    try {
      await client.createSharedPackage(matterId, {
        ...request(),
        package_revision: preview.package_revision,
        screening_id: preview.screening_id,
        screening_revision: preview.screening_revision,
        package_hash: preview.package_hash,
      });
      if (!live.current) return;
      setPreview(null); setChosen([]);
      notify({ tone: "success", message: `Files shared with ${recipient.display_name}.` });
      await refresh();
    } catch (e) {
      if (live.current) setError(explain(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  async function withdraw(id: string) {
    if (busy) return;
    setBusy(true); setError("");
    try {
      await client.withdrawSharedPackage(id);
      if (!live.current) return;
      notify({ tone: "info", message: `${recipient.display_name} can no longer read those files.` });
      await refresh();
    } catch (e) {
      if (live.current) setError(messageOf(e));
    } finally {
      if (live.current) setBusy(false);
    }
  }

  return (
    <section className="sf-panel" aria-label={`Files shared with ${recipient.display_name}`}>
      <h3>Files shared with {recipient.display_name}</h3>
      {error && <p className="error" role="alert">{error}</p>}

      {packages.length === 0 ? <p className="muted small">No files shared with them yet.</p> : (
        <ul className="sf-list">
          {packages.map((p) => {
            const active = (p.status ?? "active") === "active";
            return (
              <li key={p.id} className="sf-item">
                <span>
                  {p.file_ids.length} {p.file_ids.length === 1 ? "file" : "files"}
                  {p.excerpt_ids.length > 0 && ` · ${p.excerpt_ids.length} excerpts`} · {purposeLabel(p.purpose).toLowerCase()}
                </span>
                <span className={active ? "badge verified" : "badge"}>{active ? "Active" : p.revoked_at ? "Withdrawn" : "Ended"}</span>
                <span className="muted small">{active ? `until ${day(p.expires_at)}` : p.revoked_at ? `withdrawn ${day(p.revoked_at)}` : ""}</span>
                {active && <button type="button" className="link-btn" disabled={busy} onClick={() => void withdraw(p.id)}>Withdraw</button>}
              </li>
            );
          })}
        </ul>
      )}

      {preview ? (
        <div className="builder-proposal" role="region" aria-label="Review files to share">
          <h4>You are about to share</h4>
          <ul>{preview.file_ids.map((id) => <li key={id}>{nameOfVersion(id)}</li>)}</ul>
          <p className="small">With {recipient.display_name}, for {purposeLabel(preview.purpose).toLowerCase()}, for {preview.valid_days} days.
            {preview.reply_scope ? ` They may reply with: ${SCOPES[preview.reply_scope as ReplyScope]?.toLowerCase() ?? preview.reply_scope}.` : ""}</p>
          {preview.reasons.length > 0 && <ul className="muted small">{preview.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
          <div className="builder-actions">
            <button className="primary" disabled={busy} onClick={() => void share()}>Share these files</button>
            <button className="secondary" disabled={busy} onClick={() => setPreview(null)}>Change</button>
          </div>
        </div>
      ) : filesAllowed === false ? (
        <p className="muted small">{recipient.display_name} cleared your conflict check without files, so files can't be shared with them.</p>
      ) : files.length === 0 ? (
        <p className="muted small">Add a document to this matter first. Only documents that finished their safety check can be shared.</p>
      ) : (
        <form className="sf-form" onSubmit={(e) => { e.preventDefault(); void review(); }}>
          <fieldset disabled={busy}>
            <legend>Choose files</legend>
            {files.map((f) => <label key={f.versionId} className="team-permission">
              <input type="checkbox" checked={chosen.includes(f.versionId)}
                onChange={() => setChosen((list) => list.includes(f.versionId)
                  ? list.filter((x) => x !== f.versionId) : [...list, f.versionId])} />
              {label(f.documentId, f.index)}
            </label>)}
          </fieldset>
          <p className="muted small">For: {purposeLabel(purpose)}</p>
          <label className="field-label">What may they reply with?
            <select value={scope} disabled={busy} onChange={(e) => setScope(e.target.value as ReplyScope)}>
              {Object.entries(SCOPES).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
            </select>
          </label>
          <label className="field-label">Days they can read them
            <input type="number" min={1} max={180} value={validDays} disabled={busy}
              onChange={(e) => setValidDays(Math.min(180, Math.max(1, Number(e.target.value) || 1)))} />
          </label>
          <button className="primary" disabled={busy || chosen.length === 0}>Review what will be shared</button>
        </form>
      )}
    </section>
  );
}
