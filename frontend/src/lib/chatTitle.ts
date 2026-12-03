// Chat names: how long a name the person gives a chat may be (the API's limit),
// and the file name for an exported copy, which is named by the chat and the
// day rather than by an id (manual test A11).

export const chatTitleMax = 120;

/** A file name such as "Recourse - Deposit dispute - 2026-12-03.json". */
export function exportFileName(title: string | null | undefined, isoDate: string): string {
  const day = /^\d{4}-\d{2}-\d{2}/.test(isoDate) ? isoDate.slice(0, 10) : new Date().toISOString().slice(0, 10);
  // Letters and numbers in any script are kept; characters file systems refuse are dropped.
  const name = (title ?? "")
    .normalize("NFC")
    .replace(/[\\/:*?"<>|\u0000-\u001f\u007f]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 60)
    .trim();
  return `Recourse - ${name || "Chat"} - ${day}.json`;
}
