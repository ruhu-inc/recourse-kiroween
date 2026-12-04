// How a matter's persisted turns are shown: the item types the timeline
// renders and the mapping from server turns to them. Shared by the web and
// mobile apps so both say exactly the same thing about every event.
import type { TimelineTurn } from "./api";
import { factLabel } from "./factLabels";

// Presence: the agent's state, shown through its avatar. Durable-task states
// map onto this small set of modes.
export type Presence =
  | "idle"
  | "thinking"
  | "working"
  | "waiting"
  | "blocked"
  | "done";

export const PRESENCE_LABEL: Record<Presence, string> = {
  idle: "Ready",
  thinking: "Thinking",
  working: "Working",
  waiting: "Waiting for a reply",
  blocked: "Needs your decision",
  done: "Done",
};

// Map a durable-task state to a presence mode.
export function presenceForTaskState(state: string): Presence {
  switch (state) {
    case "running":
      return "working";
    case "queued":
    case "scheduled":
      return "thinking";
    case "waiting_for_user":
      return "blocked";
    case "waiting_for_agent":
    case "waiting_for_lawyer":
      return "waiting";
    case "paused":
    case "cancelled":
    case "expired":
    case "failed":
      return "idle";
    case "succeeded":
      return "done";
    default:
      return "idle";
  }
}

export type AvatarKind = "own-agent" | "agent" | "person";

// Who an event is about, so it can show their avatar and state.
export interface TimelineActor {
  name: string;
  seed?: string | null;
  kind: AvatarKind;
  presence?: Presence;
}

export interface TimelineTrustCard {
  variant: "firewall" | "lineage";
  title: string;
  badge: string;
  details: string[];
}

export type TimelineItem = (
  // `research`: a research check the person asked for (from the chat or the
  // Inspector), not a message they typed. `sending`: shown at once while the
  // message is on its way, before the server has saved it.
  // `turnId`: the saved turn, when known. `noReply`: the latest message whose
  // reply failed; the timeline offers to try it again under it.
  | { kind: "user"; text: string; research?: boolean; sending?: boolean;
      turnId?: string; noReply?: boolean }
  // `research`: the answer of a research check, not an ordinary chat reply.
  // `cutShort`: the reply stopped at its length limit; what it wrote is kept.
  | { kind: "agent"; text: string; research?: boolean; cutShort?: boolean }
  | { kind: "system"; text: string; actor?: TimelineActor; trustCard?: TimelineTrustCard }
  | { kind: "review"; text: string; reviewer: string }
  // A sharing decision the person made (a granted mandate). Not a review.
  | { kind: "consent"; text: string }
  | {
    kind: "peer";
    text: string;
    // The responding professional agent's display name and its owner, shown
    // from server data so every professional reply identifies as AI and names
    // who stands behind it (never a hardcoded string).
    sender: string;
    senderId?: string | null;
    senderHandle?: string | null;
    ownerDisplayName: string;
    agentType: string | null;
    provenance: string | null;
    authorDisplayName?: string | null;
    // Server-bound scope of a professional reply.
    replyScope?: string | null;
  }
) & { at?: string | null };


export const KNOWN_REPLY_SCOPES = new Set([
  "service_information",
  "scheduling",
  "intake_question",
  "legal_advice",
  "legal_opinion",
  "document_review",
]);

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

function strList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.trim().length > 0) : [];
}

// Older cut-short replies had this English note appended by the server. The
// note is now shown by the app in the person's language from `cutShort`, so
// it is taken off old replies to avoid showing it twice.
export const LEGACY_CUT_SHORT_NOTE =
  "\n\n*This reply was cut short. Ask me to carry on and I'll pick up where I stopped.*";

export function withoutLegacyCutShortNote(text: string): string {
  return text.endsWith(LEGACY_CUT_SHORT_NOTE) ? text.slice(0, -LEGACY_CUT_SHORT_NOTE.length) : text;
}

const GENERIC_FAILURE = "processing did not complete";

// What became of a request to a firm's agent, in the order it can happen.
const REQUEST_KINDS = new Set([
  "request_sent", "failed", "waiting", "held_for_screening", "declined", "prepared_private",
]);
// States after which sending again to the same firm is a retry of the same request.
const RETRYABLE = new Set(["failed", "held_for_screening"]);
// States that end a request without a reply.
const ENDED = new Set(["declined", "prepared_private"]);

