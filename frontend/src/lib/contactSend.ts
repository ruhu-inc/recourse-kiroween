// Consent and delivery for "Confirm and send".
//
// Two rules live here so they can be tested without rendering the app:
//
// 1. What is granted is what was shown. Confirming rebuilds the disclosure
//    package from live server state so its hash binds the ticked facts. If a
//    fact, a recipient or a limit changed since the screen was drawn (another
//    tab, another device, a republished agent), that rebuilt package is not what
//    the user read. It is never granted silently: the caller shows it instead.
//
// 2. One confirmation sends each recipient one request. The mandate, each
//    thread and each message id are created once per confirmation and reused if
//    the user confirms again after a failure, so a retry finishes the send
//    without repeating the part that already succeeded.
import type { Mandate, MandatePreview, SendAccepted, Thread } from "./api";

export interface ContactApi {
  previewMandate(body: {
    grantee_agent_id: string;
    matter_id: string;
    goal: string;
    question: string;
    recipient_agent_ids: string[];
    message_types: string[];
    requested_fact_keys: string[];
  }): Promise<MandatePreview>;
  grantMandate(previewHash: string): Promise<Mandate>;
  openThread(initiatorAgentId: string, recipientAgentId: string, matterId: string): Promise<Thread>;
  sendMessage(actingAgentId: string, body: {
    thread_id: string;
    client_message_id: string;
    recipient_agent_id: string;
    message_type: string;
    purpose: string;
    payload: string;
    mandate_id: string;
    disclosed_fact_keys: string[];
  }): Promise<SendAccepted>;
}

export interface ContactIntent {
  agentId: string;
  matterId: string;
  // The preview on screen when the user pressed Confirm.
  shown: MandatePreview;
  chosenKeys: string[];
  goal: string;
  question: string;
}

interface RecipientProgress {
  clientMessageId: string;
  threadId?: string;
  jobId?: string | null;
  sent: boolean;
  held?: boolean;
}

export interface SendAttempt {
  key: string;
  // Null once the server has refused it; the next confirmation asks again.
  mandateId: string | null;
  confirmed: MandatePreview;
  recipients: Record<string, RecipientProgress>;
}

// Thrown instead of granting when the live package is not the one on screen.
export class PreviewChanged extends Error {
  constructor() {
    super("The details changed since this preview was opened.");
    this.name = "PreviewChanged";
  }
}

// Checked by name, not instanceof: a subclass of Error loses its prototype when
// compiled for older targets, and the name survives either way.
export function isPreviewChanged(e: unknown): boolean {
  return (e as { name?: string } | null)?.name === "PreviewChanged";
}

const same = (a: readonly string[], b: readonly string[]) =>
  a.length === b.length && [...a].sort().join("\u0000") === [...b].sort().join("\u0000");

// True when the package the server would grant differs, in anything the user
// was shown, from the preview on screen. `shown` lists every confirmed fact;
// `confirmed` carries only the ticked ones.
export function previewDiffers(
  shown: MandatePreview, confirmed: MandatePreview, chosenKeys: readonly string[],
  goal: string, question: string,
): boolean {
  if (confirmed.goal !== goal || confirmed.question !== question) return true;
  if (confirmed.jurisdiction !== shown.jurisdiction) return true;
  if (!same(confirmed.message_types, shown.message_types)) return true;
  for (const limit of ["max_messages", "max_hop_depth", "max_tokens", "max_model_calls",
    "max_cost_usd_nanos"] as const) {
    if (confirmed[limit] !== shown[limit]) return true;
  }
  if (confirmed.recipients.length !== shown.recipients.length) return true;
  for (const now of confirmed.recipients) {
    const then = shown.recipients.find((r) => r.agent_id === now.agent_id);
    if (!then || then.display_name !== now.display_name
      || then.owner_display_name !== now.owner_display_name
      || then.agent_type !== now.agent_type || then.verified !== now.verified
      || !same(then.jurisdictions, now.jurisdictions)
      || !same(then.practice_areas, now.practice_areas)) return true;
  }
  if (!same(confirmed.shared_facts.map((f) => f.key), chosenKeys)) return true;
  return confirmed.shared_facts.some(
    (f) => shown.shared_facts.find((s) => s.key === f.key)?.value !== f.value);
}

