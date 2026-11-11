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

const TYPE_LABELS: Record<string, string> = {
  "application/pdf": "PDF document",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word document",
  "image/png": "Image",
  "image/jpeg": "Image",
};

export function documentTypeLabel(mime: string | null | undefined): string {
  return (mime && TYPE_LABELS[mime]) || "Document";
}
