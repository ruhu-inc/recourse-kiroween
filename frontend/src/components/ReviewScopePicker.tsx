// "Ask About These Documents": the person asks a question and their agent
// answers from the text of the documents they chose, quoting them. This never
// goes through legal research, so it works whether or not the law can be
// checked. Every question stays listed: answered, still being read, or not
// finished with the reason why (manual test 2 December 2026, D5).
//
// A quieter link still saves the chosen documents for a law check in Research.
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Loader2, PanelRight } from "lucide-react";
import { friendlyError } from "../lib/errors";
import { api, type MatterDocument } from "../lib/api";
import { documentName, documentTypeLabel } from "../lib/documentNames";
import {
  documentsExtendedApi,
  documentWorkFailure,
  type DocumentAnswerResult,
  type DocumentWorkView,
} from "../lib/documentsExtendedApi";
import { titleCase } from "../lib/titleCase";
import { useOpenDocument } from "./DocumentPane";

function currentVersion(doc: MatterDocument) {
  return (
    doc.versions.find((v) => v.id === doc.current_version_id) ??
    doc.versions[doc.versions.length - 1]
  );
}

function makeRequestId(prefix: string): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}_${crypto.randomUUID()}`;
  }
  return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export type AskDocumentsClient = Pick<typeof documentsExtendedApi, "askDocuments" | "listDocumentQuestions">;
export type ScopeClient = Pick<typeof api, "createReviewScope">;

const LIMIT_TEXT: Record<string, string> = {
  cut_short: "A long document was read from the start only, so the end wasn't checked.",
  quotes_not_found: "A passage your agent gave wasn't found in the document, so it was left out.",
};

const busy = (q: DocumentWorkView) => q.state === "queued" || q.state === "running";

export function ReviewScopePicker({
  matterId,
  documents,
  availableContractSetId = null,
  client = documentsExtendedApi,
  scopeClient = api,
  pollIntervalMs = 2500,
}: {
  matterId: string;
  documents: MatterDocument[];
  availableContractSetId?: string | null;
  client?: AskDocumentsClient;
  scopeClient?: ScopeClient;
  pollIntervalMs?: number;
}) {
  const eligible = documents
    .map((doc) => ({ doc, version: currentVersion(doc) }))
    .filter((item): item is { doc: MatterDocument; version: NonNullable<typeof item.version> } =>
      Boolean(item.version && item.version.model_eligible),
    );
  const eligibleKey = eligible.map((e) => e.version.id).join(",");

  // Versions the person left out; everything else that can be read is in.
  const [excluded, setExcluded] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [questions, setQuestions] = useState<DocumentWorkView[] | null>(null);
  const [scopeState, setScopeState] = useState<"idle" | "saving" | "saved">("idle");
  const retryRef = useRef<{ signature: string; requestId: string } | null>(null);
  const questionId = useId();
  const openDocument = useOpenDocument();

  const selected = eligible.map((e) => e.version.id).filter((id) => !excluded.includes(id));

  const load = useCallback(async () => {
    try {
      const res = await client.listDocumentQuestions(matterId);
      setQuestions(res.questions);
    } catch {
      setQuestions((cur) => cur ?? []);
    }
  }, [client, matterId]);

  useEffect(() => {
    if (eligible.length === 0) return;
    void load();
  }, [load, eligibleKey]);

  const anyBusy = (questions ?? []).some(busy);
  useEffect(() => {
    if (!anyBusy || pollIntervalMs <= 0) return;
    const timer = setInterval(() => void load(), pollIntervalMs);
    return () => clearInterval(timer);
  }, [anyBusy, load, pollIntervalMs]);

  if (eligible.length === 0) return null;

  const nameOf = (documentId: string) => {
    const item = eligible.find((e) => e.doc.id === documentId);
    return documentName(documentId) ?? documentTypeLabel(item?.version.detected_type);
  };

  async function ask(text: string, versionIds: string[]) {
    const trimmed = text.trim();
    if (!trimmed) {
      setError("Type your question first.");
      return;
    }
    if (versionIds.length === 0) {
      setError("Choose at least one document.");
      return;
    }
    const signature = JSON.stringify({ trimmed, versionIds: [...versionIds].sort() });
    const requestId = retryRef.current?.signature === signature
      ? retryRef.current.requestId : makeRequestId("dq");
    retryRef.current = { signature, requestId };
    setAsking(true);
    setError(null);
    try {
      const res = await client.askDocuments(matterId, {
        client_request_id: requestId, question: trimmed, document_version_ids: versionIds,
      });
      retryRef.current = null;
      setQuestion("");
      setQuestions((cur) => [res.question, ...(cur ?? []).filter((q) => q.id !== res.question.id)]);
    } catch (err) {
      setError(err instanceof Error ? friendlyError(err) : "Your question couldn't be sent. Try again.");
    } finally {
      setAsking(false);
    }
  }

  async function saveForLawCheck() {
    setScopeState("saving");
    setError(null);
    try {
      await scopeClient.createReviewScope(matterId, {
        client_request_id: makeRequestId("scope"),
        document_version_ids: [...selected].sort(),
        reading_version_ids: [],
        contract_set_version_id: availableContractSetId,
        objective: null,
      });
      setScopeState("saved");
    } catch (err) {
      setScopeState("idle");
      setError(err instanceof Error ? friendlyError(err) : "These documents couldn't be saved for a law check.");
    }
  }

  return (
    <section className="review-scope-picker" aria-label="Ask about these documents">
      <div className="panel-subtitle">{titleCase("Ask about these documents")}</div>
      <p className="muted small">
        Your agent answers from the text of your documents and quotes the parts it relies on.
        It doesn't check the law here.
      </p>

      {eligible.length > 1 && (
        <ul className="scope-doc-list" aria-label="Documents to read">
          {eligible.map(({ doc, version }) => (
            <li key={version.id}>
              <label className="scope-option">
                <input
                  type="checkbox"
                  checked={!excluded.includes(version.id)}
                  onChange={() => setExcluded((prev) => prev.includes(version.id)
                    ? prev.filter((id) => id !== version.id) : [...prev, version.id])}
                />
                <span>{nameOf(doc.id)}</span>
              </label>
            </li>
          ))}
        </ul>
      )}

      <form className="scope-field" onSubmit={(e) => { e.preventDefault(); void ask(question, selected); }}>
        <label className="muted small" htmlFor={questionId}>Your question</label>
        <input
          id={questionId}
          type="text"
          value={question}
          maxLength={2000}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. How much is the deposit, and when is it returned?"
        />
        {error && <p className="error small" role="alert">{error}</p>}
        <div className="fact-actions">
          <button type="submit" className="primary" disabled={asking || !question.trim() || selected.length === 0}>
            {asking ? "Asking…" : titleCase("Ask")}
          </button>
        </div>
      </form>

      {questions && questions.length > 0 && (
        <ul className="doc-questions" aria-label="Your questions about these documents">
          {questions.map((q) => (
            <li key={q.id} className="scope-active" data-testid={`doc-question-${q.id}`}>
              <p className="small doc-question-text">{q.question}</p>
              {busy(q) && (
                <p className="muted small" role="status">
                  <Loader2 size={12} className="spin" aria-hidden="true" /> Reading your documents…
                </p>
              )}
              {q.state === "failed" && (
                <>
                  <p className="small doc-question-failed" role="status">
                    Not answered. {documentWorkFailure(q.error_code)}
                  </p>
                  {q.question && (
                    <div className="fact-actions">
                      <button type="button" className="secondary" disabled={asking}
                        onClick={() => void ask(q.question ?? "", q.document_version_ids)}>
                        {titleCase("Ask again")}
                      </button>
                    </div>
                  )}
                </>
              )}
              {q.state === "done" && q.result && (
                <Answer result={q.result as DocumentAnswerResult} nameOf={nameOf}
                  onOpen={openDocument ? (documentId) => openDocument({ documentId }) : null} />
              )}
            </li>
          ))}
        </ul>
      )}

      <div className="fact-actions">
        {scopeState === "saved" ? (
          <p className="muted small" role="status">
            Saved. To check the law on them, choose these documents under Check the law in Research.
          </p>
        ) : (
          <button type="button" className="link-btn" disabled={scopeState === "saving" || selected.length === 0}
            onClick={() => void saveForLawCheck()}>
            {scopeState === "saving" ? "Saving…" : "Use these documents in a law check"}
          </button>
        )}
      </div>
    </section>
  );
}

function Answer({ result, nameOf, onOpen }: {
  result: DocumentAnswerResult;
  nameOf: (documentId: string) => string;
  onOpen: ((documentId: string) => void) | null;
}) {
  return (
    <div className="doc-answer">
      <p className="doc-answer-text">{result.answer}</p>
      {!result.found_in_documents && (
        <p className="muted small">Your documents don't seem to say.</p>
      )}
      {result.quotes.map((quote, i) => (
        <figure key={`${quote.document_id}-${quote.start}-${i}`} className="doc-answer-quote">
          <blockquote className="anchor-quote">{quote.quote}</blockquote>
          <figcaption className="muted small">
            From {nameOf(quote.document_id)}
            {onOpen && (
              <>
                {" · "}
                <button type="button" className="link-btn" onClick={() => onOpen(quote.document_id)}>
                  <PanelRight size={12} aria-hidden="true" /> Open beside chat
                </button>
              </>
            )}
          </figcaption>
        </figure>
      ))}
      {(result.limits ?? []).filter((l) => LIMIT_TEXT[l]).map((l) => (
        <p key={l} className="muted small">{LIMIT_TEXT[l]}</p>
      ))}
      <p className="muted small">This says what your documents say, not what the law says.</p>
    </div>
  );
}