// After a change, keep a fact ticked only if the user ticked it and its value is
// the one they saw. A changed or new value has to be opted into again.
export function keptSelection(
  shown: MandatePreview, current: MandatePreview, selected: ReadonlySet<string>,
): Set<string> {
  const seen = new Map(shown.shared_facts.map((f) => [f.key, f.value]));
  return new Set(current.shared_facts
    .filter((f) => selected.has(f.key) && seen.get(f.key) === f.value)
    .map((f) => f.key));
}

// Everything the user is consenting to send. The same key means the same
// request, so a second confirmation continues the first one.
function intentKey(i: ContactIntent): string {
  const keys = [...i.chosenKeys].sort();
  return JSON.stringify([i.agentId, i.matterId, i.shown.recipients.map((r) => r.agent_id).sort(),
    keys.map((k) => [k, i.shown.shared_facts.find((f) => f.key === k)?.value ?? null]),
    i.shown.jurisdiction, i.goal, i.question]);
}

export function sentCount(attempt: SendAttempt | null): number {
  return attempt ? Object.values(attempt.recipients).filter((r) => r.sent && !r.held).length : 0;
}

// Grant (once) and send (once per recipient). `attempt.current` holds progress
// between calls and is cleared when every recipient has been sent. Returns the
// worker job ids.
export async function sendConfirmed(
  api: ContactApi, attempt: { current: SendAttempt | null }, intent: ContactIntent,
  newId: () => string = () => crypto.randomUUID(),
  onHeld?: (count: number) => void,
): Promise<string[]> {
  const key = intentKey(intent);
  let progress = attempt.current?.key === key ? attempt.current : null;
  if (!progress?.mandateId) {
    const confirmed = await api.previewMandate({
      grantee_agent_id: intent.agentId,
      matter_id: intent.matterId,
      goal: intent.goal,
      question: intent.question,
      recipient_agent_ids: intent.shown.recipients.map((r) => r.agent_id),
      message_types: intent.shown.message_types,
      requested_fact_keys: [...intent.chosenKeys],
    });
    if (previewDiffers(intent.shown, confirmed, intent.chosenKeys, intent.goal, intent.question)) {
      throw new PreviewChanged();
    }
    const mandate = await api.grantMandate(confirmed.preview_hash);
    // Recipients already reached under an earlier permission stay reached.
    progress = { key, mandateId: mandate.id, confirmed, recipients: progress?.recipients ?? {} };
    attempt.current = progress;
  }
  const mandateId = progress.mandateId as string;
  try {
    for (const r of progress.confirmed.recipients) {
      // The id is fixed before the first try: a retry of a send whose response
      // was lost is the same message to the server, not a second one.
      const entry = (progress.recipients[r.agent_id] ??= { clientMessageId: newId(), sent: false });
      if (entry.sent) continue;
      entry.threadId ??= (await api.openThread(intent.agentId, r.agent_id, intent.matterId)).thread_id;
      const sent = await api.sendMessage(intent.agentId, {
        thread_id: entry.threadId,
        client_message_id: entry.clientMessageId,
        recipient_agent_id: r.agent_id,
        message_type: "service_query",
        purpose: progress.confirmed.goal,
        payload: progress.confirmed.question,
        mandate_id: mandateId,
        disclosed_fact_keys: [...intent.chosenKeys],
      });
      entry.held = sent.state === "awaiting_disclosure";
      entry.sent = true;
      entry.jobId = sent.job_id;
    }
  } catch (e) {
    // A refused permission (revoked, used up, or needing fresh consent) cannot
    // be reused. The next confirmation previews and grants again, and still
    // skips the recipients this one reached.
    const status = (e as { status?: number } | null)?.status;
    if (status === 403 || status === 404) progress.mandateId = null;
    throw e;
  }
  onHeld?.(Object.values(progress.recipients).filter(entry => entry.held).length);
  attempt.current = null;
  return Object.values(progress.recipients).flatMap((r) => (r.jobId ? [r.jobId] : []));
}
