// The server never stores a document's file name (it can itself be personal
// information). The name the person chose is remembered on this device only,
// so their own list reads "Tenancy agreement.pdf" rather than "PDF document".
const KEY = "recourse-document-names";

function read(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, string>;
  } catch {
    return {};
  }
}

export function rememberDocumentName(documentId: string, name: string): void {
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...read(), [documentId]: name }));
  } catch {
    // Storage blocked or full: the list falls back to the document type.
  }
}

export function documentName(documentId: string): string | null {
  return read()[documentId] ?? null;
}

export function clearDocumentNames(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // Storage unavailable.
  }
}

const TYPE_LABELS: Record<string, string> = {
  "application/pdf": "PDF document",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word document",
  "image/png": "Image",
  "image/jpeg": "Image",
};

export function documentTypeLabel(mime: string | null | undefined): string {
  return (mime && TYPE_LABELS[mime]) || "Document";
}

// A document "reading" is one way of reading a file: as written, or with its
// tracked changes applied or rejected. People see the view's name, never the
// reading's ID ("Tenancy agreement.pdf · As authored").
const READING_VIEW_LABELS: Record<string, string> = {
  as_authored: "As authored",
  proposed_changes_applied: "Proposed changes applied",
  proposed_changes_rejected: "Proposed changes rejected",
  confirmed_clean_copy: "Confirmed clean copy",
};

export function readingViewLabel(view: string): string {
  if (READING_VIEW_LABELS[view]) return READING_VIEW_LABELS[view];
  const plain = view.replaceAll("_", " ").trim();
  return plain ? plain.charAt(0).toUpperCase() + plain.slice(1) : "Reading";
}

// The same view in a sentence: "Your agent reads it with the proposed changes applied."
const READING_VIEW_PHRASES: Record<string, string> = {
  as_authored: "as written",
  proposed_changes_applied: "with the proposed changes applied",
  proposed_changes_rejected: "without the proposed changes",
  confirmed_clean_copy: "as a clean copy",
};

export function readingViewPhrase(view: string): string {
  return READING_VIEW_PHRASES[view] ?? readingViewLabel(view).toLowerCase();
}

// A reading's row revision counts saves, not versions people chose, so it is
// never shown ("version 2" after one upload was the D4 bug).
export function readingLabel(docLabel: string, view: string): string {
  return `${docLabel} · ${readingViewLabel(view)}`;
}

// Which of a document's uploaded files is in use, counted from 1 for people.
// Only worth saying once a file has been replaced.
export function fileVersionLabel(versionIds: readonly string[], currentId: string | null): string | null {
  if (versionIds.length < 2 || !currentId) return null;
  const at = versionIds.indexOf(currentId);
  return at < 0 ? null : `Version ${at + 1} of ${versionIds.length}`;
}

// Why a file with pending edits can't be read reliably, in plain words.
const UNSUPPORTED_FEATURES: Record<string, string> = {
  ocr_uncertain_words: "some words in the scan are unclear",
  revision_map_unavailable: "its tracked changes couldn't be worked out",
  revisions_in_unextracted_parts: "it has tracked changes in parts that couldn't be read",
};

export function unsupportedFeatureText(code: string): string {
  return UNSUPPORTED_FEATURES[code] ?? code.replaceAll("_", " ");
}
