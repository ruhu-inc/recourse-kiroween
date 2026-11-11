// Handle hints for typing (docs/14). The server's rules in
// backend/app/services/handles.py are the only authority: these give instant
// feedback and a starting suggestion, nothing more. A unit test fails if
// HANDLE_PATTERN ever differs from the backend's PATTERN.
export const HANDLE_PATTERN = "^[a-z](?:[a-z0-9]|-(?=[a-z0-9])){2,29}$";
const pattern = new RegExp(HANDLE_PATTERN);
export const HANDLE_MAX = 30;

export function normalizeHandle(raw: string): string {
  return raw.trim().replace(/^@/, "").toLowerCase();
}

// A plain-language reason the text cannot be a handle, or null.
export function handleFormatHint(raw: string): string | null {
  const h = normalizeHandle(raw);
  if (pattern.test(h)) return null;
  if (h.length < 3) return "Use at least 3 characters.";
  if (h.length > HANDLE_MAX) return `Use at most ${HANDLE_MAX} characters.`;
  if (!/^[a-z]/.test(h)) return "Start with a letter.";
  return "Use lowercase letters, numbers and single hyphens, not at the start or end.";
}

// A first suggestion from a display name, in whole words.
export function handleFromName(name: string): string {
  const words = name.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase()
    .replace(/&/g, " ").match(/[a-z0-9]+/g) ?? [];
  const stop = new Set(["and", "the", "of", "llp", "ltd", "llc", "inc", "plc"]);
  let kept = words.filter((w) => !stop.has(w));
  if (kept.length === 0) kept = words;
  while (kept.length && /^\d/.test(kept[0])) kept = kept.slice(1);
  let slug = "";
  for (const w of kept) {
    const next = slug ? `${slug}-${w}` : w;
    if (next.length > HANDLE_MAX - 3) break;
    slug = next;
  }
  return slug;
}
