// One review screen per document: the document's text on the left with each
// found point highlighted where it sits (and nothing else, with a line saying
// what the highlight means), and "What Your Agent Found" on the right. The
// points are the key facts the agent read out of the document (the parties,
// amounts, dates). Each is confirmed or rejected on its own, or all at once
// with "Confirm All Points"; a confirmed one also becomes one of the matter's
// facts. "Next Document" moves on without going back to the list. Nothing found
// is used until it is confirmed. A full-screen dialog: focus moves in, stays
// inside, returns to the opener, and Escape closes it.
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { ArrowRight, Check, Loader2, X } from "lucide-react";
import { api, type DocumentFact, type DocumentText, type DocumentTextAnchor } from "../lib/api";
import {
  documentsExtendedApi,
  documentWorkFailure,
  type DocumentWorkView,
} from "../lib/documentsExtendedApi";
import { titleCase } from "../lib/titleCase";

// Where one found point sits: its exact quote when it has one.
export interface DocumentTextPoint extends DocumentTextAnchor { fact_id: string }
type TextWithPoints = DocumentText & { points?: DocumentTextPoint[] };
type FoundPoint = DocumentFact & { fact_key?: string | null };

export type KeyFactsClient = Pick<typeof documentsExtendedApi, "keyFactsStatus" | "readKeyFacts">;
const NO_KEY_FACTS: KeyFactsClient = {
  keyFactsStatus: async () => ({ key_facts: null }),
  readKeyFacts: async () => { throw new Error("unavailable"); },
};

// The marks drawn on the text, one per live found point, keyed by the point.
export function pointMarks(text: TextWithPoints, facts: readonly DocumentFact[]): DocumentTextAnchor[] {
  if (text.points) return text.points.map((p) => ({ ...p, anchor_id: p.fact_id }));
  // An older server sends only blocks: mark the blocks that hold a point.
  const live = facts.filter((f) => f.state !== "rejected" && f.anchor_id);
  return text.anchors.flatMap((a) => live.filter((f) => f.anchor_id === a.anchor_id).slice(0, 1)
    .map((f) => ({ ...a, anchor_id: f.id })));
}

export interface ReviewableDocument { id: string; name: string; details: string }

export interface DocumentReviewApi {
  documentText: (matterId: string, documentId: string) => Promise<DocumentText>;
  documentFacts: (matterId: string, documentId: string) => Promise<{ facts: DocumentFact[] }>;
  decideDocumentFact: (matterId: string, factId: string, decision: "confirm" | "reject") => Promise<DocumentFact>;
}

export interface TextSegment { text: string; anchorId: string | null }

// The text cut into plain runs and highlighted runs. Overlapping or
// out-of-range points are skipped rather than drawn wrongly.
export function segmentText(text: string, anchors: readonly DocumentTextAnchor[]): TextSegment[] {
  const marks = anchors
    .filter((a) => a.in_text && a.start >= 0 && a.end > a.start && a.end <= text.length)
    .sort((a, b) => a.start - b.start);
  const out: TextSegment[] = [];
  let at = 0;
  for (const m of marks) {
    if (m.start < at) continue;
    if (m.start > at) out.push({ text: text.slice(at, m.start), anchorId: null });
    out.push({ text: text.slice(m.start, m.end), anchorId: m.anchor_id });
    at = m.end;
  }
  if (at < text.length) out.push({ text: text.slice(at), anchorId: null });
  return out;
}

export function pageLabel(anchor: DocumentTextAnchor | undefined): string | null {
  if (!anchor) return null;
  if (anchor.printed_page_label) return `Page ${anchor.printed_page_label}`;
  return anchor.page != null ? `Page ${anchor.page}` : null;
}

