// Review scope picker: choose model-eligible documents, optional confirmed
// readings and contract set, create an immutable scope, and start research
// with that scope (private-documents Requirement 22, 32.4; task 9.6).
import { friendlyError } from "../lib/errors";
import { useId, useRef, useState } from "react";
import { api, type MatterDocument, type ReviewScope } from "../lib/api";
import { documentName, documentTypeLabel } from "../lib/documentNames";
import { titleCase } from "../lib/titleCase";

function currentVersion(doc: MatterDocument) {
  return (
    doc.versions.find((v) => v.id === doc.current_version_id) ??
    doc.versions[doc.versions.length - 1]
  );
}

function makeRequestId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `scope_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export function ReviewScopePicker({
  matterId,
  documents,
  availableReadingIds = [],
  readingLabels = {},
  availableContractSetId = null,
  onScopeCreated,
  onStartResearch,
}: {
  matterId: string;
  documents: MatterDocument[];
  availableReadingIds?: string[];
  /** Plain name for each reading, e.g. "Tenancy agreement.pdf · As authored". */
  readingLabels?: Record<string, string>;
  availableContractSetId?: string | null;
  onScopeCreated?: (scope: ReviewScope) => void;
  onStartResearch?: (scopeId: string, question: string) => Promise<void> | void;
}) {
  const eligible = documents
    .map((doc) => ({ doc, version: currentVersion(doc) }))
    .filter((item): item is { doc: MatterDocument; version: NonNullable<typeof item.version> } =>
      Boolean(item.version && item.version.model_eligible),
    );

  const [selectedVersions, setSelectedVersions] = useState<string[]>(() =>
    eligible.map((item) => item.version.id),
  );
  const [selectedReadings, setSelectedReadings] = useState<string[]>(availableReadingIds);
  const [useContractSet, setUseContractSet] = useState<boolean>(Boolean(availableContractSetId));
  const [objective, setObjective] = useState("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [startingResearch, setStartingResearch] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scope, setScope] = useState<ReviewScope | null>(null);
  const retryRef = useRef<{ signature: string; requestId: string } | null>(null);
  const readingsLabelId = useId();

  if (eligible.length === 0) return null;

  function toggleVersion(versionId: string) {
    setSelectedVersions((prev) =>
      prev.includes(versionId) ? prev.filter((id) => id !== versionId) : [...prev, versionId],
    );
  }

  function toggleReading(readingId: string) {
    setSelectedReadings((prev) =>
      prev.includes(readingId) ? prev.filter((id) => id !== readingId) : [...prev, readingId],
    );
  }

  async function createScope() {
    if (selectedVersions.length === 0) {
      setError("Choose at least one document to review.");
      return;
    }
    const orderedVersions = [...selectedVersions].sort();
    const orderedReadings = [...selectedReadings].sort();
    const contractSetId = useContractSet && availableContractSetId ? availableContractSetId : null;
    const trimmedObjective = objective.trim() || null;
    const signature = JSON.stringify({
      matterId,
      orderedVersions,
      orderedReadings,
      contractSetId,
      trimmedObjective,
    });
    const requestId =
      retryRef.current && retryRef.current.signature === signature
        ? retryRef.current.requestId
        : makeRequestId();
    retryRef.current = { signature, requestId };

    setBusy(true);
    setError(null);
    try {
      const res = await api.createReviewScope(matterId, {
        client_request_id: requestId,
        document_version_ids: orderedVersions,
        reading_version_ids: orderedReadings,
        contract_set_version_id: contractSetId,
        objective: trimmedObjective,
      });
      retryRef.current = null;
      setScope(res.review_scope);
      onScopeCreated?.(res.review_scope);
    } catch (err) {
      setError(err instanceof Error ? friendlyError(err) : "Could not save the review scope.");
    } finally {
      setBusy(false);
    }
  }

  async function startResearchWithScope() {
    if (!scope) return;
    const trimmed = question.trim();
    if (!trimmed) {
      setError("Type your question before starting.");
      return;
    }
    setStartingResearch(true);
    setError(null);
    try {
      if (onStartResearch) {
        await onStartResearch(scope.id, trimmed);
      } else {
        await api.startResearch(matterId, {
          client_request_id: makeRequestId(),
          question: trimmed,
          review_scope_id: scope.id,
          current_law: true,
        });
      }
    } catch (err) {
      setError(err instanceof Error ? friendlyError(err) : "Could not start research on these documents.");
    } finally {
      setStartingResearch(false);
    }
  }

  return (
    <section className="review-scope-picker" aria-label="Document review scope">
      <div className="panel-subtitle">{titleCase("Ask about these documents")}</div>
      <p className="muted small">
        Choose which documents your agent may read when it researches a question for you.
      </p>
      <ul className="scope-doc-list">
        {eligible.map(({ doc, version }) => {
          const label = documentName(doc.id) ?? documentTypeLabel(version.detected_type);
          const checked = selectedVersions.includes(version.id);
          return (
            <li key={version.id}>
              <label className="scope-option">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleVersion(version.id)}
                />
                <span>{label}</span>
                {version.page_count != null && (
                  <span className="muted small">
                    ({version.page_count} {version.page_count === 1 ? "page" : "pages"})
                  </span>
                )}
              </label>
            </li>
          );
        })}
      </ul>

      {availableReadingIds.length > 0 && (
        <div className="scope-sublist" role="group" aria-labelledby={readingsLabelId}>
          <span id={readingsLabelId} className="muted small">
            {titleCase("Confirmed readings")}
          </span>
          {availableReadingIds.map((rid, index) => (
            <label key={rid} className="scope-option">
              <input
                type="checkbox"
                checked={selectedReadings.includes(rid)}
                onChange={() => toggleReading(rid)}
              />
              <span className="small">
                {readingLabels[rid] ?? `Confirmed reading ${index + 1}`}
              </span>
            </label>
          ))}
        </div>
      )}

      {availableContractSetId && (
        <label className="scope-option">
          <input
            type="checkbox"
            checked={useContractSet}
            onChange={(e) => setUseContractSet(e.target.checked)}
          />
          <span className="small">Include the confirmed contract set</span>
        </label>
      )}

      <label className="scope-field">
        <span className="muted small">What should the review focus on? (optional)</span>
        <input
          type="text"
          value={objective}
          onChange={(e) => setObjective(e.target.value)}
          placeholder="e.g. Check termination and notice clauses"
        />
      </label>

      {error && <p className="error small" role="alert">{error}</p>}

      <button
        type="button"
        className="secondary"
        disabled={busy || selectedVersions.length === 0}
        onClick={() => void createScope()}
      >
        {busy ? "Saving…" : "Create review scope"}
      </button>

      {scope && (
        <div className="scope-active" role="status">
          <p className="small">
            Review scope ready: {scope.document_version_ids.length}{" "}
            {scope.document_version_ids.length === 1 ? "document" : "documents"}.
          </p>
          {scope.missing_schedules.length > 0 && (
            <p className="muted small">
              These schedules seem to be missing: {scope.missing_schedules.join(", ")}.
            </p>
          )}
          <label className="scope-field">
            <span className="muted small">Your question</span>
            <input
              type="text"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask a legal question about these documents"
            />
          </label>
          <button
            type="button"
            className="primary"
            disabled={startingResearch || !question.trim()}
            onClick={() => void startResearchWithScope()}
          >
            {startingResearch ? "Starting research…" : "Start research on these documents"}
          </button>
        </div>
      )}
    </section>
  );
}
