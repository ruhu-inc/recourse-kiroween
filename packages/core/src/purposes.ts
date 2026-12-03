// What a conflict clearance, a consent and every later step are for. The
// codes must match exactly across them (the API compares them), so people
// pick from this list instead of typing a purpose.
export const INTAKE_PURPOSES: Record<string, string> = {
  consultation_request: "Asking about a consultation",
  document_review: "Reviewing documents",
  representation_request: "Asking them to act for you",
};

export const DEFAULT_PURPOSE = "consultation_request";

export function purposeLabel(code: string | null | undefined): string {
  if (!code) return INTAKE_PURPOSES[DEFAULT_PURPOSE];
  return INTAKE_PURPOSES[code] ?? code.replaceAll("_", " ");
}

// A date in words, e.g. "2 Jan 2027".
export function dayLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso
    : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
