// A document open beside the chat: a third column that takes the inspector's
// place while it is open, wide enough to read, and resizable from its left
// edge (by pointer, or arrow keys on the handle). The cited or chosen passage
// is highlighted and scrolled into view; other points the agent found are
// marked too. On phones it is a full-screen sheet.
import { createContext, useContext, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { X } from "lucide-react";
import { useT } from "../i18n/i18n";
import { api, type DocumentText } from "../lib/api";
import { documentName } from "../lib/documentNames";
import { languageName, useMessageTranslation, useTranslationScope } from "../lib/translation";
import { segmentText } from "./DocumentReview";
import { TranslateMenu } from "./TranslateMenu";

export interface DocumentTarget { documentId?: string; anchorId?: string }

// Opens a document beside the chat from anywhere inside the workspace (the
// Documents tab, a research citation). Null where there is no pane to open.
export const DocumentPaneContext = createContext<((target: DocumentTarget) => void) | null>(null);
export const useOpenDocument = () => useContext(DocumentPaneContext);

export const READING_WIDTH = { min: 360, max: 960, step: 40, initial: 560 } as const;
const WIDTH_KEY = "recourse-reading-width";

export function clampReadingWidth(px: number, viewport = typeof window === "undefined" ? 1440 : window.innerWidth): number {
  // Leave the chat at least 26rem beside the sidebar.
  const room = Math.max(READING_WIDTH.min, viewport - 256 - 416);
  return Math.round(Math.min(Math.max(px, READING_WIDTH.min), READING_WIDTH.max, room));
}

export function savedReadingWidth(): number {
  try {
    const n = Number(localStorage.getItem(WIDTH_KEY));
    return Number.isFinite(n) && n > 0 ? clampReadingWidth(n) : READING_WIDTH.initial;
  } catch {
    return READING_WIDTH.initial;
  }
}

export function saveReadingWidth(px: number) {
  try { localStorage.setItem(WIDTH_KEY, String(px)); } catch { /* per-browser convenience only */ }
}

export function DocumentPane({ matterId, target, width, onResize, onClose, client = api }: {
  matterId: string;
  target: DocumentTarget;
  width: number;
  onResize: (px: number) => void;
  onClose: () => void;
  client?: Pick<typeof api, "documentText" | "inspectAnchor">;
}) {
  const t = useT();
  const scope = useTranslationScope();
  const [documentId, setDocumentId] = useState(target.documentId ?? null);
  const [text, setText] = useState<DocumentText | null>(null);
  const [failed, setFailed] = useState(false);
  const [active, setActive] = useState<string | null>(target.anchorId ?? null);
  const body = useRef<HTMLDivElement | null>(null);
  const heading = useRef<HTMLHeadingElement | null>(null);
  const translation = useMessageTranslation(text?.text ?? "", false);
  const tr = translation.state;
  const isTranslated = tr.state === "translated" && !tr.same;
  const canTranslate = Boolean(text?.text) && scope.enabled && Boolean(scope.matterId) && scope.languages.length > 0;

  useEffect(() => { heading.current?.focus(); }, [target.documentId, target.anchorId]);

  useEffect(() => {
    let live = true;
    setText(null); setFailed(false); setActive(target.anchorId ?? null);
    (async () => {
      try {
        const id = target.documentId ?? (target.anchorId
          ? (await client.inspectAnchor(matterId, target.anchorId)).anchor.document_id : null);
        if (!id) throw new Error("no document");
        if (!live) return;
        setDocumentId(id);
        const t = await client.documentText(matterId, id);
        if (live) setText(t);
      } catch {
        if (live) setFailed(true);
      }
    })();
    return () => { live = false; };
  }, [matterId, target.documentId, target.anchorId]);

  // Bring the chosen passage into view once the text is in.
  useEffect(() => {
    if (!text || !active) return;
    body.current?.querySelector<HTMLElement>(`[data-anchor="${CSS.escape(active)}"]`)
      ?.scrollIntoView({ block: "center" });
  }, [text]);

  const name = (documentId && documentName(documentId)) || t("documents.defaultName");
  const missing = Boolean(text && target.anchorId && !text.anchors.some((a) => a.anchor_id === target.anchorId && a.in_text));

  return (
    <aside className="document-pane" aria-labelledby="document-pane-title" style={{ "--reading-width": `${width}px` } as React.CSSProperties}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <ResizeHandle width={width} onResize={onResize} />
      <header className="document-pane-head">
        <div className="document-pane-heading">
          <h2 id="document-pane-title" ref={heading} tabIndex={-1} dir="auto">{name}</h2>
          <p className="muted small">
            {text?.page_count ? `${t("documents.pages", { count: text.page_count })} · ` : ""}
            {t("documents.onlyYouSee")}
          </p>
        </div>
        <div className="document-pane-actions">
          {canTranslate && (
            <TranslateMenu
              languages={scope.languages}
              shownIn={tr.state === "translated" ? tr.target : null}
              active={isTranslated}
              from={tr.state === "translated" ? tr.from : null}
              onPick={translation.translate}
              onOriginal={translation.showOriginal}
            />
          )}
          <button type="button" className="icon-btn" aria-label={t("documents.closeDocument")} onClick={onClose}>
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      </header>
      <div className="document-pane-body" ref={body} tabIndex={0} aria-label={t("documents.textOf", { name })}>
        {!text && !failed && <p className="muted" role="status">{t("documents.loading")}</p>}
        {failed && <p className="muted">{t("documents.loadFailed")}</p>}
        {missing && <p className="doc-review-warning">
          {t("documents.missingAnchor")}
        </p>}
        {text?.ocr_unverified && <p className="doc-review-warning">
          {t("documents.ocrUnverified")}
        </p>}
        {tr.state === "translating" && (
          <div className="translating" role="status">
            <p className="translate-note">{t("translate.translating", { language: languageName(tr.target) })}</p>
            <span className="skeleton-line" />
            <span className="skeleton-line short" />
          </div>
        )}
        {tr.state === "translated" && (
          <p className="translate-note">
            {tr.same
              ? t("translate.sameLanguage", { language: languageName(tr.target) })
              : tr.from
                ? t("translate.translatedFrom", { language: languageName(tr.from) })
                : t("translate.translatedBy")}
            {!tr.same && (
              <>
                {" · "}
                <button type="button" className="link-btn" onClick={translation.showOriginal}>
                  {t("translate.showOriginal")}
                </button>
              </>
            )}
          </p>
        )}
        {tr.state === "failed" && <p className="translate-note" role="status">{t("translate.failed")}</p>}
        {text && tr.state !== "translating" && (
          isTranslated ? (
            <div className="document-pane-page" dir="auto" lang={tr.target}>{tr.text}</div>
          ) : (
            <div className="document-pane-page" dir="auto">
              {segmentText(text.text, text.anchors.filter((a) => a.anchor_id === target.anchorId)).map((s, i) => s.anchorId
                ? <mark key={i} data-anchor={s.anchorId} className={s.anchorId === active ? "active" : undefined}
                  onClick={() => setActive(s.anchorId)}>{s.text}</mark>
                : <span key={i}>{s.text}</span>)}
            </div>
          )
        )}
        {text?.truncated && <p className="muted small">{t("documents.truncated")}</p>}
      </div>
    </aside>
  );
}

// The pane's left edge. Dragging or arrow keys change the width; Home and End
// jump to the narrowest and widest.
function ResizeHandle({ width, onResize }: { width: number; onResize: (px: number) => void }) {
  const t = useT();
  const drag = useRef<{ x: number; width: number } | null>(null);
  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    drag.current = { x: e.clientX, width };
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    if (!drag.current) return;
    const isRtl = typeof document !== "undefined" && document.documentElement.dir === "rtl";
    const delta = isRtl ? e.clientX - drag.current.x : drag.current.x - e.clientX;
    onResize(clampReadingWidth(drag.current.width + delta));
  }
  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    const isRtl = typeof document !== "undefined" && document.documentElement.dir === "rtl";
    const widenKey = isRtl ? "ArrowRight" : "ArrowLeft";
    const narrowKey = isRtl ? "ArrowLeft" : "ArrowRight";
    const next = e.key === widenKey ? width + READING_WIDTH.step
      : e.key === narrowKey ? width - READING_WIDTH.step
        : e.key === "Home" ? READING_WIDTH.min : e.key === "End" ? READING_WIDTH.max : null;
    if (next === null) return;
    e.preventDefault();
    onResize(clampReadingWidth(next));
  }
  return (
    <div className="document-pane-resize" role="separator" aria-orientation="vertical" tabIndex={0}
      aria-label={t("documents.resize")} aria-valuemin={READING_WIDTH.min} aria-valuemax={READING_WIDTH.max} aria-valuenow={width}
      onPointerDown={onPointerDown} onPointerMove={onPointerMove}
      onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
      onKeyDown={onKey} />
  );
}
