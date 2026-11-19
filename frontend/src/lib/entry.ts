// Where a signed-out visitor said they wanted to go before signing in. The
// public landing page adds `?start=<path>` to the address before showing the
// sign-in card, and the app opens that view once a session exists. It only
// picks the first screen; it grants nothing.
export type EntryPath = "chat" | "directory" | "practice";
const PATHS: readonly EntryPath[] = ["chat", "directory", "practice"];

export function entryFromLink(search: string): EntryPath | null {
  const raw = new URLSearchParams(search).get("start");
  return PATHS.includes(raw as EntryPath) ? (raw as EntryPath) : null;
}

// The current address with `start` set (or removed when `path` is null),
// keeping every other part, including the hash Clerk's sign-in uses.
export function withEntry(href: string, path: EntryPath | null): string {
  const url = new URL(href);
  if (path) url.searchParams.set("start", path);
  else url.searchParams.delete("start");
  return url.pathname + url.search + url.hash;
}
