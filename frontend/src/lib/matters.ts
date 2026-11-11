import type { MatterItem } from "./api";

// A matter is named by its topic once the agent has one; until then by where
// it applies, so a list of new matters is not a column of "Untitled".
export function matterTitle(m: Pick<MatterItem, "topic" | "jurisdiction">): string {
  if (m.topic) return m.topic;
  return m.jurisdiction ? `Matter in ${m.jurisdiction}` : "New matter";
}

export function openedOn(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString(undefined, {
    day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}
