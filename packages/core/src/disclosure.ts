// Shared lawyer directory and exact disclosure preview wording (Requirements 3.2, 10.1, 10.2).
// Both web and mobile take their disclosure preview, privacy boundary, and
// consent wording from here so neither app can drift.
import type { LawyerMatches, MandatePreview, MatterItem } from "./api";
import { matterTitle } from "./matters";

export const CONTACT_STEPS = [
  "Choose Who",
  "Choose What to Share",
  "Your Question",
  "Review and Send",
] as const;

export const DEFAULT_CONTACT_GOAL =
  "Ask whether they handle this and what a consultation involves";

export const DEFAULT_CONTACT_QUESTION =
  "Do you handle this kind of matter, and what does a consultation involve?";

export const DISCLOSURE_COPY = Object.freeze({
  directoryIntro:
    "Suggestions come from what you've told Recourse about your matter. Searching shares nothing; if you contact someone, you approve exactly what is shared first.",
  emptyNoListings:
    "Only lawyers and firms whose practice has been verified, and whose agent is published, are listed.",
  factsNotice: (jurisdiction: string) =>
    `None are shared unless you tick them. The firm always sees your question and the jurisdiction (${jurisdiction}).`,
  noConfirmedFacts:
    "No confirmed facts available to share. The professional will only see your purpose and jurisdiction.",
  privacyBoundary:
    "Privacy boundary: excluded and unconfirmed facts stay in your private vault and are refused by the server.",
  missingBudgets:
    "Model limits couldn’t be loaded. Reload and review them before sending.",
  whatHappensRecipient: (preview: MandatePreview) => {
    const target =
      preview.recipients.length === 1
        ? preview.recipients[0].display_name
        : `${preview.recipients.length} professionals`;
    const unit = preview.max_messages === 1 ? "message" : "messages";
    return `Your agent asks your question to ${target}, in at most ${preview.max_messages} ${unit}.`;
  },
  whatHappensScope: (jurisdiction: string) =>
    `They see the jurisdiction (${jurisdiction}) and only the facts you tick.`,
  whatHappensCap: (nanos: number) =>
    `The AI work for this request is capped at ${formatCostCap(nanos, 2)}. This is a usage limit, not a payment or a quote for legal services.`,
  previewChangedNotice:
    "The details changed since this preview was opened. Review the updated package below before confirming.",
  confirmAndSend: "Confirm and Send",
});

// Zero is a real limit; a missing one blocks consent rather than defaulting.
export function budgetsAvailable(preview: MandatePreview): boolean {
  return (
    Number.isSafeInteger(preview.max_tokens) &&
    preview.max_tokens >= 0 &&
    Number.isSafeInteger(preview.max_model_calls) &&
    preview.max_model_calls >= 0 &&
    Number.isSafeInteger(preview.max_cost_usd_nanos) &&
    preview.max_cost_usd_nanos >= 0
  );
}

export function formatCostCap(nanos: number, digits = 2): string {
  return (nanos / 1_000_000_000).toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: digits,
  });
}

// The one-line decision shown beside the send button and in the summary.
export function requestSummaryLine(preview: MandatePreview, sharedKeys: ReadonlySet<string>): string {
  const count = preview.shared_facts.filter((f) => sharedKeys.has(f.key)).length;
  const to =
    preview.recipients.length === 1
      ? `To ${preview.recipients[0].display_name}: `
      : `To ${preview.recipients.length} professionals: `;
  return (
    to +
    "your question" +
    (count === 0
      ? " and the jurisdiction only."
      : `, the jurisdiction and ${count} ${count === 1 ? "fact" : "facts"}.`)
  );
}

// True when the request had something to match on, so an empty list means
// "nothing matched" rather than "nobody is listed".
export function hadSomethingToMatch(r: LawyerMatches): boolean {
  return Boolean(r.query.trim() || r.matter_jurisdiction || r.matter_topic);
}

// One sentence on what the suggestions are based on, in the person's terms.
export function directorySummaryLine(r: LawyerMatches, matter: MatterItem | null): string {
  const n = r.matches.length;
  const count = `${n} ${n === 1 ? "lawyer or firm" : "lawyers and firms"}`;
  const place = r.matter_jurisdiction;
  const about = matter ? `“${matterTitle(matter)}”` : null;
  if (r.query && about) return `${count} for “${r.query}”, with your matter ${about} in mind.`;
  if (r.query) return `${count} for “${r.query}”.`;
  if (about) return `Based on your matter ${about}${place ? ` in ${place}` : ""}: ${count} who may help.`;
  return `${count} listed.`;
}