export function DocumentReview({ matterId, documents, startId, onClose, onChanged, client = api,
  keyFacts = client === api ? documentsExtendedApi : NO_KEY_FACTS, pollIntervalMs = 2500 }: {
  matterId: string;
  documents: ReviewableDocument[];
  startId: string;
  onClose: () => void;
  onChanged?: () => void;
  client?: DocumentReviewApi;
  keyFacts?: KeyFactsClient;
  pollIntervalMs?: number;
}) {
  const [index, setIndex] = useState(() => Math.max(0, documents.findIndex((d) => d.id === startId)));
  const doc = documents[index];
  const [text, setText] = useState<TextWithPoints | null>(null);
  const [textError, setTextError] = useState(false);
  const [facts, setFacts] = useState<FoundPoint[] | null>(null);
  const [reading, setReading] = useState<DocumentWorkView | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const panel = useRef<HTMLDivElement | null>(null);
  const textPane = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (typeof document === "undefined") return;
    const opener = document.activeElement as HTMLElement | null;
    panel.current?.querySelector<HTMLElement>("h2")?.focus();
    return () => opener?.focus?.();
  }, []);

  const loadFound = useCallback(async (id: string, isLive: () => boolean) => {
    await Promise.all([
      client.documentText(matterId, id)
        .then((t) => { if (isLive()) setText(t); })
        .catch(() => { if (isLive()) setTextError(true); }),
      client.documentFacts(matterId, id)
        .then((r) => { if (isLive()) setFacts(r.facts); })
        .catch(() => { if (isLive()) { setFacts([]); setError("What your agent found couldn't be loaded. Try again later."); } }),
      keyFacts.keyFactsStatus(matterId, id)
        .then((r) => { if (isLive()) setReading(r.key_facts); })
        .catch(() => undefined),
    ]);
  }, [client, keyFacts, matterId]);

  useEffect(() => {
    if (!doc) return;
    let live = true;
    setText(null); setTextError(false); setFacts(null); setReading(null); setActive(null); setError(null);
    void loadFound(doc.id, () => live);
    return () => { live = false; };
  }, [matterId, doc?.id]);

  // While the key facts are being read, check again until they are in.
  const stillReading = reading?.state === "queued" || reading?.state === "running";
  useEffect(() => {
    if (!doc || !stillReading || pollIntervalMs <= 0) return;
    let live = true;
    const timer = setInterval(() => {
      keyFacts.keyFactsStatus(matterId, doc.id).then((r) => {
        if (!live) return;
        setReading(r.key_facts);
        if (r.key_facts?.state === "done") void loadFound(doc.id, () => live);
      }).catch(() => undefined);
    }, pollIntervalMs);
    return () => { live = false; clearInterval(timer); };
  }, [doc?.id, stillReading, pollIntervalMs]);

  async function readAgain() {
    if (!doc) return;
    setBusy("read"); setError(null);
    try {
      setReading((await keyFacts.readKeyFacts(matterId, doc.id)).key_facts);
    } catch {
      setError("Your agent couldn't start reading this document. Try again later.");
    }
    setBusy(null);
  }

  function onKeyDown(e: KeyboardEvent) {
    // React events bubble through the portal to the inspector it was opened
    // from; Escape closes this screen only.
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab" || !panel.current) return;
    const focusable = Array.from(panel.current.querySelectorAll<HTMLElement>(
      "button:not([disabled]), a[href], input:not([disabled]), [tabindex='0']"));
    if (focusable.length === 0) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }

  // A decision can remove the button that had focus (Confirm All, or the last
  // point's buttons). Keep focus inside: on Next Document if there is one,
  // otherwise on the findings heading.
  useEffect(() => {
    const root = panel.current;
    if (!root || typeof document === "undefined" || root.contains(document.activeElement)) return;
    (root.querySelector<HTMLElement>(".doc-review-next") ?? root.querySelector<HTMLElement>("#doc-review-found-title"))?.focus();
  }, [facts]);

  function show(anchorId: string) {
    setActive(anchorId);
    const mark = textPane.current?.querySelector<HTMLElement>(`[data-anchor="${CSS.escape(anchorId)}"]`);
    mark?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  async function decide(fact: DocumentFact, decision: "confirm" | "reject"): Promise<boolean> {
    try {
      const updated = await client.decideDocumentFact(matterId, fact.id, decision);
      setFacts((fs) => fs?.map((f) => (f.id === fact.id ? updated : f)) ?? fs);
      return true;
    } catch {
      return false;
    }
  }

  async function decideOne(fact: DocumentFact, decision: "confirm" | "reject") {
    setBusy(fact.id); setError(null);
    if (!(await decide(fact, decision))) setError("That point couldn't be saved. Try again.");
    else onChanged?.();
    setBusy(null);
  }

  async function confirmAll() {
    const open = (facts ?? []).filter((f) => f.state === "candidate");
    setBusy("all"); setError(null);
    let failed = 0;
    for (const f of open) if (!(await decide(f, "confirm"))) failed += 1;
    setBusy(null);
    if (failed) setError(`${failed} ${failed === 1 ? "point" : "points"} couldn't be saved. Try again.`);
    onChanged?.();
  }

  if (!doc) return null;
  const marks = text ? pointMarks(text, facts ?? []) : [];
  const anchors = new Map(marks.map((a) => [a.anchor_id, a]));
  const candidates = (facts ?? []).filter((f) => f.state === "candidate");
  const decided = (facts ?? []).filter((f) => f.state !== "candidate");
  const hasNext = index < documents.length - 1;

  const card = (f: FoundPoint) => {
    const where = anchors.get(f.id);
    const page = pageLabel(where);
    const pending = f.state === "candidate";
    return (
      <li key={f.id} className={`doc-point${active === f.id ? " active" : ""}${pending ? "" : ` decided ${f.state}`}`}
        onMouseEnter={() => where && setActive(f.id)}>
        <p className="doc-point-text">{f.assertion}</p>
        {f.uncertainty && <p className="doc-point-note">{f.uncertainty}</p>}
        {pending && f.fact_key && <p className="doc-point-note">The document says this. Confirming it adds it to your facts.</p>}
        <div className="doc-point-actions">
          {pending ? <>
            <button type="button" className="primary" disabled={busy !== null} onClick={() => void decideOne(f, "confirm")}>Confirm</button>
            <button type="button" className="secondary" disabled={busy !== null} onClick={() => void decideOne(f, "reject")}>Reject</button>
          </> : <span className={f.state === "confirmed" ? "doc-point-state ok" : "doc-point-state"}>
            {f.state === "confirmed" ? <><Check size={13} aria-hidden="true" /> Confirmed</> : "Rejected, not used"}
          </span>}
          {where?.in_text && <button type="button" className="link-btn" onClick={() => show(f.id)}>
            Show in document{page ? ` · ${page}` : ""}
          </button>}
          {where && !where.in_text && page && <span className="muted small">{page}, past the part shown</span>}
        </div>
      </li>
    );
  };

  const screen = (
    <div className="doc-review" role="dialog" aria-modal="true" aria-labelledby="doc-review-title"
      ref={panel} onKeyDown={onKeyDown}>
      <header className="doc-review-head">
        <div className="doc-review-heading">
          <h2 id="doc-review-title" tabIndex={-1}>{doc.name}</h2>
          <p className="muted small">
            {doc.details}{documents.length > 1 && ` · Document ${index + 1} of ${documents.length}`}
          </p>
        </div>
        <div className="doc-review-actions">
          {candidates.length > 0 && (
            <button type="button" className="primary" disabled={busy !== null} onClick={() => void confirmAll()}>
              {busy === "all" ? "Confirming…" : `Confirm All Points (${candidates.length})`}
            </button>
          )}
          {hasNext && (
            <button type="button" className="secondary doc-review-next" disabled={busy !== null} onClick={() => setIndex((i) => i + 1)}>
              Next Document <ArrowRight size={15} aria-hidden="true" className="flip-rtl" />
            </button>
          )}
          <button type="button" className="icon-btn" aria-label="Close review" onClick={onClose}>
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      </header>
      <div className="doc-review-body">
        <div className="doc-review-text" ref={textPane} tabIndex={0} aria-label={`Text of ${doc.name}`}>
          {text === null && !textError && <p className="muted" role="status">Loading the document…</p>}
          {textError && <p className="muted">
            The document's text can't be shown here yet. You can still review what your agent found.
          </p>}
          {text && <>
            {text.ocr_unverified && <p className="doc-review-warning">
              This text was read from an image and may contain mistakes. Check each point against the original.
            </p>}
            {marks.length > 0 && <p className="doc-review-legend">
              <span className="doc-review-swatch">Highlighted text</span> is where each point on the right was found.
            </p>}
            <div className="doc-review-page">
              {segmentText(text.text, marks).map((s, i) => s.anchorId
                ? <mark key={i} data-anchor={s.anchorId} className={s.anchorId === active ? "active" : undefined}
                  onClick={() => setActive(s.anchorId)}>{s.text}</mark>
                : <span key={i}>{s.text}</span>)}
            </div>
            {text.truncated && <p className="muted small">Only the first part of this document is shown.</p>}
          </>}
        </div>
        <aside className="doc-review-found" aria-labelledby="doc-review-found-title">
          <h3 id="doc-review-found-title" tabIndex={-1}>What Your Agent Found</h3>
          <p className="muted small">Nothing here is used until you confirm it. Rejected points are never used.</p>
          {error && <p className="error small" role="alert">{error}</p>}
          {facts === null && <p className="muted small" role="status">Loading…</p>}
          {facts && facts.length === 0 && !error && <KeyFactsState reading={reading} busy={busy !== null} onRead={() => void readAgain()} />}
          {candidates.length > 0 && <ul className="doc-points">{candidates.map(card)}</ul>}
          {decided.length > 0 && <>
            <h4 className="doc-points-done">Done</h4>
            <ul className="doc-points">{decided.map(card)}</ul>
          </>}
          {facts && facts.length > 0 && candidates.length === 0 && (
            <p className="doc-review-done" role="status">
              Every point in this document has an answer.{hasNext ? " Go on to the next document when you're ready." : ""}
            </p>
          )}
        </aside>
      </div>
    </div>
  );
  // Over the whole app, outside the inspector it was opened from.
  return typeof document === "undefined" ? screen : createPortal(screen, document.body);
}

