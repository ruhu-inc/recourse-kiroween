import type { MatterItem } from "./api";

// A matter is named by its topic once it has one; until then by the start of
// its first message, then by where it applies, so a list of chats is not a
// column of "New matter".
export function matterTitle(m: Pick<MatterItem, "topic" | "jurisdiction"> & {
  preview?: string | null; title?: string | null;
}): string {
  // The name the person gave the chat comes first.
  if (m.title) return m.title;
  if (m.topic) return m.topic;
  if (m.preview) return m.preview;
  return m.jurisdiction ? `Matter in ${m.jurisdiction}` : "New matter";
}

export function openedOn(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(undefined, {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}
