// Shared document display, anchor segmentation, and idempotent upload helpers.
// Keeps web and mobile wording, accepted types, and anchor rendering identical.
import type {
  DocumentState,
  DocumentTextAnchor,
  DocumentVersionView,
  MatterDocument,
} from "./api";
import { ACCEPTED_DOCUMENT_TYPES } from "./api";

export interface DocumentStateInfo {
  readonly label: string;
  readonly tone: "neutral" | "busy" | "ok" | "warn" | "bad";
  readonly detail: string;
}

export const DOCUMENT_STATES: Readonly<Record<DocumentState, DocumentStateInfo>> = Object.freeze({
  uploading: { label: "Uploading", tone: "busy", detail: "Sending the file." },
  quarantined: {
    label: "Waiting for a safety scan",
    tone: "warn",
    detail: "Every file is scanned before anything reads it. Your agent can't use it yet.",
  },
  scanning: { label: "Safety scan", tone: "busy", detail: "Checking the file before it is read." },
  extracting: { label: "Reading", tone: "busy", detail: "Extracting the text and clauses." },
  needs_confirmation: {
    label: "Needs your check",
    tone: "warn",
    detail: "Confirm what was read before your agent relies on it.",
  },
  ready: { label: "Ready", tone: "ok", detail: "Your agent can use this document." },
  partial: {
    label: "Partly read",
    tone: "warn",
    detail: "Some pages could not be read. Your agent uses the rest.",
  },
  rejected: { label: "Not accepted", tone: "bad", detail: "The file was not accepted." },
  failed: {
    label: "Could not be read",
    tone: "bad",
    detail: "Try a clearer copy, or a PDF or Word version.",
  },
});

export const READING_ELIGIBLE_STATES: ReadonlySet<DocumentState> = new Set<DocumentState>([
  "ready",
  "partial",
  "needs_confirmation",
]);

const TYPE_LABELS: Readonly<Record<string, string>> = Object.freeze({
  "application/pdf": "PDF document",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word document",
  "image/png": "Image",
  "image/jpeg": "Image",
});

const ACCEPTED_MIME_SET = new Set<string>(
  ACCEPTED_DOCUMENT_TYPES.split(",")
    .map((t) => t.trim().toLowerCase())
    .filter((t) => t.includes("/")),
);

export const ACCEPTED_DOCUMENT_MIME_LIST: readonly string[] = Object.freeze([...ACCEPTED_MIME_SET]);

export function isAcceptedDocumentMime(mime: string | null | undefined): boolean {
  if (!mime) return false;
  return ACCEPTED_MIME_SET.has(mime.split(";")[0].trim().toLowerCase());
}

export function isHeicMime(mime: string | null | undefined, fileName?: string | null): boolean {
  const clean = (mime ?? "").split(";")[0].trim().toLowerCase();
  if (clean === "image/heic" || clean === "image/heif") return true;
  if (fileName && /\.(heic|heif)$/i.test(fileName)) return true;
  return false;
}

export function documentTypeLabel(mime: string | null | undefined): string {
  return (mime && TYPE_LABELS[mime]) || "Document";
}

export function currentDocumentVersion(doc: MatterDocument): DocumentVersionView | undefined {
  return doc.versions.find((v) => v.id === doc.current_version_id) ?? doc.versions[doc.versions.length - 1];
}

export function documentSizeLabel(bytes: number): string {
  return bytes >= 1_000_000
    ? `${(bytes / 1_000_000).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

export interface TextSegment {
  text: string;
  anchorId: string | null;
}

// Cuts document text into plain runs and highlighted anchor runs. Overlapping
// or out-of-range anchors are skipped rather than rendered incorrectly.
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

export interface PendingDocumentUpload {
  idempotencyKey: string;
  matterId: string;
  fileName: string;
  contentType: string;
  file: Blob;
  status: "queued" | "uploading" | "failed" | "done";
  error: string | null;
}

export function createUploadIdempotencyKey(newId: () => string = () => crypto.randomUUID()): string {
  return `doc_${newId()}`;
}

export interface DocumentUploadApi {
  uploadDocument: (
    matterId: string,
    file: Blob,
    options?: { idempotencyKey?: string; contentType?: string },
  ) => Promise<{ document: MatterDocument; deduplicated: boolean }>;
}

// Uploads a pending document reusing its fixed idempotencyKey across retries.
export async function executeIdempotentUpload(
  client: DocumentUploadApi,
  pending: PendingDocumentUpload,
): Promise<{ document: MatterDocument; deduplicated: boolean }> {
  if (!isAcceptedDocumentMime(pending.contentType)) {
    throw new Error("Only PDF, DOCX, PNG and JPEG files are accepted.");
  }
  return client.uploadDocument(pending.matterId, pending.file, {
    idempotencyKey: pending.idempotencyKey,
    contentType: pending.contentType,
  });
}
