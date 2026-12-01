// The server never stores a document's file name (it can itself be personal
// information). The name the person chose is kept on this device only for the
// session and cleared on sign-out.
const names = new Map<string, string>();

export function rememberDocumentName(documentId: string, name: string): void {
  if (documentId && name.trim()) {
    names.set(documentId, name.trim());
  }
}

export function documentName(documentId: string): string | null {
  return names.get(documentId) ?? null;
}

export function clearDocumentNames(): void {
  names.clear();
}
