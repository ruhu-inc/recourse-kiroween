import type { Presence } from "../components/AgentPresence";
import type { TimelineItem } from "../components/MatterTimeline";
import type { TimelineTurn } from "./api";
import { factLabel } from "./factLabels";

function str(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

// Map one persisted turn to what the timeline renders. Network events carry
// server-resolved names, owner, provenance and the real reply text.
export function turnContent(t: TimelineTurn): TimelineItem {
  if (t.role === "user") return { kind: "user", text: t.text };
  if (t.role === "agent") return { kind: "agent", text: t.text };
  if (t.role === "system") return { kind: "system", text: t.text };
  const d = t.data;
  const name = str(d.recipient_display_name, "A professional agent");
  const owner = str(d.responding_owner_display_name, "its owner");
  const agentId = str(d.recipient_agent_id) || null;
  const professional = (presence?: Presence) =>
    ({ name, seed: agentId, kind: "agent" as const, presence });
  switch (t.kind) {
    case "mandate_granted": {
      const keys = Array.isArray(d.shareable_fact_keys)
        ? (d.shareable_fact_keys as string[])
        : [];
      return {
        kind: "consent",
        text:
          `You approved asking “${str(d.question)}” and sharing ` +
          (keys.length ? keys.map((k) => factLabel(k).toLowerCase()).join(", ") : "no facts") +
          ". No payment authority.",
      };
    }
    case "request_sent":
      return { kind: "system", text: `Request sent to ${name}.`, actor: professional() };
    case "reply":
      return {
        kind: "peer",
        sender: name,
        senderId: agentId,
        senderHandle: str(d.recipient_handle) || null,
        ownerDisplayName: owner,
        agentType: str(d.recipient_agent_type) || null,
        provenance: str(d.provenance) || null,
        authorDisplayName: str(d.human_author_display_name) || null,
        replyScope: str(d.reply_scope) || null,
        text: str(d.reply_text, "(reply unavailable)"),
      };
    case "waiting":
      return {
        kind: "system",
        actor: professional("waiting"),
        text: str(d.outcome) === "held_for_human"
          ? `Your message to ${name} is waiting for the professional who has taken over this conversation.`
          : `${name} (AI agent for ${owner}) prepared an answer that is waiting for a lawyer to review before it is sent to you.`,
      };
    case "prepared_private":
      return {
        kind: "system",
        actor: professional(),
        text: `${name} (AI agent for ${owner}) received your request. Its policy doesn't allow an automatic reply, so no reply is pending from this agent.`,
      };
    case "declined":
      return {
        kind: "system",
        actor: professional(),
        text: `${name} declined to answer automatically.`,
      };
    case "human_control": {
      const person = str(d.human_author_display_name, "A professional");
      return { kind: "system",
        actor: { name: person, seed: person, kind: "person" },
        text: str(d.outcome) === "resume"
          ? `${person} returned this conversation to the assistant with an approved handoff summary.`
          : `${person} took over this conversation. Automated replies are held.` };
    }
    case "failed":
      return {
        kind: "system",
        text: `Your request to ${name} could not be processed: ${str(d.reason, "processing did not complete")}. Your message is saved; you can send it again.`,
      };
    default:
      // Unknown kinds are shown neutrally, never in an agent's voice (24.9).
      return { kind: "system", text: "The matter has an update this version of the app cannot show." };
  }
}
