// Handle hints for typing (docs/14). The server's rules in
// backend/app/services/handles.py are the only authority: these give instant
// feedback and a starting suggestion, nothing more. A unit test fails if
// HANDLE_PATTERN ever differs from the backend's PATTERN.
import { friendlyError } from "./errors";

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
  // Name the characters that can't be used before anything else, so "A!"
  // doesn't just say it is too short (manual test A2).
  const refused = Array.from(new Set(h.replace(/[a-z0-9-]/g, "").replace(/\s/g, " ").split("")));
  if (refused.length) {
    const shown = refused.map((c) => (c === " " ? "spaces" : `“${c}”`)).join(", ");
    return `Use only letters a to z, numbers and hyphens. ${shown} can't be used.`;
  }
  if (h.length < 3) return "Use at least 3 characters.";
  if (h.length > HANDLE_MAX) return `Use at most ${HANDLE_MAX} characters.`;
  if (!/^[a-z]/.test(h)) return "Start with a letter.";
  return "Use lowercase letters, numbers and single hyphens, not at the start or end.";
}

// The handle or domain a public page's "Talk to this agent" link carries in
// `?agent=@handle`, or null when there is none or it cannot be one.
export function agentFromLink(search: string): string | null {
  const raw = new URLSearchParams(search).get("agent");
  if (!raw) return null;
  const value = normalizeHandle(raw);
  if (pattern.test(value)) return `@${value}`;
  // A verified firm domain such as okafor.law is also a handle (Requirement 37.10).
  return /^(?=.{3,253}$)[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(value) ? `@${value}` : null;
}

// The public page for a handle, on this site.
export function profileLink(handle: string, origin = globalThis.location?.origin ?? ""): string {
  return `${origin}/@${normalizeHandle(handle)}`;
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

// A published handle can change once every 30 days (docs/14 section 6). The
// server enforces it; these only put it into words.
export const RENAME_COOLDOWN_DAYS = 30;

// A day as the handle screens show it, such as "31 December".
export function renameDay(when: string | Date): string {
  return new Date(when).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

// The day a handle renamed now can change again.
export function nextRenameDay(now = new Date()): string {
  const next = new Date(now);
  next.setDate(next.getDate() + RENAME_COOLDOWN_DAYS);
  return renameDay(next);
}

// What to say when saving a handle fails. The server's own refusals (taken,
// too similar, the hold limit) are kept as written; "too soon" names the day
// when it is known. Sign-in, connection and server faults get friendlyError's
// wording. friendlyError alone is not enough: it would call the two 429
// refusals "Recourse is busy".
export function handleSaveError(error: unknown, renameAfter?: string | null, now = new Date()): string {
  const code = (error as { code?: unknown } | null)?.code;
  if (code === "rename_too_soon" && renameAfter && new Date(renameAfter) > now) {
    return `You can change it again after ${renameDay(renameAfter)}.`;
  }
  const message = (error as { message?: unknown } | null)?.message;
  if ((code === "rename_too_soon" || code === "limit_reached") && typeof message === "string" && message) {
    return message;
  }
  return friendlyError(error);
}

// The day a handle may next be changed, in words ("29 December 2026"), or null
// when it may be changed now. `iso` is the server's `handle_rename_after`.
export function renameDate(iso: string | null | undefined, now = new Date()): string | null {
  if (!iso) return null;
  const when = new Date(iso);
  if (Number.isNaN(when.getTime()) || when <= now) return null;
  return when.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}