// The chat shows one line per request to a firm's agent, not a log: the line
// sits where the request was made and says its latest state (sent, failed,
// waiting for review, …). Sending again after a failure updates the same
// line, and once the firm's reply arrives the line goes, since the reply
// itself is shown. Turns are oldest first; other turns pass through as they
// are. The full record stays on the server and in the matter's activity.
export function collapseRequestTurns(turns: readonly TimelineTurn[]): TimelineTurn[] {
  const out: (TimelineTurn | null)[] = [];
  interface Run { slot: number; at: string | null | undefined; state: string }
  const open = new Map<string, Run[]>();
  const place = (run: Run, t: TimelineTurn) => {
    out[run.slot] = { ...t, created_at: run.at ?? t.created_at };
    run.state = t.kind ?? "";
  };
  for (const t of turns) {
    const agent = t.role === "event" ? str(t.data?.recipient_agent_id) : "";
    const kind = t.kind ?? "";
    if (!agent || (kind !== "reply" && !REQUEST_KINDS.has(kind))) { out.push(t); continue; }
    const runs = open.get(agent) ?? [];
    open.set(agent, runs);
    if (kind === "reply") {
      // A reviewed reply ends the request waiting for review; any other ends
      // the oldest request still waiting for an answer.
      const reviewed = str(t.data?.provenance) === "human_reviewed";
      let i = runs.findIndex((r) => r.state === (reviewed ? "waiting" : "request_sent"));
      if (i < 0) i = runs.findIndex((r) => r.state !== "failed");
      if (i >= 0) { out[runs[i].slot] = null; runs.splice(i, 1); }
      out.push(t);
      continue;
    }
    if (kind === "request_sent") {
      const retry = [...runs].reverse().find((r) => RETRYABLE.has(r.state));
      if (retry) place(retry, t);
      else { runs.push({ slot: out.length, at: t.created_at, state: kind }); out.push(t); }
      continue;
    }
    let run = [...runs].reverse().find((r) => r.state === "request_sent") ?? runs[runs.length - 1];
    if (run) place(run, t);
    else { run = { slot: out.length, at: t.created_at, state: kind }; runs.push(run); out.push(t); }
    if (ENDED.has(kind)) runs.splice(runs.indexOf(run), 1);
  }
  return out.filter((t): t is TimelineTurn => t !== null);
}

// Map one persisted turn to what the timeline renders. Network events carry
// server-resolved names, owner, provenance and the real reply text.
export function turnContent(t: TimelineTurn): TimelineItem {
  if (t.role === "user") {
    return t.kind === "research_question"
      ? { kind: "user", text: t.text, research: true }
      : { kind: "user", text: t.text };
  }
  if (t.role === "agent") {
    if (t.kind === "legal_assessment") return { kind: "agent", text: t.text, research: true };
    return t.data?.cut_short === true
      ? { kind: "agent", text: withoutLegacyCutShortNote(t.text), cutShort: true }
      : { kind: "agent", text: t.text };
  }
  if (t.role === "system") return { kind: "system", text: t.text };
  const d = t.data;
  const name = str(d.recipient_display_name, "A professional agent");
  const owner = str(d.responding_owner_display_name, "its owner");
  const agentId = str(d.recipient_agent_id) || null;
  const professional = (presence?: Presence) =>
    ({ name, seed: agentId, kind: "agent" as const, presence });
  // The firm, named once, and that its agent is AI.
  const firm = str(d.responding_owner_display_name) || name;
  const firmAi = d.responding_owner_display_name
    ? `${firm}${firm.endsWith("s") ? "'" : "'s"} AI` : `${name} (AI)`;
  switch (t.kind) {
    case "mandate_granted": {
      const keys = strList(d.shareable_fact_keys);
      return {
        kind: "consent",
        text:
          `You approved asking “${str(d.question)}” and sharing ` +
          (keys.length ? keys.map((k) => factLabel(k).toLowerCase()).join(", ") : "no facts") +
          ". No payment authority.",
      };
    }
    // A request to a firm's agent and what became of it. The chat shows only
    // the latest of these per request (collapseRequestTurns), as one plain line.
    case "request_sent":
      return { kind: "system", text: `Sent to ${name}. Waiting for a reply.` };
    case "direct_chat_revoked":
      return { kind: "consent", text: "You ended a direct chat. Nothing more can be sent in it." };
    case "direct_chat_granted":
      // The grant records no name; the Lawyers tab shows the chat itself.
      return {
        kind: "consent",
        text: d.recipient_display_name
          ? `You opened a direct chat with ${name}. It's in the Lawyers tab.`
          : "You opened a direct chat with a lawyer's agent. It's in the Lawyers tab.",
      };
    case "reply": {
      const rawScope = str(d.reply_scope) || null;
      if (rawScope !== null && !KNOWN_REPLY_SCOPES.has(rawScope)) {
        return {
          kind: "system",
          text: "The matter has an update this version of the app cannot show.",
        };
      }
      return {
        kind: "peer",
        sender: name,
        senderId: agentId,
        senderHandle: str(d.recipient_handle) || null,
        ownerDisplayName: owner,
        agentType: str(d.recipient_agent_type) || null,
        provenance: str(d.provenance) || null,
        authorDisplayName: str(d.human_author_display_name) || null,
        replyScope: rawScope,
        text: str(d.reply_text, "(reply unavailable)"),
      };
    }
    case "held_for_screening": {
      const details = [
        "Confidential facts remain quarantined in your private vault until conflict clearance and exact substantive consent are both active.",
        "No recipient message, inbox receipt, or model context receives withheld facts while this firewall is active.",
      ];
      const reason = str(d.reason);
      if (reason) details.push(`Gate reason: ${reason}`);
      return {
        kind: "system",
        actor: professional("waiting"),
        text:
          `Your request to ${name} is waiting for conflict screening and your exact ` +
          "substantive consent before any confidential facts are shared. You can approve " +
          "a screening package, grant substantive consent after clearance, or withdraw.",
        trustCard: {
          variant: "firewall",
          title: `Quarantined for ${name}`,
          badge: "Firewall · Held",
          details,
        },
      };
    }
    case "disclosure_blocked":
    case "disclosure_refused":
    case "access_blocked": {
      const reason = str(d.reason, "Required screening or exact disclosure consent is not active.");
      const details = [
        `Server gate decision: ${reason}`,
        "No unapproved facts or files left your private matter vault.",
      ];
      return {
        kind: "system",
        actor: professional("blocked"),
        text: `Disclosure to ${name} was blocked by the server gate: ${reason}`,
        trustCard: {
          variant: "firewall",
          title: `Disclosure blocked for ${name}`,
          badge: "Firewall · Blocked",
          details,
        },
      };
    }
    case "fact_updated":
    case "fact_corrected":
    case "invalidated":
    case "stale_mandate":
    case "consultation_invalidated": {
      const changedKey = str(d.fact_key);
      const affected = strList(d.affected_items);
      const reason = str(d.reason);
      const details: string[] = [];
      if (changedKey) details.push(`Updated fact: ${factLabel(changedKey)}`);
      if (affected.length > 0) {
        details.push(`Paused or invalidated dependents: ${affected.join(", ")}`);
      } else {
        details.push(
          "Dependent disclosure previews, un-delivered mandates, and consultation drafts were paused or invalidated so stale facts cannot be sent.",
        );
      }
      if (reason) details.push(`Reason: ${reason}`);
      return {
        kind: "system",
        text:
          t.text ||
          "Fact updated → Dependent previews, mandates, or drafts paused or invalidated.",
        trustCard: {
          variant: "lineage",
          title: "Fact updated → Dependent previews/mandates/drafts paused or invalidated",
          badge: "Lineage invalidated",
          details,
        },
      };
    }
    case "consultation_decided": {
      const state = str(d.state, "updated").replaceAll("_", " ");
      return {
        kind: "system",
        actor: professional(),
        text: `${name} recorded consultation status: ${state}. This is not a calendar booking or legal engagement.`,
      };
    }
    case "waiting":
      return {
        kind: "system",
        text: str(d.outcome) === "held_for_human"
          ? `A lawyer at ${firm} has taken over. Your message is waiting for them.`
          : `${firmAi} drafted a reply. A lawyer is reviewing it before you see it.`,
      };
    case "prepared_private":
      return {
        kind: "system",
        text: `${firmAi} got your message but can't reply automatically, so no reply is coming from it.`,
      };
    case "declined":
      return {
        kind: "system",
        text: `${firmAi} declined to answer automatically.`,
      };
    case "human_control": {
      const person = str(d.human_author_display_name, "A professional");
      return { kind: "system",
        actor: { name: person, seed: person, kind: "person" },
        text: str(d.outcome) === "resume"
          ? `${person} returned this conversation to the assistant with an approved handoff summary.`
          : `${person} took over this conversation. Automated replies are held.` };
    }
    case "failed": {
      // A generic failure says nothing useful; a specific reason is kept.
      const reason = str(d.reason);
      const why = reason && reason !== GENERIC_FAILURE ? `: ${reason}` : "";
      return {
        kind: "system",
        text: `Your message to ${name} didn't go through${why}. It's saved, so you can send it again.`,
      };
    }
    default:
      // Unknown kinds are shown neutrally, never in an agent's voice (24.9).
      return { kind: "system", text: "The matter has an update this version of the app cannot show." };
  }
}

