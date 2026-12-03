// Guest chat: a visitor can talk to their agent for a few free replies before
// signing in. The API signs a short-lived guest token; it lives in this
// browser only and is sent like any bearer token. Signing in hands it back to
// the API, which moves the guest chat into the account.
import { ApiError, apiUrl, req } from "./api";

const KEY = "recourse.guest";

export interface GuestSession {
  token: string;
  expires_at: string;
  free_replies: number;
}

export interface GuestStatus {
  free_replies: number;
  replies_used: number;
  expires_at: string;
}

export type ClaimResult =
  | { outcome: "adopted"; matter_ids: string[] }
  | { outcome: "not_claimable" }
  | { outcome: "expired" };

function read(): GuestSession | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return null;
    const session = JSON.parse(raw) as GuestSession;
    if (!session?.token || !session.expires_at) return null;
    if (Date.parse(session.expires_at) <= Date.now()) {
      window.localStorage.removeItem(KEY);
      return null;
    }
    return session;
  } catch {
    return null;
  }
}

function write(session: GuestSession | null): void {
  try {
    if (session) window.localStorage.setItem(KEY, JSON.stringify(session));
    else window.localStorage.removeItem(KEY);
  } catch {
    // Private windows can refuse storage: the chat still works for this tab.
  }
}

let memory: GuestSession | null = null;

/** The guest session on this device, if one has started and not expired. */
export function currentGuest(): GuestSession | null {
  if (memory && Date.parse(memory.expires_at) > Date.now()) return memory;
  memory = read();
  return memory;
}

export function forgetGuest(): void {
  memory = null;
  write(null);
}

let starting: Promise<GuestSession> | null = null;

/** Starts a guest session the first time the visitor sends something. */
export async function startGuest(): Promise<GuestSession> {
  const existing = currentGuest();
  if (existing) return existing;
  starting ??= (async () => {
    try {
      const res = await fetch(apiUrl("/v1/guest/sessions"), { method: "POST", cache: "no-store" });
      if (!res.ok) {
        const problem = await res.json().catch(() => ({}));
        const body = problem?.detail && typeof problem.detail === "object" ? problem.detail : problem;
        // Guest chat switched off (404) or too many new chats from this
        // network (429): the visitor can still sign in and carry on.
        if (res.status === 404 || res.status === 429) {
          throw new ApiError(res.status, body?.message ?? "Sign in to start a chat.",
            "sign_in_required", "start_chat");
        }
        throw new ApiError(res.status, body?.message ?? "Couldn't start a chat. Try again.",
          body?.code ?? null, body?.reason ?? null);
      }
      const session = (await res.json()) as GuestSession;
      memory = session;
      write(session);
      return session;
    } finally {
      starting = null;
    }
  })();
  return starting;
}

/**
 * Whether a visitor can chat without an account. Asked before they type, so a
 * guest isn't told only after writing a whole message (manual test G1). Null
 * when it can't be told; the send itself still asks them to sign in then.
 */
export async function guestChatAvailable(): Promise<boolean | null> {
  try {
    const res = await fetch(apiUrl("/v1/guest/availability"), { cache: "no-store" });
    if (!res.ok) return null;
    const body = (await res.json()) as { available?: unknown };
    return typeof body.available === "boolean" ? body.available : null;
  } catch {
    return null;
  }
}

// What a visitor typed on the home page, kept for this tab so it survives
// signing in (the app starts afresh for the account) and a reload (G3).
const DRAFT_KEY = "recourse.guestDraft";

export function rememberGuestDraft(text: string): void {
  try {
    if (text.trim()) window.sessionStorage.setItem(DRAFT_KEY, text);
    else window.sessionStorage.removeItem(DRAFT_KEY);
  } catch {
    // Storage refused: the box still holds it while the page is open.
  }
}

/** The visitor's saved words, if any. */
export function savedGuestDraft(): string {
  try {
    return window.sessionStorage.getItem(DRAFT_KEY) ?? "";
  } catch {
    return "";
  }
}

/** Token provider for signed-out visitors: starts the session on first use. */
export async function guestToken(): Promise<string> {
  return (await startGuest()).token;
}

export function guestStatus(): Promise<GuestStatus> {
  return req<GuestStatus>("GET", "/v1/guest/status");
}

/** Hands the guest session to the signed-in account. Call with the account's token provider set. */
export async function claimGuest(token: string): Promise<ClaimResult> {
  try {
    const r = await req<{ outcome: "adopted"; matter_ids: string[] }>("POST", "/v1/guest/claim", { token });
    return { outcome: "adopted", matter_ids: r.matter_ids ?? [] };
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) return { outcome: "not_claimable" };
    if (e instanceof ApiError && (e.status === 410 || e.status === 404)) return { outcome: "expired" };
    throw e;
  }
}

/** The visitor's own words from a guest chat, to carry into a new chat when it can't be moved. */
export async function guestWords(token: string): Promise<string> {
  const headers = { Authorization: `Bearer ${token}` };
  try {
    const list = await fetch(apiUrl("/v1/inquiries"), { headers, cache: "no-store" });
    if (!list.ok) return "";
    const { matters } = await list.json() as { matters: Array<{ id: string }> };
    const latest = matters?.[0];
    if (!latest) return "";
    const res = await fetch(apiUrl(`/v1/inquiries/${latest.id}/timeline`), { headers, cache: "no-store" });
    if (!res.ok) return "";
    const { turns } = await res.json() as { turns: Array<{ role?: string; speaker?: string; text?: string }> };
    return (turns ?? [])
      .filter((t) => (t.role ?? t.speaker) === "user" && t.text)
      .map((t) => t.text!.trim())
      .join("\n\n");
  } catch {
    return "";
  }
}
