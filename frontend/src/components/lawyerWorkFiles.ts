import type { MatterDocument } from "../lib/api";

// The current, ready version of each document: the only files a direct chat or
// a shared package may carry. `index` is the document's position, for labels.
export function readyVersions(documents: MatterDocument[]): Array<{ documentId: string; versionId: string; index: number }> {
  const out: Array<{ documentId: string; versionId: string; index: number }> = [];
  documents.forEach((doc, index) => {
    const current = doc.versions.find((v) => v.id === doc.current_version_id);
    if (doc.current_version_id && current?.state === "ready") {
      out.push({ documentId: doc.id, versionId: doc.current_version_id, index });
    }
  });
  return out;
}
