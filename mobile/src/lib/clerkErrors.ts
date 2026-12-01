// Clerk's sign-in errors, read defensively: an API error carries a list of
// { code, message, longMessage }; other failures are plain errors.
type ClerkLike = {
  code?: unknown;
  message?: unknown;
  longMessage?: unknown;
  errors?: { code?: unknown; message?: unknown; longMessage?: unknown }[];
};

function first(error: unknown): ClerkLike | undefined {
  if (!error || typeof error !== "object") return undefined;
  const e = error as ClerkLike;
  return Array.isArray(e.errors) && e.errors.length ? e.errors[0] : e;
}

export function clerkErrorCode(error: unknown): string | null {
  const code = first(error)?.code;
  return typeof code === "string" ? code : null;
}

export function clerkErrorMessage(error: unknown): string {
  switch (clerkErrorCode(error)) {
    case "form_code_incorrect":
      return "That code isn't right. Check the email and try again.";
    case "verification_expired":
      return "That code has expired. Start again to get a new one.";
    case "form_param_format_invalid":
      return "Enter a valid email address.";
    case "too_many_requests":
      return "Too many attempts. Wait a moment and try again.";
  }
  const e = first(error);
  const text = typeof e?.longMessage === "string" ? e.longMessage
    : typeof e?.message === "string" ? e.message : "";
  return text || "That didn't work. Try again.";
}
