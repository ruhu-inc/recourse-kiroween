// Heterogeneous transcript (Grok Bot pattern): conversation, system events and
// (later) interactive widgets share one timeline. Each item is typed so we can
// render agent/user/system/review events distinctly but in one stream.
import { MessageContent } from "./MessageContent";

export type TimelineItem =
  | { kind: "user"; text: string }
  | { kind: "agent"; text: string }
  | { kind: "system"; text: string }
  | { kind: "review"; text: string; reviewer: string }
  | {
    kind: "peer";
    text: string;
    // The responding professional agent's display name and its owner, shown
    // from server data so every professional reply identifies as AI and names
    // who stands behind it (never a hardcoded string).
    sender: string;
    ownerDisplayName: string;
    agentType: string | null;
    provenance: string | null;
    authorDisplayName?: string | null;
    // Non-substantive scope of a professional reply, from server data.
    replyScope?: string | null;
  };

function provenanceLabel(provenance: string | null): string | null {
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

const SCOPE_LABELS: Record<string, string> = {
  service_information: "Service information",
  scheduling: "Scheduling",
  intake_question: "Intake question",
};

export function MatterTimeline({ items }: { items: TimelineItem[] }) {
  return (
    <div className="timeline">
      {items.map((item, i) => {
        switch (item.kind) {
          case "user":
            return (
              <div key={i} className="msg msg-user">
                {item.text}
              </div>
            );
          case "agent":
            return (
              <div key={i} className="msg msg-agent">
                <MessageContent text={item.text} />
              </div>
            );
          case "peer": {
            const label = provenanceLabel(item.provenance);
            return (
              <div key={i} className="msg msg-peer">
                <div className="msg-peer-head">
                  <span className="msg-peer-name">{item.sender}</span>
                  <span className="msg-peer-ai">{item.provenance === "human_authored"
                    ? `${item.authorDisplayName ?? "Professional"} for ${item.ownerDisplayName}`
                    : `AI agent for ${item.ownerDisplayName}`}</span>
                  {label && <span className="provenance-tag">{label}</span>}
                  {item.replyScope && SCOPE_LABELS[item.replyScope] && (
                    <span className="provenance-tag">{SCOPE_LABELS[item.replyScope]}</span>
                  )}
                </div>
                {item.provenance === "human_authored"
                  ? <div className="plain-message">{item.text}</div>
                  : <MessageContent text={item.text} />}
              </div>
            );
          }
          case "review":
            return (
              <div key={i} className="event event-review">
                Lawyer review ({item.reviewer}): {item.text}
              </div>
            );
          case "system":
          default:
            return (
              <div key={i} className="event event-system">
                {item.text}
              </div>
            );
        }
      })}
    </div>
  );
}
