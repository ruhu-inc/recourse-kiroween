// Whether the open matter's documents should be checked again soon.
//
// A version being uploaded, scanned or read moves on by itself, so the list is
// checked again until it settles. A version waiting for its safety scan moves on
// only if a scanner picks it up: right after upload that takes a second or two,
// so a new one is checked too, for a few minutes. One still waiting after that
// has no scanner or a failed scan, and polling would never end.
import type { DocumentVersionView, MatterDocument } from "./api";

export const BUSY_DOCUMENT_STATES = new Set(["uploading", "scanning", "extracting"]);
export const NEW_UPLOAD_SCAN_WAIT_MS = 3 * 60 * 1000;

export function versionIsSettling(version: DocumentVersionView, now: number): boolean {
  if (version.superseded) return false;
  if (BUSY_DOCUMENT_STATES.has(version.state)) return true;
  if (version.state !== "quarantined" || !version.uploaded_at) return false;
  const uploaded = Date.parse(version.uploaded_at);
  return Number.isFinite(uploaded) && now - uploaded < NEW_UPLOAD_SCAN_WAIT_MS;
}

export function documentsSettling(documents: MatterDocument[], now: number = Date.now()): boolean {
  return documents.some((d) => d.versions.some((v) => versionIsSettling(v, now)));
}
