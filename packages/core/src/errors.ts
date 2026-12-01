// Turns a failure into a sentence a person can act on. Messages the server
// already wrote for people (validation, conflicts, refusals) are kept as they
// are; technical failures (sign-in, network, overload, server faults) get a
// plain explanation and a next step instead of "Error: malformed token".
// Duck-typed on `status`, so it works for ApiError without importing the API.

const SIGNED_OUT = "Your sign-in has expired. Sign in again to continue; nothing was changed.";
const OFFLINE = "Can't reach Recourse right now. Check your connection and try again.";
const BUSY = "Recourse is busy right now. Wait a moment and try again.";
const SERVER = "Something went wrong on our side. Nothing was changed; try again in a moment.";

export function friendlyError(error: unknown): string {
  const status = typeof (error as { status?: unknown } | null)?.status === "number"
    ? (error as { status: number }).status
    : null;
  const raw = error instanceof Error ? error.message : String(error ?? "");
  const message = raw.replace(/^Error:\s*/, "").trim();

  const code = (error as { code?: unknown } | null)?.code;
  if (status === 401) return SIGNED_OUT;
  // A 429 is usually load, but a rule with its own wording (such as changing
  // a handle once every 30 days) keeps the server's sentence.
  if (status === 429 && code === "rename_too_soon" && message) return message;
  if (status === 429) return BUSY;
  if (status !== null && status >= 500) return SERVER;
  // fetch() rejects with a TypeError when the network is unreachable.
  if (status === null && (error instanceof TypeError || /failed to fetch|network ?error|network request failed|load failed/i.test(message))) {
    return OFFLINE;
  }
  if (!message || /^request failed \(\d+\)$/.test(message)) {
    return "That didn't work. Try again; if it keeps happening, reload the page.";
  }
  return message;
}
