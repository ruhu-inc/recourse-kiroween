// Presence as interface (Grok Bot pattern): the agent's state is shown through
// its avatar, not a separate indicator. Our durable-task states map onto a small
// set of presence modes. Detail is available on hover rather than always shown.

export type Presence =
  | "idle"
  | "thinking"
  | "working"
  | "waiting"
  | "blocked"
  | "done";

const LABEL: Record<Presence, string> = {
  idle: "Ready",
  thinking: "Thinking",
  working: "Working",
  waiting: "Waiting for a reply",
  blocked: "Needs your decision",
  done: "Done",
};

const COLOR: Record<Presence, string> = {
  idle: "#8b8b9a",
  thinking: "#6c8cff",
  working: "#6c8cff",
  waiting: "#e0a33e",
  blocked: "#e05c5c",
  done: "#4caf7d",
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

export function AgentPresence({
  name,
  presence,
  detail,
}: {
  name: string;
  presence: Presence;
  detail?: string;
}) {
  return (
    <div className="agent-presence" title={detail ?? LABEL[presence]}>
      <span
        className={`avatar presence-${presence}`}
        style={{ borderColor: COLOR[presence] }}
        aria-hidden
      >
        <span className="avatar-eyes" />
      </span>
      <div className="agent-presence-text">
        <div className="agent-name">{name}</div>
        <div className="agent-state" style={{ color: COLOR[presence] }}>
          {LABEL[presence]}
        </div>
      </div>
    </div>
  );
}
