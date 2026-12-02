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

export function readingLabel(docLabel: string, view: string, revision?: number | null): string {
  const base = `${docLabel} · ${readingViewLabel(view)}`;
  return revision != null && revision > 1 ? `${base} (version ${revision})` : base;
}