// What the empty findings panel says: still reading, couldn't read (and why,
// with a way to try again), never read, or read with nothing to confirm.
function KeyFactsState({ reading, busy, onRead }: {
  reading: DocumentWorkView | null; busy: boolean; onRead: () => void;
}) {
  if (reading?.state === "queued" || reading?.state === "running") {
    return <p className="muted small" role="status">
      <Loader2 size={12} className="spin" aria-hidden="true" /> Your agent is reading the key facts of this document…
    </p>;
  }
  if (reading?.state === "failed" && reading.error_code === "saved_allowance") {
    // Skipped on upload to keep today's allowance for chat (manual test D7).
    return <>
      <p className="muted small" role="status">Your agent didn't read the key facts automatically, to save your allowance for today.</p>
      <button type="button" className="secondary" disabled={busy} onClick={onRead}>{titleCase("Find key facts")}</button>
    </>;
  }
  if (reading?.state === "failed") {
    return <>
      <p className="small" role="status">Your agent couldn't read the key facts. {documentWorkFailure(reading.error_code)}</p>
      <button type="button" className="secondary" disabled={busy} onClick={onRead}>{titleCase("Try again")}</button>
    </>;
  }
  if (reading?.state === "done") {
    return <p className="muted small">Your agent found no key facts to confirm in this document.</p>;
  }
  return <>
    <p className="muted small">Your agent hasn't read the key facts of this document yet.</p>
    <button type="button" className="secondary" disabled={busy} onClick={onRead}>{titleCase("Find key facts")}</button>
  </>;
}
