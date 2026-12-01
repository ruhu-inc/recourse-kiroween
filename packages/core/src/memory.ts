// What the personal agent remembers, in words: the labels and grouping the
// memory page uses on the web and in the mobile apps.
import type { MatterItem, MemoryClass, MemoryItem, MemoryTombstone } from "./api";
import { factLabel } from "./factLabels";
import { matterTitle } from "./matters";

export const CLASS_ORDER: MemoryClass[] = ["profile", "matter", "task", "professional_knowledge", "source"];
export const CLASS_LABELS: Record<MemoryClass, string> = {
  profile: "About you",
  matter: "From your chats",
  task: "Ongoing tasks",
  professional_knowledge: "From professionals",
  source: "Sources",
};
export const ORIGIN_LABELS: Record<string, string> = {
  user_assertion: "You told your agent",
  extracted: "Taken from your messages or documents",
  inferred: "Inferred by your agent",
  peer_claim: "Said by another agent",
  retrieval: "From a source",
  runtime: "Recorded while working",
  owner_publication: "Published by its owner",
};
export const STATE_LABELS: Record<string, string> = {
  candidate: "Not confirmed", active: "In use", disputed: "Disputed",
  superseded: "Replaced", expired: "Expired", deleted: "Forgotten",
};
// Said in plain words. The backend's backup_expiry_note is for the record, not
// for this message: it names embeddings and storage soft-delete windows.
export const TOMBSTONE_LABELS: Record<MemoryTombstone["status"], string> = {
  complete: "It is gone.",
  erased: "It has been erased.",
  excluded: "Your agent won't use it again. A minimal record is kept because a retention rule requires it.",
  backup_window: "Your agent won't use it again. Copies in our backups are removed automatically when those backups expire.",
};

// System keys (snake_case) get their fact label; a name the person typed is
// shown exactly as they typed it.
export function memoryLabel(key: string | null): string {
  return !key ? "Note" : /^[a-z0-9_]+$/.test(key) ? factLabel(key) : key;
}

const PAST = new Set(["superseded", "deleted", "expired"]);

// Memories by class, in page order: what is in use, and what was replaced,
// forgotten or expired. Classes with nothing in them are left out.
export function groupMemories(items: readonly MemoryItem[]): {
  memoryClass: MemoryClass; current: MemoryItem[]; history: MemoryItem[];
}[] {
  return CLASS_ORDER.map((memoryClass) => {
    const all = items.filter((i) => i.memory_class === memoryClass);
    return {
      memoryClass,
      current: all.filter((i) => !PAST.has(i.state)),
      history: all.filter((i) => PAST.has(i.state)),
    };
  }).filter((g) => g.current.length + g.history.length > 0);
}

// Name the chat a memory came from; a count only when it is used in several.
export function memoryUsedIn(ids: readonly string[], matters: readonly MatterItem[]): string {
  if (ids.length === 0) return "";
  if (ids.length > 1) return ` · used in ${ids.length} chats`;
  const chat = matters.find((m) => m.id === ids[0]);
  return chat ? ` · from “${matterTitle(chat)}”` : " · used in 1 chat";
}