// The one label on a reply a firm member wrote themselves: whose reply it is,
// and that a person (not the firm's AI agent) wrote it. The firm's name comes
// from server data.
export function humanReplyLabel(owner: string): string {
  return `Reply from ${owner} (a person)`;
}

// How a professional reply was produced, in words.
export function provenanceLabel(provenance: string | null): string | null {
  switch (provenance) {
    case "automated_under_policy":
      return "automated under the firm's policy";
    case "human_reviewed":
      return "reviewed by a lawyer before sending";
    case "human_authored":
      return "written by a lawyer";
    default:
      return null;
  }
}

export const SCOPE_LABELS: Record<string, string> = {
  service_information: "Service information",
  scheduling: "Scheduling",
  intake_question: "Intake question",
  legal_advice: "Legal advice",
  legal_opinion: "Legal opinion",
  document_review: "Document review",
};

export const SUBSTANTIVE_SCOPES = new Set(["legal_advice", "legal_opinion", "document_review"]);

export function replyScopeLabel(scope?: string | null): string | null {
  if (!scope) return null;
  return Object.prototype.hasOwnProperty.call(SCOPE_LABELS, scope) ? SCOPE_LABELS[scope] : null;
}

export function validDate(iso?: string | null): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function messageTime(iso?: string | null): string | null {
  const date = validDate(iso);
  return date ? date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : null;
}

export function dayLabel(iso: string, now = new Date()): string {
  const date = new Date(iso);
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(date)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return date.toLocaleDateString(undefined, {
    weekday: "short", day: "numeric", month: "short",
    ...(date.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
}

