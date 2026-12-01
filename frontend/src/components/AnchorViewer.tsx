// Inspect a cited document anchor: verified quote, locator, extraction status,
// tracked-change reading label and OCR label (private-documents Requirement 15, task 9.9).
import { useEffect, useState } from "react";
import { api, type AnchorInspection } from "../lib/api";
import { TranslatablePassage } from "./TranslatablePassage";

const READING_LABELS: Record<string, string> = {
  selected_text: "Selected text",
  proposed_insertion: "Proposed insertion",
  proposed_deletion: "Proposed deletion",
  commentary: "Commentary",
};

const EXTRACTION_LABELS: Record<string, string> = {
  complete: "Complete extraction",
  partial: "Partial extraction",
  needs_confirmation: "Needs confirmation",
};

export function formatAnchorLocator(anchor: AnchorInspection): string {
  const parts: string[] = [];
  if (anchor.locator.printed_page_label) {
    parts.push(`Page ${anchor.locator.printed_page_label}`);
  } else if (anchor.locator.page != null) {
    parts.push(`Page ${anchor.locator.page}`);
  }
  if (anchor.locator.block_ref) {
    parts.push(anchor.locator.block_ref);
  }
  return parts.join(" · ") || "Document excerpt";
}

export function AnchorViewer({
  matterId,
  anchorId,
  onClose,
}: {
  matterId: string;
  anchorId: string;
  onClose: () => void;
}) {
  const [anchor, setAnchor] = useState<AnchorInspection | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    setAnchor(null);
    api
      .inspectAnchor(matterId, anchorId)
      .then((res) => {
        if (!active) return;
        setAnchor(res.anchor);
      })
      .catch(() => {
        if (!active) return;
        setError("This source excerpt is no longer available.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [matterId, anchorId]);

  return (
    <div className="anchor-viewer" role="region" aria-label="Citation excerpt">
      <div className="anchor-viewer-head">
        <span className="anchor-viewer-title">Source excerpt</span>
        <button type="button" className="link-btn" onClick={onClose}>
          Close
        </button>
      </div>
      {loading && <p className="muted small" role="status">Loading excerpt…</p>}
      {error && <p className="error small" role="alert">{error}</p>}
      {anchor && (
        <>
          <div className="anchor-viewer-meta">
            <span className="anchor-locator">{formatAnchorLocator(anchor)}</span>
            <span className="anchor-badge">
              {READING_LABELS[anchor.reading_label] ?? "Selected text"}
            </span>
            <span className="anchor-badge">
              {EXTRACTION_LABELS[anchor.extraction_status] ?? anchor.extraction_status}
            </span>
            {anchor.ocr_label && (
              <span className="anchor-badge anchor-badge-warn">Unverified OCR text</span>
            )}
          </div>
          <TranslatablePassage text={anchor.quote} kind="document" className="anchor-quote" />
        </>
      )}
    </div>
  );
}
